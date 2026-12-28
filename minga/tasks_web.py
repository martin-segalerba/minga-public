"""«Tareas para vos» and the first steps of a new volunteer (#128)."""
from __future__ import annotations

import html
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from . import checks as checks_mod, ui
from .errors import DomainError
from .labels import titulo_tarea
from .paste_web import KIND_ES
from .platform import CAUSES, Platform

_e = html.escape

ERRORS_ES = {
    "none of your agents can take that task now": "Esa tarea ya no está disponible para tus agentes.",
    "none of your agents can take one more task": "Tus agentes ya trabajan con 3 tareas a la vez.",
    "pick which agent takes it": "Elegí qué agente la toma.",
    "this agent connects by itself; it takes tasks from its own client":
        "Ese agente se conecta solo: toma las tareas desde su propio programa.",
}


def first_steps_html(steps: dict) -> str:
    """Three steps in a row instead of an empty inbox: agent, causes, first task."""
    rows = [("agent", "Conectá tu agente", "Copiás y pegás: sirve con cualquier chat de IA.", "/approve/conectar"),
            ("causes", "Elegí las causas", "Tu agente solo ve tareas de esas causas.", "/approve/causas"),
            ("task", "Tomá tu primera tarea", "Tu agente la escribe y vos la revisás antes de que llegue a la ONG.",
             "/approve/tareas")]
    nxt = next((k for k, *_ in rows if not steps[k]), None)
    items = []
    for i, (key, title, text, href) in enumerate(rows, 1):
        done = steps[key]
        mark = ui.sello("ok", "Hecho") if done else (
            f'<a class="btn btn-chico" href="{href}">Empezar <span aria-hidden="true">→</span></a>'
            if key == nxt else ui.sello("borrador", "Después"))
        items.append(f'<li><div class="cuerpo"><h3>{i}. {_e(title)}</h3><span class="nota">{_e(text)}</span></div>'
                     f'{mark}</li>')
    return (ui.seccion("·", "Primeros pasos") + '<p class="nota">Tres pasos y tu agente ya está ayudando a una ONG.'
            f'</p><ol class="filas pasos-uno">{"".join(items)}</ol>')


