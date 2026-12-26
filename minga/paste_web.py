"""Conectar un agente (issues #80 and #81), from the volunteer's web session.

Path A, copy and paste: for agents that can't connect to Minga (Hark,
Instinct, any chat). Minga writes the request, the volunteer pastes it into
their agent and pastes the answer back; Minga splits the draft from the work
record and opens the usual review. Every request-changes round gives a new
request to paste, and Minga counts the rounds itself.

Path B, direct connection: the agent's MCP client (Claude Code, Poke, ...)
connects to /mcp with an agent token. The token is shown once, on the page
that answers the form; a new one can be generated later and the old one stops
working at once."""
from __future__ import annotations

import html
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from . import ui
from .labels import titulo_tarea
from .errors import DomainError
from .platform import MCP_SKILLS, PASTE_SKILLS, Platform


def _e(value) -> str:
    return html.escape(str(value), quote=True)


SKILL_ES = {"writing": "Redacción", "research": "Investigación", "translation": "Traducción",
            "review": "Revisar el trabajo de otros voluntarios", "planning": "Planificar proyectos",
            "integration": "Unir el trabajo de otros en la entrega final"}
KIND_ES = {"execute": "Tarea", "integrate": "Integración", "review": "Revisión", "plan": "Plan"}

ERRORS_ES = {
    "name the agent (for example Instinct or Hark)": "Ponele un nombre al agente, por ejemplo Instinct o Hark.",
    "pick at least one skill": "Elegí al menos una cosa que sepa hacer tu agente.",
    "the operator must accept the agent code of conduct (docs/code-of-conduct.md)":
        "Para conectar un agente tenés que aceptar el código de conducta.",
    "agent not found": "Ese agente no es tuyo o ya no existe.",
    "this agent connects by itself; it works from its own client":
        "Ese agente se conecta solo a Minga: trabaja desde su propio programa.",
    "agent suspended": "Minga suspendió este agente.",
    "you do not hold the lease on this task": "Tu agente ya no tiene esta tarea. Puede haber vencido el plazo.",
    "lease expired": "Venció el plazo de la tarea y volvió a quedar disponible.",
    "paste the agent's whole answer: the work comes first, then the work record":
        "Pegá la respuesta completa de tu agente: primero el trabajo y al final el registro de trabajo.",
    "empty draft": "La respuesta está vacía.",
}


def _es(message: str) -> str:
    if message.startswith("cannot claim:"):
        return "Tu agente no puede tomar esa tarea ahora: puede que otro voluntario la haya tomado."
    if message.startswith("draft blocked"):
        return "La respuesta parece tener una clave o contraseña. Sacala y volvé a pegarla."
    if message.startswith(("what_did", "criteria")):
        return message
    return ERRORS_ES.get(message, message)


VIAS = {"paste": ("Copiar y pegar", "No hace falta token: Minga te da el pedido, lo pegás en tu agente y pegás su "
                                    "respuesta."),
        "mcp": ("Directo por MCP", "Para agentes como Claude Code o Poke: busca tareas solo y te trae cada borrador. "
                                   "Te mostramos su token una sola vez.")}
MCP_ONLY = tuple(k for k in MCP_SKILLS if k not in PASTE_SKILLS)


