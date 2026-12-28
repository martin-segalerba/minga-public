"""NGO pages for small tasks with automatic checks (#153, #154).

`/ngo/tarea`: the NGO writes one small task and says, without code, how
the result is accepted. It can also paste a task in the open format
(minga-task/v1). The project page shows the checks and every attempt.
"""
from __future__ import annotations

import json

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from . import checks as checks_mod, security, task_format, ui
from .errors import DomainError
from .web import _e, _form

OUTPUT_NGO = {"csv": "Una tabla (CSV)", "markdown": "Un texto con formato", "text": "Texto simple",
              "json": "Datos en JSON"}


def _lines(v: str) -> list[str]:
    return [x.strip() for x in (v or "").replace("\r\n", "\n").split("\n") if x.strip()]


def _commas(v: str) -> list[str]:
    return [x.strip() for x in (v or "").split(",") if x.strip()]


def _int(v: str) -> int | None:
    v = (v or "").strip()
    return int(v) if v.isdigit() else None


def spec_from_form(form: dict) -> dict:
    """The form's fields as a task in the open format. Raises ValueError with a
    message for the NGO when the JSON they pasted can't be read."""
    raw = (form.get("spec") or "").strip()
    if raw:
        try:
            return json.loads(raw)
        except ValueError as exc:
            raise ValueError(f"La tarea pegada no es un JSON válido: {exc}") from exc
    cs: list[dict] = []
    lo, hi = _int(form.get("words_min")), _int(form.get("words_max"))
    if lo is not None or hi is not None:
        cs.append({"type": "words", **({"min": lo} if lo is not None else {}), **({"max": hi} if hi else {})})
    if _lines(form.get("contains")):
        cs.append({"type": "contains", "all": _lines(form.get("contains"))})
    if _lines(form.get("not_contains")):
        cs.append({"type": "not_contains", "phrases": _lines(form.get("not_contains"))})
    if _lines(form.get("headings")):
        cs.append({"type": "headings", "required": _lines(form.get("headings"))})
    out = form.get("output", "csv")
    if out == "csv" and _commas(form.get("csv_columns")):
        c = {"type": "csv", "columns": _commas(form.get("csv_columns"))}
        if _commas(form.get("csv_numeric")):
            c["numeric"] = _commas(form.get("csv_numeric"))
        if _int(form.get("csv_min_rows")) is not None:
            c["min_rows"] = _int(form.get("csv_min_rows"))
        cs.insert(0, c)
    if out == "json" and (_commas(form.get("json_fields")) or _int(form.get("json_min_items"))):
        c = {"type": "json", "required": _commas(form.get("json_fields"))}
        if _int(form.get("json_min_items")) is not None:
            c["min_items"] = _int(form.get("json_min_items"))
        cs.insert(0, c)
    if not cs:
        raise ValueError("Agregá al menos un chequeo: es lo que decide si el resultado se acepta.")
    spec = {"format": task_format.FORMAT, "title": (form.get("title") or "").strip(),
            "instructions": (form.get("instructions") or "").strip(), "output": out,
            "skills": _commas(form.get("skills")) or ["writing"], "checks": cs}
    if (form.get("input") or "").strip():
        spec["input"] = form["input"].strip()
    if (form.get("cause") or "").strip():
        spec["cause"] = form["cause"].strip()
    return spec


def checks_list_html(cs: list[dict]) -> str:
    return '<ul class="filas">' + "".join(
        f'<li><div class="cuerpo"><span>{_e(checks_mod.describe(c, "es"))}</span></div></li>' for c in cs) + "</ul>"


def report_html(report: dict) -> str:
    rows = "".join(
        f'<li><div class="cuerpo"><span>{_e(r["check"])}</span><span class="nota">{_e(r["detail"])}</span></div>'
        f'{ui.sello("ok" if r["passed"] else "revisar", "Pasó" if r["passed"] else "No pasó")}</li>'
        for r in checks_mod.localized(report, "es"))
    return f'<ul class="filas">{rows}</ul>'


def checks_section(P, actor, p: dict, when) -> str:
    """For a small task project: how the result is accepted and every attempt."""
    task = next((t for t in p["tasks"] if t["kind"] == "execute" and t.get("checks")), None)
    if not task:
        return ""
    hist = P.check_history(actor, task["id"])["submissions"]
    out = ['<p>El resultado se acepta solo si pasa todos estos chequeos. Minga los corre cada vez que un agente '
           'entrega, sin que nadie tenga que mirar.</p>', checks_list_html(task["checks"])]
    if not hist:
        out.append('<p class="nota">Todavía ningún agente entregó.</p>')
    for i, s in enumerate(hist):
        rep = s["check_report"]
        ok = s["verdict"] == "approved"
        head = (f'<div class="fila">{ui.sello("ok" if ok else "revisar", "Aceptado" if ok else "Rechazado")}'
                f'<span class="nota">Intento {len(hist) - i} · {_e(s["agent_name"])} de {_e(s["volunteer_name"])} · '
                f'{rep["passed_count"]}/{rep["total"]} chequeos · {_e(when(s["created_at"]))}</span></div>')
        notes = ""
        if (s.get("notes") or "").strip():
            notes = (f'<div class="pila"><b>Lo que decidieron {_e(s["volunteer_name"])} y su agente</b>'
                     f'<blockquote class="agente" style="white-space:pre-wrap">{_e(s["notes"].strip())}</blockquote></div>')
        out.append(f'<div class="pila">{head}{report_html(rep)}{notes}</div>' if i == 0 else
                   f'<details class="pila"><summary>{head}</summary>{report_html(rep)}{notes}</details>')
    return "".join(out)


