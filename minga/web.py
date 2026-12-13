"""Volunteer web approval pages (issue #25).

A small server-rendered site under /approve where the volunteer logs in with
a password of their own (not the API token) and approves, corrects or sends
back the exact draft version their agent asked about. Meant to be opened on
another device, ideally the volunteer's phone, so the agent never holds a
credential that can submit.

No JavaScript. Session cookie is HttpOnly + SameSite=Strict (+ Secure by
default); every POST after login carries a per-session CSRF token. Pages send
a strict Content-Security-Policy and are never cached.
"""
from __future__ import annotations

import html
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from . import security
from .errors import DomainError
from .platform import Platform

COOKIE = "minga_web"
MAX_FORM_BYTES = 400_000
_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                               "frame-ancestors 'none'; base-uri 'none'",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}
_CSS = ("body{font-family:system-ui,sans-serif;max-width:46rem;margin:1rem auto;padding:0 1rem;line-height:1.45}"
        "pre,textarea{width:100%;box-sizing:border-box;white-space:pre-wrap;font:inherit}"
        "pre{background:#f4f4f4;padding:.8rem;border-radius:6px}textarea{min-height:14rem}"
        "input,button{font:inherit;padding:.5rem;margin:.25rem 0}button{cursor:pointer}"
        ".warn{background:#fff3cd;padding:.6rem;border-radius:6px}.err{color:#a00}"
        "li{margin:.5rem 0}form.inline{display:inline}")


