"""Constancia de voluntariado (issue #84).

The volunteer issues it from the web: a PDF with the tasks the NGOs
accepted, the organizations and the skills they validated, and a code that
anyone can check at /constancia. What it says is frozen when it is issued; the
volunteer can void it, and the public page then says so. Projects that are not
public show only the organization, never a title.
"""
from __future__ import annotations

import html
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from . import pdf, ui
from .labels import habilidad
from .errors import DomainError, NotFound
from .platform import Platform


def _e(value) -> str:
    return html.escape(str(value), quote=True)


ERRORS_ES = {
    "nothing to certify yet: an NGO has to accept a delivery first":
        "Todavía no hay nada para certificar: aparece cuando una ONG acepta una entrega tuya.",
    "certificate not found": "No encontramos una constancia con ese código.",
}

INTRO = ("Minga deja constancia de que {name} hizo estas tareas como parte del voluntariado de Minga, junto con "
         "su agente de inteligencia artificial, y de que las ONGs las revisaron y las aceptaron.")


def _es(message: str) -> str:
    if message.startswith("you have") and "certificates in force" in message:
        return "Tenés muchas constancias vigentes. Anulá alguna antes de sacar otra."
    return ERRORS_ES.get(message, message)


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _task_line(t: dict) -> str:
    what = ("Tarea de un proyecto reservado" if t["reserved"]
            else f"{t['title']} (proyecto «{t['project']}»)")
    return f"{ui.fecha(t['accepted_at'], larga=True)} · {t['organization']} · {what}"


def _skill_line(sk: dict) -> str:
    line = (f"{habilidad(sk['skill'])}: validada por {_plural(sk['orgs'], 'ONG', 'ONGs')} en "
            f"{_plural(sk['tasks'], 'tarea', 'tareas')}")
    ch = sk.get("change")  # certificates issued before #111 have none
    if ch:
        line += f". Por ejemplo, la sección «{ch['section']}» de «{ch['document']}», versión {ch['version']}"
    return line


def _doc_line(name: str, d: dict) -> str:
    where = f"«{d['document']}»" if d["document"] else "un documento reservado"
    return (f"{_plural(d['paragraphs'], 'párrafo', 'párrafos')} de {name} "
            f"{'está' if d['paragraphs'] == 1 else 'están'} en {where}, de {d['organization']}.")


def _numbers(tot: dict) -> str:
    parts = [_plural(tot["tasks"], "tarea aceptada", "tareas aceptadas"),
             _plural(tot["organizations"], "ONG", "ONGs"),
             _plural(tot["countries"], "país", "países")]
    if tot.get("reviews"):  # certificates issued before #99 have no count
        parts.append(_plural(tot["reviews"], "revisión hecha", "revisiones hechas"))
    return " · ".join(parts)


def certificate_pdf(cert: dict, verify_url: str) -> bytes:
    d, code = cert["data"], cert["code"]
    blocks = [("h1", "Constancia de voluntariado"),
              ("p", INTRO.format(name=d["name"])),
              ("p", f"En Minga desde {ui.mes(d['since'])}. Emitida el {ui.fecha(d['issued_at'], larga=True)}."),
              ("h2", "En números"), ("p", _numbers(d["totals"]))]
    if d["skills"]:
        blocks.append(("h2", "Habilidades que validaron las ONGs"))
        blocks += [("p", _skill_line(sk)) for sk in d["skills"]]
    if d.get("documents"):
        blocks.append(("h2", "Lo que quedó publicado"))
        blocks += [("p", _doc_line(d["name"], x)) for x in d["documents"]]
    blocks.append(("h2", "Tareas aceptadas"))
    blocks += [("p", _task_line(t)) for t in d["tasks"]]
    if any(t["reserved"] for t in d["tasks"]):
        blocks.append(("small", "Los proyectos reservados son internos o tienen datos personales: la constancia "
                                "solo nombra a la ONG."))
    blocks += [("rule", ""),
               ("b", f"Código de verificación: {code}"),
               ("small", f"Cualquiera puede verificar esta constancia en {verify_url} con ese código. "
                         "Si la persona la anuló, la página lo dice.")]
    return pdf.build(blocks, title=f"Constancia de voluntariado de {d['name']}", footer=f"Minga · {code}")


