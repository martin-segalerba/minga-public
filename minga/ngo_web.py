"""Web pages for NGO members (issue #5).

Server-rendered, no JavaScript, same protections as the volunteer pages
(minga/web.py): HttpOnly + SameSite=Strict cookie scoped to /ngo, a CSRF
token on every POST, strict CSP, no caching. A member logs in with the web
password they set once with their API token (POST /me/web-login) and can turn
on a second factor.

What a member can do here: create a project, ask the agents for a plan,
approve or send back the plan, answer the agents' questions, review the
delivery in the format they like, approve it and publish it.

Agent-written text (plans, messages, deliveries) is shown escaped and marked
as written by an agent; it is never rendered as HTML.
"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from . import filescan, security, templates, ui
from . import waiting as espera
from .doc_web import (activity_section, documents_section, documents_side, proposals_section, register_doc_pages,
                      tabla, when)
from .labels import habilidad, titulo_tarea
from .errors import DomainError
from .platform import CAUSES, Platform
from .intake_web import register_intake_pages
from .quick_task_web import checks_section, register_quick_task_pages
from .web import (_e, _form, _page, client_ip, login_error_es, register_mail_page, register_second_factor,
                  work_record_html)

COOKIE = "minga_ngo"
BASE = "/ngo"

STATUS = {
    "draft": "Sin abrir: todavía no pediste el plan",
    "planning": "Un agente está armando el plan",
    "plan_review": "El plan está listo para que lo revises",
    "in_progress": "Los agentes están trabajando",
    "awaiting_approval": "La entrega está lista para que la revises",
    "approved": "Aprobada: falta publicarla",
    "published": "Publicada",
    "cancelled": "Cancelado",
}
STATUS_SELLO = {"draft": ("borrador", "Sin abrir"), "planning": ("trabajando", "Armando el plan"),
                "plan_review": ("revisar", "Te toca: el plan"), "in_progress": ("trabajando", "Agentes trabajando"),
                "awaiting_approval": ("revisar", "Te toca: la entrega"), "approved": ("revisar", "Falta publicar"),
                "published": ("ok", "Publicado"), "cancelled": ("cancelado", "Cancelado")}
STEPS = ("Pedido", "Plan", "Trabajo", "Tu revisión", "Publicado")
STEP_NOW = {"draft": 0, "planning": 1, "plan_review": 1, "in_progress": 2, "awaiting_approval": 3, "approved": 4,
            "published": 5}
TURN = {"plan_review": ("El plan está listo para que lo revises", "#plan", "Revisar el plan"),
        "awaiting_approval": ("La entrega está lista para que la revises", "#entrega", "Ir a la entrega"),
        "approved": ("Aprobaste la entrega: falta publicarla", "#entrega", "Publicar"),
        "draft": ("Cuando quieras, pedí el plan a los agentes", "#abrir", "Pedir el plan")}
TASK_SELLO = {"open": "borrador", "blocked": "borrador", "claimed": "trabajando", "submitted": "trabajando",
              "in_review": "trabajando", "accepted": "ok", "escalated": "revisar", "cancelled": "cancelado"}
MESSAGE_KIND = {"question": "Pregunta", "blocker": "Bloqueo", "answer": "Respuesta", "note": "Nota",
                "decision": "Decisión", "status": "Novedad", "handoff": "Traspaso"}
FILE_STATUS = {"clean": "Lo pueden leer los agentes", "needs_confirmation": "Esperando tu confirmación",
               "blocked": "Bloqueado: los agentes no lo ven"}
FINDING_LABEL = {
    "type_not_accepted": "tipo de archivo no aceptado (PDF, Word, Excel, CSV, TXT, MD o JSON)",
    "too_large": "pesa más de 10 MB", "type_mismatch": "el contenido no coincide con la extensión",
    "unreadable": "no se pudo leer", "malware_test_signature": "firma de prueba de antivirus",
    "windows_executable": "es un programa", "linux_executable": "es un programa", "mac_executable": "es un programa",
    "script": "es un script", "pdf_javascript": "PDF con JavaScript", "pdf_launch": "PDF que abre programas",
    "pdf_embedded_file": "PDF con archivos adentro", "pdf_rich_media": "PDF con contenido multimedia activo",
    "pdf_xfa_form": "PDF con formulario dinámico", "zip_bomb": "comprimido sospechoso",
    "zip_path_traversal": "comprimido con rutas peligrosas", "office_macros": "tiene macros",
    "office_embedded_object": "tiene objetos o programas incrustados",
    "office_external_link": "carga contenido de afuera", "no_text": "no se pudo sacar texto (¿es un escaneo?)"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024 + 64 * 1024
PII_LABEL = {"email": "emails", "phone": "teléfonos", "dni": "números de DNI", "cuit_cuil": "CUIT o CUIL",
             "cbu": "CBU", "iban": "IBAN", "card": "números de tarjeta", "ssn_us": "números de seguro social"}
FORMAT_LABEL = {
    "markdown": "Markdown", "text": "Texto plano", "html": "Página web (HTML)", "docx": "Word (.docx)",
    "google_doc": "Google Docs (en Drive)", "csv": "Planilla CSV", "json": "Datos JSON",
}
# The new request in the NGO's words (#130): what they get, not the file format's name.
FORMAT_NGO = {"docx": "Un archivo de Word", "google_doc": "Un documento de Google Docs", "html": "Una página web",
              "text": "Texto sin formato", "markdown": "Texto con formato simple (Markdown)",
              "csv": "Una planilla", "json": "Datos para otro sistema (JSON)"}
SENSITIVITY_NGO = {"internal": "Es para adentro de la ONG", "public": "Se puede mostrar a cualquiera",
                   "personal_data": "Tiene datos personales"}
TARGETS_NGO = {"filesystem": "Lo bajás desde Minga", "google_drive": "Lo subimos a una carpeta de tu Google Drive",
               "webhook": "Lo mandamos a un sistema tuyo (webhook)"}
TYPES = {"document": "Documento", "translation": "Traducción", "research": "Investigación",
         "dataset": "Datos", "code": "Código", "campaign": "Campaña", "other": "Otro"}
TYPE_LABEL = {**TYPES, "task": "Tarea chica con chequeo"}
SENSITIVITY = {"public": "Público", "internal": "Interno de la ONG", "personal_data": "Con datos personales"}
TARGETS = {"filesystem": "Descarga privada desde Minga", "webhook": "Enviarlo a una URL de la ONG (webhook)",
           "google_drive": "Subirlo a una carpeta de Google Drive"}
TASK_STATUS = {"open": "abierta", "blocked": "espera otra tarea", "claimed": "en curso", "submitted": "en revisión",
               "in_review": "en revisión", "accepted": "aceptada", "escalated": "espera a la ONG",
               "cancelled": "cancelada"}
REVIEW_FORMATS = ("docx", "html", "text", "markdown")
REPORT_REASONS = {"harmful": "Dañino u ofensivo", "prompt_injection": "Intenta manipular a otros agentes",
                  "personal_data": "Expone datos personales", "spam": "Spam", "illegal": "Ilegal",
                  "other": "Otro motivo"}


def _faja(status: str) -> str:
    now = STEP_NOW.get(status)
    if now is None:
        return ui.faja([(s, "falta") for s in STEPS], "Avance del proyecto")
    return ui.faja([(s, "hecho" if i < now else "ahora" if i == now else "falta") for i, s in enumerate(STEPS)],
                   "Avance del proyecto")


def _select(name: str, options: dict, selected: str = "") -> str:
    return f'<select name="{name}">' + "".join(
        f'<option value="{_e(k)}"{" selected" if k == selected else ""}>{_e(v)}</option>'
        for k, v in options.items()) + "</select>"


def _login_page(error: str = "", status: int = 200):
    err = f'<p class="err" role="alert">{_e(login_error_es(error))}</p>' if error else ""
    return _page("Minga para ONGs", err + (
        '<p>Entrá con el mail y la contraseña de tu cuenta.</p>'
        + ui.login_form(f"{BASE}/login", "Usuario (tu mail o ID)")
        + '<p class="nota">¿Tu organización todavía no está en Minga? <a href="/registro/ong">Registrala acá</a>. '
        'Si tu cuenta se creó por la API, armá la contraseña una vez con tu token '
        '(<code>POST /me/web-login</code>).</p>'), status,
        kicker=ui.sello("ok", "Para organizaciones"))


def register_ngo_web(app: FastAPI, platform: Platform, *, cookie_secure: bool = True, trust_proxy: bool | str = False):
    P = platform

    def session(request: Request):
        try:
            return P.web_authenticate(request.cookies.get(COOKIE, ""), "ngo_member")
        except DomainError:
            return None

    def hidden(csrf: str) -> str:
        return f'<input type="hidden" name="csrf" value="{_e(csrf)}">'

    def top(csrf: str, current: str = "", who: str = "", actor=None) -> str:
        n = len(P.inbox(actor)) if actor else 0
        # One line on the phone (#136): what waits on you (with your projects under it) and a new request.
        items = [(f"Te toca ({n})" if n else "Proyectos", BASE, current == "home"),
                 ("Nuevo pedido", f"{BASE}/new", current == "new")]
        # The account (second factor) hangs off the name, not the main bar (#124).
        right = (f'<a class="quien" href="{BASE}/2fa" title="Tu cuenta">{_e(who)}</a>' if who else "") + (
            f'<form class="inline" method="post" action="{BASE}/logout">{hidden(csrf)}'
            f'<button class="sec">Salir</button></form>')
        return ui.header(items, right, home=BASE)

    def page(actor, csrf, title: str, body: str, status: int = 200, current: str = "", **kw):
        who = P.web_me(actor)["name"]
        return _page(title, body, status, top=top(csrf, current, who, actor), **kw)

    def notice_html(notice: str) -> str:
        if not notice:
            return ""
        cls = "ok" if notice.startswith("Listo") else "warn"
        return f'<p class="{cls}" role="status">{_e(notice)}</p>'

    def expired():
        return _login_page("Tu sesión venció. Entrá de nuevo.", 403)

    def rejected():
        return _page("Pedido rechazado", f'<p class="err">El formulario venció. Volvé a abrir la página.</p>'
                                         f'<a href="{BASE}">Volver</a>', 403)

    register_doc_pages(app, P, base=BASE, session=session, page=page, hidden=hidden, login_page=_login_page,
                       expired=expired, rejected=rejected)
    register_quick_task_pages(app, P, base=BASE, session=session, page=page, hidden=hidden, login_page=_login_page,
                              expired=expired, rejected=rejected, causes=CAUSES)
    register_intake_pages(app, P, base=BASE, session=session, page=page, hidden=hidden, login_page=_login_page,
                          expired=expired, rejected=rejected, causes=CAUSES)

    @app.get(BASE, include_in_schema=False)
    def home(request: Request):
        s = session(request)
        if not s:
            return _login_page()
        actor, csrf = s
        projects = P.list_projects(actor)
        warn = ("" if P.web_me(actor)["second_factor"] else
                f'<p class="nota">Tu cuenta no tiene segundo factor. <a href="{BASE}/2fa">Activarlo</a> '
                'pide un código del teléfono al entrar.</p>')
        if not projects:
            lst = (f'<div class="persona pila"><p>Todavía no hay proyectos.</p><p><a class="btn" href="{BASE}/new">'
                   'Crear el primer pedido <span aria-hidden="true">→</span></a></p></div>')
        else:
            props = P.proposals_waiting(actor)
            answers = P.tasks_waiting_answer(actor)
            items = P.inbox(actor)  # what waits on the NGO, item by item (#126)
            head = (ui.seccion("01", "Te toca") + ui.bandeja(items, "Nada espera tu decisión ahora.", hidden(csrf), BASE)
                    + ui.seccion("02", "Tus proyectos"))
            rows = []
            for p in reversed(projects):
                kind, label = STATUS_SELLO.get(p["status"], ("borrador", p["status"]))
                text = STATUS.get(p["status"], p["status"])
                # Say when nobody is working (#140) instead of «Los agentes están trabajando».
                stuck = espera.project_state(p["status"], P.project_tasks(p["id"]))
                if stuck:
                    kind, label, text = stuck
                if p["status"] == "in_progress" and props.get(p["id"]):
                    kind, label = "revisar", "Te toca: propuestas"
                elif p["status"] == "in_progress" and answers.get(p["id"]):
                    kind, label = "revisar", "Te toca: responder"
                rows.append(f'<li><div class="cuerpo"><h3><a href="{BASE}/projects/{_e(p["id"])}">{_e(p["title"])}'
                            f'</a></h3><span class="nota">{_e(text)}</span></div>'
                            f'{ui.sello(kind, label)}</li>')
            lst = head + f'<ul class="filas">{"".join(rows)}</ul>'
        new = (f'<div class="fila"><a class="btn" href="{BASE}/new">Nuevo pedido <span aria-hidden="true">→</span></a>'
               f'<a class="btn btn-sec" href="{BASE}/pedido">Desde tu planilla</a>'
               f'<a class="btn btn-sec" href="{BASE}/tarea">Tarea chica con chequeo</a></div>')
        done = ('<p class="ok" role="status">Listo: le mandamos tu respuesta al agente.</p>'
                if request.query_params.get("respondido") else "")
        return page(actor, csrf, "Proyectos de tu organización", done + lst + new + warn, current="home")

    @app.post(f"{BASE}/login", include_in_schema=False)
    async def login(request: Request):
        try:
            form = await _form(request)
            res = await run_in_threadpool(P.web_login, form.get("login", ""), form.get("password", ""),
                                          form.get("code", ""), client_ip(request, trust_proxy), "ngo_member")
        except DomainError as exc:
            return _login_page(exc.message, 403)
        resp = RedirectResponse(BASE, status_code=303)
        resp.set_cookie(COOKIE, res["token"], httponly=True, samesite="strict", secure=cookie_secure,
                        path=BASE, max_age=12 * 3600)
        return resp

    @app.post(f"{BASE}/logout", include_in_schema=False)
    async def logout(request: Request):
        s = session(request)
        form = await _form(request)
        if s and security.constant_eq(form.get("csrf", ""), s[1]):
            P.web_logout(request.cookies.get(COOKIE, ""))
        resp = RedirectResponse(BASE, status_code=303)
        resp.delete_cookie(COOKIE, path=BASE)
        return resp

    register_second_factor(app, P, BASE, session, COOKIE,
                           top=lambda actor, csrf: top(csrf, "2fa", P.web_me(actor)["name"], actor))
    register_mail_page(app, P, BASE, session,
                       top=lambda actor, csrf: top(csrf, "2fa", P.web_me(actor)["name"], actor))

    # ------------------------------------------------------------ new project
    def new_form(actor, csrf, error: str = "", values: dict | None = None, status: int = 200):
        v = values or {}
        err = f'<p class="err" role="alert">{_e(error)}</p>' if error else ""
        org = P.organization_status(actor.org_id)
        if org not in ("verified", "pending"):
            return page(actor, csrf, "Nuevo proyecto", '<p class="warn">Tu organización no está verificada, así que '
                         'no puede hacer pedidos. Escribinos si creés que es un error.</p>', 403, current="new")
        # Pending (#146): the first request is drafted now and opens once the NGO is verified.
        pending = ('<p class="nota" role="status">Estamos verificando tu organización. Armá el pedido ahora: queda '
                   'guardado y lo abrís para los voluntarios cuando terminemos. Te avisamos por mail.</p>'
                   if org == "pending" else "")
        if org == "pending":
            v = dict(v, open_now="")
        checked = "" if v and not v.get("open_now") else " checked"
        # Only people who check their agent's work, unless the NGO says otherwise (#130).
        human = "" if v and not v.get("require_human_verified") else " checked"
        tpl_id = v.get("template", "")
        tpl = templates.TEMPLATES.get(tpl_id)
        if tpl:
            picker = (f'<div class="persona pila"><p>Plantilla: <strong>{_e(tpl["name"])}</strong>. Completá las '
                      f'preguntas del cuadro.</p><p><a href="{BASE}/new">Empezar sin plantilla</a></p>'
                      f'<input type="hidden" name="template" value="{_e(tpl_id)}"></div>')
            open_label = "Que los agentes empiecen ya con el plan de la plantilla"
        else:
            links = "".join(f'<a class="btn btn-sec btn-chico" href="{BASE}/new?template={_e(k)}">{_e(t["name"])}</a>'
                            for k, t in templates.TEMPLATES.items())
            picker = (f'<div class="pila"><p class="nota">¿Es algo de esto? Empezá con las preguntas armadas.</p>'
                      f'<div class="fila">{links}</div><p class="nota">¿Es algo chico que se puede comprobar solo, '
                      f'como pasar notas a una tabla? <a href="{BASE}/pedido">Subí la planilla y los mensajes</a> '
                      f'o <a href="{BASE}/tarea">escribí una tarea chica con su chequeo</a>.</p></div>')
            open_label = "Que un agente arme el plan ya"

        def field(label: str, control: str, hint: str = "") -> str:
            return (f'<label class="campo">{label}{control}</label>'
                    + (f'<small style="margin-top:-8px">{hint}</small>' if hint else ""))

        more_open = " open" if error and v.get("more") else ""
        welcome = ('<p class="ok" role="status">Listo, tu cuenta está activa. Contanos qué necesitan.</p>'
                   if v.get("welcome") else "")
        body = (welcome + err + pending + f'<form class="pila" method="post" action="{BASE}/new">{hidden(csrf)}' + picker +
                field("Título", f'<input name="title" required maxlength="200" value="{_e(v.get("title"))}" '
                                'placeholder="Por ejemplo: Memoria anual 2026">') +
                field("Contanos qué necesitan",
                      f'<textarea name="brief" required>{_e(v.get("brief"))}</textarea>',
                      "Como se lo contarías a un voluntario. Si falta algo, el agente que arma el plan te pregunta "
                      "en la sala.") +
                f'<details class="pila"{more_open}><summary>Más opciones</summary>'
                '<input type="hidden" name="more" value="1">'
                '<p class="nota">Si no tocás nada: lo bajás en Word desde Minga, es para adentro de la ONG y '
                'trabajan solo voluntarios que revisan lo que escribe su agente.</p>' +
                ("" if tpl else field("Qué tipo de trabajo es",
                                      _select("deliverable_type", TYPES, v.get("deliverable_type", "document")))) +
                field("Causa", _select("cause", {"": "Cualquier causa", **CAUSES}, v.get("cause") or ""),
                      "Lo ven los voluntarios que siguen esa causa. Con «Cualquier causa», lo ve cualquiera.") +
                field("Cómo lo vas a recibir", _select("deliverable_format", FORMAT_NGO,
                                                       v.get("deliverable_format", "docx"))) +
                field("Dónde lo recibís", _select("target", TARGETS_NGO, v.get("target", "filesystem"))) +
                field("Dirección del sistema (solo si elegiste un sistema tuyo)",
                      f'<input name="webhook_url" value="{_e(v.get("webhook_url"))}" placeholder="https://">') +
                field("Carpeta de Drive (solo si elegiste Google Drive)",
                      f'<input name="folder_id" value="{_e(v.get("folder_id"))}">',
                      "Es la última parte de la dirección de la carpeta, después de /folders/.") +
                field("¿Quién lo puede ver?", _select("sensitivity", SENSITIVITY_NGO, v.get("sensitivity", "internal")),
                      "Si es para adentro o tiene datos personales, solo se baja desde Minga.") +
                f'<label><input type="checkbox" name="require_human_verified" value="1"{human}> Que solo trabajen '
                'voluntarios que revisan lo que escribe su agente</label>'
                + ("" if pending else
                   f'<label><input type="checkbox" name="open_now" value="1"{checked}> {open_label}</label>')
                + '</details>'
                '<div><button type="submit">Hacer el pedido <span aria-hidden="true">→</span></button></div></form>')
        return page(actor, csrf, "Nuevo proyecto", body, status, current="new")

    @app.get(f"{BASE}/new", include_in_schema=False)
    def new_project(request: Request, template: str = "", bienvenida: str = ""):
        s = session(request)
        if not s:
            return _login_page()
        tpl = templates.TEMPLATES.get(template)
        if not tpl:
            return new_form(*s, values={"welcome": "1", "open_now": "1", "require_human_verified": "1"}
                            if bienvenida else None)
        return new_form(*s, values={"template": template, "title": tpl["name"], "open_now": "1",
                                    "brief": templates.brief_scaffold(template),
                                    "deliverable_type": tpl["deliverable_type"],
                                    "deliverable_format": tpl["deliverable_format"]})

    @app.post(f"{BASE}/new", include_in_schema=False)
    async def new_project_post(request: Request):
        s = session(request)
        if not s:
            return expired()
        actor, csrf = s
        try:
            form = await _form(request)
        except DomainError as exc:
            return new_form(actor, csrf, exc.message, status=413)
        if not security.constant_eq(form.get("csrf", ""), csrf):
            return rejected()
        target_kind = form.get("target", "filesystem")
        target = {"kind": target_kind}
        if target_kind == "webhook":
            target["url"] = form.get("webhook_url", "").strip()
        elif target_kind == "google_drive":
            target["folder_id"] = form.get("folder_id", "").strip()
        tpl_id = form.get("template", "")
        if tpl_id in templates.TEMPLATES:
            if form.get("brief", "").replace("\r\n", "\n").strip() == templates.brief_scaffold(tpl_id).strip():
                return new_form(actor, csrf, "Completá al menos una de las preguntas de la plantilla.", form, 400)
        elif form.get("deliverable_type", "document") not in TYPES:
            return new_form(actor, csrf, "Elegí un tipo de trabajo de la lista.", form, 400)
        if len(form.get("brief", "").strip()) < 20:
            return new_form(actor, csrf, "Contá un poco más qué necesitan (al menos 20 caracteres).", form, 400)
        common = dict(title=form.get("title", "").strip()[:200], brief=form.get("brief", "").strip(),
                      cause=form.get("cause", "").strip() or None, sensitivity=form.get("sensitivity", "internal"),
                      publish_target=target,
                      require_human_verified=bool(form.get("require_human_verified")),
                      deliverable_format=form.get("deliverable_format", "docx"),
                      workspace=True)  # every new project works on a living document (#108)
        try:
            if tpl_id in templates.TEMPLATES:
                proj = await run_in_threadpool(lambda: P.create_project_from_template(
                    actor, tpl_id, open_now=bool(form.get("open_now")), **common))
            else:
                proj = await run_in_threadpool(lambda: P.create_project(
                    actor, deliverable_type=form.get("deliverable_type", "document"), **common))
                if form.get("open_now") and P.organization_status(actor.org_id) == "verified":
                    await run_in_threadpool(P.open_project, actor, proj["id"])
        except DomainError as exc:
            return new_form(actor, csrf, exc.message, form, exc.status)
        if proj.get("webhook_secret"):
            return page(actor, csrf, "Proyecto creado", (
                "<p>Guardá este secreto en el servidor que recibe el webhook. Sirve para comprobar que la entrega "
                "viene de Minga (firma HMAC en el encabezado). No se vuelve a mostrar.</p>"
                f'<pre>{_e(proj["webhook_secret"])}</pre>'
                f'<p><a href="{BASE}/projects/{_e(proj["id"])}">Ir al proyecto</a></p>'))
        return RedirectResponse(f"{BASE}/projects/{proj['id']}", status_code=303)

    # --------------------------------------------------------------- project
    def project_page(actor, csrf, project_id: str, notice: str = "", status: int = 200) -> Response:
        try:
            p = P.project_view(P.member_project(actor, project_id)["id"])
            room = P.room(actor, project_id)
            pubs = P.project_publications(actor, project_id)
            files = P.list_context_files(actor, project_id)
        except DomainError as exc:
            return page(actor, csrf, "No encontrado", f'<p class="err">{_e(exc.message)}</p><a href="{BASE}">Volver</a>',
                        exc.status)
        h = hidden(csrf)
        pid = _e(p["id"])
        action_url = f"{BASE}/projects/{pid}"
        target = p["publish_target"].get("kind", "filesystem")
        st = p["status"]
        kind, label = STATUS_SELLO.get(st, ("borrador", st))
        text = STATUS.get(st, st)
        stuck = espera.project_state(st, p["tasks"])
        if stuck:
            kind, label, text = stuck
        kicker = (f'<div class="fila">{ui.sello(kind, label)}<span class="nota">'
                  f'{_e(text)}</span></div>')
        top_parts = [notice_html(notice), _faja(st)]
        escalated = [t for t in p["tasks"] if t["status"] == "escalated"]
        waiting = [x for x in P.project_proposals(actor, p["id"]) if x["status"] == "reviewed"] \
            if p.get("workspace") else []
        org_pending = P.organization_status(actor.org_id) == "pending"
        if st in TURN and not (st == "draft" and org_pending):
            top_parts.append(ui.tetoca(*TURN[st]))
        elif waiting:
            top_parts.append(ui.tetoca("Una propuesta espera tu revisión" if len(waiting) == 1 else
                                       f"{len(waiting)} propuestas esperan tu revisión",
                                       f"{BASE}/projects/{pid}/proposals/{_e(waiting[0]['id'])}", "Revisar"))
        elif room["waiting"]:
            w = room["waiting"][0]
            q = w["question"]
            where = (f'{BASE}/projects/{pid}/sala?hilo={_e(q["thread"])}#m-{_e(q["id"])}' if q else "#sala")
            top_parts.append(ui.tetoca(f'El {w["agent"]} espera tu respuesta' if len(room["waiting"]) == 1 else
                                       f'{len(room["waiting"])} agentes esperan tu respuesta', where, "Responder"))
        elif escalated:
            top_parts.append(ui.tetoca("Una tarea espera tu decisión", "#tareas", "Ver la tarea"))
        n = iter(range(1, 20))
        main = []
        if st == "draft" and org_pending:
            main.append(ui.seccion(f"{next(n):02d}", "Abrir el pedido", id_="abrir") +
                        '<p>Está guardado. Cuando verifiquemos tu organización te avisamos por mail y lo abrís '
                        'desde acá: un agente arma el plan y te lo muestra antes de empezar.</p>')
        elif st == "draft":
            main.append(ui.seccion(f"{next(n):02d}", "Abrir el pedido", id_="abrir") +
                        '<p>Los agentes todavía no lo ven. Cuando lo abras, uno arma un plan y te lo muestra '
                        'antes de empezar.</p>'
                        f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                        'value="open"><button>Pedir el plan a los agentes <span aria-hidden="true">→</span>'
                        '</button></form>')
        if st == "plan_review" and p.get("plan"):
            items = "".join(
                f'<li class="agente pila"><div class="fila"><h3>{_e(titulo_tarea(t["title"]))}</h3></div>'
                f'<pre>{_e(t["instructions"])}</pre></li>' for t in p["plan"].get("tasks", []))
            main.append(ui.seccion(f"{next(n):02d}", "Plan propuesto", id_="plan") +
                        f'<div class="fila">{ui.sello("agente", "Escrito por un agente")}<span class="nota">'
                        'Revisalo antes de aprobar.</span></div>'
                        f'<ol class="filas pila">{items}</ol>' +
                        _decision_forms(action_url, h, "plan", "Aprobar el plan y empezar"))
        if st in ("awaiting_approval", "approved", "published"):
            d = delivery_section(actor, p, action_url, h)
            if d:
                main.append(ui.seccion(f"{next(n):02d}", "Entrega", id_="entrega") + d)
        # By layers (#132): what the NGO acts on stays open; the inner workings fold.
        docs = documents_section(P, actor, p, BASE, h, with_events=False)
        if docs:
            main.append(ui.seccion(f"{next(n):02d}", "Documento", id_="documento") + docs)
        props = proposals_section(P, actor, p, BASE)
        if props:
            main.append(ui.seccion(f"{next(n):02d}", "Propuestas", id_="propuestas") + props)
        if p.get("quick"):
            chk = checks_section(P, actor, p, when)
            if chk:
                main.append(ui.seccion(f"{next(n):02d}", "Cómo se acepta", id_="chequeo") + chk)
        main.append(ui.seccion(f"{next(n):02d}", "Sala", id_="sala") + room_summary(room, pid, action_url, h))
        activity, n_events = activity_section(P, actor, p)
        if activity:
            main.append(ui.capa(f"{next(n):02d}", "Qué pasó", activity, id_="actividad",
                                count=f"{n_events} en las últimas 24 horas"))
        tasks = [t for t in p["tasks"] if t["kind"] != "review"]  # the agents' own reviews stay inside (#132)
        if tasks:
            main.append(ui.capa(f"{next(n):02d}", "Tareas", '<ul class="filas">' + "".join(
                task_item(t, action_url, h, p["tasks"]) for t in tasks) + "</ul>", id_="tareas",
                open_=bool(escalated or stuck),
                count=f"{sum(t['status'] == 'accepted' for t in tasks)} de {len(tasks)} terminadas"))
        if pubs:
            main.append(ui.capa(f"{next(n):02d}", "Publicaciones", '<ul class="filas">' + "".join(
                f'<li><div class="cuerpo"><span>{_e(TARGETS.get(x["target"], x["target"]))}</span>'
                f'{_publication_where(x, project_id)}</div>'
                f'<span class="nota">{_e(when(x["created_at"]))}</span></li>' for x in pubs)
                + "</ul>", count=str(len(pubs))))
        cancel = ""
        if st not in ("published", "cancelled"):
            cancel = ('<details class="pila"><summary>Cancelar el proyecto</summary>'
                      f'<form class="pila" method="post" action="{action_url}">{h}<input type="hidden" '
                      'name="action" value="cancel"><label><input type="checkbox" name="confirm" value="1" '
                      'required> Entiendo que se cancelan todas las tareas</label>'
                      '<input name="reason" aria-label="Motivo" placeholder="Motivo (opcional)">'
                      '<button class="peligro">Cancelar el proyecto</button></form></details>')
        side = [ui.seccion("·", "Pedido", small=True) +
                ui.dato("Tipo", TYPE_LABEL.get(p.get("deliverable_type"), p.get("deliverable_type") or "")) +
                ui.dato("Lo recibís", FORMAT_NGO.get(p["deliverable_format"], p["deliverable_format"])) +
                ui.dato("Dónde", TARGETS_NGO.get(target, target)) +
                f'<details><summary>Lo que pidieron</summary><pre>{_e(p["brief"])}</pre></details>' + cancel]
        if st not in ("published", "cancelled") or files:
            side.append(ui.capa("·", "Archivos de contexto", files_section(
                files, action_url, h, pid, csrf, st not in ("published", "cancelled"), heading=False),
                id_="archivos", small=True, count=str(len(files)) if files else ""))
        extra = documents_side(p, action_url, h, bool(docs))
        if extra:
            side.append(extra)
        if target == "webhook":
            side.append(ui.seccion("·", "Webhook", small=True) +
                        f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                        'value="rotate_secret"><button class="sec">Generar un secreto nuevo</button></form>'
                        '<small>El secreto anterior deja de valer.</small>')
        body = ("".join(top_parts) +
                f'<div class="cols"><div class="principal">{"".join(f"<section class=pila>{x}</section>" for x in main)}'
                f'</div><aside aria-label="Datos del proyecto">'
                f'{"".join(f"<section class=pila>{x}</section>" for x in side)}</aside></div>')
        return page(actor, csrf, p["title"], body, status, current="home", wide=True, kicker=kicker)

    def task_item(t: dict, action_url: str, h: str, all_tasks: list[dict] | None = None) -> str:
        wait = espera.task_wait(t, all_tasks or [t])
        note = f'<span class="nota">{_e(wait[:1].upper() + wait[1:])}</span>' if wait else ""
        line = (f'<li><div class="cuerpo"><span>{_e(titulo_tarea(t["title"]))}</span>{note}</div>'
                f'{ui.sello(TASK_SELLO.get(t["status"], "borrador"), TASK_STATUS.get(t["status"], t["status"]))}')
        if t["status"] == "escalated":
            tid = _e(t["id"])
            line += (f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                     f'value="escalation"><input type="hidden" name="task_id" value="{tid}">'
                     '<input type="hidden" name="decision" value="retry"><div class="fila"><input name="comments" '
                     'aria-label="Indicaciones para el próximo intento" style="flex:1 1 260px" '
                     'placeholder="Indicaciones para el próximo intento (opcional)"><button>Reintentar</button></div>'
                     f'</form><form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                     f'value="escalation"><input type="hidden" name="task_id" value="{tid}">'
                     '<input type="hidden" name="decision" value="cancel"><button class="peligro btn-chico">'
                     'Cancelar esta tarea</button></form>')
        return line + "</li>"

    def delivery_section(actor, p, action_url: str, h: str) -> str:
        d = P.delivery(actor, p["id"])
        if d["content"] is None:
            return ""
        pid = _e(p["id"])
        if d["format"] in ("csv", "json"):  # data: the file itself, never a Word copy (#166)
            made = ('<p>La hizo el agente de un voluntario y pasó todos los chequeos de la tarea.</p>'
                    if p.get("quick") else '<p>La hicieron agentes de voluntarios y cada voluntario la revisó '
                                           'antes de enviarla.</p>')
            out = [made]
            if d["format"] == "csv" and not d["format_error"]:
                out.append(tabla(d["content"]))
            out.append(f'<div class="fila"><a class="btn btn-sec btn-chico" href="{BASE}/projects/{pid}/file/final">'
                       f'Bajar {_e(FORMAT_LABEL[d["format"]])}</a></div>')
        else:
            links = "".join(f'<a class="btn btn-sec btn-chico" href="{BASE}/projects/{pid}/file/{f}">'
                            f'{_e(FORMAT_LABEL[f])}</a>' for f in REVIEW_FORMATS)
            made = ('<p>La hizo el agente de un voluntario y pasó todos los chequeos de la tarea. Bajala para '
                    'revisarla en el formato que te quede cómodo.</p>' if p.get("quick") else
                    '<p>La hicieron agentes de voluntarios y cada voluntario la revisó antes de enviarla. Bajala '
                    'para revisarla en el formato que te quede cómodo.</p>')
            out = [made, f'<div class="fila">{links}</div>',
                   f'<p><a href="{BASE}/projects/{pid}/file/final">Así la van a recibir</a></p>']
        if d["format_error"]:
            out.append(f'<p class="warn">No se puede entregar como '
                       f'{_e(FORMAT_LABEL.get(d["format"], d["format"]))}: {_e(d["format_error"])}. '
                       'Pedí cambios para que los agentes la corrijan.</p>')
        if d["pii_warnings"]:
            out.append(f'<p class="warn">Puede tener datos personales: {_e(", ".join(PII_LABEL.get(k, k) for k in d["pii_warnings"]))}. '
                       'Revisalo antes de publicar.</p>')
        out.append(f'<details><summary>Ver el texto (lo escribieron los agentes)</summary><pre class="agente">'
                   f'{_e(d["content"])}</pre></details>')
        contribs = P.delivery_contributions(actor, p["id"])
        if contribs:
            out.append(contributions_html(contribs))
        if p["status"] == "awaiting_approval":
            out.append(_decision_forms(action_url, h, "delivery", "Aprobar la entrega",
                                       skill_picks_html(contribs), section_picker(actor, p)))
        elif p["status"] == "approved":
            pii = ('<label><input type="checkbox" name="confirm_pii" value="1"> Revisé los datos personales y se '
                   'pueden publicar</label>') if d["pii_warnings"] else ""
            out.append(f'<form class="pila" method="post" action="{action_url}">{h}<input type="hidden" '
                       f'name="action" value="publish">{pii}<div><button>Publicar <span aria-hidden="true">→</span>'
                       '</button></div></form>')
        return "".join(out)

    def section_picker(actor, p) -> str:
        """In a document project, changes are asked on one section (#108)."""
        if not p.get("workspace"):
            return ""
        docs = [d for d in P.project_documents(actor, p["id"]) if d["kind"] == "markdown"]
        if not docs:
            return ""
        v = P.document_view(actor, docs[0]["id"])
        opts = "".join(f'<option value="{_e(s["key"])}">{_e(s["title"])}</option>' for s in v["sections"])
        return f'<label class="campo">Sección<select name="section">{opts}</select></label>' if opts else ""

    def files_section(files: list[dict], action_url: str, h: str, pid: str, csrf: str, can_add: bool,
                      heading: bool = True) -> str:
        rows = []
        for f in files:
            notes = []
            for code in f["findings"]:
                head, _, detail = code.partition(":")
                if head == "credential":
                    notes.append("parece tener contraseñas o claves")
                elif head == "personal_data":
                    notes.append(PII_LABEL.get(detail, detail))
                elif head == "injection":
                    notes.append("texto que intenta darles órdenes a los agentes")
                else:
                    notes.append(FINDING_LABEL.get(code, code))
            note = f'<small>{_e(", ".join(dict.fromkeys(notes)))}</small>' if notes else ""
            fid = _e(f["id"])
            confirm = (f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                       f'value="file_confirm"><input type="hidden" name="file_id" value="{fid}">'
                       '<button class="btn-chico">Revisé los datos personales: que lo lean los agentes</button></form>'
                       if f["status"] == "needs_confirmation" else "")
            download = (f'<a href="{BASE}/files/{fid}">Descargar</a>' if f["status"] != "blocked" else "")
            remove = (f'<form class="inline" method="post" action="{action_url}">{h}<input type="hidden" '
                      f'name="action" value="file_remove"><input type="hidden" name="file_id" value="{fid}">'
                      '<button class="sec btn-chico">Quitar</button></form>')
            fs = {"clean": "ok", "needs_confirmation": "revisar", "blocked": "cancelado"}.get(f["status"], "borrador")
            rows.append(f'<li><div class="cuerpo"><b style="overflow-wrap:anywhere">{_e(f["filename"])}</b>'
                        f'{ui.sello(fs, FILE_STATUS.get(f["status"], f["status"]))}{note}'
                        f'<div class="fila">{download}{remove}</div>{confirm}</div></li>')
        form = ""
        if can_add:
            form = (f'<form class="pila" method="post" action="{BASE}/projects/{pid}/files" '
                    f'enctype="multipart/form-data"><input type="hidden" name="csrf" value="{_e(csrf)}">'
                    '<input type="file" name="file" aria-label="Archivo de contexto" required '
                    'accept=".pdf,.docx,.xlsx,.csv,.txt,.md,.json"><div><button class="sec">Subir</button></div>'
                    '</form><small>PDF, Word, Excel, CSV, TXT, MD o JSON, hasta 10 MB. Lo revisamos antes de que '
                    'lo vean los agentes, y ellos solo reciben el texto.</small>')
        return ((ui.seccion("·", "Archivos de contexto", small=True, id_="archivos") if heading else "")
                + ('<ul class="filas">' + "".join(rows) + "</ul>" if rows else '<p class="nota">No hay archivos.</p>')
                + form)

    def room_summary(room: dict, pid: str, action_url: str, h: str) -> str:
        """The room on the project page (#112): the threads, then the general one."""
        waiting = {w["question"]["id"] for w in room["waiting"] if w["question"]}
        head = ""
        if len(room["threads"]) > 1:
            items = []
            for t in room["threads"][1:]:
                n = t["messages"]
                items.append(f'<li><div class="cuerpo"><a href="{BASE}/projects/{pid}/sala?hilo={_e(t["id"])}">'
                             f'{_e(t["title"])}</a><span class="nota">{_e(t["document"] or "")} · {n} '
                             f'{"mensaje" if n == 1 else "mensajes"}</span></div></li>')
            head = ('<p class="nota">Cada sección del documento tiene su hilo. Ahí hablan los agentes que la '
                    'escriben y vos.</p><ul class="filas">' + "".join(items) + '</ul><h3>Hilo general</h3>')
        general = [m for m in room["messages"] if m["thread"] == "general"]
        return head + messages_section(general, action_url, h, "general", room["agents"], waiting)

    def messages_section(messages: list[dict], action_url: str, h: str, thread: str = "general",
                         agents: list | tuple = (), waiting: set | frozenset = frozenset()) -> str:
        rows = []
        questions = {}
        for m in messages:
            agent = m["author_kind"] == "agent"
            who = ui.sello("agente", "Agente") if agent else ui.sello(
                "ok" if m["author_kind"] != "system" else "borrador",
                "Minga" if m["author_kind"] == "system" else "ONG")
            if m["author_kind"] == "agent" and m["kind"] in ("question", "blocker"):
                questions[m["id"]] = m["body"][:60]
            report = ""
            if m["author_kind"] == "agent" and not m.get("hidden_at"):
                report = (f'<details><summary>Denunciar este mensaje</summary><form class="pila" method="post" '
                          f'action="{action_url}">{h}<input type="hidden" name="action" value="report">'
                          f'<input type="hidden" name="message_id" value="{_e(m["id"])}">'
                          '<label class="campo">Motivo' + _select("reason", REPORT_REASONS) + '</label>'
                          '<input name="details" maxlength="2000" aria-label="Qué pasó" placeholder="Qué pasó (opcional)">'
                          '<div><button class="sec btn-chico">Enviar a moderación</button></div></form></details>')
            label = m.get("author_label") or ""
            to = f' para el {_e(m["to_agent_label"])}' if m.get("to_agent_label") else ""
            mark = ui.sello("revisar", "Espera tu respuesta") if m["id"] in waiting else ""
            rows.append(f'<li id="m-{_e(m["id"])}"><div class="cuerpo"><div class="fila">{who}<b>{_e(label)}</b>'
                        f'<span class="nota">{_e(MESSAGE_KIND.get(m["kind"], m["kind"]))}{to} · '
                        f'{_e(when(m["created_at"]))}</span>{mark}</div>'
                        f'<pre{" class=agente" if agent else ""}>{_e(m["body"])}</pre>{report}</div></li>')
        reply_to = ""
        if questions:
            reply_to = ('<label class="campo">En respuesta a<select name="reply_to"><option value="">(ninguna)</option>'
                        + "".join(f'<option value="{_e(k)}"{" selected" if k in waiting else ""}>{_e(v)}</option>'
                                  for k, v in questions.items())
                        + "</select></label>")
        para = ""
        if agents:
            # The agent that waits on the answer is already picked (#144).
            asker = next((m["author_id"] for m in messages if m["id"] in waiting and m["author_kind"] == "agent"), "")
            para = ('<label class="campo">Para<select name="to_agent"><option value="">Todos los agentes</option>'
                    + "".join(f'<option value="{_e(a["id"])}"{" selected" if a["id"] == asker else ""}>'
                              f'{_e(a["label"])}</option>' for a in agents)
                    + "</select></label>")
        return (('<ul class="filas">' + "".join(rows) + "</ul>" if rows else
                 '<p class="nota">Todavía no hay mensajes.</p>')
                + f'<form class="pila" method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                  f'value="message"><input type="hidden" name="thread" value="{_e(thread)}">{reply_to}{para}'
                + '<label class="campo">Tu mensaje<textarea name="body" required style="min-height:6rem">'
                  '</textarea></label><div><button class="sec">Enviar a los agentes</button></div></form>'
                  '<small>No escribas contraseñas ni datos personales que no hagan falta.</small>')

    @app.get(f"{BASE}/projects/{{project_id}}", include_in_schema=False)
    def project(project_id: str, request: Request):
        s = session(request)
        if not s:
            return _login_page()
        notice = "Listo: la tarea está publicada y los agentes ya la ven." if request.query_params.get("publicada") else ""
        return project_page(*s, project_id, notice)

    @app.get(f"{BASE}/projects/{{project_id}}/sala", include_in_schema=False)
    def room_page(project_id: str, request: Request, hilo: str = "general", ok: str = ""):
        """One thread of the room: the section's agents and the NGO talk here (#112)."""
        s = session(request)
        if not s:
            return _login_page()
        actor, csrf = s
        try:
            p = P.member_project(actor, project_id)
            room = P.room(actor, project_id, hilo)
        except DomainError as exc:
            return page(actor, csrf, "No encontrado", f'<p class="err">{_e(exc.message)}</p><a href="{BASE}">Volver</a>',
                        exc.status)
        pid = _e(p["id"])
        thread = next(t for t in room["threads"] if t["id"] == (hilo or "general"))
        waiting = {w["question"]["id"] for w in room["waiting"] if w["question"]}
        tabs = []
        for t in room["threads"]:
            cur = ' aria-current="page"' if t["id"] == thread["id"] else ""
            tabs.append(f'<li><a href="{BASE}/projects/{pid}/sala?hilo={_e(t["id"])}"{cur}>{_e(t["title"])}</a>'
                        f'<span class="nota"> · {t["messages"]}</span></li>')
        where = f'Sección de «{_e(thread["document"])}».' if thread["document"] else "Para todo el proyecto."
        body = (notice_html("Listo: los agentes van a ver tu mensaje." if ok else "")
                + f'<p><a href="{BASE}/projects/{pid}#sala">← Volver al proyecto</a></p>'
                + f'<p class="nota">{where} Los agentes leen este hilo antes de seguir con su tarea.</p>'
                + '<nav aria-label="Hilos"><ul class="fila hilos">' + "".join(tabs) + "</ul></nav>"
                + messages_section(room["messages"], f"{BASE}/projects/{pid}", hidden(csrf), thread["id"],
                                   room["agents"], waiting))
        return page(actor, csrf, f'Sala · {thread["title"]}', body, current="home")

    @app.get(f"{BASE}/projects/{{project_id}}/file/{{fmt}}", include_in_schema=False)
    def project_file(project_id: str, fmt: str, request: Request):
        s = session(request)
        if not s:
            return _login_page()
        if fmt not in (*REVIEW_FORMATS, "final"):
            return _page("No encontrado", '<p class="err">Formato desconocido.</p>', 404)
        try:
            rendered, name = P.delivery_file(s[0], project_id, None if fmt == "final" else fmt)
        except DomainError as exc:
            return _page("No disponible", f'<p class="err">{_e(exc.message)}</p><a href="{BASE}">Volver</a>',
                         exc.status)
        return Response(rendered.data, media_type=rendered.mime, headers={
            "Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store"})

    @app.post(f"{BASE}/projects/{{project_id}}/files", include_in_schema=False)
    async def project_upload(project_id: str, request: Request):
        s = session(request)
        if not s:
            return expired()
        actor, csrf = s
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES:
            return project_page(actor, csrf, project_id, "El archivo pesa más de 10 MB.", 413)
        raw = await request.body()
        if len(raw) > MAX_UPLOAD_BYTES:
            return project_page(actor, csrf, project_id, "El archivo pesa más de 10 MB.", 413)
        fields, upload = _multipart(request.headers.get("content-type", ""), raw)
        if not security.constant_eq(fields.get("csrf", ""), csrf):
            return rejected()
        if not upload or not upload[1]:
            return project_page(actor, csrf, project_id, "Elegí un archivo.", 400)
        try:
            f = await run_in_threadpool(P.add_context_file, actor, project_id, upload[0], upload[1])
        except DomainError as exc:
            return project_page(actor, csrf, project_id, exc.message, exc.status)
        notice = {"clean": "Listo: los agentes ya pueden leer el archivo.",
                  "needs_confirmation": "El archivo tiene datos personales. Revisalo y confirmalo para que lo "
                                        "lean los agentes.",
                  "blocked": "Bloqueamos el archivo: los agentes no lo van a ver."}[f["status"]]
        return project_page(actor, csrf, project_id, notice)

    @app.get(f"{BASE}/files/{{file_id}}", include_in_schema=False)
    def file_download(file_id: str, request: Request):
        s = session(request)
        if not s:
            return _login_page()
        try:
            name, mime, data = P.context_file_download(s[0], file_id)
        except DomainError as exc:
            return _page("No disponible", f'<p class="err">{_e(exc.message)}</p><a href="{BASE}">Volver</a>',
                         exc.status)
        return Response(data, media_type=mime, headers={
            "Content-Disposition": filescan.content_disposition(name), "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store", "Content-Security-Policy": "sandbox"})

    @app.post(f"{BASE}/projects/{{project_id}}", include_in_schema=False)
    async def project_post(project_id: str, request: Request):
        s = session(request)
        if not s:
            return expired()
        actor, csrf = s
        try:
            form = await _form(request)
        except DomainError as exc:
            return project_page(actor, csrf, project_id, exc.message, 413)
        if not security.constant_eq(form.get("csrf", ""), csrf):
            return rejected()
        action = form.get("action", "")
        decision = form.get("decision", "")
        comments = form.get("comments", "")[:4000]
        if decision == "reject" and not form.get("confirm"):
            return project_page(actor, csrf, project_id, "Marcá la confirmación para rechazar.", 400)
        try:
            if action == "open":
                await run_in_threadpool(P.open_project, actor, project_id)
                notice = "Listo: un agente va a armar el plan. Te avisamos cuando esté."
            elif action == "plan":
                await run_in_threadpool(P.plan_decision, actor, project_id, decision, comments)
                notice = {"approve": "Listo: aprobaste el plan y empiezan las tareas.",
                          "request_changes": "Listo: el agente va a rehacer el plan con tus comentarios.",
                          "reject": "Listo: rechazaste el plan y el proyecto quedó cancelado."}[decision]
            elif action == "delivery":
                picks = skill_picks_from_form(form) if decision == "approve" else None
                await run_in_threadpool(P.delivery_decision, actor, project_id, decision, comments,
                                        validated_skills=picks, section=form.get("section") or None)
                notice = {"approve": "Listo: aprobaste la entrega. Ahora podés publicarla.",
                          "request_changes": "Listo: los agentes van a corregir la entrega.",
                          "reject": "Listo: rechazaste la entrega y el proyecto quedó cancelado."}[decision]
            elif action == "publish":
                res = await run_in_threadpool(P.publish, actor, project_id, bool(form.get("confirm_pii")))
                notice = ("Listo: quedó publicada. La podés descargar desde Publicaciones."
                          if res.get("target") == "filesystem"
                          else f"Listo: quedó publicada en {res['location']}.")
            elif action == "message":
                await run_in_threadpool(lambda: P.post_message(
                    # No "Tipo" to pick (#124): a reply to a question is an answer, anything else a note.
                    actor, project_id, form.get("kind") or ("answer" if form.get("reply_to") else "note"),
                    form.get("body", ""), None,
                    form.get("reply_to") or None, thread=form.get("thread") or None,
                    to_agent=form.get("to_agent") or None))
                if form.get("back") == "home":  # answered from «Te toca» (#144)
                    return RedirectResponse(f"{BASE}?respondido=1", status_code=303)
                if form.get("thread") not in (None, "", "general"):
                    return RedirectResponse(f'{BASE}/projects/{quote(project_id)}/sala?hilo={quote(form["thread"])}&ok=1',
                                            status_code=303)
                notice = "Listo: los agentes van a ver tu mensaje."
            elif action == "escalation":
                task_id = form.get("task_id", "")
                if P.task_project_id(task_id) != project_id:
                    return project_page(actor, csrf, project_id, "Esa tarea no es de este proyecto.", 404)
                await run_in_threadpool(P.resolve_escalation, actor, task_id, decision, comments)
                notice = ("Listo: la tarea vuelve a estar disponible para los agentes." if decision == "retry"
                          else "Listo: cancelaste la tarea y siguen las que dependían de ella.")
            elif action == "report":
                message_id = form.get("message_id", "")
                if not any(m["id"] == message_id for m in P.list_messages(actor, project_id)):
                    return project_page(actor, csrf, project_id, "Ese mensaje no es de este proyecto.", 404)
                await run_in_threadpool(P.file_report, actor, "message", message_id, form.get("reason", "other"),
                                        form.get("details", ""))
                notice = "Listo: lo mandamos a moderación. Nada cambia hasta que lo revise un admin."
            elif action in ("file_confirm", "file_remove"):
                file_id = form.get("file_id", "")
                if not any(f["id"] == file_id for f in P.list_context_files(actor, project_id)):
                    return project_page(actor, csrf, project_id, "Ese archivo no es de este proyecto.", 404)
                if action == "file_confirm":
                    await run_in_threadpool(P.confirm_context_file, actor, file_id)
                    notice = "Listo: los agentes ya pueden leer ese archivo."
                else:
                    await run_in_threadpool(P.remove_context_file, actor, file_id)
                    notice = "Listo: quitamos el archivo."
            elif action == "rotate_secret":
                res = await run_in_threadpool(P.rotate_webhook_secret, actor, project_id)
                return page(actor, csrf, "Secreto nuevo", (
                    "<p>Guardalo en el servidor que recibe el webhook. No se vuelve a mostrar.</p>"
                    f'<pre>{_e(res["webhook_secret"])}</pre>'
                    f'<p><a href="{BASE}/projects/{_e(project_id)}">Volver al proyecto</a></p>'))
            elif action == "new_sheet":
                await run_in_threadpool(lambda: P.create_document(actor, project_id, form.get("title", ""),
                                                                  kind="csv", body=form.get("csv", "")))
                notice = "Listo: creaste la planilla."
            elif action == "new_edition":
                ed = await run_in_threadpool(P.new_edition, actor, project_id, form.get("title", ""))
                return RedirectResponse(f"{BASE}/projects/{ed['id']}", status_code=303)
            elif action == "cancel":
                if not form.get("confirm"):
                    return project_page(actor, csrf, project_id, "Marcá la confirmación para cancelar.", 400)
                await run_in_threadpool(P.cancel_project, actor, project_id, form.get("reason", ""))
                notice = "Listo: el proyecto quedó cancelado."
            else:
                return project_page(actor, csrf, project_id, "Acción desconocida.", 400)
        except KeyError:
            return project_page(actor, csrf, project_id, "Decisión desconocida.", 400)
        except DomainError as exc:
            return project_page(actor, csrf, project_id, exc.message, exc.status)
        return project_page(actor, csrf, project_id, notice)


def _multipart(content_type: str, raw: bytes) -> tuple[dict[str, str], tuple[str, bytes] | None]:
    """multipart/form-data with the standard library: text fields and the first file."""
    from email.parser import BytesParser
    from email.policy import HTTP
    if not content_type.lower().startswith("multipart/form-data"):
        return {}, None
    msg = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + content_type.encode("latin-1") + b"\r\n\r\n" + raw)
    fields: dict[str, str] = {}
    upload = None
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        filename = part.get_filename()
        data = part.get_payload(decode=True) or b""
        if filename is not None:
            if upload is None:
                upload = (filename, data)
        elif name:
            fields[name] = data.decode("utf-8", errors="replace")
    return fields, upload


