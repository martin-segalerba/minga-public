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

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from . import filescan, security, templates
from .errors import DomainError
from .platform import Platform
from .web import _e, _form, _page, client_ip, register_second_factor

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
TYPES = {"document": "Documento", "translation": "Traducción", "research": "Investigación",
         "dataset": "Datos", "code": "Código", "campaign": "Campaña", "other": "Otro"}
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


def _select(name: str, options: dict, selected: str = "") -> str:
    return f'<select name="{name}">' + "".join(
        f'<option value="{_e(k)}"{" selected" if k == selected else ""}>{_e(v)}</option>'
        for k, v in options.items()) + "</select>"


def _login_page(error: str = "", status: int = 200):
    err = f'<p class="err">{_e(error)}</p>' if error else ""
    return _page("Minga para ONGs", err + (
        '<p>Entrá con tu usuario de Minga y tu contraseña web. Si todavía no tenés contraseña web, creala una '
        'vez con tu token de la API (<code>POST /me/web-login</code>).</p>'
        f'<form method="post" action="{BASE}/login">'
        '<label>Usuario (tu ID o email)<br><input name="login" autocomplete="username" required></label><br>'
        '<label>Contraseña<br><input name="password" type="password" autocomplete="current-password" required>'
        '</label><br><label>Código de tu app de autenticación o código de recuperación '
        '(solo si activaste el segundo factor)<br><input name="code" autocomplete="one-time-code"></label><br>'
        '<button type="submit">Entrar</button></form>'), status)


