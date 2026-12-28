"""NGO pages to turn a template and raw material into a small task (#160).

`/ngo/pedido`: the NGO uploads the file it has to fill (a CSV template) and
the material (a chat export or notes) and says in one sentence what it
needs. Minga drafts the task and how its result is accepted
(minga/intake.py); the NGO keeps or drops each check and publishes.
"""
from __future__ import annotations

import json
from email.parser import BytesParser
from email.policy import HTTP

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from starlette.concurrency import run_in_threadpool

from . import checks as checks_mod, intake, security, ui
from .errors import DomainError
from .web import _e, _form

MAX_INTAKE_BYTES = 1_000_000

ERRORS = {
    "template_empty": "Subí la planilla que te piden completar, en CSV.",
    "template_too_big": "La planilla pesa demasiado: tiene que ser de menos de 200 KB.",
    "template_header": "La primera fila de la planilla tiene que tener el nombre de cada columna, sin repetir.",
    "template_too_wide": "La planilla tiene demasiadas columnas: hasta 40.",
    "need_short": "Contanos en una frase qué necesitás.",
    "material_empty": "Subí los mensajes o pegalos: es lo que el agente va a usar.",
    "material_too_big": "Los mensajes son demasiado largos para una tarea chica.",
    "no_checks": "Dejá al menos un chequeo: es lo que decide si el resultado se acepta.",
    "too_big": "Los archivos pesan más de 1 MB entre los dos.",
    "bad_draft": "No pudimos leer el borrador. Volvé a subir los archivos.",
}


def multipart_files(content_type: str, raw: bytes) -> tuple[dict[str, str], dict[str, tuple[str, bytes]]]:
    """multipart/form-data with the standard library: text fields and every file by field name."""
    if not content_type.lower().startswith("multipart/form-data"):
        return {}, {}
    msg = BytesParser(policy=HTTP).parsebytes(b"Content-Type: " + content_type.encode("latin-1") + b"\r\n\r\n" + raw)
    fields: dict[str, str] = {}
    files: dict[str, tuple[str, bytes]] = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        filename = part.get_filename()
        data = part.get_payload(decode=True) or b""
        if not name:
            continue
        if filename is not None:
            if data and name not in files:
                files[name] = (filename, data)
        else:
            fields[name] = data.decode("utf-8", errors="replace")
    return fields, files


def _why(c: dict, removed: dict) -> str:
    """Where each drafted check comes from, for the NGO."""
    if c["type"] == "csv":
        return "Sale de las columnas de tu planilla" + (
            " y de los números de su fila de ejemplo." if c.get("numeric") else ".")
    if c["type"] == "no_contact_details":
        n = sum(removed.values())
        return (f"Encontramos {n} dato{'s' if n != 1 else ''} de contacto en los mensajes y los sacamos antes de "
                "que los lea cualquier agente.")
    return ""