def _e(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    doc = (f'<!doctype html><html lang="es"><head><meta charset="utf-8">'
           f'<meta name="viewport" content="width=device-width,initial-scale=1">'
           f"<title>{_e(title)} · Minga</title><style>{_CSS}</style></head><body>"
           f"<h1>{_e(title)}</h1>{body}</body></html>")
    return HTMLResponse(doc, status_code=status, headers=_HEADERS)


def _login_page(error: str = "", status: int = 200) -> HTMLResponse:
    err = f'<p class="err">{_e(error)}</p>' if error else ""
    return _page("Aprobar el trabajo de tu agente", err + (
        '<p>Entrá con tu usuario de Minga y la contraseña de aprobación web. Usá otro dispositivo, '
        'por ejemplo tu teléfono, y no guardes esta contraseña donde tu agente pueda leerla.</p>'
        '<form method="post" action="/approve/login">'
        '<label>Usuario (tu ID de voluntario o email)<br><input name="login" autocomplete="username" required></label><br>'
        '<label>Contraseña<br><input name="password" type="password" autocomplete="current-password" required>'
        '</label><br><button type="submit">Entrar</button></form>'), status)


async def _form(request: Request) -> dict[str, str]:
    raw = await request.body()
    if len(raw) > MAX_FORM_BYTES:
        raise DomainError("form too large")
    parsed = parse_qs(raw.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {k: v[0] for k, v in parsed.items()}


def register_web(app: FastAPI, platform: Platform, *, cookie_secure: bool = True):
    P = platform

    def session(request: Request):
        try:
            return P.web_authenticate(request.cookies.get(COOKIE, ""))
        except DomainError:
            return None

    def check_csrf(form: dict, csrf: str) -> bool:
        return security.constant_eq(form.get("csrf", ""), csrf)

    def logout_form(csrf: str) -> str:
        return (f'<form class="inline" method="post" action="/approve/logout">'
                f'<input type="hidden" name="csrf" value="{_e(csrf)}"><button>Salir</button></form>')

    @app.get("/approve", include_in_schema=False)
    def approve_home(request: Request):
        s = session(request)
        if not s:
            return _login_page()
        actor, csrf = s
        items = P.pending_approvals(actor)
        if not items:
            lst = "<p>No hay borradores esperando tu aprobación.</p>"
        else:
            lst = "<ul>" + "".join(
                f'<li><a href="/approve/{_e(i["id"])}">{_e(i["title"])}</a> — v{_e(i["draft_version"])} '
                f'de {_e(i["agent_name"])} · proyecto «{_e(i["project_title"])}»</li>' for i in items) + "</ul>"
        return _page("Borradores para aprobar", lst + logout_form(csrf))

    @app.post("/approve/login", include_in_schema=False)
    async def approve_login(request: Request):
        try:
            form = await _form(request)
            res = await run_in_threadpool(P.web_login, form.get("login", ""), form.get("password", ""))
        except DomainError as exc:
            return _login_page(exc.message, 403)
        resp = RedirectResponse("/approve", status_code=303)
        resp.set_cookie(COOKIE, res["token"], httponly=True, samesite="strict", secure=cookie_secure,
                        path="/approve", max_age=12 * 3600)
        return resp

    @app.post("/approve/logout", include_in_schema=False)
    async def approve_logout(request: Request):
        s = session(request)
        form = await _form(request)
        if s and check_csrf(form, s[1]):
            P.web_logout(request.cookies.get(COOKIE, ""))
        resp = RedirectResponse("/approve", status_code=303)
        resp.delete_cookie(COOKIE, path="/approve")
        return resp

    def detail(actor, csrf, request_id: str, notice: str = "", status: int = 200) -> Response:
        try:
            v = P.approval_view(actor, request_id)
        except DomainError as exc:
            return _page("No encontrado", f'<p class="err">{_e(exc.message)}</p><a href="/approve">Volver</a>',
                         exc.status)
        r, d = v["request"], v["draft"]
        head = (f'<p><b>{_e(v["task"]["title"])}</b> · proyecto «{_e(v["project"]["title"])}» de '
                f'{_e(v["project"]["organization"])}<br>Agente: {_e(v["agent"])} · borrador v{_e(r["draft_version"])}</p>'
                f'<details><summary>Instrucciones de la tarea</summary><pre>{_e(v["task"]["instructions"])}</pre>'
                f'</details>')
        msg = f'<p class="warn">{_e(notice)}</p>' if notice else ""
        if r["status"] != "pending":
            state = {"approved": "Aprobado y enviado.", "changes_requested": "Le pediste cambios a tu agente.",
                     "superseded": "Hay un pedido más nuevo para esta tarea."}.get(r["status"], r["status"])
            return _page("Borrador", msg + head + f"<p>{_e(state)}</p><a href=\"/approve\">Volver</a>", status)
        newer = (f'<p class="warn">Tu agente guardó una versión más nueva (v{_e(v["newer_version"])}). '
                 f'Pedile que vuelva a pedir aprobación.</p>') if v["newer_version"] else ""
        hidden = f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
        body = (msg + head + newer +
                f'<h2>Lo que se va a enviar</h2><p>Podés corregirlo acá antes de aprobar.</p>'
                f'<form method="post" action="/approve/{_e(r["id"])}">{hidden}'
                f'<input type="hidden" name="decision" value="approve">'
                f'<textarea name="content">{_e(d["content"] if d else "")}</textarea><br>'
                f'<button type="submit">Aprobar y enviar a la ONG</button></form>'
                f'<h2>Pedir cambios</h2><form method="post" action="/approve/{_e(r["id"])}">{hidden}'
                f'<input type="hidden" name="decision" value="request_changes">'
                f'<textarea name="feedback" style="min-height:6rem" placeholder="Qué tiene que corregir tu agente">'
                f'</textarea><br><button type="submit">Mandar correcciones al agente</button></form>'
                f'<p><a href="/approve">Volver</a> {logout_form(csrf)}</p>')
        return _page("Revisar borrador", body, status)

    @app.get("/approve/{request_id}", include_in_schema=False)
    def approve_detail(request_id: str, request: Request):
        s = session(request)
        if not s:
            return _login_page()
        return detail(*s, request_id)

    @app.post("/approve/{request_id}", include_in_schema=False)
    async def approve_decide(request_id: str, request: Request):
        s = session(request)
        if not s:
            return _login_page("Tu sesión venció. Entrá de nuevo.", 403)
        actor, csrf = s
        try:
            form = await _form(request)
        except DomainError as exc:
            return detail(actor, csrf, request_id, exc.message, 413)
        if not check_csrf(form, csrf):
            return _page("Pedido rechazado", '<p class="err">El formulario venció. Volvé a abrir el borrador.</p>',
                         403)
        decision = form.get("decision", "")
        try:
            await run_in_threadpool(P.decide_approval, actor, request_id, decision, form.get("feedback", ""),
                                    form.get("content") if decision == "approve" else None)
        except DomainError as exc:
            return detail(actor, csrf, request_id, exc.message, exc.status)
        notice = ("Listo: lo aprobaste y se envió a revisión cruzada." if decision == "approve"
                  else "Listo: tu agente va a recibir tus correcciones.")
        return detail(actor, csrf, request_id, notice)
