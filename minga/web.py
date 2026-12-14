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
        '</label><br><label>Código de tu app de autenticación o código de recuperación '
        '(solo si activaste el segundo factor)<br><input name="code" autocomplete="one-time-code" '
        'inputmode="text"></label><br><button type="submit">Entrar</button></form>'), status)


async def _form(request: Request) -> dict[str, str]:
    raw = await request.body()
    if len(raw) > MAX_FORM_BYTES:
        raise DomainError("form too large")
    parsed = parse_qs(raw.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {k: v[0] for k, v in parsed.items()}


def client_ip(request: Request, trust_proxy: bool | str) -> str:
    """With trust_proxy (one reverse proxy in front, MINGA_TRUST_PROXY=1) take
    the address that proxy appended, i.e. the last X-Forwarded-For entry;
    earlier entries are client-supplied and can be forged.

    A string names a header that the platform's proxy sets itself and clients
    can't forge, e.g. "fly-client-ip" on Fly.io, where the last X-Forwarded-For
    entry is the app's own address (MINGA_CLIENT_IP_HEADER)."""
    if isinstance(trust_proxy, str) and trust_proxy:
        value = request.headers.get(trust_proxy, "").strip()
        if value:
            return value
    elif trust_proxy:
        forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if forwarded:
            return forwarded[-1]
    return request.client.host if request.client else "unknown"


def factor_page(P: Platform, actor, csrf, base: str, notice: str = "", status: int = 200,
                setup: dict | None = None, codes: list[str] | None = None) -> Response:
    """Second-factor setup page, shared by /approve (volunteers) and /ngo."""
    hidden = f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
    msg = f'<p class="warn">{_e(notice)}</p>' if notice else ""
    keep = ("fuera de la computadora donde corre tu agente" if base == "/approve"
            else "fuera de la computadora que usás para Minga")
    if codes:
        return _page("Segundo factor activado", msg + (
            f"<p>Guardá estos códigos de recuperación en un lugar seguro, {keep}. Cada uno sirve una sola vez "
            "si perdés el teléfono. No se vuelven a mostrar.</p>"
            "<pre>" + "\n".join(_e(c) for c in codes) + f'</pre><a href="{base}">Seguir</a>'), status)
    if P.web_me(actor)["second_factor"]:
        left = P.web_recovery_codes_left(actor)
        return _page("Segundo factor", msg + (
            f"<p>Está activado. Te quedan {left} códigos de recuperación.</p>"
            f'<form method="post" action="{base}/2fa">{hidden}<input type="hidden" name="action" '
            f'value="disable"><label>Código actual para desactivarlo<br><input name="code" required '
            f'autocomplete="one-time-code"></label><br><button>Desactivar</button></form>'
            f'<p><a href="{base}">Volver</a></p>'), status)
    if setup:
        return _page("Activar el segundo factor", msg + (
            "<p>En tu app de autenticación (por ejemplo Google Authenticator, Aegis o 1Password) agregá una "
            "cuenta con esta clave:</p>"
            f'<pre>{_e(setup["secret"])}</pre><p>O abrí este enlace en el teléfono: '
            f'<a href="{_e(setup["uri"])}">agregar a la app</a></p>'
            f'<form method="post" action="{base}/2fa">{hidden}<input type="hidden" name="action" '
            f'value="confirm"><label>Código que muestra la app<br><input name="code" required '
            f'autocomplete="one-time-code" inputmode="numeric"></label><br><button>Activar</button></form>'),
            status)
    who = "aprobar en tu nombre" if base == "/approve" else "actuar en nombre de tu organización"
    return _page("Segundo factor", msg + (
        "<p>Con el segundo factor, entrar a esta página pide además un código de tu teléfono. "
        f"Así, aunque alguien sepa tu contraseña, no puede {who}.</p>"
        f'<form method="post" action="{base}/2fa">{hidden}<input type="hidden" name="action" '
        f'value="begin"><button>Configurar</button></form><p><a href="{base}">Volver</a></p>'), status)


def register_second_factor(app: FastAPI, P: Platform, base: str, session, cookie: str):
    """GET/POST {base}/2fa for a web area whose `session(request)` returns
    (actor, csrf) or None."""

    def login_redirect():
        return RedirectResponse(base, status_code=303)

    @app.get(f"{base}/2fa", include_in_schema=False)
    def second_factor(request: Request):
        s = session(request)
        if not s:
            return login_redirect()
        return factor_page(P, *s, base)

    @app.post(f"{base}/2fa", include_in_schema=False)
    async def second_factor_post(request: Request):
        s = session(request)
        if not s:
            return login_redirect()
        actor, csrf = s
        try:
            form = await _form(request)
        except DomainError as exc:
            return factor_page(P, actor, csrf, base, exc.message, 413)
        if not security.constant_eq(form.get("csrf", ""), csrf):
            return _page("Pedido rechazado", '<p class="err">El formulario venció. Volvé a abrir la página.</p>', 403)
        action = form.get("action", "")
        try:
            if action == "begin":
                return factor_page(P, actor, csrf, base, setup=await run_in_threadpool(P.web_totp_begin, actor))
            if action == "confirm":
                res = await run_in_threadpool(P.web_totp_confirm, actor, form.get("code", ""),
                                              request.cookies.get(cookie, ""))
                return factor_page(P, actor, csrf, base, codes=res["recovery_codes"])
            if action == "disable":
                await run_in_threadpool(P.web_totp_disable, actor, form.get("code", ""))
                return factor_page(P, actor, csrf, base, "Listo: el segundo factor quedó desactivado.")
        except DomainError as exc:
            return factor_page(P, actor, csrf, base, exc.message, exc.status)
        return factor_page(P, actor, csrf, base, "Acción desconocida.", 400)


def register_web(app: FastAPI, platform: Platform, *, cookie_secure: bool = True, trust_proxy: bool | str = False):
    P = platform

    def session(request: Request):
        try:
            return P.web_authenticate(request.cookies.get(COOKIE, ""), "donor")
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
        me = P.web_me(actor)
        factor = ("" if me["second_factor"] else
                  '<p class="warn">Te recomendamos activar el segundo factor: '
                  '<a href="/approve/2fa">configurarlo</a>.</p>')
        return _page("Borradores para aprobar",
                     factor + lst + f'<p><a href="/approve/2fa">Segundo factor</a> {logout_form(csrf)}</p>')

    @app.post("/approve/login", include_in_schema=False)
    async def approve_login(request: Request):
        try:
            form = await _form(request)
            res = await run_in_threadpool(P.web_login, form.get("login", ""), form.get("password", ""),
                                          form.get("code", ""), client_ip(request, trust_proxy))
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

    register_second_factor(app, P, "/approve", session, COOKIE)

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
        rid = _e(r["id"])
        downloads = (f'<p>Bajalo para revisarlo como prefieras: <a href="/approve/{rid}/file/docx">Word</a> · '
                     f'<a href="/approve/{rid}/file/html">página web</a> · <a href="/approve/{rid}/file/text">texto</a>'
                     f' · <a href="/approve/{rid}/file/markdown">Markdown</a>. La ONG lo recibe como '
                     f'{_e(v["project"].get("format", "markdown"))}.</p>')
        body = (msg + head + newer + downloads +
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

    @app.get("/approve/{request_id}/file/{fmt}", include_in_schema=False)
    def approve_file(request_id: str, fmt: str, request: Request):
        s = session(request)
        if not s:
            return _login_page()
        if fmt not in ("docx", "html", "text", "markdown", "csv", "json"):
            return _page("No encontrado", '<p class="err">Formato desconocido.</p>', 404)
        try:
            rendered, name = P.approval_file(s[0], request_id, fmt)
        except DomainError as exc:
            return _page("No disponible", f'<p class="err">{_e(exc.message)}</p><a href="/approve">Volver</a>',
                         exc.status)
        return Response(rendered.data, media_type=rendered.mime, headers={
            "Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store"})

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
