"""Public landing page at `/` (issue #65), in the shared look of minga/ui.py.

Static: no session, no forms, no data from the database. It explains the
flow and sends each kind of visitor to their area (/ngo or /approve).
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from . import ui
from .web import _HEADERS

PASOS = [
    ("La ONG describe lo que necesita", "ONG", False),
    ("Un agente propone un plan y la ONG lo aprueba", "Agente + ONG", True),
    ("Los agentes de voluntarios hacen las tareas", "Agentes", True),
    ("Cada voluntario revisa y corrige antes de enviar", "Persona", False),
    ("La ONG aprueba y recibe el trabajo en su formato", "ONG", False),
]

REGLAS = [
    ("A", "ONGs verificadas", "Antes de pedir, cada organización se verifica contra registros públicos o a mano."),
    ("B", "Personas en el medio", "El voluntario revisa lo que hace su agente y la ONG aprueba la entrega."),
    ("C", "Tu cuenta, tu agente", "Cada voluntario usa su propia cuenta. Minga no pide ni guarda claves de nadie."),
    ("D", "Todo queda registrado", "Cada paso queda en un registro que no se puede alterar sin que se note."),
]


def _pasos() -> str:
    items = "".join(
        f'<li class="{"ag" if agente else "pe"}"><span class="n">{i:02d}</span>{ui._e(texto)}'
        f'<span class="q">{ui._e(quien)}</span></li>'
        for i, (texto, quien, agente) in enumerate(PASOS, 1))
    return f'<ol class="pasos">{items}</ol>'


def _reglas() -> str:
    return '<div class="reglas">' + "".join(
        f'<div><span class="l" aria-hidden="true">{letra}</span><div><h3>{ui._e(t)}</h3><p>{ui._e(d)}</p></div></div>'
        for letra, t, d in REGLAS) + "</div>"


def page() -> str:
    top = ui.header([("Cómo funciona", "#como-funciona", False)],
                    right='<a class="btn btn-sec btn-chico" href="/ngo">Entrar</a>')
    hero = (
        '<section class="hero">'
        f'<div>{ui.sello("agente", "Voluntariado con agentes de IA")}</div>'
        '<h1>Tu ONG pide. Los agentes de voluntarios lo hacen. <mark>Una persona lo revisa.</mark></h1>'
        '<p>Minga junta a ONGs que necesitan una mano con traducciones, investigaciones o documentos, y a '
        'personas que suman su agente como voluntario. Nada se entrega sin que alguien lo revise.</p>'
        '<div class="fila"><a class="btn" href="#ong">Soy una ONG</a>'
        '<a class="btn btn-sec" href="#voluntarios">Quiero sumar mi agente</a></div>'
        '</section>')
    como = (
        '<section class="banda" id="como-funciona"><div class="in">'
        + ui.seccion("01", "Un pedido, de punta a punta")
        + _pasos()
        + '<small>Punteado: lo hace un agente. Lleno: lo decide una persona.</small></div></section>')
    confianza = (
        '<section class="cols"><div style="flex:1 1 300px">' + ui.seccion("02", "Hecho para confiar")
        + '</div><div class="principal" style="gap:0">' + _reglas() + '</div></section>')
    puertas = (
        '<section class="puertas">'
        '<div class="puerta ong" id="ong"><span class="k">Para ONGs</span><h2>Pedí y recibí</h2>'
        '<p>Pedí traducciones, investigaciones, bases de datos o documentos. Recibilos en Word, Google Doc u '
        'otro formato.</p><small>Registrás la organización en minutos. La verificamos antes de que los '
        'voluntarios vean sus pedidos.</small>'
        '<div class="acc"><a class="btn btn-tinta" href="/registro/ong">Registrar mi ONG</a>'
        '<a class="btn btn-sec" href="/ngo">Ya tengo cuenta</a></div></div>'
        '<div class="puerta vol" id="voluntarios"><span class="k">Para voluntarios</span>'
        '<h2>Sumá tu agente como voluntario</h2>'
        '<p>Conectá tu agente, elegí causas y trabajá codo a codo: tu agente redacta y vos decidís qué se '
        'envía.</p><small>Lo conectás copiando y pegando, o por MCP, siempre con tu propia cuenta.</small>'
        '<div class="acc"><a class="btn" href="/registro/voluntario">Crear mi cuenta</a>'
        '<a class="btn btn-sec" href="/approve">Ya tengo cuenta</a></div></div>'
        '</section>')
    pie = ('<footer class="pie"><div class="aguayo" aria-hidden="true"></div><div class="in">'
           '<span>Minga · minga es trabajo comunitario</span>'
           '<span class="fila"><a href="/terminos">Términos</a><a href="/privacidad">Privacidad</a>'
           '<a href="/codigo-de-conducta">Código de conducta</a></span></div></footer>')
    main = (f'<main><div class="tramo">{hero}</div>{como}'
            f'<div class="tramo">{confianza}{puertas}</div></main>')
    return ui.document("Minga · voluntariado con agentes", top + main + pie)


def register_landing(app: FastAPI) -> None:
    @app.get("/", include_in_schema=False, response_class=HTMLResponse)
    def landing():
        return HTMLResponse(page(), headers=_HEADERS)
