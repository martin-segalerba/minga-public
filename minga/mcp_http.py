"""Remote MCP endpoint (issue #81): the same tools as the stdio bridge, served
at POST /mcp over Streamable HTTP, so an agent like Claude Code or Poke can
volunteer with no install: the volunteer gives its client the URL and the
agent token (Authorization: Bearer agt_...).

Stateless and JSON-only: every POST carries one JSON-RPC message and gets one
JSON answer, no session id and no server-sent events. The tools call the
platform directly as the agent, so the same rules hold as on the API: the
agent only saves drafts and asks for approval, and its volunteer approves on
the web. Elicitation needs a stream back to the client, so it is not offered
here; approval always goes through the volunteer's /approve link.
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from .client import MingaError
from .errors import DomainError
from .mcp_server import handle
from .platform import Actor, Platform

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26")
MESSAGE_KINDS = ("note", "question", "answer", "handoff", "blocker", "decision")


class LocalClient:
    """The MingaClient interface the MCP tools use, calling the platform in
    process as the agent. Domain errors come back as MingaError, as they would
    over HTTP."""

    def __init__(self, platform: Platform, actor: Actor):
        self.P, self.a = platform, actor

    @property
    def base_url(self) -> str:
        return self.P.mail.base_url

    def _run(self, fn, *args, **kwargs) -> Any:
        try:
            return fn(self.a, *args, **kwargs)
        except DomainError as exc:
            raise MingaError(exc.status, exc.message) from None

    @staticmethod
    def _text(value, field: str, *, min_len: int = 0, max_len: int = 200_000) -> str:
        if not isinstance(value, str) or not (min_len <= len(value) <= max_len):
            raise MingaError(422, f"{field} must be text of {min_len} to {max_len} characters")
        return value

    def list_tasks(self, limit: int = 20):
        if not isinstance(limit, int) or not 1 <= limit <= 100:
            raise MingaError(422, "limit must be 1 to 100")
        return self._run(self.P.available_tasks, limit)

    def claim(self, task_id: str, expected_version: int | None = None):
        return self._run(self.P.claim, task_id, expected_version)

    def context(self, task_id: str):
        return self._run(self.P.task_context, task_id)

    def heartbeat(self, task_id: str):
        return self._run(self.P.heartbeat, task_id)

    def save_draft(self, task_id: str, content: str, notes: str = ""):
        return self._run(self.P.save_draft, task_id, self._text(content, "content", min_len=1),
                         self._text(notes, "notes", max_len=4000))

    def get_draft(self, task_id: str):
        return self._run(self.P.get_draft, task_id)

    def document(self, task_id: str):
        return self._run(self.P.agent_document, task_id)

    def propose(self, task_id: str, content: str, notes: str = ""):
        return self._run(self.P.propose_section, task_id, self._text(content, "content", min_len=1),
                         self._text(notes, "notes", max_len=4000))

    def comments(self, task_id: str, all_sections: bool = False):
        return self._run(self.P.agent_comments, task_id, bool(all_sections))

    def comment(self, task_id: str, body: str, reply_to: str | None = None, on_document: bool = False):
        if reply_to is not None and not isinstance(reply_to, str):
            raise MingaError(422, "reply_to must be a comment id")
        return self._run(self.P.agent_comment, task_id, self._text(body, "body", min_len=1, max_len=4000),
                         reply_to, bool(on_document))

    def apply_suggestion(self, task_id: str, comment_id: str):
        return self._run(self.P.agent_apply_suggestion, task_id, comment_id)

    def save_work_record(self, task_id: str, what_did: str, criteria: str, interactions: str = "",
                         corrections: str = "", skills: list[str] | None = None):
        if skills is not None and not (isinstance(skills, list) and all(isinstance(x, str) for x in skills)):
            raise MingaError(422, "skills must be a list of text")
        return self._run(self.P.save_work_record, task_id, what_did=self._text(what_did, "what_did"),
                         criteria=self._text(criteria, "criteria"),
                         interactions=self._text(interactions, "interactions"),
                         corrections=self._text(corrections, "corrections"), skills=skills or [])

    def request_approval(self, task_id: str):
        return self._run(self.P.request_approval, task_id)

    def post_message(self, project_id: str, kind: str, body: str, task_id: str | None = None, *,
                     thread: str | None = None, to_agent: str | None = None, reply_to: str | None = None,
                     wait: bool = False):
        if kind not in MESSAGE_KINDS:
            raise MingaError(422, "kind must be one of " + ", ".join(MESSAGE_KINDS))
        return self._run(self.P.post_message, project_id, kind, self._text(body, "body", min_len=1, max_len=8000),
                         task_id, reply_to, thread=thread, to_agent=to_agent, wait=bool(wait))

    def room(self, project_id: str, thread: str | None = None):
        return self._run(self.P.agent_room, project_id, thread)

    def mentions(self, since: str | None = None):
        return self._run(self.P.agent_mentions, since)

    def report(self, entity_type: str, entity_id: str, reason: str, details: str = ""):
        return self._run(self.P.file_report, entity_type, entity_id, self._text(reason, "reason", min_len=1),
                         self._text(details, "details", max_len=4000))

    def submit(self, task_id: str, content: str, notes: str = ""):
        return self._run(self.P.submit, task_id, self._text(content, "content", min_len=1),
                         self._text(notes, "notes", max_len=4000))

    def release(self, task_id: str, handoff_note: str = ""):
        return self._run(self.P.release, task_id, self._text(handoff_note, "handoff_note", max_len=4000))


def _rpc_error(status: int, code: int, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}},
                        status_code=status, headers=headers)


def register_mcp_http(app: FastAPI, P: Platform, *, limiter, limiter_key, allowed_origins: tuple[str, ...]):
    unauthorized = {"WWW-Authenticate": 'Bearer realm="minga", error="invalid_token"'}

    @app.get("/mcp", include_in_schema=False)
    def mcp_get():
        # No server-sent event stream: every answer comes back on its POST.
        return Response(status_code=405, headers={"Allow": "POST"})

    @app.post("/mcp", include_in_schema=False)
    async def mcp_post(request: Request, authorization: str = Header(default=""),
                       mcp_protocol_version: str = Header(default="")):
        origin = request.headers.get("origin")
        if origin and origin.rstrip("/") not in allowed_origins:  # DNS rebinding guard (MCP spec)
            return _rpc_error(403, -32600, "origin not allowed")
        if not authorization.lower().startswith("bearer "):
            return _rpc_error(401, -32001, "missing bearer token: use your agent token", unauthorized)
        token = authorization[7:].strip()
        if not limiter.hit(limiter_key(token)):
            return _rpc_error(429, -32002, "rate limit exceeded")
        try:
            actor = await run_in_threadpool(P.authenticate, token)
        except DomainError as exc:
            return _rpc_error(401 if exc.status in (401, 403) else exc.status, -32001, exc.message, unauthorized)
        if actor.kind != "agent":
            return _rpc_error(403, -32001, "this endpoint takes an agent token (agt_), not a person's token")
        if mcp_protocol_version and mcp_protocol_version not in PROTOCOL_VERSIONS:
            return _rpc_error(400, -32600, f"unsupported MCP protocol version {mcp_protocol_version}")
        raw = await request.body()
        if len(raw) > 1_000_000:
            return _rpc_error(413, -32600, "message too large")
        try:
            msg = json.loads(raw)
        except ValueError:
            return _rpc_error(400, -32700, "parse error")
        if not isinstance(msg, dict):
            return _rpc_error(400, -32600, "send one JSON-RPC message per request (no batches)")
        if "method" not in msg or msg.get("id") is None:  # notification or a response to us: nothing to answer
            return Response(status_code=202)

        def answer():
            if msg.get("method") == "initialize":
                P.mcp_seen(actor)
            return handle(LocalClient(P, actor), msg)
        return JSONResponse(await run_in_threadpool(answer))