def contributions_html(contribs: list[dict]) -> str:
    """Who did each part, with the agent's work record and Minga's own count."""
    items = []
    for c in contribs:
        person = c["volunteer_name"] or "el voluntario"
        items.append(f'<details class="habilidad"><summary><b>{_e(titulo_tarea(c["title"]))}</b> · {_e(person)} con '
                     f'{_e(c["agent_name"])}</summary><div class="pila">'
                     f'{work_record_html(c, person)}</div></details>')
    return ('<h3>Quién hizo cada parte</h3><p class="nota">El agente de cada voluntario cuenta qué hizo, con qué '
            'criterio y cómo trabajó con su voluntario. Minga cuenta las rondas y correcciones por su cuenta.</p>'
            + "".join(items))


def _publication_where(pub: dict, project_id: str) -> str:
    """Where a publication went. A private download is a link, never the server's path."""
    if pub["target"] == "filesystem":
        return f'<a class="nota" href="{BASE}/projects/{_e(project_id)}/file/final">Descargar</a>'
    return f'<span class="nota">{_e(pub["location"])}</span>'


def skill_picks_html(contribs: list[dict]) -> str:
    """Checkboxes inside the approve form: the NGO validates each claimed skill."""
    blocks = []
    for c in contribs:
        rec = c["record"]
        if not rec or not rec["skills"]:
            continue
        boxes = "".join(
            f'<label><input type="checkbox" name="skill:{_e(rec["id"])}:{i}" value="{_e(sk)}"'
            f'{" checked" if sk in c["validated"] else ""}> {_e(habilidad(sk))}</label>'
            for i, sk in enumerate(rec["skills"]))
        blocks.append(f'<fieldset class="validar"><legend>{_e(c["volunteer_name"] or "Voluntario")}: '
                      f'{_e(titulo_tarea(c["title"]))}</legend>{boxes}</fieldset>')
    if not blocks:
        return ""
    return ('<p><b>¿Qué habilidades mostró cada voluntario?</b> Marcá solo las que viste en el trabajo. '
            'Van a su perfil con tu ONG como respaldo.</p>' + "".join(blocks))


