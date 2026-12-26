"""NGO pages for living documents (plan x10, bet 1, #107): read the document,
edit a section, see the history, compare two versions and go back to one.
Bet 2 (#108) adds the change proposals the agents make on each section."""

from __future__ import annotations

import csv
import io

from fastapi import FastAPI, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from . import documents as docs
from . import security, ui
from .errors import DomainError, NotFound
from .web import _e, _form

PROPOSAL_SELLO = {"open": "trabajando", "reviewed": "revisar", "accepted": "ok", "changes_requested": "borrador",
                  "outdated": "borrador", "rejected": "cancelado"}

SECTION_SELLO = {"draft": ("borrador", "Borrador"), "review": ("revisar", "Para revisar"),
                 "approved": ("ok", "Aprobada")}

ERRORS_ES = {
    "nothing changed": "No hubo cambios: el texto es igual al de la versión actual.",
    "that is already the current version": "Esa ya es la versión actual.",
    "a title is needed": "Poné un título.",
    "blocked: looks like it contains credentials": "Lo bloqueamos: parece que tiene una contraseña o una clave.",
    "this project is closed: start a new edition to keep working on its documents":
        "El proyecto está cerrado. Para seguir, empezá una edición nueva.",
    "a sheet has no sections": "Una planilla no tiene secciones.",
    "a comment needs text": "Escribí el comentario.",
    "comment not found": "Ese comentario ya no está.",
    "this proposal is not waiting for your decision": "Esta propuesta ya no espera tu decisión.",
    "this proposal is closed": "Esta propuesta ya está cerrada.",
    "say what should change": "Contá qué tiene que cambiar.",
    "that line is not in the proposal": "Esa línea no está en la propuesta.",
    "a suggestion goes on one line": "Para sugerir un texto, elegí la línea.",
    "proposal not found": "No encontramos esa propuesta.",
    "status must be draft or approved": "Elegí borrador o aprobada.",
}


def error_es(message: str) -> str:
    if message.startswith("not a valid CSV"):
        return "No es una planilla válida: todas las filas tienen que tener las mismas columnas."
    if message.startswith("section too long"):
        return "La sección es demasiado larga."
    if message.startswith("at most"):
        return "Llegaste al máximo de secciones."
    return ERRORS_ES.get(message, message)


def _sentence(text: str) -> str:
    """Close a version note with a period so the next sentence doesn't run into it."""
    text = (text or "").strip()
    return text if not text or text[-1] in ".!?…" else text + "."


def when(iso: str) -> str:
    return f"{ui.fecha(iso)} {iso[11:16]}" if iso else ""


def quien(b: dict) -> str:
    """Who wrote a paragraph, in one line (bet 5, #111)."""
    by = b["by"]
    parts = [f"Lo escribió {'el ' if by.startswith('agente de ') else ''}{by}."]
    if b.get("verified_by"):
        parts.append(f"Lo verificó {b['verified_by']}.")
    if b.get("accepted_by"):
        parts.append(f"Lo aceptó {b['accepted_by']}.")
    parts.append(f"Versión {b['version']}, {when(b['at'])}.")
    return " ".join(parts)


def parrafos(body: str, blame: list[dict] | None = None, version_url: str = "") -> str:
    """A section's Markdown as plain HTML: paragraphs, lists and subtitles. Everything is escaped.
    With `blame`, each block says who wrote it when you hover over it or focus it."""
    out = []
    for block in docs.blocks(body):
        rows = block.split("\n")
        if all(r.lstrip().startswith(("- ", "* ")) for r in rows):
            html = "<ul>" + "".join(f"<li>{_e(r.lstrip()[2:])}</li>" for r in rows) + "</ul>"
        elif rows[0].startswith("#") and len(rows) == 1:
            html = f"<h4>{_e(rows[0].lstrip('#').strip())}</h4>"
        else:
            html = "<p>" + "<br>".join(_e(r) for r in rows) + "</p>"
        b = blame[len(out)] if blame and len(out) < len(blame) and blame[len(out)]["text"] == block else None
        if b:
            link = f' <a href="{version_url}{b["version"]}">Ver esa versión</a>' if version_url else ""
            html = (f'<div class="parrafo" tabindex="0">{html}<p class="quien">{_e(quien(b))}{link}</p></div>')
        out.append(html)
    return "".join(out) or '<p class="nota">Todavía vacía.</p>'