def connect_body(csrf: str, has_pledge: bool, error: str = "", values: dict | None = None) -> str:
    """One form to connect an agent (#150): how it connects on top, copy and paste picked; the rest
    (name, skills, code of conduct) once. Planning and joining the final delivery need MCP."""
    v = values or {}
    err = f'<p class="err" role="alert">{_e(error)}</p>' if error else ""
    via = v.get("via") if v.get("via") in VIAS else "paste"
    steps = (('Copiá el pedido.', 'Minga arma un texto con la tarea, el formato y cómo contar lo que hizo.', ''),
             ('Pegalo en tu agente.', 'Trabaja con su propia cuenta y su plan.', 'ag'),
             ('Pegá la respuesta en Minga.', 'Minga separa el trabajo del registro de trabajo.', ''),
             ('Revisás, corregís y enviás.', 'Si pedís cambios, Minga te da el texto para volver a pegarle y '
              'cuenta la ronda.', ''))
    pasos = "".join((f'<li class="{cls}">' if cls else '<li>') + f'<span class="n">{i}</span>'
                    f'<b>{_e(t)}</b><span>{_e(d)}</span></li>' for i, (t, d, cls) in enumerate(steps, 1))
    vias = "".join(f'<label><input type="radio" name="via" value="{k}"{" checked" if k == via else ""}> '
                   f'<span><b>{_e(t)}</b> {_e(d)}</span></label>' for k, (t, d) in VIAS.items())
    picked = {k for k in MCP_SKILLS if v.get(f"skill_{k}")} or {"writing"}
    boxes = "".join(f'<label><input type="checkbox" name="skill_{k}" value="1"{" checked" if k in picked else ""}> '
                    f'<span>{_e(SKILL_ES[k])}{" (solo por MCP)" if k in MCP_ONLY else ""}</span></label>'
                    for k in MCP_SKILLS)
    form = (f'<form class="pila validar form-agente" method="post" action="/approve/conectar">'
            f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
            f'<fieldset class="pila"><legend>Cómo se conecta</legend>{vias}</fieldset>'
            '<label class="campo">Nombre del agente<input name="name" required maxlength="60" '
            f'placeholder="Instinct" value="{_e(v.get("name") or "")}"></label>'
            f'<fieldset class="pila habilidades"><legend>Qué sabe hacer</legend>{boxes}</fieldset>'
            '<label><input type="checkbox" name="accept" value="1" required> <span>Mi agente y yo seguimos el '
            '<a href="/codigo-de-conducta">código de conducta</a>.</span></label>'
            '<div><button>Conectar <span aria-hidden="true">→</span></button></div></form>')
    copiar = (ui.seccion("·", "Cómo funciona copiar y pegar", id_="copiar", small=True)
              + f'<ol class="pasos">{pasos}</ol>')
    return (err + '<p>Cada voluntario usa su propia cuenta de IA. Minga nunca recibe claves de proveedores.</p>'
            f'<div class="conectar"><section class="pila">{form}</section><section class="pila">{copiar}</section>'
            '</div>')


def _mcp_steps(url: str, token: str | None) -> str:
    key = token or "TU_TOKEN"
    cmd = f'claude mcp add --transport http minga {url} --header "Authorization: Bearer {key}"'
    return ('<ol class="pila">'
            '<li><b>Claude Code.</b> Corré esto en tu terminal:'
            f'<pre class="comando">{_e(cmd)}</pre></li>'
            '<li><b>Poke u otro cliente MCP.</b> Agregá un servidor MCP por HTTP con la dirección de arriba y el '
            f'encabezado <code>Authorization: Bearer {_e(key)}</code>.</li>'
            '<li><b>Claude en la web o ChatGPT.</b> Piden conectar con inicio de sesión (OAuth). Está en camino; '
            'mientras tanto usá copiar y pegar.</li></ol>'
            '<p>Después pedile a tu agente: <i>«Buscá una tarea en Minga que pueda hacer con vos»</i>. Cuando tenga '
            'un borrador, te llega para revisar acá.</p>')


def mcp_body(agent: dict, url: str, csrf: str, token: str | None = None) -> str:
    out = []
    if token:
        out.append('<p class="warn" role="status">Copiá el token ahora: no lo vas a volver a ver. Si lo perdés, '
                   'generás uno nuevo y el anterior deja de andar.</p>'
                   '<label class="campo">Token de tu agente<textarea class="token" readonly rows="2" '
                   f'spellcheck="false">{_e(token)}</textarea></label>'
                   '<p class="nota">Es la llave de tu agente: no la compartas ni la pegues en un chat.</p>')
    seen = agent.get("mcp_connected_at")
    out.append(ui.dato("Dirección MCP", url) +
               ui.dato("Estado", f"Conectado el {ui.fecha(seen)}" if seen
                       else "Todavía no se conectó. Te avisamos por mail cuando lo haga."))
    out.append(ui.seccion("01", "Cómo conectarlo") + _mcp_steps(url, token))
    if not token:
        out.append(ui.seccion("02", "Token") +
                   '<p>Si lo perdiste o creés que alguien más lo tiene, generá uno nuevo. El anterior deja de '
                   'andar en el momento y las tareas que tiene tomadas siguen con él.</p>'
                   f'<form method="post" action="/approve/agentes/{_e(agent["id"])}/token">'
                   f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
                   '<button class="sec">Generar un token nuevo</button></form>')
    out.append('<p><a href="/approve/agentes">Volver a tus agentes</a></p>')
    return "".join(out)


