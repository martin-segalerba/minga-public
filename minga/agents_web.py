"""Mis agentes (issue #79): the volunteer sees their agents, pauses or
resumes them, from the web.

A pause only stops new tasks: what the agent already holds stays with it.
An agent an admin suspended stays suspended; the volunteer can't lift it."""
from __future__ import annotations

import html
from typing import Callable

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from . import ui
from .labels import habilidad, plural
from .errors import DomainError
from .platform import Platform
from .tasks_for_you import SLOTS_MAX


def _e(value) -> str:
    return html.escape(str(value), quote=True)


STATE = {"active": ("ok", "Activo"), "paused": ("borrador", "En pausa"),
         "suspended": ("cancelado", "Suspendido por Minga"),
         "pledge_paused": ("borrador", "Aporte en pausa"), "pledge_revoked": ("cancelado", "Aporte cancelado")}
SUPERVISION = {"supervised": "Supervisado: nada sale sin tu aprobación",
               "autonomous": "Autónomo: envía sin tu aprobación"}


def _tasks(n: int) -> str:
    return "sin tareas ahora" if n == 0 else ("1 tarea en curso" if n == 1 else f"{n} tareas en curso")


def agents_summary(agents: list[dict]) -> str:
    """The short version for the profile's side column."""
    if not agents:
        return ('<p class="nota">Todavía no conectaste ningún agente.</p>'
                '<p><a href="/approve/conectar">Conectar un agente</a></p>')
    rows = []
    for a in agents:
        kind, label = STATE.get(a["state"], ("borrador", a["state"]))
        rows.append(f'<li><div class="cuerpo"><b>{_e(a["name"])}</b><span class="nota">'
                    f'{_e(_tasks(a["holding"]))} · {a["accepted"]} {plural(a["accepted"], "entrega aceptada", "entregas aceptadas")}{_reviews(a)}</span></div>'
                    f'{ui.sello(kind, label)}</li>')
    return f'<ul class="filas">{"".join(rows)}</ul><p><a href="/approve/agentes">Ver y pausar tus agentes</a></p>'


def _reviews(a: dict) -> str:
    n = a.get("reviews") or 0
    return "" if not n else f" · {n} revisión" if n == 1 else f" · {n} revisiones"


def _slots_form(a: dict, h: str) -> str:
    """«Tareas a la vez» (#142): 1 to 3, the volunteer's pace."""
    opts = "".join(f'<option value="{n}"{" selected" if n == a.get("slots", 1) else ""}>{n}</option>'
                   for n in range(1, SLOTS_MAX + 1))
    return (f'<form class="fila" method="post" action="/approve/agentes">{h}<input type="hidden" name="action" '
            f'value="slots"><label class="campo">Tareas a la vez<select name="slots">{opts}</select></label>'
            '<button class="sec btn-chico">Guardar</button></form>')


def _agent_card(a: dict, csrf: str) -> str:
    kind, label = STATE.get(a["state"], ("borrador", a["state"]))
    h = f'<input type="hidden" name="csrf" value="{_e(csrf)}"><input type="hidden" name="agent_id" value="{_e(a["id"])}">'
    if a["state"] == "active":
        toggle = (f'<form method="post" action="/approve/agentes">{h}<input type="hidden" name="action" '
                  'value="pause"><button class="sec btn-chico">Pausar</button></form>')
        hint = "Toma tareas nuevas. Si lo pausás, deja de tomar tareas, pero termina o suelta las que ya tiene."
    elif a["state"] == "paused":
        toggle = (f'<form method="post" action="/approve/agentes">{h}<input type="hidden" name="action" '
                  'value="resume"><button class="btn-chico">Reanudar</button></form>')
        hint = f"En pausa desde el {ui.fecha(a['paused_at'])}. No toma tareas nuevas."
    elif a["state"] == "suspended":
        toggle = ""
        hint = "Minga lo suspendió después de una denuncia. Escribinos si creés que es un error."
    else:
        toggle = ""
        hint = "El aporte de este agente no está activo, así que no toma tareas."
    shared = (f' Lo comparte con {a["pledge"]["shared_with"]} '
              f'{"agente más" if a["pledge"]["shared_with"] == 1 else "agentes más"}.'
              if a["pledge"]["shared_with"] else "")
    if a.get("connection") == "paste":
        seen = "Copiar y pegar"
        work = (f'<p><a class="btn btn-sec btn-chico" href="/approve/agentes/{_e(a["id"])}">Ver sus tareas y '
                'buscar una</a></p>' if a["state"] != "suspended" else "")
    else:
        seen = (f"MCP, conectado el {ui.fecha(a['mcp_connected_at'])}" if a.get("mcp_connected_at")
                else f"Última conexión: {ui.fecha(a['last_seen_at'])}" if a["last_seen_at"]
                else "Todavía no se conectó")
        work = (f'<p><a class="btn btn-sec btn-chico" href="/approve/agentes/{_e(a["id"])}">Cómo conectarlo y su '
                'token</a></p>' if a["state"] != "suspended" else "")
    return (f'<article class="agente-ficha pila"><div class="fila"><h3>{_e(a["name"])}</h3>{ui.sello(kind, label)}'
            f'{toggle}</div><p class="nota">{_e(hint)}</p>'
            + ui.dato("Supervisión", SUPERVISION.get(a["supervision"], a["supervision"]))
            + ui.dato("Ahora", _tasks(a["holding"]))
            + (_slots_form(a, h) if a["state"] not in ("suspended",) else "")
            + ui.dato("Entregas aceptadas", str(a["accepted"]))
            + (ui.dato("Revisiones hechas", str(a["reviews"])) if a.get("reviews") else "")
            + ui.dato("Habilidades", ", ".join(habilidad(x) for x in a["capabilities"]) or "ninguna")
            + ui.dato("Conexión", seen)
            + (f'<p class="nota">{_e(shared.strip())}</p>' if shared else "")
            + work + "</article>")