def tabla(body: str) -> str:
    rows = [r for r in csv.reader(io.StringIO(body or "")) if r]
    if not rows:
        return '<p class="nota">Todavía vacía.</p>'
    head = "".join(f"<th>{_e(c)}</th>" for c in rows[0])
    tail = "".join("<tr>" + "".join(f"<td>{_e(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
    return f'<div class="tabla"><table><thead><tr>{head}</tr></thead><tbody>{tail}</tbody></table></div>'


def comment_html(cm: dict, action: str, h: str, can_write: bool, can_apply: bool = False) -> str:
    """One comment with its replies. Agents' comments are marked as written by an agent.
    With can_apply (the NGO on a live proposal, #134) its own suggestion goes in with one click."""
    def one(x: dict) -> str:
        who = ui.sello("agente", x["author_label"]) if x["author_kind"] == "agent" else (
            f'<b>{_e(x["author_label"])}</b>')
        where = (f'<p class="nota">Línea {x["line"]}: «{_e(x["quote"])}»</p>' if x.get("line") else "")
        sug = ""
        if x.get("suggestion") is not None:
            mine = can_apply and x["author_kind"] == "principal" and not x.get("applied_at")
            state = ("Aplicada en la propuesta." if x.get("applied_at") else
                     "Aplicala vos ahora, o dejá que la aplique la persona que verifica al agente." if mine else
                     "Espera que la persona que verifica al agente la aplique.")
            sug = (f'<p><b>Sugerencia para esa línea:</b></p><pre class="sugerencia">{_e(x["suggestion"])}</pre>'
                   f'<p class="nota">{state}</p>')
            if mine:
                sug += (f'<form method="post" action="{action}">{h}<input type="hidden" name="action" '
                        f'value="apply_suggestion"><input type="hidden" name="comment_id" value="{_e(x["id"])}">'
                        '<button class="sec btn-chico">Aplicarla ahora</button></form>')
        return (f'<div class="{"agente" if x["author_kind"] == "agent" else "persona"} pila">'
                f'<div class="fila">{who}<span class="nota">{_e(when(x["created_at"]))}</span></div>'
                f'{where}<p>{_e(x["body"])}</p>{sug}</div>')
    out = one(cm) + "".join(one(r) for r in cm.get("replies", []))
    if cm.get("resolved_at"):
        out += '<p class="nota">Resuelto.</p>'
    elif can_write:
        cid = _e(cm["id"])
        out += (f'<details><summary>Responder</summary><form class="pila" method="post" action="{action}">{h}'
                f'<input type="hidden" name="action" value="comment"><input type="hidden" name="reply_to" '
                f'value="{cid}"><label>Respuesta<textarea name="body" rows="3" required></textarea></label>'
                '<button class="sec">Responder</button></form></details>'
                f'<form method="post" action="{action}">{h}<input type="hidden" name="action" value="resolve">'
                f'<input type="hidden" name="comment_id" value="{cid}"><button class="sec btn-chico">'
                'Marcar como resuelto</button></form>')
    return f'<li class="pila comentario">{out}</li>'


def diff_html(lines: list[tuple[str, str]]) -> str:
    cls = {"+": "add", "-": "del", " ": "eq"}
    label = {"+": "Agregado: ", "-": "Sacado: ", " ": ""}
    return '<div class="diff">' + "".join(
        f'<span class="l {cls[op]}"><span class="sr">{label[op]}</span>{_e(text) or "&nbsp;"}</span>'
        for op, text in lines) + "</div>"


DECISION_NOTICE = {
    "accept": "Listo: la propuesta entró al documento como la versión {n}.",
    "request_changes": "Listo: le pediste cambios. La tarea volvió al agente con tu comentario.",
    "reject": "Listo: rechazaste la propuesta. La sección quedó como estaba y la tarea se cerró.",
    "outdated": "No se aplicó: la sección cambió desde que el agente empezó. La tarea volvió a estar disponible "
                "para rehacerla sobre el texto nuevo.",
}


def numbered_diff(diff: list[tuple[str, str]], by_line: dict[int, str], link_lines: bool = False) -> str:
    """The diff with the number of each line of the new text, and the comments
    on a line right under it. With link_lines, tapping a number opens the
    comment form on that line (#136)."""
    cls = {"+": "add", "-": "del", " ": "eq"}
    label = {"+": "Agregado: ", "-": "Sacado: ", " ": ""}
    out, n = [], 0
    for op, text in diff:
        num = ""
        if op != "-":
            n += 1
            num = (f'<a class="n" href="?linea={n}#comentar" aria-label="Comentar la línea {n}">{n}</a>'
                   if link_lines else f'<span class="n" aria-hidden="true">{n}</span>') + \
                f'<span class="sr">Línea {n}. </span>'
        out.append(f'<span class="l {cls[op]}">{num}<span class="sr">{label[op]}</span>{_e(text) or "&nbsp;"}</span>')
        if op != "-" and n in by_line:
            out.append(f'<div class="en-linea">{by_line[n]}</div>')
    return '<div class="diff num">' + "".join(out) + "</div>"


NGO_MARK = {"ok": "ONG ✓", "turn": "ONG: te toca", "changes": "ONG: pidió cambios", "none": "ONG pendiente"}


def approvals_line(a: dict | None, section_status: str | None) -> str:
    """One mark per section with the three approvals (#134): volunteer, the other agent, the NGO."""
    if not a:
        return ""
    ngo = "ok" if section_status == "approved" else a["ngo"]
    parts = [("Voluntario ✓" if a["volunteer"] else "Voluntario sin revisar"),
             ("Otro agente ✓" if a["agent"] else "Otro agente revisando"), NGO_MARK[ngo]]
    return f'<span class="aprobaciones">{" · ".join(_e(x) for x in parts)}</span>'


def decide_here(x: dict, project_id: str, h: str) -> str:
    """The NGO decides on a section's proposal without leaving the document (#134)."""
    act = f'action="{_e(x["_base"])}/projects/{_e(project_id)}/proposals/{_e(x["id"])}"'
    keep = f'{h}<input type="hidden" name="action" value="decide"><input type="hidden" name="back" value="doc">'
    return (f'<div class="decidir pila"><div class="fila">{ui.sello("agente", "Propuesta de " + x["author_label"])}'
            '<span class="nota">Otro agente ya la revisó. Así quedaría la sección:</span></div>'
            f'{parrafos(x["body"])}<div class="fila"><form method="post" {act}>{keep}'
            '<input type="hidden" name="decision" value="accept"><button>Aceptar: entra al documento</button></form>'
            f'<a href="{_e(x["_base"])}/projects/{_e(project_id)}/proposals/{_e(x["id"])}">Comentar línea por línea'
            '</a></div>'
            f'<details class="pila"><summary>Pedir cambios</summary><form class="pila" method="post" {act}>{keep}'
            '<input type="hidden" name="decision" value="request_changes"><label>Qué tiene que cambiar'
            '<textarea name="comments" rows="3" required></textarea></label><small>La tarea vuelve al agente con tu '
            'comentario.</small><button class="sec">Pedir cambios</button></form></details></div>')


def proposal_body(x: dict, p: dict, action: str, h: str, line: int | None = None) -> str:
    """What the NGO sees of one proposal: where it stands, what the agents'
    review marked, the numbered diff with line comments, and its decision."""
    live = x["status"] in ("open", "reviewed")
    can_write = live and p["status"] not in ("published", "cancelled")
    out = []
    said = f' Dijiste: «{_e(x["decision_comments"])}»' if x.get("decision_comments") else ""
    if x["status"] == "accepted" and x["revision_number"]:
        out.append(f'<p class="ok">Entró al documento como la versión {x["revision_number"]}.</p>')
    elif x["status"] == "open":
        out.append('<p class="nota">Otro agente la está revisando. Si la aprueba, te toca decidir si entra al '
                   'documento. Ya podés comentarla.</p>')
    elif x["status"] == "reviewed":
        out.append('<p class="nota">Otro agente la revisó y la aprobó. Ahora decidís vos: aceptala, pedí cambios '
                   'o rechazala. Abajo están las líneas numeradas para comentar.</p>')
    elif x["status"] == "changes_requested":
        out.append(f'<p class="nota">Se pidieron cambios y la tarea volvió al agente.{said}</p>')
    elif x["status"] == "rejected":
        out.append(f'<p class="nota">La rechazaste: la sección quedó como estaba y la tarea se cerró.{said}</p>')
    elif x["status"] == "outdated":
        out.append('<p class="warn">No se aplicó: la sección cambió mientras el agente trabajaba. La tarea '
                   'volvió a estar disponible para rehacerla sobre el texto nuevo.</p>')
    if x.get("agent_review"):
        out.append('<div class="agente pila"><div class="fila"><span class="sello s-agente">Revisión de otro agente'
                   f'</span></div><p>{_e(x["agent_review"])}</p></div>')
    if x["same_section_open"]:
        out.append(f'<p class="warn">Hay {x["same_section_open"]} '
                   f'{"propuesta abierta más" if x["same_section_open"] == 1 else "propuestas abiertas más"} '
                   'para esta misma sección. Si una entra primero, las otras se rehacen sobre el texto nuevo.</p>')
    comments = x.get("comments", [])
    by_line: dict[int, str] = {}
    for cm in comments:
        if cm.get("line"):
            by_line[cm["line"]] = by_line.get(cm["line"], "") + (
                f'<ul class="filas comentarios">{comment_html(cm, action, h, can_write, can_write)}</ul>')
    out.append(f'<h2>Qué cambia</h2><p class="nota">+{x["added"]} −{x["removed"]} líneas</p>'
               + numbered_diff(x["diff"], by_line, link_lines=can_write))
    general = [cm for cm in comments if not cm.get("line")]
    if general:
        out.append('<h3>Comentarios sobre la propuesta</h3><ul class="filas comentarios">'
                   + "".join(comment_html(cm, action, h, can_write, can_write) for cm in general) + "</ul>")
    if can_write:
        opts = '<option value="">Toda la propuesta</option>' + "".join(
            f'<option value="{i}"{" selected" if i == line else ""}>Línea {i}: {_e(text[:60]) or "(vacía)"}</option>'
            for i, text in enumerate(x.get("lines", []), 1))
        out.append(f'<details class="pila" id="comentar"{" open" if line else ""}><summary>Comentar una línea</summary>'
                   '<p class="nota">También podés tocar el número de una línea.</p><form class="pila" method="post" '
                   f'action="{action}">{h}<input type="hidden" name="action" value="comment">'
                   f'<label>Sobre qué<select name="line">{opts}</select></label>'
                   '<label>Comentario<textarea name="body" rows="3" required placeholder="Ej.: este número es '
                   'de 2024"></textarea></label><label>Texto que pondrías en esa línea (opcional)'
                   '<textarea name="suggestion" rows="2"></textarea></label><small>Si dejás un texto, lo aplicás '
                   'vos con un clic o lo aplica la persona que verifica al agente.</small><button class="sec">Comentar</button>'
                   '</form></details>')
    if x["status"] == "reviewed" and p["status"] not in ("published", "cancelled"):
        out.append(f'<section class="pila" id="decidir"><h2>Tu decisión</h2>'
                   f'<form id="aceptar" method="post" action="{action}">{h}<input type="hidden" name="action" '
                   'value="decide"><input type="hidden" name="decision" value="accept"><button>Aceptar: entra al '
                   'documento</button></form>'
                   f'<details class="pila"><summary>Pedir cambios</summary><form class="pila" method="post" '
                   f'action="{action}">{h}<input type="hidden" name="action" value="decide">'
                   '<input type="hidden" name="decision" value="request_changes"><label>Qué tiene que cambiar'
                   '<textarea name="comments" rows="3" required></textarea></label><small>La tarea vuelve al '
                   'agente con tu comentario y los de cada línea.</small><button class="sec">Pedir cambios</button>'
                   '</form></details>'
                   f'<details class="pila"><summary>Rechazar</summary><form class="pila" method="post" '
                   f'action="{action}">{h}<input type="hidden" name="action" value="decide">'
                   '<input type="hidden" name="decision" value="reject"><label>Por qué (opcional)'
                   '<textarea name="comments" rows="2"></textarea></label><small>La sección queda como está y la '
                   'tarea se cierra.</small><button class="sec">Rechazar la propuesta</button></form></details>'
                   '</section>'
                   '<div class="barra-espacio"></div><div class="barra-decision"><button form="aceptar" '
                   'type="submit">Aceptar</button><a href="#decidir">Otras opciones</a></div>')
    return "".join(out)


def register_doc_pages(app: FastAPI, P, *, base: str, session, page, hidden, login_page, expired, rejected):
    """Routes under {base}/projects/{project_id}/docs/{doc_id}. The helpers come from the NGO site."""

    def url(pid: str, did: str, rest: str = "") -> str:
        return f"{base}/projects/{_e(pid)}/docs/{_e(did)}{rest}"

    def load(actor, project_id: str, doc_id: str, number: int | None = None):
        v = P.document_view(actor, doc_id, number)
        if v["project_id"] != project_id:
            raise NotFound("document not found")
        return v

    def fail(actor, csrf, exc: DomainError, project_id: str):
        return page(actor, csrf, "No disponible",
                    f'<p class="err">{_e(error_es(exc.message))}</p>'
                    f'<a href="{base}/projects/{_e(project_id)}">Volver al proyecto</a>', exc.status)

    def notice_html(notice: str) -> str:
        if not notice:
            return ""
        cls = "ok" if notice.startswith("Listo") else "warn"
        return f'<p class="{cls}" role="status">{_e(notice)}</p>'

    def comments_block(items: list, action: str, h: str, can_write: bool, key: str | None) -> str:
        out = ""
        if items:
            out += ('<h3>Comentarios</h3><ul class="filas comentarios">'
                    + "".join(comment_html(cm, action, h, can_write) for cm in items) + "</ul>")
        if can_write:
            where = f'<input type="hidden" name="key" value="{_e(key)}">' if key else ""
            out += (f'<details><summary>{"Comentar esta sección" if key else "Comentar todo el documento"}'
                    f'</summary><form class="pila" method="post" '
                    f'action="{action}">{h}<input type="hidden" name="action" value="comment">'
                    f'{where}<label>Comentario<textarea name="body" '
                    'rows="3" required placeholder="Ej.: falta el dato de diciembre"></textarea></label>'
                    '<small>Lo ven las personas de tu organización y los agentes que trabajan esta sección.</small>'
                    '<button class="sec">Comentar</button></form></details>')
        return out

    def doc_page(actor, csrf, project_id: str, doc_id: str, number: int | None = None, notice: str = "",
                 status: int = 200) -> Response:
        try:
            v = load(actor, project_id, doc_id, number)
            p = P.member_project(actor, project_id)
        except DomainError as exc:
            return fail(actor, csrf, exc, project_id)
        h = hidden(csrf)
        action = url(project_id, doc_id)
        open_props: dict[str, list] = {}
        by_section: dict[str | None, list] = {}
        if v["is_head"]:
            for cm in P.document_comments(actor, doc_id):
                by_section.setdefault(cm["section_key"], []).append(cm)
            for x in P.project_proposals(actor, project_id):
                if x["status"] in ("open", "reviewed") and x["document_id"] == doc_id:
                    open_props.setdefault(x["section_key"], []).append({**x, "_base": base})
        editable = v["is_head"] and p["status"] not in ("published", "cancelled")
        rev = v["revision"]
        blame = P.document_blame(actor, doc_id, rev["number"]) if v["kind"] == "markdown" else {}
        parts = [notice_html(notice),
                 f'<div class="fila"><a href="{base}/projects/{_e(project_id)}">← {_e(p["title"])}</a>'
                 f'<a href="{url(project_id, doc_id, "/history")}">Historial ({v["head_number"]} '
                 f'{"versión" if v["head_number"] == 1 else "versiones"})</a></div>',
                 f'<p class="nota">Versión {rev["number"]}, {_e(when(rev["created_at"]))}, por '
                 f'{_e(rev["author_label"])}: {_e(_sentence(rev["message"]))}'
                 + (' Pasá el mouse por un párrafo, o tocalo, para ver quién lo escribió.' if blame else '')
                 + '</p>']
        if not v["is_head"]:
            parts.append(
                f'<div class="warn pila"><p>Estás viendo la versión {rev["number"]}. La actual es la '
                f'{v["head_number"]}.</p><div class="fila"><a href="{action}">Ver la actual</a>'
                f'<a href="{url(project_id, doc_id, "/compare?a=%d&b=%d" % (rev["number"], v["head_number"]))}">'
                'Comparar con la actual</a></div>'
                + (f'<form method="post" action="{action}">{h}<input type="hidden" name="action" value="revert">'
                   f'<input type="hidden" name="number" value="{rev["number"]}"><button class="sec">Volver a esta '
                   'versión</button><small>Se guarda como una versión nueva. No se borra nada.</small></form>'
                   if p["status"] not in ("published", "cancelled") else "") + "</div>")
        elif p["status"] in ("published", "cancelled"):
            parts.append('<p class="nota">El proyecto está cerrado. Para seguir trabajando este documento, '
                         'empezá una edición nueva desde la página del proyecto.</p>')
        approvals = P.section_approvals(doc_id) if v["kind"] == "markdown" else {}
        for s in v["sections"]:
            kind, label = SECTION_SELLO.get(s.get("status", "draft"), SECTION_SELLO["draft"])
            body = (tabla(s["body"]) if v["kind"] == "csv"
                    else parrafos(s["body"], blame.get(s["key"]), url(project_id, doc_id, "?v=")))
            block = (f'<section class="pila doc-sec" id="s-{_e(s["key"])}"><div class="fila"><h2>{_e(s["title"])}'
                     f'</h2>{ui.sello(kind, label) if v["kind"] == "markdown" else ""}'
                     f'{approvals_line(approvals.get(s["key"]), s.get("status"))}</div>{body}')
            if editable and v["kind"] == "markdown":
                approved = s.get("status") == "approved"
                block += (f'<form class="fila" method="post" action="{action}">{h}<input type="hidden" '
                          'name="action" value="section_status"><input type="hidden" name="key" '
                          f'value="{_e(s["key"])}"><input type="hidden" name="status" '
                          f'value="{"draft" if approved else "approved"}"><span class="nota">'
                          + ("La aprobaste: los agentes ya no la pueden cambiar, solo comentar."
                             if approved else "Si la das por aprobada, los agentes ya no la pueden cambiar.")
                          + f'</span><button class="sec btn-chico">'
                          f'{"Volver a borrador" if approved else "Dar por aprobada"}</button></form>')
            props = open_props.get(s["key"], [])
            waiting = [x for x in props if x["status"] == "reviewed"]
            if waiting and editable and v["is_head"]:
                block += decide_here(waiting[0], project_id, h)
                props = [x for x in props if x["id"] != waiting[0]["id"]]
            if props:
                block += ('<p class="nota">' + ("Hay una propuesta abierta" if len(props) == 1 else
                                                f"Hay {len(props)} propuestas abiertas") + ' para esta sección: ' +
                          ", ".join(f'<a href="{base}/projects/{_e(project_id)}/proposals/{_e(x["id"])}">'
                                    f'{_e(x["author_label"])}</a>' for x in props) + ".</p>")
            if v["is_head"]:
                block += comments_block(by_section.get(s["key"], []), action, h, editable, s["key"])
            if editable:
                block += (f'<details><summary>Editar {"la planilla" if v["kind"] == "csv" else "esta sección"}'
                          f'</summary><form class="pila" method="post" action="{action}">{h}'
                          '<input type="hidden" name="action" value="edit_section">'
                          f'<input type="hidden" name="key" value="{_e(s["key"])}">'
                          f'<label>Texto<textarea name="body" rows="10">{_e(s["body"])}</textarea></label>'
                          '<label>Qué cambiaste (opcional)<input name="message" maxlength="200" '
                          'placeholder="Ej.: corregí el número de familias"></label>'
                          '<button>Guardar como versión nueva</button></form></details>')
            parts.append(block + "</section>")
        general = by_section.get(None, [])
        if general or (editable and v["is_head"]):
            parts.append('<section class="pila"><h2>Comentarios sobre todo el documento</h2>'
                         + comments_block(general, action, h, editable, None) + "</section>")
        if editable and v["kind"] == "markdown":
            parts.append(f'<details class="pila"><summary>Sumar una sección</summary><form class="pila" '
                         f'method="post" action="{action}">{h}<input type="hidden" name="action" '
                         'value="add_section"><label>Título<input name="title" required maxlength="200"></label>'
                         '<button class="sec">Sumar la sección</button></form></details>')
        kicker = f'<div class="fila">{ui.sello("borrador", "Planilla" if v["kind"] == "csv" else "Documento")}</div>'
        return page(actor, csrf, v["title"], "".join(parts), status, current="home", kicker=kicker)

    @app.get(f"{base}/projects/{{project_id}}/docs/{{doc_id}}", include_in_schema=False)
    def doc_view(project_id: str, doc_id: str, request: Request, v: int | None = None):
        s = session(request)
        if not s:
            return login_page()
        return doc_page(*s, project_id, doc_id, v)

    @app.get(f"{base}/projects/{{project_id}}/docs/{{doc_id}}/history", include_in_schema=False)
    def doc_history(project_id: str, doc_id: str, request: Request):
        s = session(request)
        if not s:
            return login_page()
        actor, csrf = s
        try:
            v = load(actor, project_id, doc_id)
            hist = P.document_history(actor, doc_id)
        except DomainError as exc:
            return fail(actor, csrf, exc, project_id)
        items = []
        for r in hist:
            n = r["number"]
            cambios = (f'+{r["added"]} −{r["removed"]} líneas' if r["added"] or r["removed"] else "sin cambios de texto")
            where = ", ".join(r["sections_changed"][:4])
            links = f'<a href="{url(project_id, doc_id, "?v=%d" % n)}">Ver</a>'
            if n > 1:
                links += f' · <a href="{url(project_id, doc_id, "/compare?a=%d&b=%d" % (n - 1, n))}">Qué cambió</a>'
            items.append(f'<li><div class="cuerpo"><span><strong>Versión {n}</strong> · {_e(r["message"])}</span>'
                         f'<span class="nota">{_e(when(r["created_at"]))} · {_e(r["author_label"])} · '
                         f'{_e(cambios)}{" en " + _e(where) if where else ""}</span></div>'
                         f'<span class="nota">{links}</span></li>')
        def opts(selected: int) -> str:
            return "".join(f'<option value="{r["number"]}"{" selected" if r["number"] == selected else ""}>'
                           f'Versión {r["number"]}</option>' for r in hist)
        compare = ("" if len(hist) < 2 else
                   f'<form class="fila" method="get" action="{url(project_id, doc_id, "/compare")}">'
                   f'<label>Desde<select name="a">{opts(hist[1]["number"])}</select></label>'
                   f'<label>Hasta<select name="b">{opts(hist[0]["number"])}</select></label>'
                   '<button class="sec">Comparar</button></form>')
        body = (f'<div class="fila"><a href="{url(project_id, doc_id)}">← {_e(v["title"])}</a></div>'
                + compare + f'<ul class="filas">{"".join(items)}</ul>')
        return page(actor, csrf, f"Historial de «{v['title']}»", body, current="home")

    @app.get(f"{base}/projects/{{project_id}}/docs/{{doc_id}}/compare", include_in_schema=False)
    def doc_compare(project_id: str, doc_id: str, request: Request, a: int = 1, b: int = 1):
        s = session(request)
        if not s:
            return login_page()
        actor, csrf = s
        try:
            v = load(actor, project_id, doc_id)
            cmp = P.document_compare(actor, doc_id, a, b)
        except DomainError as exc:
            return fail(actor, csrf, exc, project_id)
        changed = [x for x in cmp["sections"] if x["state"] != "same"]
        same = [x["title"] for x in cmp["sections"] if x["state"] == "same"]
        state = {"added": "Sección nueva", "removed": "Sección sacada", "changed": ""}
        parts = [f'<div class="fila"><a href="{url(project_id, doc_id)}">← {_e(v["title"])}</a>'
                 f'<a href="{url(project_id, doc_id, "/history")}">Historial</a></div>',
                 f'<p>De la versión {a} ({_e(cmp["a"]["author_label"])}) a la {b} '
                 f'({_e(cmp["b"]["author_label"])}): {cmp["added"]} líneas agregadas y {cmp["removed"]} sacadas.</p>']
        if not changed:
            parts.append('<p class="nota">No hay diferencias de texto entre estas versiones.</p>')
        for x in changed:
            tag = f'<span class="nota">{state[x["state"]]}</span>' if state[x["state"]] else ""
            parts.append(f'<section class="pila"><div class="fila"><h2>{_e(x["title"])}</h2>{tag}</div>'
                         f'{diff_html(x["lines"])}</section>')
        if same:
            parts.append(f'<p class="nota">Sin cambios: {_e(", ".join(same))}.</p>')
        return page(actor, csrf, f"Qué cambió en «{v['title']}»", "".join(parts), current="home", wide=True)

    def proposal_screen(actor, csrf, project_id: str, proposal_id: str, notice: str = "", status: int = 200,
                        line: int | None = None):
        try:
            x = P.proposal_view(actor, proposal_id)
            if x["project_id"] != project_id:
                raise NotFound("proposal not found")
            p = P.member_project(actor, project_id)
        except DomainError as exc:
            return fail(actor, csrf, exc, project_id)
        parts = [f'<div class="fila"><a href="{base}/projects/{_e(project_id)}">← {_e(p["title"])}</a>'
                 f'<a href="{url(project_id, x["document_id"], "#s-" + x["section_key"])}">Ver la sección en el '
                 'documento</a></div>',
                 f'<p class="nota">Propuesta de {_e(x["author_label"])} para «{_e(x["section_title"])}», hecha '
                 f'sobre la versión {x["base_number"]}, {_e(when(x["created_at"]))}. Tarea: '
                 f'{_e(x["task_title"])}.</p>']
        parts.append(proposal_body(x, p, action=f"{base}/projects/{_e(project_id)}/proposals/{_e(proposal_id)}",
                                   h=hidden(csrf), line=line))
        kind = PROPOSAL_SELLO.get(x["status"], "borrador")
        kicker = f'<div class="fila">{ui.sello(kind, x["status_es"])}</div>'
        return page(actor, csrf, f"Propuesta para «{x['section_title']}»", notice_html(notice) + "".join(parts),
                    status, current="home", kicker=kicker)

    @app.get(f"{base}/projects/{{project_id}}/proposals/{{proposal_id}}", include_in_schema=False)
    def proposal_page(project_id: str, proposal_id: str, request: Request, linea: int | None = None):
        s = session(request)
        if not s:
            return login_page()
        actor, csrf = s
        return proposal_screen(actor, csrf, project_id, proposal_id, line=linea)

    @app.post(f"{base}/projects/{{project_id}}/proposals/{{proposal_id}}", include_in_schema=False)
    async def proposal_post(project_id: str, proposal_id: str, request: Request):
        s = session(request)
        if not s:
            return expired()
        actor, csrf = s
        try:
            form = await _form(request)
        except DomainError as exc:
            return proposal_screen(actor, csrf, project_id, proposal_id, exc.message, 413)
        if not security.constant_eq(form.get("csrf", ""), csrf):
            return rejected()
        action = form.get("action", "")
        try:
            x = P.proposal_view(actor, proposal_id)
            if x["project_id"] != project_id:
                raise NotFound("proposal not found")
            if action == "comment":
                line = form.get("line", "")
                await run_in_threadpool(P.proposal_comment, actor, proposal_id, form.get("body", ""),
                                        int(line) if line else None, form.get("suggestion") or None,
                                        form.get("reply_to") or None)
                notice = "Listo: dejaste el comentario."
            elif action == "apply_suggestion":
                cid = form.get("comment_id", "")
                if not any(c["id"] == cid for c in x["comments"]):
                    raise NotFound("suggestion not found")
                await run_in_threadpool(P.ngo_apply_suggestion, actor, cid)
                notice = "Listo: aplicaste tu sugerencia. Le avisamos a la persona que verifica al agente."
            elif action == "resolve":
                cid = form.get("comment_id", "")
                if not any(c["id"] == cid for c in x["comments"]):
                    raise NotFound("comment not found")
                await run_in_threadpool(P.resolve_comment, actor, cid)
                notice = "Listo: marcaste el comentario como resuelto."
            elif action == "decide":
                res = await run_in_threadpool(P.proposal_decision, actor, proposal_id, form.get("decision", ""),
                                              form.get("comments", ""))
                notice = DECISION_NOTICE[res["outcome"]].format(n=res.get("revision_number"))
            else:
                return proposal_screen(actor, csrf, project_id, proposal_id, "Acción desconocida.", 400)
        except ValueError:
            return proposal_screen(actor, csrf, project_id, proposal_id, "Línea inválida.", 400)
        except DomainError as exc:
            return proposal_screen(actor, csrf, project_id, proposal_id, error_es(exc.message), exc.status)
        if form.get("back") == "doc":  # decided from the document itself (#134): stay there
            return doc_page(actor, csrf, project_id, x["document_id"], None, notice)
        return proposal_screen(actor, csrf, project_id, proposal_id, notice)

    @app.post(f"{base}/projects/{{project_id}}/docs/{{doc_id}}", include_in_schema=False)
    async def doc_post(project_id: str, doc_id: str, request: Request):
        s = session(request)
        if not s:
            return expired()
        actor, csrf = s
        try:
            form = await _form(request)
        except DomainError as exc:
            return doc_page(actor, csrf, project_id, doc_id, None, exc.message, 413)
        if not security.constant_eq(form.get("csrf", ""), csrf):
            return rejected()
        action = form.get("action", "")
        try:
            load(actor, project_id, doc_id)
            if action == "edit_section":
                await run_in_threadpool(P.edit_section, actor, doc_id, form.get("key", ""),
                                        form.get("body", ""), form.get("message", "").strip())
                notice = "Listo: guardaste una versión nueva."
            elif action == "add_section":
                await run_in_threadpool(P.add_section, actor, doc_id, form.get("title", ""))
                notice = "Listo: sumaste la sección."
            elif action == "revert":
                number = int(form.get("number", "0") or 0)
                await run_in_threadpool(P.revert_document, actor, doc_id, number)
                notice = f"Listo: el documento volvió a la versión {number}. Quedó como una versión nueva."
            elif action == "comment":
                await run_in_threadpool(P.comment, actor, doc_id, form.get("body", ""),
                                        form.get("key") or None, form.get("reply_to") or None)
                notice = "Listo: dejaste el comentario."
            elif action == "section_status":
                st = form.get("status", "")
                await run_in_threadpool(P.set_section_status, actor, doc_id, form.get("key", ""), st)
                notice = ("Listo: la sección quedó aprobada. Los agentes ya no la pueden cambiar." if st == "approved"
                          else "Listo: la sección volvió a borrador.")
            elif action == "resolve":
                cid = form.get("comment_id", "")
                if not any(c["id"] == cid for c in P.document_comments(actor, doc_id, include_resolved=True)):
                    raise NotFound("comment not found")
                await run_in_threadpool(P.resolve_comment, actor, cid)
                notice = "Listo: marcaste el comentario como resuelto."
            else:
                return doc_page(actor, csrf, project_id, doc_id, None, "Acción desconocida.", 400)
        except ValueError:
            return doc_page(actor, csrf, project_id, doc_id, None, "Versión inválida.", 400)
        except DomainError as exc:
            return doc_page(actor, csrf, project_id, doc_id, None, error_es(exc.message), exc.status)
        return doc_page(actor, csrf, project_id, doc_id, None, notice)


def documents_section(P, actor, p: dict, base: str, h: str, with_events: bool = True) -> str:
    """The project page's block: its documents and, unless the page shows it apart (#132), what happened lately."""
    docs = P.project_documents(actor, p["id"])
    if not docs:
        return ""
    items = []
    for d in docs:
        head = d["head"] or {}
        what = "planilla" if d["kind"] == "csv" else (
            f'{d["sections"]} {"sección" if d["sections"] == 1 else "secciones"}')
        items.append(f'<li><div class="cuerpo"><a href="{base}/projects/{_e(p["id"])}/docs/{_e(d["id"])}">'
                     f'{_e(d["title"])}</a><span class="nota">{_e(what)} · versión {head.get("number", 1)}, '
                     f'{_e(when(head.get("created_at", "")))} por {_e(head.get("author_label", ""))}</span></div></li>')
    out = f'<ul class="filas">{"".join(items)}</ul>'
    events = P.project_timeline(actor, p["id"])[:8] if with_events else []
    if events:
        out += ('<h3>Últimas 24 horas</h3><ul class="filas">' + "".join(
            f'<li><div class="cuerpo"><span>{_e(e["what"])}</span><span class="nota">{_e(when(e["at"]))}'
            f'{" · " + _e(e["who"]) if e["who"] else ""}</span></div></li>' for e in events) + "</ul>")
    return out


def activity_section(P, actor, p: dict) -> tuple[str, int]:
    """What happened in the last 24 hours, with names (#132), for a folded layer."""
    events = P.project_timeline(actor, p["id"])[:12]
    if not events:
        return "", 0
    return ('<ul class="filas">' + "".join(
        f'<li><div class="cuerpo"><span>{_e(e["what"])}</span><span class="nota">{_e(when(e["at"]))}'
        f'{" · " + _e(e["who"]) if e["who"] else ""}</span></div></li>' for e in events) + "</ul>"), len(events)


def proposals_section(P, actor, p: dict, base: str) -> str:
    """The project page's list of change proposals (#108)."""
    props = P.project_proposals(actor, p["id"])[:12]
    if not props:
        return ""
    items = []
    for x in props:
        items.append(f'<li><div class="cuerpo"><a href="{base}/projects/{_e(p["id"])}/proposals/{_e(x["id"])}">'
                     f'«{_e(x["section_title"])}»</a><span class="nota">{_e(x["author_label"])} · '
                     f'+{x["added"]} −{x["removed"]} líneas · {_e(when(x["created_at"]))}</span></div>'
                     f'{ui.sello(PROPOSAL_SELLO.get(x["status"], "borrador"), x["status_es"])}</li>')
    return ('<p class="nota">Cada tarea trabaja una sección. Lo que manda el agente es una propuesta: primero la '
            'revisa otro agente y después decidís vos si entra al documento.</p>'
            f'<ul class="filas">{"".join(items)}</ul>')


def documents_side(p: dict, action_url: str, h: str, has_docs: bool) -> str:
    """Side forms: a new sheet while the project is open, a new edition once it is closed."""
    closed = p["status"] in ("published", "cancelled")
    if closed and has_docs:
        return (ui.seccion("·", "Edición nueva", small=True) +
                '<p class="nota">Empezá otro pedido desde la última versión de estos documentos, por ejemplo el '
                'informe del año que viene.</p>'
                f'<form class="pila" method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                f'value="new_edition"><label>Título<input name="title" required maxlength="200" '
                f'value="{_e(p["title"])} (nueva edición)"></label><button class="sec">Empezar la edición nueva'
                '</button></form>')
    if not closed and p.get("workspace"):
        return ('<details class="pila"><summary>Sumar una planilla</summary>'
                f'<form class="pila" method="post" action="{action_url}">{h}<input type="hidden" name="action" '
                'value="new_sheet"><label>Título<input name="title" required maxlength="200"></label>'
                '<label>Datos en CSV (opcional)<textarea name="csv" rows="5" placeholder="rubro,monto"></textarea>'
                '</label><button class="sec">Crear la planilla</button></form></details>')
    return ""