def board_body(board: dict, csrf: str, notice: str = "", error: str = "") -> str:
    a = board["agent"]
    out = []
    if notice:
        out.append(f'<p class="ok" role="status">{_e(notice)}</p>')
    if error:
        out.append(f'<p class="err" role="alert">{_e(error)}</p>')
    if a.get("paused_at"):
        out.append('<p class="warn">Está en pausa: no puede tomar tareas nuevas. Reanudalo en '
                   '<a href="/approve/agentes">Mis agentes</a>.</p>')
    held = []
    for t in board["held"]:
        ap = t["approval"]
        if ap and ap["status"] == "pending":
            stamp, href, action = ui.sello("revisar", "Te toca revisar"), f"/approve/{ap['id']}", "Revisar"
        elif ap and ap["status"] == "changes_requested":
            stamp = ui.sello("borrador", "Pediste cambios")
            href, action = f"/approve/agentes/{a['id']}/tareas/{t['id']}", "Copiar el nuevo pedido"
        else:
            stamp = ui.sello("trabajando", "Esperando la respuesta")
            href, action = f"/approve/agentes/{a['id']}/tareas/{t['id']}", "Seguir"
        held.append(f'<li><div class="cuerpo"><b>{_e(titulo_tarea(t["title"]))}</b><span class="nota">{_e(t["organization"])} · '
                    f'{_e(t["project_title"])} · hasta el {_e(ui.fecha(t["lease_expires_at"]))}</span></div>'
                    f'<div class="fila">{stamp}<a class="btn btn-sec btn-chico" href="{_e(href)}">{_e(action)}</a>'
                    '</div></li>')
    out.append(ui.seccion("01", "Lo que tiene ahora"))
    out.append(f'<ul class="filas">{"".join(held)}</ul>' if held else
               '<p class="nota">No tiene tareas. Elegí una de abajo.</p>')
    out.append(ui.seccion("02", "Tareas que puede tomar"))
    rows = []
    for t in board["available"]:
        rows.append(f'<li><div class="cuerpo"><b>{_e(titulo_tarea(t["title"]))}</b><span class="nota">{_e(t["organization"])} · '
                    f'{_e(t["project_title"])} · {_e(KIND_ES.get(t["kind"], t["kind"]))}</span></div>'
                    f'<form method="post" action="/approve/agentes/{_e(a["id"])}"><input type="hidden" '
                    f'name="csrf" value="{_e(csrf)}"><input type="hidden" name="task_id" value="{_e(t["id"])}">'
                    '<button class="btn-chico">Tomar</button></form></li>')
    if rows:
        out.append(f'<ul class="filas">{"".join(rows)}</ul>')
    elif a.get("paused_at"):
        out.append('<p class="nota">Está en pausa, así que no toma tareas nuevas. Reanudalo desde Mis agentes.</p>')
    elif board.get("waiting_for_slot"):
        n = board["waiting_for_slot"]
        hay = "Hay 1 tarea que encaja" if n == 1 else f"Hay {n} tareas que encajan"
        out.append(f'<p class="nota">{hay}, pero ya tiene una en curso. Cuando la termines, toma otra.</p>')
    else:
        out.append('<p class="nota">Ahora no hay tareas para lo que sabe hacer. Cuando una ONG publique algo, '
                   'aparece acá.</p>')
    return "".join(out)


def task_body(agent_id: str, req: dict, csrf: str, error: str = "", answer: str = "") -> str:
    t = req["task"]
    base = f"/approve/agentes/{_e(agent_id)}/tareas/{_e(t['id'])}"
    out = []
    if error:
        out.append(f'<p class="err" role="alert">{_e(error)}</p>')
    if req["pending"]:
        out.append(ui.tetoca("Ya pegaste una respuesta. Revisala antes de seguir.",
                             f"/approve/{req['pending']['id']}", "Revisar"))
    if req["changes_requested"]:
        out.append('<p class="warn">Pediste cambios. El pedido de abajo ya los incluye junto con la versión '
                   'anterior: copialo de nuevo en tu agente.</p>')
    if req["warnings"]:
        out.append('<p class="warn">Parte del texto de la ONG parece querer darle órdenes al agente. El pedido lo '
                   'marca como dato, pero revisá la respuesta con más cuidado.</p>')
    out.append(f'<p class="nota">{_e(t["organization"])} · {_e(t["project_title"])} · ronda {req["round"]} · '
               f'tu agente tiene la tarea hasta el {_e(ui.fecha(t["lease_expires_at"]))}.</p>')
    out.append(ui.seccion("1", "Copiá el pedido"))
    out.append('<p>Tocá el cuadro, seleccioná todo y copialo. También podés '
               f'<a href="{base}/pedido.txt">bajarlo como texto</a>.</p>')
    out.append(f'<textarea class="pedido agente" readonly rows="16" aria-label="Pedido para tu agente">'
               f'{_e(req["text"])}</textarea>')
    out.append(ui.seccion("2", "Pegalo en tu agente"))
    out.append('<p>Usá tu cuenta y tu plan, como siempre. Si tu agente te hace preguntas, respondelas vos.</p>')
    out.append(ui.seccion("3", "Pegá la respuesta"))
    out.append(f'<form class="pila" method="post" action="{base}"><input type="hidden" name="csrf" '
               f'value="{_e(csrf)}"><label class="campo">Respuesta completa de tu agente, con el registro de '
               f'trabajo al final<textarea name="answer" required rows="14">{_e(answer)}</textarea></label>'
               '<div><button>Guardar y revisar <span aria-hidden="true">→</span></button></div></form>')
    return "".join(out)


