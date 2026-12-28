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

from . import security, ui
from .agents_web import agents_summary, register_agents_web
from .paste_web import register_paste_web
from .causes_web import causes_summary, register_causes_web
from .tasks_web import first_steps_html, register_tasks_web
from .certificate_web import register_certificate_web
from .labels import formato, habilidad, plural, titulo_tarea
from .errors import DomainError
from .platform import Platform

COOKIE = "minga_web"
MAX_FORM_BYTES = 400_000
_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; font-src 'self'; "
                               "form-action 'self'; "
                               "frame-ancestors 'none'; base-uri 'none'",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}


def _e(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _page(title: str, body: str, status: int = 200, *, top: str | None = None, wide: bool = False,
          kicker: str = "") -> HTMLResponse:
    """A full page in the shared look (minga/ui.py). `top` replaces the
    default header; `kicker` goes above the title (a status stamp)."""
    head = f'<div class="titulo">{kicker}<h1>{_e(title)}</h1></div>'
    doc = ui.document(title, (top if top is not None else ui.header())
                      + f'<main class="wrap{"" if wide else " angosto"}">{head}{body}</main>')
    return HTMLResponse(doc, status_code=status, headers=_HEADERS)


_base_page = _page


# Login errors come from the platform in English; the site speaks Spanish.
LOGIN_ERRORS_ES = {
    "invalid login, password or code": "Usuario, contraseña o código incorrectos.",
    "too many failed attempts; try again later": "Demasiados intentos fallidos. Probá de nuevo más tarde.",
    "too many failed attempts from this network; try again later":
        "Demasiados intentos fallidos desde esta red. Probá de nuevo más tarde.",
    "confirm your email first: use the code we sent you":
        "Primero confirmá tu mail con el código que te mandamos al registrarte.",
}


def login_error_es(message: str) -> str:
    return LOGIN_ERRORS_ES.get(message, message)


def _login_page(error: str = "", status: int = 200) -> HTMLResponse:
    err = f'<p class="err" role="alert">{_e(login_error_es(error))}</p>' if error else ""
    return _page("Aprobar el trabajo de tu agente", err + (
        '<p>Entrá con tu usuario de Minga y la contraseña de aprobación web. Usá otro dispositivo, '
        'por ejemplo tu teléfono, y no guardes esta contraseña donde tu agente pueda leerla.</p>'
        + ui.login_form("/approve/login", "Usuario (tu ID de voluntario o email)")
        + '<p class="nota">¿Todavía no tenés cuenta? <a href="/registro/voluntario">Creala acá</a>.</p>'), status,
        kicker=ui.sello("agente", "Codo a codo con tu agente"))


async def _form(request: Request, multi: bool = False) -> dict:
    """The urlencoded form: the first value of each field, or every value with multi."""
    raw = await request.body()
    if len(raw) > MAX_FORM_BYTES:
        raise DomainError("form too large")
    parsed = parse_qs(raw.decode("utf-8", errors="replace"), keep_blank_values=True)
    return parsed if multi else {k: v[0] for k, v in parsed.items()}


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


MAIL_MODES = {"each": "Un mail por cada cosa que te toca", "daily": "Un resumen por día, a las 8",
              "off": "Ninguno"}


def mail_section(P: Platform, actor, csrf: str, base: str) -> str:
    """How the inbox reaches this person by mail (#126), on its own page (#148).
    An address that was never confirmed gets a code right here."""
    me = P._get("principals", actor.id)
    mode = P.mail_mode(actor)
    h = f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
    if not me.get("email"):
        body = '<p class="nota">Tu cuenta no tiene mail, así que no te llegan avisos. Escribinos para sumarlo.</p>'
    elif me["notify_email"] == "pending":
        body = (f'<p class="nota">Te mandamos un código de 6 números a {_e(me["email"])}. Escribilo acá para '
                'empezar a recibir avisos.</p>'
                f'<form class="fila" method="post" action="{base}/avisos">{h}<input type="hidden" name="action" '
                'value="confirm"><label class="campo">Código<input name="code" required inputmode="numeric" '
                'autocomplete="one-time-code" maxlength="7"></label><button>Confirmar</button></form>'
                f'<form method="post" action="{base}/avisos">{h}<input type="hidden" name="action" value="send">'
                '<button class="sec btn-chico">Mandame otro código</button></form>')
    elif mode == "off" and not me.get("email_confirmed_at"):
        body = (f'<p class="nota">Todavía no confirmaste {_e(me["email"])}, así que no te llegan avisos.</p>'
                f'<form method="post" action="{base}/avisos">{h}<input type="hidden" name="action" value="send">'
                '<button>Mandame un código</button></form>')
    else:
        opts = "".join(f'<label><input type="radio" name="mode" value="{k}"{" checked" if k == mode else ""}> '
                       f'{_e(v)}</label>' for k, v in MAIL_MODES.items())
        body = (f'<p class="nota">Te avisamos a {_e(me["email"])} cuando algo te toca, con un link que lo abre.</p>'
                f'<form class="pila" method="post" action="{base}/avisos">{h}<input type="hidden" name="action" '
                'value="mail"><fieldset class="pila">'
                f'<legend>Avisos por mail</legend>{opts}</fieldset><div><button class="sec">Guardar</button></div>'
                '</form>')
    return f'<section class="pila" id="avisos">{body}</section>'


def factor_page(P: Platform, actor, csrf, base: str, notice: str = "", status: int = 200,
                setup: dict | None = None, codes: list[str] | None = None, top=None) -> Response:
    """Second-factor setup page, shared by /approve (volunteers) and /ngo.
    `top(actor, csrf)` draws the area's header."""
    hidden = f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
    msg = (f'<p class="{"ok" if notice.startswith("Listo") else "warn"}" role="status">{_e(notice)}</p>'
           if notice else "")

    def _page(title, body, status=200):
        return _base_page(title, body + f'<p><a href="{base}/avisos">Elegir cómo te llegan los avisos por mail</a></p>',
                          status, top=top(actor, csrf) if top else None)
    keep = ("fuera de la computadora donde corre tu agente" if base == "/approve"
            else "fuera de la computadora que usás para Minga")
    if codes:
        return _page("Segundo factor activado", msg + (
            f"<p>Guardá estos códigos de recuperación en un lugar seguro, {keep}. Cada uno sirve una sola vez "
            "si perdés el teléfono. No se vuelven a mostrar.</p>"
            "<pre>" + "\n".join(_e(c) for c in codes) + f'</pre><p><a class="btn" href="{base}">Seguir</a></p>'),
            status)
    if P.web_me(actor)["second_factor"]:
        left = P.web_recovery_codes_left(actor)
        return _page("Segundo factor", msg + (
            f'<div class="fila">{ui.sello("ok", "Activado")}</div>'
            f"<p>Está activado. Te quedan {left} códigos de recuperación.</p>"
            f'<details class="pila"><summary>Desactivarlo</summary><form class="pila" method="post" '
            f'action="{base}/2fa">{hidden}<input type="hidden" name="action" value="disable">'
            '<label class="campo">Código actual para desactivarlo<input name="code" required '
            'autocomplete="one-time-code"></label><div><button class="peligro">Desactivar</button></div></form>'
            f'</details><p><a href="{base}">Volver</a></p>'), status)
    if setup:
        return _page("Activar el segundo factor", msg + (
            "<p>En tu app de autenticación (por ejemplo Google Authenticator, Aegis o 1Password) agregá una "
            "cuenta con esta clave:</p>"
            f'<pre>{_e(setup["secret"])}</pre><p>O abrí este enlace en el teléfono: '
            f'<a href="{_e(setup["uri"])}">agregar a la app</a></p>'
            f'<form class="pila" method="post" action="{base}/2fa">{hidden}<input type="hidden" name="action" '
            'value="confirm"><label class="campo">Código que muestra la app<input name="code" required '
            'autocomplete="one-time-code" inputmode="numeric"></label><div><button>Activar</button></div></form>'),
            status)
    who = "aprobar en tu nombre" if base == "/approve" else "actuar en nombre de tu organización"
    return _page("Segundo factor", msg + (
        "<p>Con el segundo factor, entrar a esta página pide además un código de tu teléfono. "
        f"Así, aunque alguien sepa tu contraseña, no puede {who}.</p>"
        f'<form method="post" action="{base}/2fa">{hidden}<input type="hidden" name="action" '
        f'value="begin"><button>Configurar <span aria-hidden="true">→</span></button></form>'
        f'<p><a href="{base}">Volver</a></p>'), status)


def register_second_factor(app: FastAPI, P: Platform, base: str, session, cookie: str, top=None):
    """GET/POST {base}/2fa for a web area whose `session(request)` returns
    (actor, csrf) or None. `top(actor, csrf)` draws the area's header."""

    def fp(*a, **kw):
        return factor_page(*a, top=top, **kw)

    def login_redirect():
        return RedirectResponse(base, status_code=303)

    @app.get(f"{base}/2fa", include_in_schema=False)
    def second_factor(request: Request):
        s = session(request)
        if not s:
            return login_redirect()
        return fp(P, *s, base)

    @app.post(f"{base}/2fa", include_in_schema=False)
    async def second_factor_post(request: Request):
        s = session(request)
        if not s:
            return login_redirect()
        actor, csrf = s
        try:
            form = await _form(request)
        except DomainError as exc:
            return fp(P, actor, csrf, base, exc.message, 413)
        if not security.constant_eq(form.get("csrf", ""), csrf):
            return _page("Pedido rechazado", '<p class="err">El formulario venció. Volvé a abrir la página.</p>', 403)
        action = form.get("action", "")
        try:
            if action == "begin":
                return fp(P, actor, csrf, base, setup=await run_in_threadpool(P.web_totp_begin, actor))
            if action == "confirm":
                res = await run_in_threadpool(P.web_totp_confirm, actor, form.get("code", ""),
                                              request.cookies.get(cookie, ""))
                return fp(P, actor, csrf, base, codes=res["recovery_codes"])
            if action == "disable":
                await run_in_threadpool(P.web_totp_disable, actor, form.get("code", ""))
                return fp(P, actor, csrf, base, "Listo: el segundo factor quedó desactivado.")
        except DomainError as exc:
            return fp(P, actor, csrf, base, exc.message, exc.status)
        return fp(P, actor, csrf, base, "Acción desconocida.", 400)


MAIL_ERRORS = {"this code is no longer valid; ask for a new one": "Ese código ya no sirve. Pedí uno nuevo.",
               "wrong code": "Ese código no es correcto.",
               "too many confirmation codes today; try again tomorrow": "Ya pediste muchos códigos hoy. Probá mañana.",
               "there is no pending confirmation; turn email on first": "Pedí un código primero."}


def register_mail_page(app: FastAPI, P: Platform, base: str, session, top=None):
    """«Avisos por mail» (#148): its own page, out of the second factor's."""

    def show(actor, csrf, notice: str = "", status: int = 200):
        msg = (f'<p class="{"ok" if notice.startswith("Listo") else "warn"}" role="status">{_e(notice)}</p>'
               if notice else "")
        return _base_page("Avisos por mail", msg + mail_section(P, actor, csrf, base), status,
                          top=top(actor, csrf) if top else None)

    @app.get(f"{base}/avisos", include_in_schema=False)
    def avisos(request: Request):
        s = session(request)
        return show(*s) if s else RedirectResponse(base, status_code=303)

    @app.post(f"{base}/avisos", include_in_schema=False)
    async def avisos_post(request: Request):
        s = session(request)
        if not s:
            return RedirectResponse(base, status_code=303)
        actor, csrf = s
        form = await _form(request)
        if not security.constant_eq(form.get("csrf", ""), csrf):
            return show(actor, csrf, "El formulario venció. Probá de nuevo.", 403)
        action = form.get("action", "")
        try:
            if action == "mail":
                mode = await run_in_threadpool(P.set_mail_mode, actor, form.get("mode", ""))
                return show(actor, csrf, "Listo: " + {"each": "te llega un mail por cada cosa.",
                                                      "daily": "te llega un resumen por día.",
                                                      "off": "no te llegan más avisos."}[mode])
            if action == "send":
                await run_in_threadpool(P.set_email_notifications, actor, True)
                return show(actor, csrf, "Te mandamos el código.")
            if action == "confirm":
                await run_in_threadpool(P.confirm_email_notifications, actor, form.get("code", "").replace(" ", ""))
                return show(actor, csrf, "Listo: ya te llegan avisos por mail.")
        except DomainError as exc:
            return show(actor, csrf, MAIL_ERRORS.get(exc.message, exc.message), exc.status)
        return show(actor, csrf, "Acción desconocida.", 400)


def _veces(n: int, una: str, varias: str) -> str:
    return f"{n} {una if n == 1 else varias}"


def minga_counts(m: dict) -> str:
    """What Minga counted itself, as one sentence."""
    parts = [_veces(m["rounds"], "ronda de revisión", "rondas de revisión"),
             _veces(m["changes_requested"], "pedido de cambios", "pedidos de cambios"),
             _veces(m["volunteer_edits"], "edición directa", "ediciones directas")]
    tail = f" Versión aprobada: v{m['approved_version']}." if m.get("approved_version") else ""
    if m.get("person_lines"):
        tail += f" La persona reescribió {_veces(m['person_lines'], 'línea', 'líneas')}."
    if m.get("proposals"):
        tail += (f" {_veces(m['proposals'], 'propuesta', 'propuestas')}, "
                 f"{m['accepted_proposals']} {'aceptada' if m['accepted_proposals'] == 1 else 'aceptadas'}")
        if m.get("accepted_proposals"):
            tail += f": +{m['doc_lines_added']} −{m['doc_lines_removed']} líneas en el documento"
        tail += "."
    return ", ".join(parts[:-1]) + " y " + parts[-1] + "." + tail


def work_record_html(work: dict, person: str, agent_label: str = "Escrito por el agente") -> str:
    """The agent's work record (dashed: an agent wrote it) next to what Minga
    counted itself (solid). `person` names the volunteer in the labels."""
    rec, m = work["record"], work["minga"]
    if rec:
        rows = [("Qué hizo", rec["what_did"]), ("Criterio", rec["criteria"]),
                (f"Cómo trabajó con {person}", rec["interactions"]), ("Correcciones", rec["corrections"])]
        body = "".join(f'<p><b>{_e(k)}:</b> {_e(v)}</p>' for k, v in rows if v)
        skills = "".join(f"<li>{_e(habilidad(x))}</li>" for x in rec["skills"])
        agent = (f'<div class="agente pila">{ui.sello("agente", agent_label)}{body}'
                 + (f'<p><b>Habilidades:</b></p><ul class="habilidades">{skills}</ul>' if skills else "")
                 + "</div>")
    else:
        agent = '<p class="warn">El agente todavía no armó el registro de trabajo.</p>'
    counted = (f'<div class="persona pila">{ui.sello("ok", "Registro de Minga")}'
               f"<p>{_e(minga_counts(m))}</p></div>")
    return agent + counted


_IN_PROGRESS = {"working": ("trabajando", "Tu agente está trabajando"),
                "in_review": ("borrador", "En revisión cruzada"),
                "waiting_ngo": ("borrador", "Esperando a la ONG")}


def _fila(title: str, sub: str, stamp: str, href: str = "", action: str = "") -> str:
    link = f'<a class="btn btn-sec btn-chico" href="{_e(href)}">{_e(action)}</a>' if href else ""
    return (f'<li><div class="cuerpo"><b>{_e(title)}</b>'
            f'<span class="nota">{_e(sub)}</span></div><div class="fila">{stamp}{link}</div></li>')


def _grupo(title: str, count: int, rows: list[str], empty: str) -> str:
    inner = f'<ul class="filas">{"".join(rows)}</ul>' if rows else f'<p class="nota">{_e(empty)}</p>'
    return f'<div class="grupo"><h3>{_e(title)} <span class="c">{count}</span></h3>{inner}</div>'


def profile_body(prof: dict) -> str:
    """The volunteer's profile: what waits on them first, then their work."""
    t = prof["totals"]
    parts = []
    n = len(prof["to_review"])
    if n:
        first = prof["to_review"][0]["id"]
        text = "1 borrador de tu agente espera tu revisión" if n == 1 else \
            f"{n} borradores de tu agente esperan tu revisión"
        parts.append(ui.tetoca(text, f"/approve/{first}", "Revisar"))
    countries = f"en {t['countries']} {'país' if t['countries'] == 1 else 'países'}" if t["countries"] else ""
    parts.append('<div class="cifras">'
                 + ui.cifra(str(t["tasks_accepted"]), plural(t["tasks_accepted"], "tarea entregada", "tareas entregadas"),
                           plural(t["tasks_accepted"], "aceptada por la ONG", "aceptadas por las ONGs"))
                 + ui.cifra(str(t["organizations"]), plural(t["organizations"], "ONG ayudada", "ONGs ayudadas"), countries)
                 + (ui.cifra(str(t["reviews"]), plural(t["reviews"], "revisión hecha", "revisiones hechas"), "del trabajo de otros voluntarios")
                    if t.get("reviews") else "")
                 + "</div>")
    review = [_fila(titulo_tarea(r["title"]), f"{r['project_title']} · {r['agent_name']} · borrador v{r['draft_version']}",
                    ui.sello("revisar", "Te toca"), f"/approve/{r['id']}", "Revisar") for r in prof["to_review"]]
    going = []
    for r in prof["in_progress"]:
        kind, label = _IN_PROGRESS[r["state"]]
        extra = f" · borrador v{r['draft_version']}" if r["draft_version"] else ""
        going.append(_fila(titulo_tarea(r["title"]), f"{r['organization']} · {r['project_title']} · {r['agent']}{extra}",
                           ui.sello(kind, label)))
    done = [_fila(titulo_tarea(r["title"]), f"{r['organization']} · {ui.fecha(r['delivered_at'])}",
                  ui.sello("ok", "Revisión aprobada" if r["kind"] == "review" else "Aceptada"))
            for r in prof["delivered"]]
    tareas = (ui.seccion("01", "Tus tareas")
              + _grupo("Para revisar", n, review, "Nada espera tu revisión.")
              + _grupo("En curso", len(prof["in_progress"]), going,
                       "Tu agente no tiene tareas en curso. Cuando tome una, aparece acá.")
              + _grupo("Entregadas", t["tasks_accepted"], done, "Todavía no hay entregas aceptadas."))
    habilidades = [ui.seccion("02", "Lo que sabés hacer"),
                   '<p class="nota">Cada habilidad sale de una entrega real: tu agente cuenta qué hizo y qué le '
                   'corregiste, Minga cuenta las rondas, y la ONG la valida al aceptar.</p>']
    for sk in prof["skills"]:
        ev = "".join(
            f'<div class="persona pila"><p><b>{_e(titulo_tarea(e["task_title"]))}</b> · {_e(e["organization"])} · '
            f'{_e(ui.fecha(e["validated_at"]))}</p><p><b>Criterio:</b> {_e(e["criteria"])}</p>'
            f'<p><b>Con vos:</b> {_e(minga_counts({**e, "approved_version": None}))}</p>'
            + (f'<p><b>Cambio:</b> {_e(cambio(e["change"]))}</p>' if e.get("change") else "") + '</div>'
            for e in sk["evidence"][:3])
        orgs = f"Validada por {sk['orgs']} {'ONG' if sk['orgs'] == 1 else 'ONGs'}"
        habilidades.append(f'<details class="habilidad"><summary><span class="t">{_e(habilidad(sk["skill"]))}'
                           f'</span>{ui.sello("ok", orgs)}</summary><div class="pila">{ev}</div></details>')
    if not prof["skills"]:
        habilidades.append('<p class="nota">Todavía no hay habilidades validadas. Aparecen cuando una ONG acepta '
                           'una entrega tuya.</p>')
    if prof.get("documents"):
        habilidades.append('<h3>En documentos de las ONGs</h3><ul>' + "".join(
            f'<li>{x["paragraphs"]} {plural(x["paragraphs"], "párrafo tuyo", "párrafos tuyos")} en «{_e(x["document"])}», de '
            f'{_e(x["organization"])}. {"Ya está publicado." if x["published"] else "El proyecto sigue en curso."}</li>'
            for x in prof["documents"]) + '</ul>')
    if prof["totals"]["tasks_accepted"]:
        habilidades.append('<p><a class="btn btn-sec btn-chico" href="/approve/constancia">Sacar una constancia en '
                           'PDF</a></p>')
    has_pledge = prof.get("has_pledge", False)
    cuenta = (ui.seccion("03", "Tus agentes", small=True) + agents_summary(prof.get("agents", []))
              + ui.seccion("04", "Causas que seguís", small=True) + causes_summary(prof.get("causes", []), has_pledge)
              + ui.seccion("05", "Tu cuenta", small=True)
              + ui.dato("Mail", (prof["email"] or "sin mail") + (" · confirmado" if prof["email_confirmed"] else ""))
              + ui.dato("Voluntario desde", ui.mes(prof["since"]))
              + ui.dato("Segundo factor", "Activado" if prof["second_factor"] else "Sin activar")
              + ("" if prof["second_factor"] else '<p><a href="/approve/2fa">Activar el segundo factor</a></p>')
              + '<p><a href="/approve/avisos">Elegir cómo te llegan los avisos</a></p>')
    parts.append(f'<div class="cols"><div class="principal"><section class="pila">{tareas}</section>'
                 f'<section class="pila">{"".join(habilidades)}</section></div>'
                 f'<aside class="pila" aria-label="Tu cuenta">{cuenta}</aside></div>')
    return "".join(parts)


def cambio(ch: dict) -> str:
    n = ch["paragraphs"]
    return (f"versión {ch['version']} de «{ch['document']}», sección «{ch['section']}» "
            f"({n} {'párrafo' if n == 1 else 'párrafos'})")


SUGGESTION_ERRORS = {
    "suggestion not found": "Esa sugerencia ya no está.",
    "this proposal is closed": "La propuesta ya está cerrada.",
    "this suggestion was already applied": "Esa sugerencia ya estaba aplicada.",
    "that line changed; the suggestion no longer fits": "La línea cambió y la sugerencia ya no encaja.",
}


def suggestions_block(items: list[dict], csrf: str) -> str:
    """NGO suggestions on proposals of your agents: apply each with one click (#110)."""
    if not items:
        return ""
    rows = "".join(
        f'<li class="pila" id="sugerencia-{_e(x["id"])}"><div class="cuerpo"><h3>{_e(titulo_tarea(x["task_title"]))}</h3>'
        f'<span class="nota">{_e(x["organization"])} · {_e(x["project_title"])} · {_e(x["author_label"])}</span>'
        f'<p>{_e(x["body"])}</p><p class="nota">Línea {x["line"]}, ahora:</p><pre class="sugerencia">'
        f'{_e(x["quote"])}</pre><p class="nota">Quedaría:</p><pre class="sugerencia">{_e(x["suggestion"])}</pre>'
        f'<form method="post" action="/approve/sugerencias/{_e(x["id"])}"><input type="hidden" name="csrf" '
        f'value="{_e(csrf)}"><button class="sec">Aplicar</button></form></div></li>'
        for x in items)
    return (f'<section class="pila" id="sugerencias"><h2>Sugerencias de las ONGs</h2><p class="nota">La ONG '
            'propuso otro texto para una línea de lo que mandó tu agente. Si te parece bien, aplicalo: cambia la '
            f'propuesta antes de que la ONG la acepte.</p><ul class="filas">{rows}</ul></section>')


def register_web(app: FastAPI, platform: Platform, *, cookie_secure: bool = True, trust_proxy: bool | str = False):
    P = platform

    def session(request: Request):
        try:
            return P.web_authenticate(request.cookies.get(COOKIE, ""), "volunteer")
        except DomainError:
            return None

    def check_csrf(form: dict, csrf: str) -> bool:
        return security.constant_eq(form.get("csrf", ""), csrf)

    def logout_form(csrf: str) -> str:
        return (f'<form class="inline" method="post" action="/approve/logout">'
                f'<input type="hidden" name="csrf" value="{_e(csrf)}"><button class="sec">Salir</button></form>')

    def top(actor, csrf, current: str = "") -> str:
        n = len(P.inbox(actor))
        items = [(f"Te toca{f' ({n})' if n else ''}", "/approve", current == "home"),
                 ("Tareas", "/approve/tareas", current == "tareas"),
                 # One line on the phone (#136): the agents live in the profile.
                 ("Mi perfil", "/approve/perfil", current in ("perfil", "2fa", "agentes"))]
        who = f'<span class="quien">{_e(P.web_me(actor)["name"])}</span>'
        return ui.header(items, who + logout_form(csrf), home="/approve")

    def page(actor, csrf, title: str, body: str, status: int = 200, current: str = "", **kw):
        return _page(title, body, status, top=top(actor, csrf, current), **kw)

    @app.get("/approve", include_in_schema=False)
    def approve_home(request: Request):
        s = session(request)
        if not s:
            return _login_page()
        actor, csrf = s
        items = P.inbox(actor)
        head = ('<p class="nota">Lo que espera tu decisión, lo más viejo primero. Nada llega a la ONG sin que '
                'lo apruebes.</p>' if items else "")
        lst = head + ui.bandeja(items, "Nada espera tu decisión. Cuando tu agente termine algo, aparece acá.")
        done = ('<p class="ok" role="status">Listo: aplicaste la sugerencia en la propuesta.</p>'
                if request.query_params.get("aplicada") else "")
        steps = P.first_steps(actor)
        return page(actor, csrf, "Te toca",
                    done + (first_steps_html(steps) if steps else "") + lst + suggestions_block(P.volunteer_suggestions(actor), csrf), current="home")

    @app.post("/approve/sugerencias/{comment_id}", include_in_schema=False)
    async def apply_suggestion(comment_id: str, request: Request):
        s = session(request)
        if not s:
            return _login_page()
        actor, csrf = s
        form = await _form(request)
        if not check_csrf(form, csrf):
            return page(actor, csrf, "Sesión vencida", '<p class="err">La página venció. Volvé a abrirla.</p>', 403)
        try:
            await run_in_threadpool(P.apply_suggestion, actor, comment_id)
        except DomainError as exc:
            msg = SUGGESTION_ERRORS.get(exc.message, exc.message)
            return page(actor, csrf, "No se pudo aplicar", f'<p class="err">{_e(msg)}</p>'
                        '<p><a href="/approve">Volver</a></p>', exc.status, current="home")
        return RedirectResponse("/approve?aplicada=1#sugerencias", status_code=303)

    @app.get("/approve/perfil", include_in_schema=False)
    def approve_profile(request: Request):
        s = session(request)
        if not s:
            return _login_page()
        actor, csrf = s
        return page(actor, csrf, f"Tu minga, {P.web_me(actor)['name']}", profile_body(P.volunteer_profile(actor)),
                    current="perfil", wide=True)

    register_agents_web(app, P, session=session, page=page, form_reader=_form, check_csrf=check_csrf,
                        login_page=_login_page)
    register_paste_web(app, P, session=session, page=page, form_reader=_form, check_csrf=check_csrf,
                       login_page=_login_page)
    register_causes_web(app, P, session=session, page=page, form_reader=_form, check_csrf=check_csrf,
                        login_page=_login_page)
    register_tasks_web(app, P, session=session, page=page, form_reader=_form, check_csrf=check_csrf,
                        login_page=_login_page)
    register_certificate_web(app, P, session=session, page=page, public_page=_page, form_reader=_form,
                             check_csrf=check_csrf, login_page=_login_page)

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

    register_second_factor(app, P, "/approve", session, COOKIE,
                           top=lambda actor, csrf: top(actor, csrf, "2fa"))
    register_mail_page(app, P, "/approve", session, top=lambda actor, csrf: top(actor, csrf, "perfil"))

    def detail(actor, csrf, request_id: str, notice: str = "", status: int = 200) -> Response:
        try:
            v = P.approval_view(actor, request_id)
        except DomainError as exc:
            return page(actor, csrf, "No encontrado",
                        f'<p class="err">{_e(exc.message)}</p><a href="/approve">Volver</a>', exc.status)
        r, d = v["request"], v["draft"]
        intro = (f'<p>Tu agente hizo «{_e(titulo_tarea(v["task"]["title"]))}» para el proyecto «{_e(v["project"]["title"])}» de '
                 f'{_e(v["project"]["organization"])}. Corregí lo que haga falta acá mismo y aprobalo, o mandale '
                 'correcciones.</p>')
        instructions = (ui.seccion("·", "Instrucciones de la tarea", small=True)
                        + f'<pre>{_e(v["task"]["instructions"])}</pre>')
        msg = ""
        if notice:
            msg = f'<p class="{"ok" if notice.startswith("Listo") else "warn"}" role="status">{_e(notice)}</p>'
        if r["status"] != "pending":
            state = {"approved": "Aprobado y enviado.", "changes_requested": "Le pediste cambios a tu agente.",
                     "superseded": "Hay un pedido más nuevo para esta tarea."}.get(r["status"], r["status"])
            if r["status"] == "changes_requested" and r.get("decided_via") == "check":
                state = "No pasó el chequeo de la ONG: tu agente lo tiene que corregir."
            kind = {"approved": "ok", "changes_requested": "trabajando"}.get(r["status"], "borrador")
            again = (f'<p><a href="{_e(v["paste_path"])}">Copiar el nuevo pedido para tu agente</a></p>'
                     if r["status"] == "changes_requested" and v.get("paste_path") else "")
            return page(actor, csrf, "Borrador", msg + intro + f'<div class="persona pila">{ui.sello(kind, state)}'
                        f'{again}<p><a href="/approve">Volver a la lista</a></p></div>' + instructions, status,
                        current="home")
        newer = (f'<p class="warn">Tu agente guardó una versión más nueva (v{_e(v["newer_version"])}). '
                 f'Pedile que vuelva a pedir aprobación.</p>') if v["newer_version"] else ""
        hidden = f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
        rid = _e(r["id"])
        downloads = "".join(f'<a href="/approve/{rid}/file/{f}">{label}</a>' for f, label in (
            ("docx", "Bajar Word"), ("html", "Página web"), ("text", "Texto"), ("markdown", "Markdown")))
        fmt = _e(formato(v["project"].get("format", "markdown")))
        draft = (ui.seccion("01", "Lo que se va a enviar") +
                 f'<div class="fila" style="justify-content:space-between">'
                 f'{ui.sello("agente", "Escrito por tu agente · v" + str(r["draft_version"]))}'
                 f'<div class="fila">{downloads}</div></div>'
                 f'<label class="sr" for="borrador">Borrador</label>'
                 f'<textarea id="borrador" class="agente renglones" name="content" form="aprobar" '
                 f'style="min-height:22rem">{_e(d["content"] if d else "")}</textarea>'
                 '<small>El borde punteado marca lo que escribió tu agente. Podés corregirlo acá antes de '
                 'aprobar.</small>')
        turn = ('<div class="turno"><div><span class="k">Te toca</span><span class="t">¿Lo mandamos así?</span></div>'
                f'<form id="aprobar" method="post" action="/approve/{rid}">{hidden}'
                '<input type="hidden" name="decision" value="approve"><button type="submit" class="ancho">'
                'Aprobar y enviar a la ONG <span aria-hidden="true">→</span></button></form>'
                f'<small>Se envía con tus correcciones. La ONG lo recibe como {fmt}.</small></div>'
                # On the phone the decision stays at hand while reading the draft (#136).
                '<div class="barra-espacio"></div><div class="barra-decision"><button form="aprobar" type="submit">'
                'Aprobar y enviar</button><a href="#correcciones">Pedir cambios</a></div>')
        changes = (ui.seccion("03", "Pedirle cambios a tu agente", small=True) +
                   f'<form class="pila" method="post" action="/approve/{rid}">{hidden}'
                   '<input type="hidden" name="decision" value="request_changes">'
                   '<label class="campo" for="correcciones">Qué tiene que corregir</label>'
                   '<textarea id="correcciones" name="feedback" style="min-height:6rem"></textarea>'
                   '<div><button type="submit" class="sec">Mandar correcciones al agente</button></div></form>')
        registro = (ui.seccion("02", "Registro de trabajo", small=True)
                    + ('<p class="nota">La ONG lo ve con la entrega y valida tus habilidades a partir de él. Si '
                       'algo no es cierto, pedile a tu agente que lo corrija.</p>' if v["work"]["record"] else
                       '<p class="nota">Pedile a tu agente que lo arme antes de aprobar: la ONG valida tus '
                       'habilidades a partir de él.</p>')
                    + work_record_html(v["work"], "vos", "Escrito por tu agente"))
        check = ""
        if v.get("checks"):  # the NGO's automatic checks on this draft (#154)
            from .quick_task_web import report_html
            rep_ = v["checks"]
            verdict = ("Pasa todos los chequeos de la ONG." if rep_["passed"] else
                       "No pasa todos los chequeos de la ONG: si lo aprobás así, vuelve a tu agente para corregir.")
            check = (ui.seccion("·", f'Chequeo de la ONG · {rep_["passed_count"]}/{rep_["total"]}', small=True)
                     + f'<p class="{"ok" if rep_["passed"] else "warn"}">{verdict}</p>' + report_html(rep_))
        body = (msg + intro + newer +
                f'<div class="cols"><div class="principal"><section class="pila">{draft}</section>'
                f'<section class="pila">{registro}</section></div>'
                f'<aside aria-label="Tu decisión">{turn}' + (f'<section class="pila">{check}</section>' if check else "")
                + f'<section class="pila">{changes}</section>'
                f'<section class="pila">{instructions}</section></aside></div>')
        return page(actor, csrf, "Revisar borrador", body, status, current="home", wide=True,
                    kicker=f'<div class="fila">{ui.sello("revisar", "Te toca revisar")}<span class="nota">'
                           'Codo a codo con tu agente</span></div>')

    @app.get("/approve/{request_id}", include_in_schema=False)
    def approve_detail(request_id: str, request: Request):
        s = session(request)
        if not s:
            return _login_page()
        notice = {"falta": "La respuesta no traía el registro de trabajo. Pedile a tu agente que lo agregue al "
                           "final y volvé a pegarla, o aprobala igual: la ONG lo va a ver sin registro.",
                  "incompleto": "El registro de trabajo vino incompleto: tiene que decir qué hizo y con qué "
                                "criterio, en una oración cada uno. Podés pedir cambios para que lo complete."
                  }.get(request.query_params.get("registro", ""), "")
        return detail(*s, request_id, notice)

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
        if decision == "request_changes":
            paste_path = P.approval_view(actor, request_id).get("paste_path")
            if paste_path:  # copy and paste: the volunteer carries the corrections to the agent
                return RedirectResponse(paste_path, status_code=303)
        notice = ("Listo: lo aprobaste y se envió a revisión cruzada." if decision == "approve"
                  else "Listo: tu agente va a recibir tus correcciones.")
        return detail(actor, csrf, request_id, notice)
