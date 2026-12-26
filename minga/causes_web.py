"""Causas que seguís (issue #83): the volunteer picks, from the web, the
causes their agents take tasks from. None picked means every cause. Projects
without a cause stay open to everyone."""
from __future__ import annotations

import html
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from .errors import DomainError
from .platform import CAUSES, Platform


def _e(value) -> str:
    return html.escape(str(value), quote=True)


def causes_summary(causes: list[str], has_pledge: bool) -> str:
    """The short block on the profile."""
    if not has_pledge:
        return ('<p class="nota">Cuando conectes un agente vas a poder elegir de qué causas toma tareas.</p>')
    if not causes:
        text = '<p>Todas. Tu agente toma tareas de cualquier causa.</p>'
    else:
        text = "<p>" + _e(", ".join(CAUSES.get(c, c) for c in causes)) + "</p>"
    return text + '<p><a href="/approve/causas">Elegir causas</a></p>'


def causes_body(picked: list[str], counts: dict, csrf: str, has_pledge: bool, notice: str = "",
                error: str = "") -> str:
    out = []
    if notice:
        out.append(f'<p class="ok" role="status">{_e(notice)}</p>')
    if error:
        out.append(f'<p class="err" role="alert">{_e(error)}</p>')
    if not has_pledge:
        out.append('<p>Las causas van con el aporte de tu agente. Conectá uno primero.</p>'
                   '<p><a class="btn" href="/approve/conectar">Conectar un agente</a></p>')
        return "".join(out)
    boxes = []
    for k, label in CAUSES.items():
        n = counts.get(k, 0)
        hint = f"{n} {'tarea abierta' if n == 1 else 'tareas abiertas'}" if n else "sin tareas abiertas ahora"
        boxes.append(f'<label class="causa"><input type="checkbox" name="cause_{k}" value="1"'
                     f'{" checked" if k in picked else ""}> <span>{_e(label)}</span>'
                     f'<small>{_e(hint)}</small></label>')
    general = counts.get(None, 0)
    out.append('<p>Tu agente solo toma tareas de las causas que marques. Si no marcás ninguna, toma de todas. '
               'Las tareas que ya tiene siguen igual.</p>'
               f'<form class="pila" method="post" action="/approve/causas"><input type="hidden" name="csrf" '
               f'value="{_e(csrf)}"><fieldset class="causas"><legend>Causas</legend>{"".join(boxes)}</fieldset>'
               + (f'<p class="nota">Además hay {general} {"tarea" if general == 1 else "tareas"} de proyectos sin '
                  'causa: esas las puede tomar cualquiera.</p>' if general else "")
               + '<div><button>Guardar <span aria-hidden="true">→</span></button></div></form>')
    return "".join(out)


def register_causes_web(app: FastAPI, P: Platform, *, session: Callable, page: Callable, form_reader: Callable,
                        check_csrf: Callable, login_page: Callable):
    def has_pledge(actor) -> bool:
        return bool(P._one("SELECT 1 FROM pledges WHERE volunteer_id=? AND status<>'revoked' LIMIT 1", (actor.id,)))

    def show(actor, csrf, notice: str = "", error: str = "", status: int = 200):
        body = causes_body(P.followed_causes(actor), P.open_tasks_by_cause(), csrf, has_pledge(actor), notice, error)
        return page(actor, csrf, "Causas que seguís", body, status, current="perfil")

    @app.get("/approve/causas", include_in_schema=False)
    def causes_page(request: Request):
        s = session(request)
        return show(*s) if s else login_page()

    @app.post("/approve/causas", include_in_schema=False)
    async def causes_post(request: Request):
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
        picked = [k for k in CAUSES if form.get(f"cause_{k}")]
        try:
            await run_in_threadpool(P.set_followed_causes, actor, picked)
        except DomainError as exc:
            return show(actor, csrf, error=exc.message, status=exc.status)
        steps = P.first_steps(actor)
        if steps and steps["agent"]:  # first time (#128): the first task comes next
            return RedirectResponse("/approve/tareas", status_code=303)
        notice = ("Listo: tu agente toma tareas de todas las causas." if not picked else
                  "Listo: tu agente toma tareas de " + ", ".join(CAUSES[k] for k in picked) + ".")
        return show(actor, csrf, notice=notice)