def register_intake_pages(app: FastAPI, P, *, base: str, session, page, hidden, login_page, expired, rejected,
                          causes: dict):
    def form_page(actor, csrf, error: str = "", v: dict | None = None, status: int = 200):
        v = v or {}
        if P.organization_status(actor.org_id) != "verified":
            return page(actor, csrf, "Pedido desde tu planilla", '<p class="warn">Tu organización todavía no está '
                        'verificada. Cuando la verifiquemos vas a poder publicar tareas.</p>', 403, current="new")
        err = f'<p class="err" role="alert">{_e(error)}</p>' if error else ""
        cause_sel = "".join(f'<option value="{k}"{" selected" if v.get("cause") == k else ""}>{_e(t)}</option>'
                            for k, t in {"": "Cualquier causa", **causes}.items())
        body = (err + '<p>Subí la planilla que te piden completar y los mensajes donde está la información. '
                'Minga arma la tarea y cómo se acepta el resultado. Lo revisás y publicás.</p>'
                f'<form class="pila" method="post" action="{base}/pedido" enctype="multipart/form-data">'
                f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
                + ui.seccion("01", "Lo que necesitás")
                + '<label class="campo">Qué necesitás, en una frase<input name="need" required maxlength="300" '
                f'value="{_e(v.get("need"))}" placeholder="Por ejemplo: Necesito estos datos en la planilla que me '
                'pide la municipalidad"></label>'
                + '<label class="campo">La planilla que te piden (CSV)<input type="file" name="template" '
                'accept=".csv,text/csv" required></label>'
                + '<small style="margin-top:-8px">Con la fila de títulos. Si trae una fila de ejemplo, mejor.</small>'
                + ui.seccion("02", "Dónde está la información")
                + '<label class="campo">Los mensajes (archivo .txt, por ejemplo el chat exportado)<input type="file" '
                'name="material_file" accept=".txt,text/plain"></label>'
                + '<label class="campo">O pegalos acá<textarea name="material" rows="6">'
                f'{_e(v.get("material"))}</textarea></label>'
                + '<small style="margin-top:-8px">Antes de que los lea un agente, Minga saca teléfonos y mails.'
                '</small>'
                + f'<label class="campo">Causa<select name="cause">{cause_sel}</select></label>'
                + '<div><button type="submit">Armar la tarea <span aria-hidden="true">→</span></button></div></form>')
        return page(actor, csrf, "Pedido desde tu planilla", body, status, current="new")

    def review_page(actor, csrf, d: dict, error: str = "", status: int = 200):
        spec, removed = d["spec"], d["removed"]
        err = f'<p class="err" role="alert">{_e(error)}</p>' if error else ""
        rows = "".join(
            f'<li><label class="cuerpo" style="display:flex;gap:12px;align-items:flex-start">'
            f'<input type="checkbox" name="keep" value="{i}" checked style="margin-top:4px">'
            f'<span class="pila" style="gap:2px"><b>{_e(checks_mod.describe(c, "es"))}</b>'
            f'<span class="nota">{_e(_why(c, removed))}</span></span></label></li>'
            for i, c in enumerate(spec["checks"]))
        cols = d["template"]["columns"]
        notice = ""
        if removed:
            n = sum(removed.values())
            notice = (f'<p class="ok" role="status">Sacamos {n} dato{"s" if n != 1 else ""} de contacto de los '
                      'mensajes. Ningún agente los va a ver.</p>')
        body = (err + notice + '<p>Esto es lo que armó Minga con tu planilla y tus mensajes. Revisalo: '
                'cuando lo aceptes, cualquier voluntario puede apuntar su agente a la tarea.</p>'
                f'<form class="pila" method="post" action="{base}/pedido/publicar">{hidden(csrf)}'
                f'<input type="hidden" name="draft" value="{_e(json.dumps(d))}">'
                + ui.seccion("01", "La tarea")
                + f'<label class="campo">Título<input name="title" required maxlength="140" value="{_e(spec["title"])}">'
                '</label>'
                + f'<p class="nota">El agente entrega una planilla con {len(cols)} columnas: {_e(", ".join(cols))}.</p>'
                + ui.seccion("02", "Cómo se acepta el resultado")
                + '<p class="nota">Minga corre estos chequeos cada vez que un agente entrega. Si uno no pasa, el '
                'agente recibe el motivo y lo vuelve a intentar.</p>'
                + f'<ul class="filas">{rows}</ul>'
                + '<details class="pila"><summary>Lo que van a leer los agentes</summary>'
                + f'<pre style="white-space:pre-wrap;font-size:13px">{_e(spec["input"])}</pre>'
                + f'<pre style="white-space:pre-wrap;font-size:13px">{_e(spec["instructions"])}</pre></details>'
                + '<div><button type="submit">Aceptar y publicar <span aria-hidden="true">→</span></button></div>'
                + "</form>")
        return page(actor, csrf, "Revisá la tarea", body, status, current="new")

    @app.get(f"{base}/pedido", include_in_schema=False)
    def intake_form(request: Request):
        s = session(request)
        if not s:
            return login_page()
        return form_page(*s)

    @app.post(f"{base}/pedido", include_in_schema=False)
    async def intake_post(request: Request):
        s = session(request)
        if not s:
            return expired()
        actor, csrf = s
        raw = await request.body()
        if len(raw) > MAX_INTAKE_BYTES:
            return form_page(actor, csrf, ERRORS["too_big"], status=413)
        fields, files = multipart_files(request.headers.get("content-type", ""), raw)
        if not security.constant_eq(fields.get("csrf", ""), csrf):
            return rejected()
        template = files.get("template")
        material = fields.get("material", "")
        if files.get("material_file"):
            material = intake._decode(files["material_file"][1])
        try:
            d = intake.draft(template[0] if template else "", template[1] if template else b"", material,
                             fields.get("need", ""), (fields.get("cause") or "").strip() or None)
        except intake.IntakeError as exc:
            return form_page(actor, csrf, ERRORS.get(str(exc), str(exc)), fields, 400)
        return review_page(actor, csrf, d)

    @app.post(f"{base}/pedido/publicar", include_in_schema=False)
    async def intake_publish(request: Request):
        s = session(request)
        if not s:
            return expired()
        actor, csrf = s
        try:
            form = await _form(request, multi=True)
        except DomainError as exc:
            return form_page(actor, csrf, exc.message, status=413)
        if not security.constant_eq(form.get("csrf", [""])[0], csrf):
            return rejected()
        try:
            d = json.loads(form.get("draft", [""])[0])
            spec = dict(d["spec"])
        except (ValueError, KeyError, TypeError):
            return form_page(actor, csrf, ERRORS["bad_draft"], status=400)
        title = (form.get("title", [""])[0] or "").strip()
        if title:
            spec["title"] = title
        try:
            spec = intake.keep_checks(spec, [int(k) for k in form.get("keep", []) if k.isdigit()])
            out = await run_in_threadpool(P.publish_task, actor, spec)
        except intake.IntakeError as exc:
            return review_page(actor, csrf, d, ERRORS.get(str(exc), str(exc)), 400)
        except DomainError as exc:
            return review_page(actor, csrf, d, exc.message, exc.status)
        return RedirectResponse(f"{base}/projects/{out['project']['id']}?publicada=1", status_code=303)