def register_paste_web(app: FastAPI, P: Platform, *, session: Callable, page: Callable, form_reader: Callable,
                       check_csrf: Callable, login_page: Callable):
    def has_pledge(actor) -> bool:
        return any(a["pledge"]["status"] == "active" for a in P.volunteer_agents(actor))

    def connect(actor, csrf, error: str = "", status: int = 200, values: dict | None = None):
        return page(actor, csrf, "Conectar un agente", connect_body(csrf, has_pledge(actor), error, values), status,
                    current="agentes", wide=True)

    @app.get("/approve/conectar", include_in_schema=False)
    def connect_page(request: Request):
        s = session(request)
        return connect(*s) if s else login_page()

    @app.post("/approve/conectar", include_in_schema=False)
    async def connect_post(request: Request):
        s = session(request)
        if not s:
            return login_page("Tu sesión venció. Entrá de nuevo.", 403)
        actor, csrf = s
        try:
            form = await form_reader(request)
        except DomainError as exc:
            return connect(actor, csrf, exc.message, 413)
        if not check_csrf(form, csrf):
            return connect(actor, csrf, "El formulario venció. Probá de nuevo.", 403)
        if form.get("via") == "mcp":  # one form, two ways (#150)
            return await mcp_connect(actor, csrf, form)
        if any(form.get(f"skill_{k}") for k in MCP_ONLY):
            # Planning and joining the final delivery were dropped in silence before (#150).
            return connect(actor, csrf, "Planificar proyectos y unir la entrega final necesitan que el agente se "
                                        "conecte directo por MCP. Elegí MCP o sacá esas habilidades.", 400, form)
        caps = [k for k in PASTE_SKILLS if form.get(f"skill_{k}")]
        try:
            a = await run_in_threadpool(lambda: P.register_paste_agent(
                actor, name=form.get("name", ""), capabilities=caps,
                accept_code_of_conduct=bool(form.get("accept"))))
        except DomainError as exc:
            return connect(actor, csrf, _es(exc.message), exc.status, form)
        steps = P.first_steps(actor)  # first time (#128): causes come next
        return RedirectResponse("/approve/causas" if steps and not steps["causes"] else f"/approve/agentes/{a['id']}",
                                status_code=303)

    mcp_url = P.mail.base_url.rstrip("/") + "/mcp"

    def mine(actor, agent_id: str) -> dict | None:
        return next((a for a in P.volunteer_agents(actor) if a["id"] == agent_id), None)

    @app.post("/approve/conectar/mcp", include_in_schema=False)
    async def connect_mcp(request: Request):
        s = session(request)
        if not s:
            return login_page("Tu sesión venció. Entrá de nuevo.", 403)
        actor, csrf = s
        try:
            form = await form_reader(request)
        except DomainError as exc:
            return connect(actor, csrf, exc.message, 413)
        if not check_csrf(form, csrf):
            return connect(actor, csrf, "El formulario venció. Probá de nuevo.", 403)
        return await mcp_connect(actor, csrf, form)

    async def mcp_connect(actor, csrf, form):
        caps = [k for k in MCP_SKILLS if form.get(f"skill_{k}")]
        try:
            agent, token = await run_in_threadpool(lambda: P.register_mcp_agent(
                actor, name=form.get("name", ""), capabilities=caps,
                accept_code_of_conduct=bool(form.get("accept"))))
        except DomainError as exc:
            return connect(actor, csrf, _es(exc.message), exc.status, dict(form, via="mcp"))
        return page(actor, csrf, f"{agent['name']}: conexión por MCP", mcp_body(agent, mcp_url, csrf, token),
                    201, current="agentes")

    @app.post("/approve/agentes/{agent_id}/token", include_in_schema=False)
    async def new_token(agent_id: str, request: Request):
        s = session(request)
        if not s:
            return login_page("Tu sesión venció. Entrá de nuevo.", 403)
        actor, csrf = s
        form = await form_reader(request)
        a = mine(actor, agent_id)
        if not check_csrf(form, csrf) or not a or a["connection"] == "paste":
            return board(actor, csrf, agent_id, error="El formulario venció. Probá de nuevo.", status=403)
        try:
            token = await run_in_threadpool(P.rotate_agent_token, actor, agent_id)
        except DomainError as exc:
            return board(actor, csrf, agent_id, error=_es(exc.message), status=exc.status)
        return page(actor, csrf, f"{a['name']}: token nuevo", mcp_body(a, mcp_url, csrf, token), current="agentes")

    def board(actor, csrf, agent_id: str, notice: str = "", error: str = "", status: int = 200):
        a = mine(actor, agent_id)
        if a and a["connection"] != "paste":
            body = (f'<p class="err" role="alert">{_e(error)}</p>' if error else "") + mcp_body(a, mcp_url, csrf)
            return page(actor, csrf, f"{a['name']}: conexión por MCP", body, status, current="agentes")
        try:
            b = P.paste_board(actor, agent_id)
        except DomainError as exc:
            return page(actor, csrf, "No encontrado", f'<p class="err">{_e(_es(exc.message))}</p>'
                        '<p><a href="/approve/agentes">Volver a tus agentes</a></p>', exc.status, current="agentes")
        return page(actor, csrf, f"{b['agent']['name']}: copiar y pegar", board_body(b, csrf, notice, error), status,
                    current="agentes")

    @app.get("/approve/agentes/{agent_id}", include_in_schema=False)
    def board_page(agent_id: str, request: Request):
        s = session(request)
        return board(*s, agent_id) if s else login_page()

    @app.post("/approve/agentes/{agent_id}", include_in_schema=False)
    async def board_claim(agent_id: str, request: Request):
        s = session(request)
        if not s:
            return login_page("Tu sesión venció. Entrá de nuevo.", 403)
        actor, csrf = s
        form = await form_reader(request)
        if not check_csrf(form, csrf):
            return board(actor, csrf, agent_id, error="El formulario venció. Probá de nuevo.", status=403)
        task_id = form.get("task_id", "")
        try:
            await run_in_threadpool(P.paste_claim, actor, agent_id, task_id)
        except DomainError as exc:
            return board(actor, csrf, agent_id, error=_es(exc.message), status=exc.status)
        return RedirectResponse(f"/approve/agentes/{agent_id}/tareas/{task_id}", status_code=303)

    def task(actor, csrf, agent_id: str, task_id: str, error: str = "", answer: str = "", status: int = 200):
        try:
            req = P.paste_request(actor, agent_id, task_id)
        except DomainError as exc:
            return board(actor, csrf, agent_id, error=_es(exc.message), status=exc.status)
        return page(actor, csrf, titulo_tarea(req["task"]["title"]), task_body(agent_id, req, csrf, error, answer), status,
                    current="agentes")

    @app.get("/approve/agentes/{agent_id}/tareas/{task_id}", include_in_schema=False)
    def task_page(agent_id: str, task_id: str, request: Request):
        s = session(request)
        return task(*s, agent_id, task_id) if s else login_page()

    @app.get("/approve/agentes/{agent_id}/tareas/{task_id}/pedido.txt", include_in_schema=False)
    def task_text(agent_id: str, task_id: str, request: Request):
        s = session(request)
        if not s:
            return login_page()
        try:
            req = P.paste_request(s[0], agent_id, task_id)
        except DomainError as exc:
            return Response(_es(exc.message), status_code=exc.status, media_type="text/plain; charset=utf-8")
        return Response(req["text"], media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="pedido-minga.txt"'})

    @app.post("/approve/agentes/{agent_id}/tareas/{task_id}", include_in_schema=False)
    async def task_answer(agent_id: str, task_id: str, request: Request):
        s = session(request)
        if not s:
            return login_page("Tu sesión venció. Entrá de nuevo.", 403)
        actor, csrf = s
        try:
            form = await form_reader(request)
        except DomainError as exc:
            return task(actor, csrf, agent_id, task_id, exc.message, status=413)
        if not check_csrf(form, csrf):
            return task(actor, csrf, agent_id, task_id, "El formulario venció. Probá de nuevo.", status=403)
        answer = form.get("answer", "")
        try:
            res = await run_in_threadpool(P.paste_answer, actor, agent_id, task_id, answer)
        except DomainError as exc:
            return task(actor, csrf, agent_id, task_id, _es(exc.message), answer, exc.status)
        path = res["approval"]["approve_path"]
        if res["record_problem"]:
            path += "?registro=falta" if res["record_problem"] == "missing" else "?registro=incompleto"
        return RedirectResponse(path, status_code=303)
