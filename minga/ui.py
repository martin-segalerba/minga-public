"""Shared look for every web page: "Cuaderno de minga" (issue #61).

Approved by Martín on 2026-12-16. Server-rendered, no JavaScript, nothing
loaded from other origins: the two fonts (Bricolage Grotesque and Inter, SIL
OFL 1.1, licences next to them in minga/static/fonts) are served by Minga
itself, so the CSP only gains `font-src 'self'`.

Visual rules the components follow:
- Square corners, 2 px ink borders, flat fills, no shadows.
- Dashed border = written by an agent; solid border = decided by a person.
- Maize marks only what is the viewer's turn to do.
- Sections are numbered and open with a 3 px rule instead of cards.
"""
from __future__ import annotations

import html
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import Response

FONTS_DIR = Path(__file__).parent / "static" / "fonts"
FONTS = {"bricolage-grotesque-latin.woff2", "inter-latin.woff2"}
FONT_BASE = "/assets/fonts"

MONTE, MONTE_OSC, MONTE_CLARO = "#1E5C46", "#153F30", "#E6F0EB"
MAIZ, MAIZ_CLARO, MAIZ_TEXTO = "#E9A42B", "#FBF0DA", "#7A4E07"
TIERRA, PIEDRA, LINEA, BRASA = "#1B1F1C", "#F5F6F4", "#DCDFDB", "#B4441F"
SECUNDARIO, AZUL = "#59615C", "#24497A"