def certificate_html(cert: dict) -> str:
    d = cert["data"]
    if cert["valid"]:
        stamp = ui.sello("ok", "Vigente")
        state = f'<p class="ok" role="status">Esta constancia es válida. La emitió Minga el ' \
                f'{_e(ui.fecha(cert["created_at"], larga=True))}.</p>'
    else:
        stamp = ui.sello("cancelado", "Anulada")
        state = (f'<p class="err" role="alert">Esta constancia fue anulada el '
                 f'{_e(ui.fecha(cert["revoked_at"], larga=True))}. Ya no vale.</p>')
    skills = "".join(f"<li>{_e(_skill_line(sk))}</li>" for sk in d["skills"])
    tasks = "".join(f"<li>{_e(_task_line(t))}</li>" for t in d["tasks"])
    published = "".join(f"<li>{_e(_doc_line(d['name'], x))}</li>" for x in d.get("documents") or [])
    return (state + f'<div class="fila"><h2>{_e(d["name"])}</h2>{stamp}</div>'
            f'<p>{_e(INTRO.format(name=d["name"]))}</p>'
            + ui.dato("Código", cert["code"]) + ui.dato("En Minga desde", ui.mes(d["since"]))
            + ui.dato("En números", _numbers(d["totals"]))
            + (ui.seccion("01", "Habilidades que validaron las ONGs") + f"<ul>{skills}</ul>" if skills else "")
            + (ui.seccion("02", "Lo que quedó publicado") + f"<ul>{published}</ul>" if published else "")
            + ui.seccion("03", "Tareas aceptadas") + f"<ul>{tasks}</ul>"
            + '<p class="nota">Lo que dice la constancia es lo que había cuando se emitió. Los proyectos reservados '
              'solo nombran a la ONG.</p>')


def _lookup_form(value: str = "", error: str = "") -> str:
    err = f'<p class="err" role="alert">{_e(error)}</p>' if error else ""
    return (err + '<p>Escribí el código que figura al pie de la constancia.</p>'
            '<form class="fila" method="get" action="/constancia"><label class="campo">Código'
            f'<input name="codigo" required value="{_e(value)}" placeholder="MNG-XXXXX-XXXXX" '
            'autocapitalize="characters" spellcheck="false"></label><button>Verificar</button></form>')


def own_body(certs: list[dict], can_issue: bool, csrf: str, notice: str = "", error: str = "") -> str:
    out = []
    if notice:
        out.append(f'<p class="ok" role="status">{_e(notice)}</p>')
    if error:
        out.append(f'<p class="err" role="alert">{_e(error)}</p>')
    out.append('<p>Un PDF con las tareas que aceptaron las ONGs, las ONGs y las habilidades que validaron. Trae un '
               'código para que cualquiera lo verifique en Minga. De los proyectos reservados solo figura la ONG.</p>')
    if can_issue:
        out.append(f'<form method="post" action="/approve/constancia"><input type="hidden" name="csrf" '
                   f'value="{_e(csrf)}"><input type="hidden" name="action" value="issue">'
                   '<button>Sacar una constancia nueva <span aria-hidden="true">→</span></button></form>')
    else:
        out.append('<p class="nota">Vas a poder sacarla cuando una ONG acepte una entrega tuya.</p>')
    if certs:
        out.append(ui.seccion("01", "Tus constancias"))
        for c in certs:
            d = c["data"]
            if c["revoked_at"]:
                stamp = ui.sello("cancelado", "Anulada")
                actions = ""
            else:
                stamp = ui.sello("ok", "Vigente")
                actions = (f'<a class="btn btn-chico" href="/approve/constancia/{_e(c["code"])}.pdf">Bajar PDF</a>'
                           f'<form method="post" action="/approve/constancia"><input type="hidden" name="csrf" '
                           f'value="{_e(csrf)}"><input type="hidden" name="action" value="revoke">'
                           f'<input type="hidden" name="code" value="{_e(c["code"])}">'
                           '<button class="sec btn-chico">Anular</button></form>')
            out.append(f'<div class="persona pila"><div class="fila"><b>{_e(c["code"])}</b>{stamp}</div>'
                       + ui.dato("Emitida", ui.fecha(c["created_at"], larga=True))
                       + ui.dato("Incluye", _numbers(d["totals"]))
                       + f'<div class="fila">{actions}<a href="/constancia/{_e(c["code"])}">Ver cómo la ve otra '
                         'persona</a></div></div>')
    return "".join(out)


