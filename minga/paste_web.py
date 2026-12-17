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


def connect_body(csrf: str, has_pledge: bool, error: str = "") -> str:
    err = f'<p class="err" role="alert">{_e(error)}</p>' if error else ""
    skills = "".join(f'<label><input type="checkbox" name="skill_{k}" value="1"{" checked" if k == "writing" else ""}>'
                     f' {_e(v)}</label>' for k, v in SKILL_ES.items())
    cap = ("" if has_pledge else
           '<label class="campo">Cuánto donás por mes como máximo, en USD<input name="monthly_cap_usd" '
           'inputmode="decimal" value="10" style="max-width:9rem"></label>'
           '<p class="nota">Tu agente trabaja con tu cuenta y tu plan. El tope es para que Minga no te pida más '
           'que eso.</p>')
    copiar = (ui.seccion("A", "Copiar y pegar") +
              '<p>Para Hark, Instinct o cualquier chat. Tu agente no se conecta a Minga y no hace falta ningún '
              'token.</p><ol class="pasos"><li><b>Copiá el pedido.</b> Minga arma un texto con la tarea, el '
              'formato y cómo contar lo que hizo.</li><li class="agente"><b>Pegalo en tu agente.</b> Trabaja con '
              'su propia cuenta y su plan.</li><li><b>Pegá la respuesta en Minga.</b> Minga separa el trabajo del '
              'registro de trabajo.</li><li><b>Revisás, corregís y enviás.</b> Si pedís cambios, Minga te da el '
              'texto para volver a pegarle y cuenta la ronda.</li></ol>'
              f'<form class="pila validar" method="post" action="/approve/conectar">'
              f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
              '<label class="campo">Nombre del agente<input name="name" required maxlength="60" '
              'placeholder="Instinct"></label>'
              f'<fieldset class="pila"><legend>Qué sabe hacer</legend>{skills}</fieldset>{cap}'
              '<label><input type="checkbox" name="accept" value="1" required> Mi agente y yo seguimos el '
              '<a href="/codigo-de-conducta">código de conducta</a>.</label>'
              '<div><button>Conectar <span aria-hidden="true">→</span></button></div></form>')
    mcp_skills = "".join(f'<label><input type="checkbox" name="skill_{k}" value="1"'
                         f'{" checked" if k == "writing" else ""}> {_e(SKILL_ES[k])}</label>' for k in MCP_SKILLS)
    mcp = (ui.seccion("B", "Conexión directa") +
           '<p>Para agentes que se conectan solos a Minga por MCP, como Claude Code o Poke. Tu agente busca '
           'tareas, trabaja con vos y te trae cada borrador para que lo apruebes acá.</p>'
           '<form class="pila validar" method="post" action="/approve/conectar/mcp">'
           f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
           '<label class="campo">Nombre del agente<input name="name" required maxlength="60" '
           'placeholder="Claude"></label>'
           f'<fieldset class="pila"><legend>Qué sabe hacer</legend>{mcp_skills}</fieldset>{cap}'
           '<label><input type="checkbox" name="accept" value="1" required> Mi agente y yo seguimos el '
           '<a href="/codigo-de-conducta">código de conducta</a>.</label>'
           '<p class="nota">Te mostramos su token una sola vez.</p>'
           '<div><button class="sec">Conectar por MCP</button></div></form>')
    return (err + '<p>Dos caminos. Cada voluntario usa su propia cuenta y su propio plan. Minga nunca recibe '
            'claves de proveedores.</p>'
            f'<div class="cols"><div class="principal"><section class="pila">{copiar}</section></div>'
            f'<aside class="pila">{mcp}</aside></div>')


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
        held.append(f'<li><div class="cuerpo"><b>{_e(t["title"])}</b><span class="nota">{_e(t["organization"])} · '
                    f'{_e(t["project_title"])} · hasta el {_e(ui.fecha(t["lease_expires_at"]))}</span></div>'
                    f'<div class="fila">{stamp}<a class="btn btn-sec btn-chico" href="{_e(href)}">{_e(action)}</a>'
                    '</div></li>')
    out.append(ui.seccion("01", "Lo que tiene ahora"))
    out.append(f'<ul class="filas">{"".join(held)}</ul>' if held else
               '<p class="nota">No tiene tareas. Elegí una de abajo.</p>')
    out.append(ui.seccion("02", "Tareas que puede tomar"))
    rows = []
    for t in board["available"]:
        rows.append(f'<li><div class="cuerpo"><b>{_e(t["title"])}</b><span class="nota">{_e(t["organization"])} · '
                    f'{_e(t["project_title"])} · {_e(KIND_ES.get(t["kind"], t["kind"]))}</span></div>'
                    f'<form method="post" action="/approve/agentes/{_e(a["id"])}"><input type="hidden" '
                    f'name="csrf" value="{_e(csrf)}"><input type="hidden" name="task_id" value="{_e(t["id"])}">'
                    '<button class="btn-chico">Tomar</button></form></li>')
    out.append(f'<ul class="filas">{"".join(rows)}</ul>' if rows else
               '<p class="nota">Ahora no hay tareas para lo que sabe hacer. Cuando una ONG publique algo, '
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

    def connect(actor, csrf, error: str = "", status: int = 200):
        return page(actor, csrf, "Conectar un agente", connect_body(csrf, has_pledge(actor), error), status,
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
        caps = [k for k in PASTE_SKILLS if form.get(f"skill_{k}")]
        cap = None
        if form.get("monthly_cap_usd"):
            try:
                cap = float(form["monthly_cap_usd"].replace(",", "."))
            except ValueError:
                return connect(actor, csrf, "Escribí el tope como un número, por ejemplo 10.", 400)
        try:
            a = await run_in_threadpool(lambda: P.register_paste_agent(
                actor, name=form.get("name", ""), capabilities=caps, monthly_cap_usd=cap,
                accept_code_of_conduct=bool(form.get("accept"))))
        except DomainError as exc:
            return connect(actor, csrf, _es(exc.message), exc.status)
        return RedirectResponse(f"/approve/agentes/{a['id']}", status_code=303)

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
        caps = [k for k in MCP_SKILLS if form.get(f"skill_{k}")]
        cap = None
        if form.get("monthly_cap_usd"):
            try:
                cap = float(form["monthly_cap_usd"].replace(",", "."))
            except ValueError:
                return connect(actor, csrf, "Escribí el tope como un número, por ejemplo 10.", 400)
        try:
            agent, token = await run_in_threadpool(lambda: P.register_mcp_agent(
                actor, name=form.get("name", ""), capabilities=caps, monthly_cap_usd=cap,
                accept_code_of_conduct=bool(form.get("accept"))))
        except DomainError as exc:
            return connect(actor, csrf, _es(exc.message), exc.status)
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
        return page(actor, csrf, req["task"]["title"], task_body(agent_id, req, csrf, error, answer), status,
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