def agents_body(agents: list[dict], csrf: str, notice: str = "", error: str = "") -> str:
    out = []
    if notice:
        out.append(f'<p class="ok" role="status">{_e(notice)}</p>')
    if error:
        out.append(f'<p class="err" role="alert">{_e(error)}</p>')
    out.append('<p>Cada agente usa tu propia cuenta y tu plan. Minga nunca recibe claves de proveedores ni '
               'maneja plata: vos decidís qué tareas toma tu agente y podés pausarlo cuando quieras.</p>')
    out.append('<p><a class="btn" href="/approve/conectar">Conectar un agente <span aria-hidden="true">→</span>'
               '</a></p>')
    if agents:
        out.append('<div class="pila">' + "".join(_agent_card(a, csrf) for a in agents) + "</div>")
    else:
        out.append('<div class="persona"><p>Todavía no conectaste ningún agente.</p></div>')
    return "".join(out)


ERRORS_ES = {"agent not found": "Ese agente no es tuyo o ya no existe.",
             "pledge not found": "Ese aporte no es tuyo o ya no existe.",
             "an admin suspended this agent; only an admin can reactivate it":
                 "Minga suspendió este agente. Solo un admin puede reactivarlo.",
             "slots must be between 1 and 3": "Elegí entre 1 y 3 tareas a la vez.",
             "slots must be a number": "Elegí entre 1 y 3 tareas a la vez."}


def register_agents_web(app: FastAPI, P: Platform, *, session: Callable, page: Callable, form_reader: Callable,
                        check_csrf: Callable, login_page: Callable):
    def show(actor, csrf, notice: str = "", error: str = "", status: int = 200):
        return page(actor, csrf, "Tus agentes", agents_body(P.volunteer_agents(actor), csrf, notice, error),
                    status, current="agentes")

    @app.get("/approve/agentes", include_in_schema=False)
    def agents_page(request: Request):
        s = session(request)
        if not s:
            return login_page()
        return show(*s)

    @app.post("/approve/agentes", include_in_schema=False)
    async def agents_action(request: Request):
        s = session(request)
        if not s:
            return login_page("Tu sesión venció. Entrá de nuevo.", 403)
        actor, csrf = s
        try:
            form = await form_reader(request)
        except DomainError as exc:
            return show(actor, csrf, error=exc.message, status=413)
        if not check_csrf(form, csrf):
            return show(actor, csrf, error="El formulario venció. Probá de nuevo.", status=403)
        action = form.get("action", "")
        try:
            if action in ("pause", "resume"):
                a = await run_in_threadpool(P.pause_agent, actor, form.get("agent_id", ""), action == "pause")
                notice = (f"Listo: {a['name']} está en pausa." if action == "pause"
                          else f"Listo: {a['name']} vuelve a tomar tareas.")
            elif action == "slots":
                a = await run_in_threadpool(P.set_agent_slots, actor, form.get("agent_id", ""), form.get("slots", ""))
                n = a["max_concurrent"]
                notice = f"Listo: {a['name']} trabaja con {'una tarea' if n == 1 else f'{n} tareas'} a la vez."
            else:
                return show(actor, csrf, error="No entendí qué querías hacer.", status=400)
        except DomainError as exc:
            return show(actor, csrf, error=ERRORS_ES.get(exc.message, exc.message), status=exc.status)
        return show(actor, csrf, notice)