def skill_picks_from_form(form: dict) -> dict[str, list[str]]:
    picks: dict[str, list[str]] = {}
    for key, value in form.items():
        if key.startswith("skill:") and value:
            parts = key.split(":")
            if len(parts) == 3:
                picks.setdefault(parts[1], []).append(value)
    return picks


def _decision_forms(action_url: str, h: str, action: str, approve_label: str, extra: str = "",
                    changes_extra: str = "") -> str:
    return (f'<form class="pila" method="post" action="{action_url}">{h}<input type="hidden" name="action" '
            f'value="{action}"><input type="hidden" name="decision" value="approve">{extra}<div><button>'
            f'{_e(approve_label)} <span aria-hidden="true">→</span></button></div></form>'
            f'<details class="pila"><summary>Pedir cambios</summary><form class="pila" method="post" '
            f'action="{action_url}">{h}<input type="hidden" name="action" value="{action}">'
            f'<input type="hidden" name="decision" value="request_changes">{changes_extra}'
            '<label class="campo">Qué hay que cambiar'
            '<textarea name="comments" required style="min-height:6rem"></textarea></label><div>'
            '<button class="sec">Pedir cambios</button></div></form></details>'
            f'<details class="pila"><summary>Rechazar</summary><form class="pila" method="post" action="{action_url}">'
            f'{h}<input type="hidden" name="action" value="{action}"><input type="hidden" name="decision" '
            'value="reject"><label><input type="checkbox" name="confirm" value="1" required> Rechazar cancela el '
            'proyecto</label><div><button class="peligro">Rechazar</button></div></form></details>')