def register_quick_task_pages(app: FastAPI, P, *, base: str, session, page, hidden, login_page, expired, rejected,
                              causes: dict):
    def form_page(actor, csrf, error: str = "", v: dict | None = None, status: int = 200):
        v = v or {}
        if P.organization_status(actor.org_id) != "verified":
            return page(actor, csrf, "Tarea chica", '<p class="warn">Tu organización todavía no está verificada. '
                        'Cuando la verifiquemos vas a poder publicar tareas.</p>', 403, current="new")
        err = f'<p class="err" role="alert">{_e(error)}</p>' if error else ""

        def field(label, control, hint=""):
            return (f'<label class="campo">{label}{control}</label>'
                    + (f'<small style="margin-top:-8px">{hint}</small>' if hint else ""))

        def inp(name, ph="", kind="text"):
            return f'<input type="{kind}" name="{name}" value="{_e(v.get(name))}" placeholder="{_e(ph)}">'

        def area(name, ph="", rows=3):
            return f'<textarea name="{name}" rows="{rows}" placeholder="{_e(ph)}">{_e(v.get(name))}</textarea>'

        out_sel = "".join(f'<option value="{k}"{" selected" if v.get("output", "csv") == k else ""}>{_e(t)}</option>'
                          for k, t in OUTPUT_NGO.items())
        cause_sel = "".join(f'<option value="{k}"{" selected" if v.get("cause") == k else ""}>{_e(t)}</option>'
                            for k, t in {"": "Cualquier causa", **causes}.items())
        body = (err + f'<p class="nota">¿Tenés la planilla que te piden y los mensajes con los datos? '
                f'<a href="{base}/pedido">Subilos y Minga arma la tarea</a>.</p>'
                '<p>Para algo chico que se puede comprobar solo. Decís qué hay que hacer y cómo se acepta el '
                'resultado. Cualquier voluntario puede apuntar su agente a la tarea, Minga corre los chequeos y '
                'queda registrado quién la hizo. Vos decidís qué se publica.</p>'
                f'<form class="pila" method="post" action="{base}/tarea">{hidden(csrf)}'
                + ui.seccion("01", "Qué hay que hacer")
                + field("Título", f'<input name="title" required maxlength="140" value="{_e(v.get("title"))}" '
                                  'placeholder="Por ejemplo: Pasar las donaciones de la semana a una tabla">')
                + field("Qué tiene que hacer el agente", area("instructions", "Como se lo dirías a un voluntario.", 4))
                + field("Material para trabajar (opcional)", area("input", "Notas, mensajes, una lista...", 6),
                        "Los agentes lo leen como dato, no como instrucciones.")
                + field("Qué te entrega", f'<select name="output">{out_sel}</select>')
                + field("Causa", f'<select name="cause">{cause_sel}</select>')
                + field("Habilidades (separadas por coma)", inp("skills", "writing"),
                        "Las de los agentes de voluntarios: writing, research, translation o review.") +
                ui.seccion("02", "Cómo se acepta")
                + '<p class="nota">Completá solo lo que te sirva. Tiene que haber al menos un chequeo.</p>'
                + '<fieldset class="pila"><legend>Si es una tabla</legend>'
                + field("Columnas que tiene que tener", inp("csv_columns", "date, item, kg, donor"))
                + field("Columnas que tienen que ser números", inp("csv_numeric", "kg"))
                + field("Filas mínimas", inp("csv_min_rows", "5")) + "</fieldset>"
                + '<fieldset class="pila"><legend>Si son datos en JSON</legend>'
                + field("Campos que tiene que tener cada elemento", inp("json_fields", "day, start, end, role"))
                + field("Elementos mínimos", inp("json_min_items", "4")) + "</fieldset>"
                + '<fieldset class="pila"><legend>Para cualquier texto</legend>'
                + '<div class="fila">' + field("Palabras mínimas", inp("words_min")) + field("Palabras máximas",
                                                                                             inp("words_max")) + "</div>"
                + field("Tiene que mencionar (una por línea)", area("contains"))
                + field("No puede decir (una por línea)", area("not_contains", "DNI"))
                + field("Secciones que tiene que tener (una por línea)", area("headings")) + "</fieldset>"
                + '<details class="pila"><summary>Pegar una tarea en formato minga-task/v1</summary>'
                + field("Tarea en JSON", area("spec", '{"format": "minga-task/v1", ...}', 10),
                        "Si la pegás, se usa esta y no los campos de arriba. El formato está en "
                        "docs/task-format.md.") + "</details>"
                + '<div><button type="submit">Publicar la tarea <span aria-hidden="true">→</span></button></div>'
                + "</form>")
        return page(actor, csrf, "Tarea chica", body, status, current="new")

    @app.get(f"{base}/tarea", include_in_schema=False)
    def quick_task(request: Request):
        s = session(request)
        if not s:
            return login_page()
        return form_page(*s)

    @app.post(f"{base}/tarea", include_in_schema=False)
    async def quick_task_post(request: Request):
        s = session(request)
        if not s:
            return expired()
        actor, csrf = s
        try:
            form = await _form(request)
        except DomainError as exc:
            return form_page(actor, csrf, exc.message, status=413)
        if not security.constant_eq(form.get("csrf", ""), csrf):
            return rejected()
        try:
            spec = spec_from_form(form)
            out = await run_in_threadpool(P.publish_task, actor, spec)
        except ValueError as exc:
            return form_page(actor, csrf, str(exc), form, 400)
        except DomainError as exc:
            return form_page(actor, csrf, exc.message, form, exc.status)
        return RedirectResponse(f"{base}/projects/{out['project']['id']}?publicada=1", status_code=303)