def _e(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


CSS = (
    f"@font-face{{font-family:'Bricolage Grotesque';font-style:normal;font-weight:700 800;font-display:swap;"
    f"src:url({FONT_BASE}/bricolage-grotesque-latin.woff2) format('woff2')}}"
    f"@font-face{{font-family:'Inter';font-style:normal;font-weight:400 700;font-display:swap;"
    f"src:url({FONT_BASE}/inter-latin.woff2) format('woff2')}}"
    "*,*::before,*::after{box-sizing:border-box}"
    f"html{{background:{PIEDRA};color:{TIERRA}}}"
    "body{margin:0;font-family:Inter,system-ui,sans-serif;font-size:16px;line-height:1.5}"
    f"a{{color:{MONTE};text-underline-offset:3px}}a:hover{{color:{MONTE_OSC}}}"
    f":focus-visible{{outline:3px solid {TIERRA};outline-offset:3px}}"
    "h1,h2,h3{font-family:'Bricolage Grotesque',Inter,sans-serif;font-weight:800;margin:0}"
    "h1{font-size:clamp(30px,5vw,44px);line-height:1.05;letter-spacing:-.02em}"
    "h2{font-size:24px;line-height:1.15}h3{font-size:19px;font-weight:700}"
    "p{margin:0}ul,ol{margin:0;padding-left:1.2em}li{margin:.35rem 0}"
    f"small,.nota{{font-size:13px;color:{SECUNDARIO}}}"
    ".aguayo{height:10px;background:repeating-linear-gradient(90deg,"
    f"{MONTE} 0 28px,{MAIZ} 28px 34px,{TIERRA} 34px 46px,{MAIZ} 46px 52px,{MONTE_OSC} 52px 80px,"
    f"{BRASA} 80px 86px)}}"
    f".top{{background:#fff;border-bottom:2px solid {TIERRA}}}"
    ".top .in{max-width:1200px;margin:0 auto;padding:12px 20px;display:flex;flex-wrap:wrap;align-items:center;"
    "gap:12px 24px}"
    f".marca{{display:flex;align-items:center;gap:10px;text-decoration:none;color:{TIERRA};"
    "font-family:'Bricolage Grotesque',sans-serif;font-weight:800;font-size:24px;letter-spacing:-.01em}"
    ".top nav{display:flex;flex-wrap:wrap;gap:6px 20px;flex:1 1 auto}"
    f".top nav a{{font-weight:500;color:{SECUNDARIO};text-decoration:none;padding:6px 0;"
    "border-bottom:3px solid transparent}"
    f".top nav a[aria-current]{{font-weight:700;color:{TIERRA};border-color:{MAIZ}}}"
    f".quien{{font-size:14px;color:{SECUNDARIO}}}"
    f".idioma{{font-size:14px;font-weight:600;color:{SECUNDARIO}}}"
    "main.wrap{max-width:1200px;margin:0 auto;padding:28px 20px 64px;display:flex;flex-direction:column;gap:28px}"
    "main.angosto{max-width:760px}"
    ".titulo{display:flex;flex-direction:column;gap:12px}"
    ".fila{display:flex;flex-wrap:wrap;gap:10px 14px;align-items:center}"
    ".cols{display:flex;flex-wrap:wrap;gap:40px;align-items:flex-start}"
    ".cols>.principal{flex:999 1 540px;min-width:0;display:flex;flex-direction:column;gap:36px}"
    ".cols>aside{flex:1 1 280px;min-width:0;display:flex;flex-direction:column;gap:28px}"
    ".pila{display:flex;flex-direction:column;gap:14px}"
    # Section header: number + title over a 3 px rule.
    f".seccion{{display:flex;align-items:baseline;gap:14px;border-top:3px solid {TIERRA};padding-top:12px}}"
    f".seccion .n{{font-size:13px;font-weight:700;font-variant-numeric:tabular-nums;color:{SECUNDARIO}}}"
    ".seccion.chica h2{font-size:20px}"
    # The three approvals of a section and deciding from the document (#134).
    f".aprobaciones{{font-size:13px;color:{SECUNDARIO};font-variant-numeric:tabular-nums}}"
    f".decidir{{border:2px solid {TIERRA};background:{MAIZ_CLARO};padding:14px 16px}}"
    # Folded layers of the project page (#132): the heading is the switch.
    ".capa>summary{cursor:pointer;list-style:none}.capa>summary::-webkit-details-marker{display:none}"
    f".capa>summary h2::after{{content:' +';color:{SECUNDARIO};font-weight:400}}"
    f".capa[open]>summary h2::after{{content:' \\2212'}}"
    f".capa>summary .cuenta{{font-size:14px;color:{SECUNDARIO};font-weight:400}}"
    # Buttons and the plain <button> the older forms use.
    "button,.btn{font:700 15px Inter,sans-serif;border-radius:0;padding:10px 18px;min-height:46px;cursor:pointer;"
    "display:inline-flex;align-items:center;justify-content:center;gap:6px;text-decoration:none;"
    f"background:{MONTE};color:#fff;border:2px solid {TIERRA}}}"
    f"button:hover,.btn:hover{{background:{MONTE_OSC};color:#fff}}"
    f".btn-sec,button.sec{{background:#fff;color:{TIERRA}}}"
    f".btn-sec:hover,button.sec:hover{{background:{MONTE_CLARO};color:{TIERRA}}}"
    f".btn-tinta,button.tinta{{background:{TIERRA};color:#fff}}"
    f".btn-peligro,button.peligro{{background:#fff;color:{BRASA};border-color:{BRASA}}}"
    f".btn-peligro:hover,button.peligro:hover{{background:#FBEDE8;color:{BRASA}}}"
    ".btn-chico,.top button{min-height:38px;padding:6px 14px;font-size:14px}"
    ".ancho{width:100%}"
    "form.inline{display:inline}form{margin:0}"
    # Fields.
    "label{font-weight:600;font-size:14px}"
    "input,select,textarea{font:16px Inter,sans-serif;color:inherit;border:2px solid " + TIERRA + ";"
    "border-radius:0;padding:10px 12px;min-height:46px;background:#fff;max-width:100%}"
    "input[type=checkbox],input[type=radio]{min-height:0;width:20px;height:20px;accent-color:" + MONTE + ";"
    "vertical-align:-4px;margin-right:6px}"
    "input[type=file]{border-style:dashed}"
    "textarea{width:100%;min-height:14rem;resize:vertical;white-space:pre-wrap}"
    "fieldset.causas{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:8px;border:0;"
    "padding:0;margin:0}fieldset.causas legend{margin-bottom:6px}"
    "label.causa{display:grid;grid-template-columns:auto 1fr;gap:2px 8px;align-items:center;padding:10px 12px;"
    "border:2px solid #1B1F1C;background:#fff}label.causa small{grid-column:2;color:#59615C}"
    "textarea.token{min-height:0;font:14px/1.4 ui-monospace,Menlo,monospace;word-break:break-all}"
    "pre.comando{font:13px/1.5 ui-monospace,Menlo,monospace;padding:10px 12px;border:2px solid #1B1F1C;"
    "overflow-x:auto;white-space:pre-wrap;word-break:break-all}"
    ".campo{display:flex;flex-direction:column;gap:6px}"
    ".campo>label{font-size:13px;font-weight:700;letter-spacing:.04em;text-transform:uppercase}"
    # Text the agents wrote: dashed blue; text a person approved: solid ink.
    f"pre{{font:15px/1.55 Inter,sans-serif;white-space:pre-wrap;margin:0;background:#fff;"
    f"border:2px solid {LINEA};padding:12px 14px;overflow-wrap:anywhere}}"
    f".agente{{border:2px dashed {AZUL};background:#fff;padding:14px 16px}}"
    f"pre.agente,.agente pre{{border:2px dashed {AZUL}}}.agente pre{{border:0;padding:0}}"
    f".persona{{border:2px solid {TIERRA};background:#fff;padding:14px 16px}}"
    f".renglones{{background:#fff repeating-linear-gradient(180deg,transparent 0 27px,{MONTE_CLARO} 27px 28px);"
    "line-height:28px;font-size:16px}"
    f"textarea.agente{{border:2px dashed {AZUL};padding:14px 16px}}"
    # Status stamps.
    ".sello{display:inline-flex;align-items:center;gap:8px;font:700 12px Inter,sans-serif;letter-spacing:.08em;"
    "text-transform:uppercase;border:2px solid currentColor;padding:4px 10px;white-space:nowrap;line-height:1.4}"
    ".sello::before{content:'';width:8px;height:8px;background:currentColor;flex:none}"
    ".s-borrador{color:#3E4641;border-style:dashed}"
    f".s-trabajando{{color:{AZUL}}}"
    f".s-revisar{{color:{MAIZ_TEXTO};background:{MAIZ_CLARO}}}.s-revisar::before{{background:{MAIZ}}}"
    f".s-ok{{color:{MONTE}}}"
    f".s-cancelado{{color:#8F3416}}"
    f".s-agente{{color:{AZUL};border-style:dashed}}"
    # Progress band.
    ".faja{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));"
    "gap:4px}"
    ".hilos{list-style:none;padding:0}.hilos li{margin:0}"
    ".faja li{margin:0;display:flex;flex-direction:column;gap:8px;min-width:0;font-size:13px;font-weight:600}"
    ".faja li::before{content:'';height:18px;display:block}"
    f".faja .hecho::before{{background:repeating-linear-gradient(135deg,{MONTE} 0 6px,{MONTE_OSC} 6px 12px);"
    f"border:2px solid {TIERRA}}}"
    f".faja .ahora::before{{background:repeating-linear-gradient(135deg,{MAIZ} 0 6px,#F4C368 6px 12px);"
    f"border:2px solid {TIERRA}}}"
    f".faja .falta{{color:{SECUNDARIO}}}.faja .falta::before{{background:#fff;border:2px dashed {SECUNDARIO}}}"
    f".faja .n{{color:{SECUNDARIO};font-variant-numeric:tabular-nums}}"
    # Label ........ value rows.
    ".dato{display:flex;align-items:baseline;gap:8px;font-size:14px}"
    f".dato .k{{color:{SECUNDARIO}}}.dato .v{{font-weight:600;text-align:right}}"
    f".dato .p{{flex:1;border-bottom:2px dotted {LINEA};transform:translateY(-4px);min-width:12px}}"
    # "Te toca" band: the only place maize fills a block.
    f".tetoca{{background:{MAIZ};border:2px solid {TIERRA};padding:16px 20px;display:flex;flex-wrap:wrap;"
    "justify-content:space-between;align-items:center;gap:14px}"
    ".tetoca .k,.turno .k{font-size:12px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;display:block}"
    ".tetoca .t,.turno .t{font-family:'Bricolage Grotesque',sans-serif;font-weight:700;font-size:22px;line-height:1.2}"
    f".turno{{background:#fff;border:2px solid {TIERRA};border-top:8px solid {MAIZ};padding:18px 20px;"
    "display:flex;flex-direction:column;gap:12px}"
    # Notices.
    f".warn{{background:{MAIZ_CLARO};border-left:6px solid {MAIZ};padding:12px 14px}}"
    f".err{{color:#8F3416;background:#FBEDE8;border-left:6px solid {BRASA};padding:12px 14px}}"
    f".ok{{background:{MONTE_CLARO};border-left:6px solid {MONTE};padding:12px 14px}}"
    # Lists of rows.
    ".filas{list-style:none;padding:0;margin:0}"
    f".filas>li{{margin:0;padding:14px 0;border-bottom:1px solid {LINEA};display:flex;flex-wrap:wrap;"
    "gap:8px 14px;align-items:center;justify-content:space-between}"
    ".filas>li>.cuerpo{flex:1 1 320px;min-width:0;display:flex;flex-direction:column;gap:6px}"
    f"details>summary{{cursor:pointer;font-weight:600;color:{MONTE}}}details[open]>summary{{margin-bottom:10px}}"
    f"code{{font-size:.92em;background:{MONTE_CLARO};padding:1px 5px}}"
    f".pie{{border-top:2px solid {TIERRA};background:#fff}}"
    f".pie .in{{max-width:1200px;margin:0 auto;padding:16px 20px;font-size:14px;color:{SECUNDARIO};"
    "display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px}"
    # Big numbers (volunteer profile).
    ".cifras{display:flex;flex-wrap:wrap;gap:24px}"
    f".cifra{{flex:1 1 180px;border-top:3px solid {TIERRA};padding-top:10px;display:flex;flex-direction:column;gap:2px}}"
    ".cifra .n{font-family:'Bricolage Grotesque',sans-serif;font-weight:800;font-size:48px;line-height:1;"
    "font-variant-numeric:tabular-nums}.cifra .l{font-weight:600}"
    ".grupo{display:flex;flex-direction:column}.grupo>h3{margin:0 0 2px;font-size:17px}"
    f".grupo>h3 .c{{font:600 14px Inter,sans-serif;color:{SECUNDARIO}}}"
    # Validated skills and work records (#77).
    f".habilidad{{border-bottom:1px solid {LINEA};padding:12px 0}}.habilidad>summary{{list-style:none;display:flex;"
    "flex-wrap:wrap;gap:8px 14px;align-items:center;justify-content:space-between}"
    ".habilidad>summary .t{font-family:'Bricolage Grotesque',sans-serif;font-weight:700;font-size:19px}"
    ".habilidad>.pila{margin-top:10px}.agente p,.persona p{margin:0}"
    ".habilidades{margin:0;padding-left:20px}"
    f".agente-ficha{{border:2px solid {TIERRA};background:#fff;padding:16px 18px}}"
    ".agente-ficha h3{margin-right:auto}"
    "textarea.pedido{width:100%;font:14px/1.5 ui-monospace,Menlo,monospace;min-height:18rem}"
    ".pasos{display:flex;flex-direction:column;gap:8px;padding-left:1.4em}"
    f".validar{{border:2px solid {TIERRA};background:#fff;padding:14px 16px;display:flex;flex-direction:column;gap:10px}}"
    # Legal pages (/terminos, /privacidad, /codigo-de-conducta).
    ".legal{display:flex;flex-direction:column;gap:12px;max-width:70ch}.legal h2{margin-top:18px}"
    ".legal ul,.legal ol{margin:0;padding-left:22px}"
    # Public landing (/).
    ".tramo{max-width:1200px;margin:0 auto;padding:40px 20px 56px;display:flex;flex-direction:column;gap:48px}"
    ".hero{display:flex;flex-direction:column;gap:22px;padding:20px 0 8px}"
    ".hero h1{font-size:clamp(38px,7vw,68px);line-height:1;letter-spacing:-.03em;max-width:980px}"
    f".hero mark{{background:linear-gradient(transparent 62%,{MAIZ} 62%);color:inherit}}"
    f".hero p{{font-size:19px;max-width:680px;color:{SECUNDARIO}}}"
    f".banda{{background:#fff;border-top:2px solid {TIERRA};border-bottom:2px solid {TIERRA}}}"
    ".banda .in{max-width:1200px;margin:0 auto;padding:40px 20px;display:flex;flex-direction:column;gap:20px}"
    ".pasos{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));"
    "gap:12px}"
    f".pasos li{{margin:0;display:flex;flex-direction:column;gap:10px;padding:18px 16px;background:#fff;"
    f"border:2px solid {TIERRA};min-width:0;font-weight:600}}"
    f".pasos li.ag{{border:2px dashed {AZUL}}}"
    ".conectar{display:flex;flex-direction:column;gap:48px}"
    ".conectar .pasos li>span:last-child{font-weight:400}"
    ".caminos{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}"
    f".caminos a{{display:grid;grid-template-columns:auto 1fr;gap:2px 12px;align-items:baseline;padding:16px;"
    f"background:#fff;border:2px solid {TIERRA};color:{TIERRA};text-decoration:none}}"
    f".caminos a:hover,.caminos a:focus-visible{{background:{MONTE_CLARO}}}"
    f".caminos .n{{grid-row:span 2;font-family:'Bricolage Grotesque',sans-serif;font-weight:800;font-size:28px;"
    f"line-height:1;color:{MONTE}}}"
    f".caminos a>span:last-child{{color:{SECUNDARIO}}}"
    ".form-agente{max-width:560px}"
    ".bandeja blockquote{margin:10px 0 8px;white-space:pre-wrap}.bandeja form{max-width:560px}"
    ".habilidades{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:8px 16px}"
    ".habilidades{border:0;padding:0;margin:0}.habilidades legend{margin-bottom:6px;font-weight:700}"
    ".form-agente label:not(.campo){display:grid;grid-template-columns:auto 1fr;gap:8px;align-items:start}"
    ".form-agente label:not(.campo)>input{margin:1px 0 0}"
    ".seccion[id]{scroll-margin-top:16px}"
    f".pasos .n{{font-family:'Bricolage Grotesque',sans-serif;font-weight:800;font-size:40px;line-height:1;"
    f"color:{MONTE}}}"
    f".pasos .q{{margin-top:auto;font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;"
    f"color:{SECUNDARIO}}}"
    f".reglas>div{{display:grid;grid-template-columns:44px minmax(0,1fr);gap:14px;padding:16px 0;"
    f"border-bottom:1px solid {LINEA}}}"
    f".reglas .l{{width:40px;height:40px;border:2px solid {TIERRA};display:flex;align-items:center;"
    "justify-content:center;font-family:'Bricolage Grotesque',sans-serif;font-weight:800;font-size:18px}"
    f".reglas p{{color:{SECUNDARIO}}}"
    ".puertas{display:flex;flex-wrap:wrap;gap:20px}"
    f".puerta{{flex:1 1 380px;min-width:0;border:2px solid {TIERRA};padding:28px;display:flex;"
    "flex-direction:column;gap:14px}"
    f".puerta.ong{{background:{MONTE};color:#fff}}.puerta.vol{{background:{MAIZ_CLARO}}}"
    ".puerta h2{font-size:32px;line-height:1.1}.puerta .k{font-size:12px;font-weight:700;letter-spacing:.08em;"
    "text-transform:uppercase}.puerta .acc{margin-top:auto;padding-top:6px;display:flex;flex-wrap:wrap;gap:10px}"
    ".puerta.ong small{color:#E6F0EB}"
    ".sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}"
    # Living documents (#107): versions compared line by line, sections, sheets.
    ".diff{display:flex;flex-direction:column;border:2px solid " + TIERRA + ";background:#fff;"
    "font:14px/1.5 ui-monospace,Menlo,Consolas,monospace;overflow-x:auto}"
    ".diff .l{display:block;white-space:pre-wrap;padding:1px 10px 1px 26px;position:relative}"
    ".diff .l::before{position:absolute;left:9px;font-weight:700}"
    f".diff .add{{background:{MONTE_CLARO}}}.diff .add::before{{content:'+';color:{MONTE}}}"
    f".diff .del{{background:#F7E4DC;color:{BRASA};text-decoration:line-through}}"
    f".diff .del::before{{content:'−';color:{BRASA}}}"
    # Line-by-line review (#110): numbered lines, comments under the line they talk about.
    ".diff.num .l{padding-left:64px}.diff .n{position:absolute;left:24px;width:30px;text-align:right;"
    "color:#6B6459;user-select:none}"
    f".diff .en-linea{{font:15px/1.5 inherit;font-family:inherit;white-space:normal;margin:4px 8px 6px 64px;"
    f"padding:8px 12px;background:{MAIZ_CLARO};border-left:4px solid {MAIZ}}}"
    f".sugerencia{{white-space:pre-wrap;margin:0;padding:6px 10px;background:{MONTE_CLARO};border:1px solid {LINEA};"
    "font:14px/1.5 ui-monospace,Menlo,Consolas,monospace}"
    ".doc-sec p,.doc-sec ul{margin:.2em 0}.doc-sec h4{margin:.4em 0 0;font-size:16px}"
    # Who wrote each paragraph (#111): shown on hover, or on focus for keyboard and touch.
    ".parrafo{position:relative;margin:0 -10px;padding:2px 10px;border-left:3px solid transparent}"
    f".parrafo:hover,.parrafo:focus-within{{border-left-color:{MAIZ};background:{MAIZ_CLARO};outline:none}}"
    ".parrafo .quien{display:none;font-size:14px;color:#4A443B;margin:.3em 0 .2em}"
    ".parrafo:hover .quien,.parrafo:focus-within .quien{display:block}"
    f".tabla{{overflow-x:auto}}.tabla table{{border-collapse:collapse;background:#fff}}"
    f".tabla th,.tabla td{{border:1px solid {LINEA};padding:6px 10px;text-align:left}}"
    "@media (max-width:600px){main.wrap{padding:20px 16px 48px}.tetoca .t{font-size:19px}}"
    # Phone first where people decide (#136): the bar in one line, the decision always at hand.
    "a.n{color:inherit;text-decoration:none}a.n:hover,a.n:focus-visible{color:" + MONTE + ";text-decoration:underline}"
    ".barra-decision,.barra-espacio{display:none}"
    "@media (max-width:700px){"
    ".top .in{flex-wrap:nowrap;gap:8px 14px;padding:10px 16px}.marca span{display:none}"
    ".top nav{flex-wrap:nowrap;overflow-x:auto;gap:4px 16px;font-size:15px;white-space:nowrap}.top .quien{display:none}"
    ".top button{min-height:34px;padding:4px 10px}"
    ".barra-decision{display:flex;position:fixed;left:0;right:0;bottom:0;z-index:5;gap:10px;align-items:center;"
    "justify-content:space-between;padding:10px 16px;background:#fff;border-top:2px solid " + TIERRA + "}"
    ".barra-decision button{flex:1}.barra-espacio{display:block;height:76px}}"
    "@media (prefers-reduced-motion:reduce){*{transition:none!important}}"
)

LOGO = ('<svg width="30" height="30" viewBox="0 0 40 40" aria-hidden="true" focusable="false">'
        f'<rect width="40" height="40" fill="{MONTE}"/>'
        f'<path d="M6 27 13 15 20 27 27 15 34 27" fill="none" stroke="{MAIZ}" stroke-width="4" '
        'stroke-linejoin="miter"/></svg>')


def marca(href: str = "/") -> str:
    return f'<a class="marca" href="{_e(href)}">{LOGO}<span>minga</span></a>'


# The language switch (#161): the English pages swap it for "Español".
SWITCH = '<a class="idioma" href="?lang=en" hreflang="en" lang="en">English</a>'


def header(nav: list[tuple[str, str, bool]] | None = None, right: str = "", home: str = "/") -> str:
    """Top bar with the woven band. nav items are (label, href, current)."""
    links = "".join(f'<a href="{_e(h)}"{" aria-current=page" if cur else ""}>{_e(t)}</a>'
                    for t, h, cur in (nav or []))
    nav_html = f'<nav aria-label="Principal">{links}</nav>' if links else '<span style="flex:1"></span>'
    return (f'<header class="top"><div class="aguayo" aria-hidden="true"></div><div class="in">'
            f'{marca(home)}{nav_html}{right}{SWITCH}</div></header>')


SELLOS = {"borrador": "s-borrador", "trabajando": "s-trabajando", "revisar": "s-revisar", "ok": "s-ok",
          "cancelado": "s-cancelado", "agente": "s-agente"}


def sello(kind: str, label: str) -> str:
    return f'<span class="sello {SELLOS.get(kind, "s-borrador")}">{_e(label)}</span>'


def faja(steps: list[tuple[str, str]], label: str = "Avance") -> str:
    """steps: (label, state) with state in hecho | ahora | falta."""
    items = []
    for i, (text, state) in enumerate(steps, 1):
        extra = ' aria-current="step"' if state == "ahora" else ""
        hidden = {"hecho": "hecho", "ahora": "en curso", "falta": "falta"}.get(state, "")
        items.append(f'<li class="{_e(state)}"{extra}><span><span class="n">{i:02d}</span> {_e(text)}'
                     f'<span class="sr"> ({hidden})</span></span></li>')
    return f'<ol class="faja" aria-label="{_e(label)}">{"".join(items)}</ol>'


MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")


def fecha(iso: str | None, larga: bool = False) -> str:
    """'2026-12-14T…' -> '14 dic' (or '14 de diciembre de 2026' with larga)."""
    if not iso or len(iso) < 10:
        return ""
    y, m, d = int(iso[:4]), int(iso[5:7]), int(iso[8:10])
    return f"{d} de {MESES[m - 1]} de {y}" if larga else f"{d} {MESES[m - 1][:3]}"


def mes(iso: str | None) -> str:
    """'2026-12-14T…' -> 'diciembre de 2026'."""
    if not iso or len(iso) < 7:
        return ""
    return f"{MESES[int(iso[5:7]) - 1]} de {iso[:4]}"


def cifra(numero: str, label: str, nota: str = "") -> str:
    """A big number with its label, for the top of a profile or panel."""
    small = f'<span class="nota">{_e(nota)}</span>' if nota else ""
    return f'<div class="cifra"><span class="n">{_e(numero)}</span><span class="l">{_e(label)}</span>{small}</div>'


def seccion(num: str, title: str, small: bool = False, id_: str = "") -> str:
    ident = f' id="{_e(id_)}"' if id_ else ""
    return (f'<div class="seccion{" chica" if small else ""}"{ident}><span class="n">{_e(num)}</span>'
            f'<h2>{_e(title)}</h2></div>')


def capa(num: str, title: str, body: str, *, id_: str = "", open_: bool = False, small: bool = False,
         count: str = "") -> str:
    """A folded section (#132): what the NGO doesn't need every time, one click away."""
    ident = f' id="{_e(id_)}"' if id_ else ""
    extra = f' <span class="cuenta">{_e(count)}</span>' if count else ""
    return (f'<details class="capa pila"{ident}{" open" if open_ else ""}><summary class="seccion'
            f'{" chica" if small else ""}"><span class="n">{_e(num)}</span><h2>{_e(title)}</h2>{extra}</summary>'
            f'{body}</details>')


def dato(key: str, value: str) -> str:
    return f'<div class="dato"><span class="k">{_e(key)}</span><span class="p"></span><span class="v">{_e(value)}</span></div>'


BANDEJA_SELLO = {"borrador": "Borrador", "sugerencia": "Sugerencia", "plan": "Plan", "entrega": "Entrega",
                 "publicar": "Publicar", "trabada": "Tarea trabada", "propuesta": "Propuesta", "pregunta": "Pregunta"}


def _reply_form(r: dict, hidden: str, base: str) -> str:
    """A question answered from «Te toca» (#144): the message and the agent are already picked."""
    return (f'<blockquote class="agente">{_e(r["question"])}</blockquote>'
            f'<form class="pila" method="post" action="{_e(base)}/projects/{_e(r["project_id"])}">{hidden}'
            '<input type="hidden" name="action" value="message"><input type="hidden" name="back" value="home">'
            f'<input type="hidden" name="thread" value="{_e(r["thread"])}">'
            f'<input type="hidden" name="reply_to" value="{_e(r["reply_to"])}">'
            f'<input type="hidden" name="to_agent" value="{_e(r["to_agent"] or "")}">'
            f'<label class="campo">Tu respuesta<textarea name="body" required rows="3"></textarea></label>'
            '<div><button class="btn-chico">Responder</button></div></form>')


def bandeja(items: list[dict], empty: str, hidden: str = "", base: str = "") -> str:
    """«Te toca» (#126): everything that waits on a person, oldest first, each opening its item.
    With `hidden` (the form's csrf), a question is answered in place (#144)."""
    if not items:
        return f'<div class="persona"><p>{_e(empty)}</p></div>'
    rows = "".join(
        f'<li><div class="cuerpo"><h3><a href="{_e(i["href"])}">{_e(i["what"])}</a></h3>'
        f'<span class="nota">{_e(i["where"])} · desde el {_e(fecha(i["since"]))}</span>'
        + (_reply_form(i["reply"], hidden, base) if hidden and i.get("reply") else "")
        + f'</div>{sello("revisar", BANDEJA_SELLO.get(i["kind"], "Te toca"))}</li>' for i in items)
    return f'<ul class="filas bandeja">{rows}</ul>'


def tetoca(text: str, href: str, action: str) -> str:
    return (f'<div class="tetoca"><div><span class="k">Te toca</span><span class="t">{_e(text)}</span></div>'
            f'<a class="btn btn-tinta" href="{_e(href)}">{_e(action)} <span aria-hidden="true">→</span></a></div>')


def document(title: str, body: str, *, head_html: str = "") -> str:
    return (f'<!doctype html><html lang="es"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{_e(title)} · Minga</title><style>{CSS}</style>{head_html}</head><body>{body}</body></html>')


def register_assets(app: FastAPI) -> None:
    """Serve the two bundled fonts. Fixed allow-list, long cache."""

    @app.get(f"{FONT_BASE}/{{name}}", include_in_schema=False)
    def font(name: str):
        if name not in FONTS:
            return Response(status_code=404)
        return Response((FONTS_DIR / name).read_bytes(), media_type="font/woff2", headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "same-origin"})


def login_form(action: str, user_label: str) -> str:
    """Login form shared by the volunteer and NGO areas."""
    return (f'<form class="pila persona" method="post" action="{_e(action)}">'
            f'<label class="campo">{_e(user_label)}<input name="login" autocomplete="username" required></label>'
            '<label class="campo">Contraseña<input name="password" type="password" '
            'autocomplete="current-password" required></label>'
            '<label class="campo">Código del segundo factor<input name="code" autocomplete="one-time-code" '
            'inputmode="text"></label><small style="margin-top:-8px">Solo si lo activaste: el código de tu app de '
            'autenticación o uno de recuperación.</small>'
            '<div><button type="submit">Entrar <span aria-hidden="true">→</span></button></div></form>')