def register_certificate_web(app: FastAPI, P: Platform, *, session: Callable, page: Callable,
                             public_page: Callable, form_reader: Callable, check_csrf: Callable,
                             login_page: Callable):
    verify_url = P.mail.base_url.rstrip("/") + "/constancia"

    def show(actor, csrf, notice: str = "", error: str = "", status: int = 200):
        can_issue = bool(P.volunteer_profile(actor)["totals"]["tasks_accepted"])
        return page(actor, csrf, "Tu constancia", own_body(P.my_certificates(actor), can_issue, csrf, notice, error),
                    status, current="perfil")

    @app.get("/approve/constancia", include_in_schema=False)
    def own_page(request: Request):
        s = session(request)
        return show(*s) if s else login_page()

    @app.post("/approve/constancia", include_in_schema=False)
    async def own_post(request: Request):
        s = session(request)
        if not s:
            return login_page("Tu sesión venció. Entrá de nuevo.", 403)
        actor, csrf = s
        form = await form_reader(request)
        if not check_csrf(form, csrf):
            return show(actor, csrf, error="El formulario venció. Probá de nuevo.", status=403)
        try:
            if form.get("action") == "revoke":
                c = await run_in_threadpool(P.revoke_certificate, actor, form.get("code", ""))
                return show(actor, csrf, notice=f"Anulaste la constancia {c['code']}. Quien la verifique va a ver "
                                                "que ya no vale.")
            c = await run_in_threadpool(P.issue_certificate, actor)
        except DomainError as exc:
            return show(actor, csrf, error=_es(exc.message), status=exc.status)
        return RedirectResponse(f"/approve/constancia/{c['code']}.pdf", status_code=303)

    @app.get("/approve/constancia/{code}.pdf", include_in_schema=False)
    def own_pdf(code: str, request: Request):
        s = session(request)
        if not s:
            return login_page()
        cert = next((c for c in P.my_certificates(s[0]) if c["code"] == code), None)
        if not cert:
            return show(*s, error=_es("certificate not found"), status=404)
        return Response(certificate_pdf(cert, verify_url), media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="constancia-minga-{code}.pdf"',
            "Cache-Control": "no-store"})

    @app.get("/constancia", include_in_schema=False)
    def lookup(codigo: str = ""):
        if not codigo:
            return public_page("Verificar una constancia", _lookup_form())
        try:
            cert = P.certificate(codigo)
        except NotFound:
            return public_page("Verificar una constancia", _lookup_form(codigo, _es("certificate not found")), 404)
        return RedirectResponse(f"/constancia/{cert['code']}", status_code=303)

    @app.get("/constancia/{code}", include_in_schema=False)
    def verify(code: str):
        try:
            cert = P.certificate(code)
        except NotFound:
            return public_page("Verificar una constancia", _lookup_form(code, _es("certificate not found")), 404)
        return public_page("Constancia de voluntariado", certificate_html(cert))
