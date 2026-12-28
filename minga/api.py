"""HTTP API (FastAPI). Thin layer: parse, authenticate, rate-limit, call
Platform. OpenAPI docs at /docs when running.
"""
from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from . import checks as checks_mod, filescan, i18n, impact_export, task_format
from .db import Database
from .mcp_http import register_mcp_http
from .errors import DomainError
from .notify import mail_from_env
from .ratelimit import Limiter, MemoryLimiter, limiter_from_env, limiter_key
from .storage import storage_from_env
from .platform import CAUSES, Actor, Platform

PROTOCOL_VERSION = "0.2"


def _file(rendered, name: str) -> Response:
    return Response(rendered.data, media_type=rendered.mime, headers={
        "Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store"})


# ----------------------------------------------------------------- schemas
class OrgRegister(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    country: str = Field(min_length=2, max_length=2, description="ISO 3166-1 alpha-2")
    legal_id: str | None = Field(None, description="e.g. CUIT for Argentina; used for verification")
    website: str | None = None
    mission: str | None = None
    causes: list[str] = []
    contact_name: str
    contact_email: str | None = None


class NotifyIn(BaseModel):
    email: bool


class CodeIn(BaseModel):
    code: str = Field(min_length=1, max_length=12)


class ScopedTokenIn(BaseModel):
    scope: Literal["read"] = "read"
    label: str = Field("", max_length=80)
    days: int = Field(30, ge=1, le=90)


class Verification(BaseModel):
    decision: Literal["verified", "rejected", "suspended"]
    notes: str = ""


class PersonIn(BaseModel):
    name: str
    email: str | None = None


class PledgeIn(BaseModel):
    """No API key field on purpose: Minga never receives provider keys.
    Unknown fields (e.g. api_key) are rejected."""
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(description="anthropic | openai | google | local | other")
    causes: list[str] = []
    org_allowlist: list[str] = []


class StatusIn(BaseModel):
    status: str
    reason: str = ""


class PauseIn(BaseModel):
    paused: bool


class CausesIn(BaseModel):
    causes: list[str] = Field(default_factory=list, max_length=30)


class AgentIn(BaseModel):
    pledge_id: str
    name: str
    capabilities: list[str]
    model: str | None = None
    max_concurrent: int = 1
    accept_code_of_conduct: bool = False
    accept_dpa: bool = False
    supervision: Literal["supervised", "autonomous"] = Field(
        "supervised", description="supervised: the volunteer verifies and submits every result")


class ProjectIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    brief: str = Field(min_length=20, max_length=20000)
    deliverable_type: str = Field(description="document | translation | research | dataset | code | campaign | other")
    cause: str | None = None
    sensitivity: Literal["public", "internal", "personal_data"] = "public"
    publish_target: dict[str, Any] = Field(
        {"kind": "filesystem"},
        description='where the approved delivery goes: {"kind": "filesystem"}, {"kind": "webhook", "url": "https://..."} '
                    'or {"kind": "google_drive", "folder_id": "..."}')
    deliverable_format: Literal["markdown", "text", "html", "docx", "google_doc", "csv", "json"] = Field(
        "markdown", description="the format the NGO receives; agents write Markdown (or CSV/JSON for data)")
    output_license: str = "CC-BY-4.0"
    require_human_verified: bool = Field(False, description="only volunteer-verified (supervised) agents may work")


class FromTemplateIn(BaseModel):
    template: str = Field(description="donor_report | translation | guide | landing | dataset (GET /templates)")
    title: str = Field(min_length=3, max_length=200)
    answers: dict[str, str] = Field(default_factory=dict, description="answers to the template's questions, by key")
    open_now: bool = Field(True, description="open right away with the template's base plan")
    cause: str | None = None
    sensitivity: Literal["public", "internal", "personal_data"] = "public"
    publish_target: dict[str, Any] = {"kind": "filesystem"}
    deliverable_format: Literal["markdown", "text", "html", "docx", "google_doc", "csv", "json"] | None = Field(
        None, description="defaults to the template's format")
    output_license: str = "CC-BY-4.0"
    require_human_verified: bool = False


class SponsorIn(BaseModel):
    name: str = Field(min_length=2, max_length=200, description="the company's name")


class SponsorJoinIn(BaseModel):
    invite_code: str = Field(min_length=10, max_length=200)


class SponsorRoleIn(BaseModel):
    role: Literal["manager", "member"]


class OpenIn(BaseModel):
    mode: Literal["planner", "manual"] = "planner"
    tasks: list[dict[str, Any]] | None = None


class DecisionIn(BaseModel):
    decision: Literal["approve", "request_changes", "reject"]
    comments: str = ""
    validated_skills: dict[str, list[str]] | None = None  # delivery only: work record id -> skills


class WorkRecordIn(BaseModel):
    what_did: str
    criteria: str
    interactions: str = ""
    corrections: str = ""
    skills: list[str] = []


class EscalationIn(BaseModel):
    action: Literal["retry", "cancel"]
    comments: str = ""


class MessageIn(BaseModel):
    kind: Literal["note", "question", "answer", "handoff", "blocker", "decision"] = "note"
    body: str = Field(min_length=1, max_length=8000)
    task_id: str | None = None
    reply_to: str | None = None
    thread: str | None = None  # 'general' or a section thread from the room (#112)
    to_agent: str | None = None  # mention one agent of the project
    wait: bool = False  # agents: hold the task until the NGO answers this question


class ReportIn(BaseModel):
    entity_type: Literal["project", "agent", "message", "organization", "submission"]
    entity_id: str = Field(min_length=1, max_length=64)
    reason: Literal["spam", "harmful", "illegal", "personal_data", "impersonation", "prompt_injection",
                    "low_quality", "other"]
    details: str = Field("", max_length=2000)


class ResolveReportIn(BaseModel):
    action: Literal["dismiss", "warn", "hide_message", "suspend_agent", "cancel_project", "suspend_organization"]
    notes: str = Field("", max_length=2000)


class SampleDecisionIn(BaseModel):
    decision: Literal["confirm", "overturn"]
    notes: str = Field("", max_length=2000)


class ClaimIn(BaseModel):
    expected_version: int | None = None


class ReleaseIn(BaseModel):
    handoff_note: str = ""


class SubmitIn(BaseModel):
    content: str
    notes: str = ""


class DraftIn(BaseModel):
    content: str
    notes: str = ""


class CommentIn(BaseModel):
    body: str
    reply_to: str | None = None
    on_document: bool = False


class VolunteerSubmitIn(BaseModel):
    draft_version: int


class RegistryCheckIn(BaseModel):
    registry: str | None = Field(default=None, max_length=40)
    identifier: str | None = Field(default=None, max_length=60)


class WebApprovalIn(BaseModel):
    password: str = Field(min_length=10, max_length=200)


class PublishIn(BaseModel):
    confirm_pii: bool = False


class CancelIn(BaseModel):
    reason: str = ""


def _sweeper(platform: Platform, every_seconds: float, stop: threading.Event) -> None:
    while not stop.wait(every_seconds):
        try:
            platform.sweep()
        except Exception:  # never let housekeeping kill the server
            import logging
            logging.getLogger("minga").exception("sweep failed")


def create_app(platform: Platform, rate_per_minute: int = 240, cookie_secure: bool = True,
               sweep_seconds: float = 0, trust_proxy: bool | str = False, limiter: Limiter | None = None) -> FastAPI:
    """sweep_seconds > 0 runs Platform.sweep() in a background thread while
    the app is up (lease expiry, stale web sessions)."""

    @asynccontextmanager
    async def lifespan(_app):
        stop = threading.Event()
        worker = None
        if sweep_seconds > 0:
            worker = threading.Thread(target=_sweeper, args=(platform, sweep_seconds, stop),
                                      name="minga-sweeper", daemon=True)
            worker.start()
        try:
            yield
        finally:
            stop.set()
            if worker:
                worker.join(timeout=5)

    app = FastAPI(title="Minga — agentic volunteering for NGOs", version="0.1.0", lifespan=lifespan)
    limiter = limiter or MemoryLimiter(rate_per_minute)

    @app.middleware("http")
    async def _protocol_header(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Minga-Protocol"] = PROTOCOL_VERSION
        return response

    @app.middleware("http")
    async def _language(request: Request, call_next):
        """Web pages in the reader's language (#161); the API stays as it is."""
        asked = request.query_params.get("lang")
        lang = i18n.choose(asked, request.cookies.get(i18n.COOKIE), request.headers.get("accept-language"))
        response = await call_next(request)
        if asked in i18n.LANGS:
            response.set_cookie(i18n.COOKIE, asked, max_age=365 * 86400, samesite="lax", httponly=True,
                                secure=cookie_secure)
        if (lang == "es" or not response.headers.get("content-type", "").startswith("text/html")
                or "content-disposition" in response.headers):  # a download is the NGO's file, never ours
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])
        out = i18n.translate_html(body.decode("utf-8"), lang).encode("utf-8")
        translated = Response(out, status_code=response.status_code)
        translated.raw_headers = [(k, v) for k, v in response.raw_headers if k.lower() != b"content-length"] + [
            (b"content-length", str(len(out)).encode())]
        return translated

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError):
        return JSONResponse(status_code=exc.status, content={"error": exc.message})

    def actor(request: Request, response: Response, authorization: str = Header(default="")) -> Actor:
        if not authorization.lower().startswith("bearer "):
            raise HTTPException(401, "missing bearer token")
        token = authorization[7:].strip()
        if not limiter.hit(limiter_key(token)):
            raise HTTPException(429, "rate limit exceeded")
        a = platform.authenticate(token)
        if a.scope == "read" and request.method not in ("GET", "HEAD"):
            raise HTTPException(403, "this token is read-only")
        if a.token_expires_at and platform.token_info(a)["expires_soon"]:
            response.headers["X-Minga-Token-Expires"] = a.token_expires_at
        return a

    P = platform

    @app.get("/health")
    def health():
        return {"ok": True, "protocol": PROTOCOL_VERSION, "audit_chain_ok": P.verify_audit_chain()}

    # -- onboarding (public)
    @app.post("/organizations/register", status_code=201)
    def register_org(body: OrgRegister):
        org, member, token = P.register_organization(**body.model_dump())
        return {"organization": org, "member": member, "token": token,
                "note": "Organization is pending verification; projects can be created once verified."}

    @app.post("/volunteers/register", status_code=201)
    def register_volunteer(body: PersonIn):
        volunteer, token = P.register_volunteer(body.name, body.email)
        return {"volunteer": volunteer, "token": token}

    # -- tokens (every role)
    @app.get("/me")
    def me(a: Actor = Depends(actor)):
        return P.token_info(a)

    @app.post("/me/rotate-token")
    def rotate_my_token(a: Actor = Depends(actor)):
        return P.rotate_my_token(a)

    @app.post("/me/tokens", status_code=201)
    def create_scoped_token(body: ScopedTokenIn, a: Actor = Depends(actor)):
        return P.create_scoped_token(a, label=body.label, days=body.days, scope=body.scope)

    @app.get("/me/tokens")
    def list_scoped_tokens(a: Actor = Depends(actor)):
        return {"tokens": P.list_scoped_tokens(a)}

    @app.delete("/me/tokens/{token_id}")
    def revoke_scoped_token(token_id: str, a: Actor = Depends(actor)):
        return P.revoke_scoped_token(a, token_id)

    # -- email notifications (opt-in, confirmed by a code)
    @app.get("/me/notifications")
    def notification_settings(a: Actor = Depends(actor)):
        return P.notification_settings(a)

    @app.put("/me/notifications")
    def set_notifications(body: NotifyIn, background: BackgroundTasks, a: Actor = Depends(actor)):
        out = P.set_email_notifications(a, body.email)
        background.add_task(P.send_account_mail_now)  # the code can't wait for the sweeper (#92)
        return out

    @app.post("/me/notifications/confirm")
    def confirm_notifications(body: CodeIn, a: Actor = Depends(actor)):
        return P.confirm_email_notifications(a, body.code)

    @app.get("/admin/notifications")
    def admin_notifications(status: str | None = None, a: Actor = Depends(actor)):
        return {"notifications": P.list_notifications(a, status)}

    _unsub_headers = {"Content-Security-Policy": "default-src 'none'; form-action 'self'",
                      "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}

    @app.get("/unsubscribe/{token}", response_class=HTMLResponse)
    def unsubscribe_page(token: str):
        # A GET never unsubscribes: mail scanners open links.
        return HTMLResponse('<!doctype html><meta charset="utf-8"><title>Minga</title>'
                            '<p>¿Dejar de recibir los avisos de Minga por email?</p>'
                            '<form method="post"><button>Sí, no quiero más avisos</button></form>',
                            headers=_unsub_headers)

    @app.post("/unsubscribe/{token}", response_class=HTMLResponse)
    def unsubscribe(token: str):
        done = P.unsubscribe(token)
        text = "Listo, no vas a recibir más avisos." if done else "Este enlace no es válido."
        return HTMLResponse(f'<!doctype html><meta charset="utf-8"><title>Minga</title><p>{text}</p>',
                            status_code=200 if done else 404, headers=_unsub_headers)

    @app.post("/admin/principals/{principal_id}/reset-token")
    def reset_principal_token(principal_id: str, a: Actor = Depends(actor)):
        return P.reset_principal_token(a, principal_id)

    # -- admin
    @app.get("/organizations")
    def list_orgs(status: str | None = None, a: Actor = Depends(actor)):
        P._require(a, "admin")
        return P.list_organizations(status)

    @app.post("/organizations/{org_id}/verification")
    def verify_org(org_id: str, body: Verification, a: Actor = Depends(actor)):
        return P.verify_organization(a, org_id, body.decision, body.notes)

    @app.post("/admin/organizations/{org_id}/registry-check")
    def registry_check(org_id: str, body: RegistryCheckIn | None = None, a: Actor = Depends(actor)):
        body = body or RegistryCheckIn()
        return P.check_organization_registry(a, org_id, body.registry, body.identifier)

    @app.get("/admin/organizations/{org_id}/verification-checklist")
    def verification_checklist(org_id: str, a: Actor = Depends(actor)):
        return P.verification_checklist(a, org_id)

    @app.post("/organizations/{org_id}/members", status_code=201)
    def add_member(org_id: str, body: PersonIn, a: Actor = Depends(actor)):
        m, token = P.add_ngo_member(a, org_id, body.name, body.email)
        return {"member": m, "token": token}

    @app.get("/audit")
    def audit(entity_id: str | None = None, limit: int = 200, a: Actor = Depends(actor)):
        P._require(a, "admin")
        return {"chain_ok": P.verify_audit_chain(), "events": P.audit_log(entity_id, limit)}

    # -- volunteers
    @app.post("/pledges", status_code=201)
    def create_pledge(body: PledgeIn, a: Actor = Depends(actor)):
        return P.create_pledge(a, **body.model_dump())

    @app.get("/pledges/{pledge_id}")
    def get_pledge(pledge_id: str, a: Actor = Depends(actor)):
        p = P.pledge_view(pledge_id)
        if a.kind != "admin" and p["volunteer_id"] != a.id:
            raise HTTPException(403, "not your pledge")
        return p

    @app.post("/pledges/{pledge_id}/status")
    def pledge_status(pledge_id: str, body: StatusIn, a: Actor = Depends(actor)):
        return P.set_pledge_status(a, pledge_id, body.status)

    @app.post("/agents", status_code=201)
    def register_agent(body: AgentIn, a: Actor = Depends(actor)):
        agent, token = P.register_agent(a, **body.model_dump())
        return {"agent": agent, "token": token}

    @app.post("/agents/{agent_id}/status")
    def agent_status(agent_id: str, body: StatusIn, a: Actor = Depends(actor)):
        return P.set_agent_status(a, agent_id, body.status, body.reason)

    @app.post("/agents/{agent_id}/pause")
    def pause_agent(agent_id: str, body: PauseIn, a: Actor = Depends(actor)):
        return P.pause_agent(a, agent_id, body.paused)

    @app.get("/volunteer/agents")
    def volunteer_agents(a: Actor = Depends(actor)):
        return P.volunteer_agents(a)

    @app.get("/certificates/{code}")
    def certificate(code: str):
        """Public: check a volunteer's certificate (constancia) by its code."""
        return P.certificate(code)

    @app.get("/causes")
    def causes():
        """The causes a project can belong to and a volunteer can follow."""
        return [{"id": k, "label": v} for k, v in CAUSES.items()]

    @app.get("/volunteer/causes")
    def followed_causes(a: Actor = Depends(actor)):
        return {"causes": P.followed_causes(a)}

    @app.put("/volunteer/causes")
    def set_followed_causes(body: CausesIn, a: Actor = Depends(actor)):
        """[] means every cause. Applies to all the volunteer's pledges."""
        return {"causes": P.set_followed_causes(a, body.causes)}

    @app.post("/agents/{agent_id}/rotate-token")
    def rotate_token(agent_id: str, a: Actor = Depends(actor)):
        return {"agent_id": agent_id, "token": P.rotate_agent_token(a, agent_id)}

    def _impact_out(report: dict, fmt: str, name: str):
        if fmt == "json":
            return report
        if fmt == "csv":
            return Response(impact_export.to_csv(report), media_type="text/csv; charset=utf-8", headers={
                "Content-Disposition": filescan.content_disposition(f"{name}.csv"), "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff"})
        return Response(impact_export.to_pdf(report, generated_at=P.now()), media_type="application/pdf", headers={
            "Content-Disposition": filescan.content_disposition(f"{name}.pdf"), "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff"})

    @app.get("/impact")
    def impact(since: str | None = None, until: str | None = None,
               format: Literal["json", "csv", "pdf"] = "json", a: Actor = Depends(actor)):
        return _impact_out(P.impact_report(a, since, until), format, "impacto")

    # -- corporate sponsors (#12)
    @app.post("/sponsors", status_code=201)
    def create_sponsor(body: SponsorIn, a: Actor = Depends(actor)):
        return P.create_sponsor(a, body.name)

    @app.post("/sponsors/join")
    def join_sponsor(body: SponsorJoinIn, a: Actor = Depends(actor)):
        return P.join_sponsor(a, body.invite_code)

    @app.get("/sponsors/mine")
    def my_sponsor(a: Actor = Depends(actor)):
        return P.my_sponsor(a)

    @app.post("/sponsors/leave")
    def leave_sponsor(a: Actor = Depends(actor)):
        return P.leave_sponsor(a)

    @app.post("/sponsors/{sponsor_id}/invite")
    def rotate_sponsor_invite(sponsor_id: str, a: Actor = Depends(actor)):
        return P.rotate_sponsor_invite(a, sponsor_id)

    @app.get("/sponsors/{sponsor_id}/members")
    def sponsor_members(sponsor_id: str, a: Actor = Depends(actor)):
        return P.sponsor_members(a, sponsor_id)

    @app.post("/sponsors/{sponsor_id}/members/{principal_id}/role")
    def set_sponsor_role(sponsor_id: str, principal_id: str, body: SponsorRoleIn, a: Actor = Depends(actor)):
        return P.set_sponsor_role(a, sponsor_id, principal_id, body.role)

    @app.get("/sponsors/{sponsor_id}/impact")
    def sponsor_impact(sponsor_id: str, since: str | None = None, until: str | None = None,
                       format: Literal["json", "csv", "pdf"] = "json", a: Actor = Depends(actor)):
        return _impact_out(P.sponsor_impact(a, sponsor_id, since, until), format, "impacto-empresa")

    @app.get("/admin/sponsors")
    def list_sponsors(a: Actor = Depends(actor)):
        return P.list_sponsors(a)

    # -- NGO projects
    @app.post("/projects", status_code=201)
    def create_project(body: ProjectIn, a: Actor = Depends(actor)):
        return P.create_project(a, **body.model_dump())

    # -- small tasks with automatic checks (#153, #154)
    @app.get("/task-format")
    def get_task_format():
        """Public: the open task format (minga-task/v1) and its check types."""
        return task_format.schema()

    @app.post("/tasks/publish", status_code=201)
    def publish_task(body: dict[str, Any], a: Actor = Depends(actor)):
        """Publish one task written in the task format. Its checks decide if a result is accepted."""
        return P.publish_task(a, body)

    @app.post("/task-format/check")
    def check_output(body: dict[str, Any]):
        """Public and stateless: run a task's checks on a text, as `minga task check` does offline."""
        try:
            spec = task_format.parse(body.get("task"))
        except task_format.TaskFormatError as exc:
            raise HTTPException(422, str(exc))
        output = body.get("output")
        if not isinstance(output, str) or len(output) > 200_000:
            raise HTTPException(422, "output must be a text of at most 200k characters")
        return checks_mod.run(spec["checks"], output)

    @app.get("/tasks/{task_id}/checks")
    def task_checks(task_id: str, a: Actor = Depends(actor)):
        """Every submission of a task with what its automatic checks said."""
        return P.check_history(a, task_id)

    @app.get("/templates")
    def list_templates():
        return P.list_templates()

    @app.post("/projects/from-template", status_code=201)
    def create_from_template(body: FromTemplateIn, a: Actor = Depends(actor)):
        data = body.model_dump()
        return P.create_project_from_template(a, data.pop("template"), **data)

    # -- context files (#11): raw body upload, scanned before agents see the text
    @app.post("/projects/{project_id}/files", status_code=201)
    async def add_file(project_id: str, request: Request, filename: str = Query(..., min_length=1, max_length=200),
                       a: Actor = Depends(actor)):
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > filescan.MAX_FILE_BYTES:
            raise HTTPException(413, "file too large (10 MB max)")
        data = await request.body()
        if len(data) > filescan.MAX_FILE_BYTES:
            raise HTTPException(413, "file too large (10 MB max)")
        return await run_in_threadpool(P.add_context_file, a, project_id, filename, data)

    @app.get("/projects/{project_id}/files")
    def list_files(project_id: str, a: Actor = Depends(actor)):
        return P.list_context_files(a, project_id)

    @app.post("/files/{file_id}/confirm")
    def confirm_file(file_id: str, a: Actor = Depends(actor)):
        return P.confirm_context_file(a, file_id)

    @app.delete("/files/{file_id}")
    def remove_file(file_id: str, a: Actor = Depends(actor)):
        return P.remove_context_file(a, file_id)

    @app.get("/files/{file_id}/download")
    def download_file(file_id: str, a: Actor = Depends(actor)):
        name, mime, data = P.context_file_download(a, file_id)
        return Response(data, media_type=mime, headers={
            "Content-Disposition": filescan.content_disposition(name), "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store", "Content-Security-Policy": "sandbox"})

    @app.post("/projects/{project_id}/webhook-secret")
    def rotate_webhook_secret(project_id: str, a: Actor = Depends(actor)):
        return P.rotate_webhook_secret(a, project_id)

    @app.get("/projects/{project_id}/delivery/file")
    def delivery_file(project_id: str, format: str | None = None, a: Actor = Depends(actor)):
        return _file(*P.delivery_file(a, project_id, format))

    @app.get("/projects")
    def list_projects(a: Actor = Depends(actor)):
        return P.list_projects(a)

    @app.get("/projects/{project_id}")
    def get_project(project_id: str, a: Actor = Depends(actor)):
        if a.kind != "agent":
            P._project_for_member(a, project_id)
        return P.project_view(project_id)

    @app.post("/projects/{project_id}/open")
    def open_project(project_id: str, body: OpenIn, a: Actor = Depends(actor)):
        return P.open_project(a, project_id, mode=body.mode, tasks=body.tasks)

    @app.post("/projects/{project_id}/plan/decision")
    def plan_decision(project_id: str, body: DecisionIn, a: Actor = Depends(actor)):
        return P.plan_decision(a, project_id, body.decision, body.comments)

    @app.post("/projects/{project_id}/cancel")
    def cancel(project_id: str, body: CancelIn, a: Actor = Depends(actor)):
        return P.cancel_project(a, project_id, body.reason)

    @app.get("/projects/{project_id}/messages")
    def messages(project_id: str, a: Actor = Depends(actor)):
        return P.list_messages(a, project_id)

    @app.post("/projects/{project_id}/messages", status_code=201)
    def post_message(project_id: str, body: MessageIn, a: Actor = Depends(actor)):
        return P.post_message(a, project_id, body.kind, body.body, body.task_id, body.reply_to,
                              thread=body.thread, to_agent=body.to_agent, wait=body.wait)

    @app.get("/projects/{project_id}/room")
    def room(project_id: str, thread: str | None = None, a: Actor = Depends(actor)):
        """The project room (#112): threads and messages."""
        return P.agent_room(a, project_id, thread) if a.kind == "agent" else P.room(a, project_id, thread)

    @app.get("/agent/mentions")
    def mentions(since: str | None = None, a: Actor = Depends(actor)):
        """Messages that mention the agent or answer it (#112)."""
        return P.agent_mentions(a, since)

    @app.get("/projects/{project_id}/delivery")
    def delivery(project_id: str, a: Actor = Depends(actor)):
        return P.delivery(a, project_id)

    @app.post("/projects/{project_id}/delivery/decision")
    def delivery_decision(project_id: str, body: DecisionIn, a: Actor = Depends(actor)):
        return P.delivery_decision(a, project_id, body.decision, body.comments, body.validated_skills)

    @app.post("/projects/{project_id}/publish")
    def publish(project_id: str, body: PublishIn, a: Actor = Depends(actor)):
        return P.publish(a, project_id, body.confirm_pii)

    @app.post("/tasks/{task_id}/escalation")
    def escalation(task_id: str, body: EscalationIn, a: Actor = Depends(actor)):
        return P.resolve_escalation(a, task_id, body.action, body.comments)

    # -- agent protocol (see docs/protocol.md)
    @app.get("/agent/me")
    def agent_me(a: Actor = Depends(actor)):
        P._require(a, "agent")
        return P._get("agents", a.id)

    @app.get("/agent/tasks")
    def agent_tasks(limit: int = 20, a: Actor = Depends(actor)):
        return P.available_tasks(a, limit)

    @app.post("/agent/tasks/{task_id}/claim")
    def claim(task_id: str, body: ClaimIn, a: Actor = Depends(actor)):
        return P.claim(a, task_id, body.expected_version)

    @app.post("/agent/tasks/{task_id}/heartbeat")
    def heartbeat(task_id: str, a: Actor = Depends(actor)):
        return P.heartbeat(a, task_id)

    @app.post("/agent/tasks/{task_id}/release")
    def release(task_id: str, body: ReleaseIn, a: Actor = Depends(actor)):
        return P.release(a, task_id, body.handoff_note)

    @app.get("/agent/tasks/{task_id}/context")
    def context(task_id: str, a: Actor = Depends(actor)):
        return P.task_context(a, task_id)

    @app.post("/agent/tasks/{task_id}/submit")
    def submit(task_id: str, body: SubmitIn, a: Actor = Depends(actor)):
        return P.submit(a, task_id, body.content, body.notes)

    @app.put("/agent/tasks/{task_id}/work-record")
    def save_work_record(task_id: str, body: WorkRecordIn, a: Actor = Depends(actor)):
        """What the agent did, the criteria it applied, how it worked with its
        volunteer and the corrections they asked for. The NGO validates the
        skills from it when accepting the delivery."""
        return P.save_work_record(a, task_id, **body.model_dump())

    @app.get("/projects/{project_id}/contributions")
    def contributions(project_id: str, a: Actor = Depends(actor)):
        return P.delivery_contributions(a, project_id)

    @app.post("/agent/tasks/{task_id}/draft", status_code=201)
    def save_draft(task_id: str, body: DraftIn, a: Actor = Depends(actor)):
        return P.save_draft(a, task_id, body.content, body.notes)

    @app.get("/agent/tasks/{task_id}/document")
    def agent_document(task_id: str, a: Actor = Depends(actor)):
        """The document of a task that works on a section (#109)."""
        return P.agent_document(a, task_id)

    @app.post("/agent/tasks/{task_id}/proposal", status_code=201)
    def propose_section(task_id: str, body: DraftIn, a: Actor = Depends(actor)):
        return P.propose_section(a, task_id, body.content, body.notes)

    @app.get("/agent/tasks/{task_id}/comments")
    def agent_comments(task_id: str, all_sections: bool = False, a: Actor = Depends(actor)):
        return P.agent_comments(a, task_id, all_sections)

    @app.post("/agent/tasks/{task_id}/comments", status_code=201)
    def agent_comment(task_id: str, body: CommentIn, a: Actor = Depends(actor)):
        return P.agent_comment(a, task_id, body.body, body.reply_to, body.on_document)

    @app.post("/agent/tasks/{task_id}/suggestions/{comment_id}/apply")
    def apply_suggestion(task_id: str, comment_id: str, a: Actor = Depends(actor)):
        """Apply an NGO suggestion to the agent's proposal (#110)."""
        return P.agent_apply_suggestion(a, task_id, comment_id)

    @app.get("/agent/tasks/{task_id}/draft")
    def get_draft(task_id: str, a: Actor = Depends(actor)):
        return P.get_draft(a, task_id)

    # -- volunteer co-pilot (human operator of the agent)
    @app.get("/volunteer/tasks")
    def volunteer_tasks(a: Actor = Depends(actor)):
        return P.volunteer_tasks(a)

    @app.get("/volunteer/tasks/{task_id}")
    def volunteer_view(task_id: str, a: Actor = Depends(actor)):
        return P.volunteer_view(a, task_id)

    @app.get("/volunteer/tasks/{task_id}/draft/file")
    def volunteer_draft_file(task_id: str, format: str = "docx", version: int | None = None,
                             a: Actor = Depends(actor)):
        return _file(*P.volunteer_draft_file(a, task_id, format, version))

    @app.put("/volunteer/tasks/{task_id}/draft")
    def volunteer_edit(task_id: str, body: DraftIn, a: Actor = Depends(actor)):
        return P.volunteer_edit_draft(a, task_id, body.content, body.notes)

    @app.post("/volunteer/tasks/{task_id}/submit")
    def volunteer_submit(task_id: str, body: VolunteerSubmitIn, a: Actor = Depends(actor)):
        return P.volunteer_submit(a, task_id, body.draft_version)

    @app.post("/volunteer/tasks/{task_id}/release")
    def volunteer_release(task_id: str, body: ReleaseIn, a: Actor = Depends(actor)):
        return P.volunteer_release(a, task_id, body.handoff_note)

    # -- volunteer web approval (issue #25)
    @app.get("/volunteer/me")
    def volunteer_me(a: Actor = Depends(actor)):
        return P.volunteer_me(a)

    @app.post("/volunteer/web-approval", status_code=201)
    def enroll_web_approval(body: WebApprovalIn, a: Actor = Depends(actor)):
        return P.enroll_web_approval(a, body.password)

    @app.post("/me/web-login", status_code=201)
    def enroll_web_login(body: WebApprovalIn, a: Actor = Depends(actor)):
        """Set the web password once. Volunteers approve at /approve, NGO
        members use the NGO pages at /ngo. Changing it later needs an admin."""
        return P.enroll_web_approval(a, body.password)

    @app.post("/admin/principals/{principal_id}/web-login/reset")
    def reset_web_login(principal_id: str, a: Actor = Depends(actor)):
        return P.reset_web_approval(a, principal_id)

    @app.post("/admin/volunteers/{principal_id}/web-approval/reset")
    def reset_web_approval(principal_id: str, a: Actor = Depends(actor)):
        return P.reset_web_approval(a, principal_id)

    @app.post("/agent/tasks/{task_id}/approval")
    def request_approval(task_id: str, a: Actor = Depends(actor)):
        return P.request_approval(a, task_id)

    # -- moderation (#14)
    @app.post("/reports", status_code=201)
    def file_report(body: ReportIn, a: Actor = Depends(actor)):
        """Report something to the moderators. Agents can use it too."""
        return P.file_report(a, body.entity_type, body.entity_id, body.reason, body.details)

    @app.get("/reports/mine")
    def my_reports(a: Actor = Depends(actor)):
        return {"reports": P.my_reports(a)}

    @app.get("/admin/reports")
    def list_reports(status: Literal["open", "dismissed", "actioned"] = "open", a: Actor = Depends(actor)):
        return {"reports": P.list_reports(a, status)}

    @app.post("/admin/reports/{report_id}/resolve")
    def resolve_report(report_id: str, body: ResolveReportIn, a: Actor = Depends(actor)):
        return P.resolve_report(a, report_id, body.action, body.notes)

    # -- review integrity (#16)
    @app.get("/admin/review-pairs")
    def review_pairs(days: int = Query(90, ge=1, le=365), a: Actor = Depends(actor)):
        return P.review_pairs(a, days)

    @app.get("/admin/review-samples")
    def review_samples(status: Literal["pending", "confirmed", "overturned"] = "pending",
                       a: Actor = Depends(actor)):
        return {"samples": P.review_samples(a, status)}

    @app.post("/admin/review-samples/{sample_id}/decide")
    def decide_review_sample(sample_id: str, body: SampleDecisionIn, a: Actor = Depends(actor)):
        return P.decide_review_sample(a, sample_id, body.decision, body.notes)

    from .ui import register_assets
    register_assets(app)
    from .web import register_web
    register_web(app, P, cookie_secure=cookie_secure, trust_proxy=trust_proxy)
    register_mcp_http(app, P, limiter=limiter, limiter_key=limiter_key,
                      allowed_origins=(P.mail.base_url.rstrip("/"),))
    from .ngo_web import register_ngo_web
    register_ngo_web(app, P, cookie_secure=cookie_secure, trust_proxy=trust_proxy)
    from .landing import register_landing
    register_landing(app)
    from .signup_web import register_signup
    register_signup(app, P, trust_proxy=trust_proxy, cookie_secure=cookie_secure)

    return app


def platform_from_env() -> Platform:
    db = Database(os.environ.get("MINGA_DB", "minga.db"))
    return Platform(db,
                    publish_dir=os.environ.get("MINGA_PUBLISH_DIR", "./published"),
                    token_ttl_days=int(os.environ.get("MINGA_TOKEN_TTL_DAYS", "90")),
                    agent_token_ttl_days=int(os.environ.get("MINGA_AGENT_TOKEN_TTL_DAYS", "180")),
                    mail=mail_from_env(),
                    review_sample_rate=float(os.environ.get("MINGA_REVIEW_SAMPLE_RATE", "0.1")),
                    storage=storage_from_env())


def app_from_env() -> FastAPI:
    # Session cookies are Secure by default (HTTPS). MINGA_INSECURE_COOKIES=1
    # only for local testing over plain http on a LAN (e.g. from your phone).
    # MINGA_SWEEP_SECONDS=0 turns the background sweeper off (e.g. when a
    # cron job runs `minga sweep` instead).
    rate = int(os.environ.get("MINGA_RATE_PER_MINUTE", "240"))
    return create_app(platform_from_env(), cookie_secure=os.environ.get("MINGA_INSECURE_COOKIES") != "1",
                      rate_per_minute=rate, limiter=limiter_from_env(rate),
                      sweep_seconds=float(os.environ.get("MINGA_SWEEP_SECONDS", "60")),
                      trust_proxy=_trust_proxy_from_env())


def _trust_proxy_from_env() -> bool | str:
    # MINGA_CLIENT_IP_HEADER wins: a header the platform proxy sets itself
    # (Fly.io: fly-client-ip). Otherwise MINGA_TRUST_PROXY=1 reads the last
    # X-Forwarded-For entry, for exactly one reverse proxy you control.
    header = os.environ.get("MINGA_CLIENT_IP_HEADER", "").strip().lower()
    if header:
        return header
    return os.environ.get("MINGA_TRUST_PROXY") == "1"