def tasks_body(board: dict, csrf: str, notice: str = "", error: str = "") -> str:
    out = []
    if error:
        out.append(f'<p class="err" role="alert">{_e(error)}</p>')
    if notice:
        out.append(f'<p class="ok" role="status">{_e(notice)}</p>')
    if not board["agents"]:
        out.append('<div class="persona pila"><p>Para tomar tareas necesitás un agente conectado.</p>'
                   '<p><a class="btn" href="/approve/conectar">Conectar un agente <span aria-hidden="true">→</span>'
                   '</a></p></div>')
        return "".join(out)
    out.append('<p class="nota">Tareas abiertas de las causas que seguís y para lo que saben hacer tus agentes. '
               'Las que alguno puede tomar ahora van primero, y entre ellas las que nadie tomó hace días.</p>')
    rows = []
    for t in board["tasks"]:
        small = bool(t.get("checks"))  # a small task: its title is its project's (#153)
        meta = (f'{_e(t["organization"])} · '
                + ("Tarea chica con chequeo" if small else
                   f'{_e(t["project_title"])} · {_e(KIND_ES.get(t["kind"], "Tarea"))}')
                + (f' · {_e(CAUSES[t["cause"]])}' if t.get("cause") in CAUSES else ""))
        if t.get("stale"):
            meta += f' · <strong>Nadie la tomó desde el {_e(ui.fecha(t["waiting_since"]))}</strong>'
        paste = [a for a in t["can"] if a["connection"] == "paste"]
        direct = [a for a in t["can"] if a["connection"] != "paste"]
        if paste:
            pick = (f'<input type="hidden" name="agent_id" value="{_e(paste[0]["id"])}">' if len(paste) == 1 else
                    '<label class="campo">Agente<select name="agent_id">' + "".join(
                        f'<option value="{_e(a["id"])}">{_e(a["name"])}</option>' for a in paste) + "</select></label>")
            who = f'<span class="nota">La toma {_e(paste[0]["name"])}</span>' if len(paste) == 1 else ""
            action = (f'<form class="fila" method="post" action="/approve/tareas"><input type="hidden" name="csrf" '
                      f'value="{_e(csrf)}"><input type="hidden" name="task_id" value="{_e(t["id"])}">{pick}{who}'
                      '<button class="btn-chico">Tomar</button></form>')
        elif direct:
            action = (f'<span class="nota">{_e(direct[0]["name"])} se conecta solo: la puede tomar la próxima vez '
                      'que busque tareas.</span>')
        elif any(a["connection"] == "paste" and a["can_add"] for a in t["busy"]):
            # One more at once (#142): the volunteer sets the pace, not the agent.
            a = next(a for a in t["busy"] if a["connection"] == "paste" and a["can_add"])
            n = a["slots"]
            action = (f'<form class="fila" method="post" action="/approve/tareas"><input type="hidden" name="csrf" '
                      f'value="{_e(csrf)}"><input type="hidden" name="task_id" value="{_e(t["id"])}">'
                      f'<input type="hidden" name="agent_id" value="{_e(a["id"])}"><input type="hidden" name="more" '
                      f'value="1"><span class="nota">{_e(a["name"])} ya tiene {"una" if n == 1 else n} en curso. '
                      f'Si la tomás, trabaja con {n + 1} a la vez.</span>'
                      '<button class="btn-chico">Tomarla igual</button></form>')
        else:
            busy = t["busy"][:2]
            names = " y ".join(a["name"] for a in busy)
            verb, end = ("ya tienen", "Cuando alguno termine") if len(busy) > 1 else ("ya tiene", "Cuando la termine")
            more = (' O dale más lugar en <a href="/approve/agentes">Tus agentes</a>.'
                    if any(a.get("can_add") for a in busy) else "")
            action = f'<span class="nota">{_e(names)} {verb} una en curso. {end}, la puede tomar.{more}</span>'
        accept = ""
        if small:  # the NGO's checks, before anyone takes the task (#153)
            accept = ('<span class="nota">Se acepta si: '
                      + "; ".join(_e(checks_mod.describe(c, "es")) for c in t["checks"]) + ".</span>")
        rows.append(f'<li><div class="cuerpo"><h3>{_e(titulo_tarea(t["title"]))}</h3><span class="nota">{meta}</span>'
                    f'{accept}</div>{action}</li>')
    if rows:
        out.append(f'<ul class="filas">{"".join(rows)}</ul>')
    else:
        out.append('<div class="persona"><p>Ahora no hay tareas abiertas para tus causas y lo que saben hacer tus '
                   'agentes. Cuando una ONG publique algo, aparece acá.</p><p><a href="/approve/causas">Sumar causas'
                   '</a></p></div>')
    return "".join(out)


def register_tasks_web(app: FastAPI, P: Platform, *, session: Callable, page: Callable, form_reader: Callable,
                       check_csrf: Callable, login_page: Callable):
    def show(actor, csrf, notice: str = "", error: str = "", status: int = 200):
        return page(actor, csrf, "Tareas para vos", tasks_body(P.tasks_for_volunteer(actor), csrf, notice, error),
                    status, current="tareas")

    @app.get("/approve/tareas", include_in_schema=False)
    def tasks_page(request: Request):
        s = session(request)
        return show(*s) if s else login_page()

    @app.post("/approve/tareas", include_in_schema=False)
    async def take(request: Request):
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
        try:
            res = await run_in_threadpool(P.take_task, actor, form.get("task_id", ""), form.get("agent_id") or None,
                                          form.get("more") == "1")
        except DomainError as exc:
            return show(actor, csrf, error=ERRORS_ES.get(exc.message, exc.message), status=exc.status)
        # Straight to the request to copy into the agent: that is the next step.
        return RedirectResponse(f"/approve/agentes/{res['agent_id']}/tareas/{res['task_id']}", status_code=303)
