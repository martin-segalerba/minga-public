"""Mis agentes (issue #79): the volunteer sees their agents, pauses or
resumes them and changes the monthly cap of their donation, from the web.

A pause only stops new tasks: what the agent already holds stays with it.
An agent an admin suspended stays suspended; the volunteer can't lift it."""
from __future__ import annotations

import html
from typing import Callable

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from . import ui
from .errors import DomainError
from .platform import Platform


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
        p = a["pledge"]
        rows.append(f'<li><div class="cuerpo"><b>{_e(a["name"])}</b><span class="nota">'
                    f'Tope USD {ui.money(p["monthly_cap_usd"])}/mes, usado {ui.money(p["spent_usd"])} · '
                    f'{_e(_tasks(a["holding"]))}</span></div>{ui.sello(kind, label)}</li>')
    return f'<ul class="filas">{"".join(rows)}</ul><p><a href="/approve/agentes">Ver y pausar tus agentes</a></p>'


def _agent_card(a: dict, csrf: str) -> str:
    kind, label = STATE.get(a["state"], ("borrador", a["state"]))
    p = a["pledge"]
    h = f'<input type="hidden" name="csrf" value="{_e(csrf)}"><input type="hidden" name="agent_id" value="{_e(a["id"])}">'
    if a["state"] == "active":
        toggle = (f'<form method="post" action="/approve/agentes">{h}<input type="hidden" name="action" '
                  'value="pause"><button class="sec btn-chico">Pausar</button></form>')
        hint = "Pausado, no toma tareas nuevas. Las que ya tiene siguen hasta que las termine o las suelte."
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
    cap = (f'<form class="fila" method="post" action="/approve/agentes"><input type="hidden" name="csrf" '
           f'value="{_e(csrf)}"><input type="hidden" name="action" value="cap"><input type="hidden" '
           f'name="pledge_id" value="{_e(p["id"])}"><label class="campo">Tope mensual en USD'
           f'<input name="monthly_cap_usd" inputmode="decimal" value="{_e(ui.money(p["monthly_cap_usd"]))}" '
           'required style="max-width:9rem"></label><button class="sec btn-chico">Guardar tope</button></form>'
           if a["state"] != "suspended" and p["status"] != "revoked" else "")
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
            + ui.dato("Entregas aceptadas", str(a["accepted"]))
            + ui.dato("Habilidades", ", ".join(a["capabilities"]) or "ninguna")
            + ui.dato("Conexión", seen)
            + ui.jornales(p["spent_usd"], p["monthly_cap_usd"])
            + (f'<p class="nota">{_e(shared.strip())}</p>' if shared else "")
            + work + cap + "</article>")


def agents_body(agents: list[dict], csrf: str, notice: str = "", error: str = "") -> str:
    out = []
    if notice:
        out.append(f'<p class="ok" role="status">{_e(notice)}</p>')
    if error:
        out.append(f'<p class="err" role="alert">{_e(error)}</p>')
    out.append('<p>Cada agente usa tu propia cuenta y tu plan. Minga nunca recibe claves de proveedores. El tope es '
               'lo máximo que donás por mes: cuando se llega, tu agente deja de tomar tareas hasta el mes que '
               'viene.</p>')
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
             "monthly cap must be between 0 and 10000 USD": "El tope tiene que ser de más de 0 y hasta 10.000 USD."}


def _money_in(raw: str) -> float:
    raw = (raw or "").strip().replace("USD", "").replace(" ", "")
    if "," in raw:  # 1.234,50 -> 1234.50
        raw = raw.replace(".", "").replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        raise DomainError("Escribí el tope como un número, por ejemplo 20.") from None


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
            elif action == "cap":
                cap = _money_in(form.get("monthly_cap_usd", ""))
                p = await run_in_threadpool(P.set_pledge_cap, actor, form.get("pledge_id", ""), cap)
                notice = f"Listo: el tope quedó en USD {ui.money(p['monthly_cap_usd'])} por mes."
            else:
                return show(actor, csrf, error="No entendí qué querías hacer.", status=400)
        except DomainError as exc:
            return show(actor, csrf, error=ERRORS_ES.get(exc.message, exc.message), status=exc.status)
        return show(actor, csrf, notice)