def register_ngo_web(app: FastAPI, platform: Platform, *, cookie_secure: bool = True, trust_proxy: bool | str = False):
    P = platform

    def session(request: Request):
        try:
            return P.web_authenticate(request.cookies.get(COOKIE, ""), "ngo_member")
        except DomainError:
            return None

    def hidden(csrf: str) -> str:
        return f'<input type="hidden" name="csrf" value="{_e(csrf)}">'

    def nav(csrf: str) -> str:
        return (f'<p><a href="{BASE}">Proyectos</a> · <a href="{BASE}/new">Nuevo proyecto</a> · '
                f'<a href="{BASE}/2fa">Segundo factor</a> '
                f'<form class="inline" method="post" action="{BASE}/logout">{hidden(csrf)}'
                f'<button>Salir</button></form></p>')

    def expired():
        return _login_page("Tu sesión venció. Entrá de nuevo.", 403)

    def rejected():
        return _page("Pedido rechazado", f'<p class="err">El formulario venció. Volvé a abrir la página.</p>'
                                         f'<a href="{BASE}">Volver</a>', 403)

    @app.get(BASE, include_in_schema=False)
    def home(request: Request):
        s = session(request)
        if not s:
            return _login_page()
        actor, csrf = s
        projects = P.list_projects(actor)
        warn = ("" if P.web_me(actor)["second_factor"] else
                f'<p class="warn">Te recomendamos activar el segundo factor: <a href="{BASE}/2fa">configurarlo</a>.'
                f'</p>')
        if not projects:
            lst = f'<p>Todavía no hay proyectos. <a href="{BASE}/new">Crear el primero</a>.</p>'
        else:
            lst = "<ul>" + "".join(
                f'<li><a href="{BASE}/projects/{_e(p["id"])}">{_e(p["title"])}</a> — '
                f'{_e(STATUS.get(p["status"], p["status"]))}</li>' for p in reversed(projects)) + "</ul>"
        return _page("Proyectos de tu organización", warn + nav(csrf) + lst)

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

    register_second_factor(app, P, BASE, session, COOKIE)

    # ------------------------------------------------------------ new project
    def new_form(actor, csrf, error: str = "", values: dict | None = None, status: int = 200):
        v = values or {}
        err = f'<p class="err">{_e(error)}</p>' if error else ""
        org = P.organization_status(actor.org_id)
        if org != "verified":
            return _page("Nuevo proyecto", nav(csrf) + '<p class="warn">Tu organización todavía no está verificada. '
                         'Vas a poder crear proyectos cuando un administrador la verifique.</p>', 403)
        checked = "" if v and not v.get("open_now") else " checked"
        human = " checked" if v.get("require_human_verified") else ""
        tpl_id = v.get("template", "")
        tpl = templates.TEMPLATES.get(tpl_id)
        if tpl:
            picker = (f'<p>Plantilla: <strong>{_e(tpl["name"])}</strong>. Completá las preguntas del cuadro. '
                      f'<a href="{BASE}/new">Empezar sin plantilla</a></p>'
                      f'<input type="hidden" name="template" value="{_e(tpl_id)}">')
            open_label = "Abrir ahora con el plan de la plantilla"
        else:
            links = " · ".join(f'<a href="{BASE}/new?template={_e(k)}">{_e(t["name"])}</a>'
                               for k, t in templates.TEMPLATES.items())
            picker = f'<p>Empezar desde una plantilla: {links}</p>'
            open_label = "Pedir el plan a los agentes ahora"
        body = (err + nav(csrf) + f'<form method="post" action="{BASE}/new">{hidden(csrf)}' + picker +
                f'<label>Título<br><input name="title" required maxlength="200" value="{_e(v.get("title"))}"></label><br>'
                '<label>Qué necesitan (contalo como se lo contarías a un voluntario)<br>'
                f'<textarea name="brief" required>{_e(v.get("brief"))}</textarea></label><br>'
                + ("" if tpl else f'<label>Tipo de trabajo<br>'
                   f'{_select("deliverable_type", TYPES, v.get("deliverable_type", "document"))}</label><br>') +
                f'<label>Causa (opcional, por ejemplo education)<br><input name="cause" value="{_e(v.get("cause"))}">'
                '</label><br>'
                f'<label>En qué formato lo quieren recibir<br>'
                f'{_select("deliverable_format", FORMAT_LABEL, v.get("deliverable_format", "markdown"))}</label><br>'
                f'<label>Cómo lo reciben<br>{_select("target", TARGETS, v.get("target", "filesystem"))}</label><br>'
                f'<label>URL del webhook (solo si elegiste webhook)<br><input name="webhook_url" '
                f'value="{_e(v.get("webhook_url"))}" placeholder="https://"></label><br>'
                f'<label>ID de la carpeta de Drive (solo si elegiste Drive)<br><input name="folder_id" '
                f'value="{_e(v.get("folder_id"))}"></label><br>'
                f'<label>Qué tan sensible es<br>{_select("sensitivity", SENSITIVITY, v.get("sensitivity", "public"))}'
                '</label><br><small>Un proyecto interno o con datos personales solo se puede descargar en forma '
                'privada.</small><br>'
                f'<label>Tope de gasto en créditos donados (USD)<br><input name="budget_cap_usd" inputmode="decimal" '
                f'value="{_e(v.get("budget_cap_usd", "50"))}"></label><br>'
                f'<label><input type="checkbox" name="require_human_verified" value="1"{human}> Que solo trabajen '
                'voluntarios que revisan lo que produce su agente</label><br>'
                f'<label><input type="checkbox" name="open_now" value="1"{checked}> {open_label}</label><br>'
                '<button type="submit">Crear proyecto</button></form>')
        return _page("Nuevo proyecto", body, status)

    @app.get(f"{BASE}/new", include_in_schema=False)
    def new_project(request: Request, template: str = ""):
        s = session(request)
        if not s:
            return _login_page()
        tpl = templates.TEMPLATES.get(template)
        if not tpl:
            return new_form(*s)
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
        try:
            budget = float(form.get("budget_cap_usd", "50").replace(",", "."))
        except ValueError:
            return new_form(actor, csrf, "El tope de gasto tiene que ser un número.", form, 400)
        tpl_id = form.get("template", "")
        if tpl_id in templates.TEMPLATES:
            if form.get("brief", "").replace("\r\n", "\n").strip() == templates.brief_scaffold(tpl_id).strip():
                return new_form(actor, csrf, "Completá al menos una de las preguntas de la plantilla.", form, 400)
        elif form.get("deliverable_type") not in TYPES:
            return new_form(actor, csrf, "Elegí un tipo de trabajo de la lista.", form, 400)
        if len(form.get("brief", "").strip()) < 20:
            return new_form(actor, csrf, "Contá un poco más qué necesitan (al menos 20 caracteres).", form, 400)
        common = dict(title=form.get("title", "").strip()[:200], brief=form.get("brief", "").strip(),
                      cause=form.get("cause", "").strip() or None, sensitivity=form.get("sensitivity", "public"),
                      publish_target=target, budget_cap_usd=budget,
                      require_human_verified=bool(form.get("require_human_verified")),
                      deliverable_format=form.get("deliverable_format", "markdown"))
        try:
            if tpl_id in templates.TEMPLATES:
                proj = await run_in_threadpool(lambda: P.create_project_from_template(
                    actor, tpl_id, open_now=bool(form.get("open_now")), **common))
            else:
                proj = await run_in_threadpool(lambda: P.create_project(
                    actor, deliverable_type=form["deliverable_type"], **common))
                if form.get("open_now"):
                    await run_in_threadpool(P.open_project, actor, proj["id"])
        except DomainError as exc:
            return new_form(actor, csrf, exc.message, form, exc.status)
        if proj.get("webhook_secret"):
            return _page("Proyecto creado", nav(csrf) + (
                "<p>Guardá este secreto en el servidor que recibe el webhook. Sirve para comprobar que la entrega "
                "viene de Minga (firma HMAC en el encabezado). No se vuelve a mostrar.</p>"
                f'<pre>{_e(proj["webhook_secret"])}</pre>'
                f'<p><a href="{BASE}/projects/{_e(proj["id"])}">Ir al proyecto</a></p>'))
        return RedirectResponse(f"{BASE}/projects/{proj['id']}", status_code=303)

    # --------------------------------------------------------------- project
    def project_page(actor, csrf, project_id: str, notice: str = "", status: int = 200) -> Response:
        try:
            p = P.project_view(P.member_project(actor, project_id)["id"])
            messages = P.list_messages(actor, project_id)
            pubs = P.project_publications(actor, project_id)
            files = P.list_context_files(actor, project_id)
        except DomainError as exc:
            return _page("No encontrado", f'<p class="err">{_e(exc.message)}</p><a href="{BASE}">Volver</a>',
                         exc.status)
        h = hidden(csrf)
        pid = _e(p["id"])
        action_url = f"{BASE}/projects/{pid}"
        msg = f'<p class="warn">{_e(notice)}</p>' if notice else ""
        target = p["publish_target"].get("kind", "filesystem")
        head = (f'<p><b>{_e(STATUS.get(p["status"], p["status"]))}</b></p>'
                f'<p>Formato: {_e(FORMAT_LABEL.get(p["deliverable_format"], p["deliverable_format"]))} · '
                f'Destino: {_e(TARGETS.get(target, target))} · '
                f'Gastado: USD {p["spent_usd"]:.2f} de {p["budget_cap_usd"]:.2f}</p>'
                f'<details><summary>Lo que pidieron</summary><pre>{_e(p["brief"])}</pre></details>')
        parts = [msg, nav(csrf), head]
        st = p["status"]
        if st == "draft":
            parts.append(f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                         'value="open"><button>Pedir el plan a los agentes</button></form>')
        if st == "plan_review" and p.get("plan"):
            items = "".join(
                f'<li><b>{_e(t["title"])}</b> (estimado USD {float(t.get("estimate_usd", 0)):.2f})'
                f'<pre>{_e(t["instructions"])}</pre></li>' for t in p["plan"].get("tasks", []))
            parts.append('<h2>Plan propuesto</h2><p>Lo escribió un agente. Revisalo antes de aprobar.</p>'
                         f'<ol>{items}</ol>' + _decision_forms(action_url, h, "plan",
                                                                "Aprobar el plan y empezar"))
        if st in ("awaiting_approval", "approved", "published"):
            parts.append(delivery_section(actor, p, action_url, h))
        tasks = p["tasks"]
        if tasks:
            parts.append("<h2>Tareas</h2><ul>" + "".join(task_item(t, action_url, h) for t in tasks) + "</ul>")
        if st not in ("published", "cancelled") or files:
            parts.append(files_section(files, action_url, h, pid, csrf, st not in ("published", "cancelled")))
        parts.append(messages_section(messages, action_url, h))
        if pubs:
            parts.append("<h2>Publicaciones</h2><ul>" + "".join(
                f'<li>{_e(x["created_at"][:16].replace("T", " "))} · {_e(TARGETS.get(x["target"], x["target"]))}'
                f' · {_e(x["location"])}</li>' for x in pubs) + "</ul>")
        if target == "webhook":
            parts.append(f'<h2>Webhook</h2><form method="post" action="{action_url}">{h}'
                         '<input type="hidden" name="action" value="rotate_secret"><button>Generar un secreto '
                         'nuevo</button></form><p><small>El secreto anterior deja de valer.</small></p>')
        if st not in ("published", "cancelled"):
            parts.append(f'<h2>Cancelar</h2><form method="post" action="{action_url}">{h}'
                         '<input type="hidden" name="action" value="cancel"><label><input type="checkbox" '
                         'name="confirm" value="1" required> Entiendo que se cancelan todas las tareas</label><br>'
                         '<input name="reason" placeholder="Motivo (opcional)"><br><button>Cancelar el proyecto'
                         '</button></form>')
        return _page(p["title"], "".join(parts), status)

    def task_item(t: dict, action_url: str, h: str) -> str:
        line = f'<li>{_e(t["title"])} — {_e(TASK_STATUS.get(t["status"], t["status"]))}'
        if t["status"] == "escalated":
            tid = _e(t["id"])
            line += (f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                     f'value="escalation"><input type="hidden" name="task_id" value="{tid}">'
                     '<input type="hidden" name="decision" value="retry"><input name="comments" '
                     'placeholder="Indicaciones para el próximo intento (opcional)"><button>Reintentar</button>'
                     f'</form><form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                     f'value="escalation"><input type="hidden" name="task_id" value="{tid}">'
                     '<input type="hidden" name="decision" value="cancel"><button>Cancelar esta tarea</button>'
                     '</form>')
        return line + "</li>"

    def delivery_section(actor, p, action_url: str, h: str) -> str:
        d = P.delivery(actor, p["id"])
        if d["content"] is None:
            return ""
        pid = _e(p["id"])
        links = " · ".join(f'<a href="{BASE}/projects/{pid}/file/{f}">{_e(FORMAT_LABEL[f])}</a>'
                           for f in REVIEW_FORMATS)
        out = [f'<h2>Entrega</h2><p>Bajala para revisarla como prefieras: {links}. '
               f'<a href="{BASE}/projects/{pid}/file/final">Así la van a recibir</a>.</p>']
        if d["format_error"]:
            out.append(f'<p class="warn">No se puede entregar como '
                       f'{_e(FORMAT_LABEL.get(d["format"], d["format"]))}: {_e(d["format_error"])}. '
                       'Pedí cambios para que los agentes la corrijan.</p>')
        if d["pii_warnings"]:
            out.append(f'<p class="warn">Puede tener datos personales: {_e(", ".join(PII_LABEL.get(k, k) for k in d["pii_warnings"]))}. '
                       'Revisalo antes de publicar.</p>')
        out.append(f'<details><summary>Ver el texto (lo escribieron los agentes)</summary><pre>{_e(d["content"])}'
                   '</pre></details>')
        if p["status"] == "awaiting_approval":
            out.append(_decision_forms(action_url, h, "delivery", "Aprobar la entrega"))
        elif p["status"] == "approved":
            pii = ('<label><input type="checkbox" name="confirm_pii" value="1"> Revisé los datos personales y se '
                   'pueden publicar</label><br>') if d["pii_warnings"] else ""
            out.append(f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                       f'value="publish">{pii}<button>Publicar</button></form>')
        return "".join(out)

    def files_section(files: list[dict], action_url: str, h: str, pid: str, csrf: str, can_add: bool) -> str:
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
            note = f' <small>({_e(", ".join(dict.fromkeys(notes)))})</small>' if notes else ""
            fid = _e(f["id"])
            confirm = (f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                       f'value="file_confirm"><input type="hidden" name="file_id" value="{fid}">'
                       '<button>Revisé los datos personales: que lo lean los agentes</button></form>'
                       if f["status"] == "needs_confirmation" else "")
            download = (f' · <a href="{BASE}/files/{fid}">Descargar</a>' if f["status"] != "blocked" else "")
            remove = (f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                      f'value="file_remove"><input type="hidden" name="file_id" value="{fid}">'
                      '<button>Quitar</button></form>')
            rows.append(f'<li><b>{_e(f["filename"])}</b> · {_e(FILE_STATUS.get(f["status"], f["status"]))}'
                        f'{note}{download}{confirm}{remove}</li>')
        form = ""
        if can_add:
            form = (f'<form method="post" action="{BASE}/projects/{pid}/files" enctype="multipart/form-data">'
                    f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
                    '<input type="file" name="file" required accept=".pdf,.docx,.xlsx,.csv,.txt,.md,.json"> '
                    '<button>Subir</button></form><p><small>PDF, Word, Excel, CSV, TXT, MD o JSON, hasta 10 MB. '
                    'Lo revisamos antes de que lo vean los agentes, y ellos solo reciben el texto.</small></p>')
        return ('<h2 id="archivos">Archivos de contexto</h2>'
                + ("<ul>" + "".join(rows) + "</ul>" if rows else "<p>No hay archivos.</p>") + form)

    def messages_section(messages: list[dict], action_url: str, h: str) -> str:
        rows = []
        questions = {}
        for m in messages:
            who = {"agent": "Agente", "system": "Minga"}.get(m["author_kind"], "ONG")
            if m["author_kind"] == "agent" and m["kind"] in ("question", "blocker"):
                questions[m["id"]] = m["body"][:60]
            report = ""
            if m["author_kind"] == "agent" and not m.get("hidden_at"):
                report = (f'<details><summary>Denunciar este mensaje</summary><form method="post" '
                          f'action="{action_url}">{h}<input type="hidden" name="action" value="report">'
                          f'<input type="hidden" name="message_id" value="{_e(m["id"])}">'
                          + _select("reason", REPORT_REASONS) +
                          '<input name="details" maxlength="2000" placeholder="Qué pasó (opcional)">'
                          '<button>Enviar a moderación</button></form></details>')
            rows.append(f'<li><b>{who}</b> · {_e(m["kind"])} · {_e(m["created_at"][:16].replace("T", " "))}'
                        f'<pre>{_e(m["body"])}</pre>{report}</li>')
        reply_to = ""
        if questions:
            reply_to = ('<label>En respuesta a<br><select name="reply_to"><option value="">(ninguna)</option>'
                        + "".join(f'<option value="{_e(k)}">{_e(v)}</option>' for k, v in questions.items())
                        + "</select></label><br>")
        return ('<h2 id="mensajes">Mensajes</h2>' + ("<ul>" + "".join(rows) + "</ul>" if rows else
                                                     "<p>Todavía no hay mensajes.</p>")
                + f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                  f'value="message">{reply_to}<label>Tipo<br>'
                + _select("kind", {"answer": "Respuesta", "note": "Nota", "decision": "Decisión"})
                + '</label><br><textarea name="body" required style="min-height:6rem"></textarea><br>'
                  '<button>Enviar a los agentes</button></form>'
                  '<p><small>No escribas contraseñas ni datos personales que no hagan falta.</small></p>')

    @app.get(f"{BASE}/projects/{{project_id}}", include_in_schema=False)
    def project(project_id: str, request: Request):
        s = session(request)
        if not s:
            return _login_page()
        return project_page(*s, project_id)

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
                await run_in_threadpool(P.delivery_decision, actor, project_id, decision, comments)
                notice = {"approve": "Listo: aprobaste la entrega. Ahora podés publicarla.",
                          "request_changes": "Listo: los agentes van a corregir la entrega.",
                          "reject": "Listo: rechazaste la entrega y el proyecto quedó cancelado."}[decision]
            elif action == "publish":
                res = await run_in_threadpool(P.publish, actor, project_id, bool(form.get("confirm_pii")))
                notice = f"Listo: quedó publicada en {res['location']}."
            elif action == "message":
                await run_in_threadpool(P.post_message, actor, project_id, form.get("kind", "answer"),
                                        form.get("body", ""), None, form.get("reply_to") or None)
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
                return _page("Secreto nuevo", nav(csrf) + (
                    "<p>Guardalo en el servidor que recibe el webhook. No se vuelve a mostrar.</p>"
                    f'<pre>{_e(res["webhook_secret"])}</pre>'
                    f'<p><a href="{BASE}/projects/{_e(project_id)}">Volver al proyecto</a></p>'))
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


def _decision_forms(action_url: str, h: str, action: str, approve_label: str) -> str:
    return (f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" value="{action}">'
            f'<input type="hidden" name="decision" value="approve"><button>{_e(approve_label)}</button></form>'
            f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" value="{action}">'
            '<input type="hidden" name="decision" value="request_changes"><textarea name="comments" required '
            'style="min-height:6rem" placeholder="Qué hay que cambiar"></textarea><br><button>Pedir cambios'
            '</button></form>'
            f'<form method="post" action="{action_url}">{h}<input type="hidden" name="action" value="{action}">'
            '<input type="hidden" name="decision" value="reject"><label><input type="checkbox" name="confirm" '
            'value="1" required> Rechazar cancela el proyecto</label><br><button>Rechazar</button></form>')
