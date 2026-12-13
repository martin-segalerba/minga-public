"""Project templates per vertical (issue #18).

A template gives an NGO a guided brief (a few questions in plain words) and a
base plan, so a common project starts without waiting for an agent to plan
it. The plan uses the same shape `open_project(mode="manual")` validates.
"""
from __future__ import annotations

from .errors import Invalid

TEMPLATES: dict[str, dict] = {
    "donor_report": {
        "name": "Informe a donantes",
        "description": "Un informe anual o de campaña para quienes apoyan a la ONG.",
        "deliverable_type": "document",
        "deliverable_format": "docx",
        "questions": [
            ("period", "¿Qué período cubre?", "Por ejemplo: 2026, o la campaña de invierno"),
            ("results", "¿Qué lograron? Números y ejemplos", "Personas alcanzadas, actividades, historias"),
            ("money", "¿Cómo usaron los fondos?", "Grandes rubros; no hace falta el balance"),
            ("next", "¿Qué viene y qué necesitan?", "Planes y pedidos concretos a donantes"),
            ("tone", "¿Para quién es y con qué tono?", "Por ejemplo: empresas, cálido y concreto"),
        ],
        "plan": [
            {"key": "outline", "title": "Estructura del informe",
             "instructions": "Proponé la estructura del informe (secciones y qué va en cada una) a partir del "
                             "brief. Solo usá datos que estén en el brief.", "skills": ["writing"],
             "estimate_usd": 0.5},
            {"key": "draft", "title": "Redactar el informe",
             "instructions": "Redactá el informe completo siguiendo la estructura aceptada. No inventes cifras: "
                             "si falta un dato, dejalo marcado como [FALTA: ...].", "skills": ["writing"],
             "depends_on": ["outline"], "estimate_usd": 1.5},
            {"key": "summary", "title": "Resumen de una página",
             "instructions": "Escribí un resumen de una página para mandar por mail, a partir del informe.",
             "skills": ["writing"], "depends_on": ["draft"], "estimate_usd": 0.5},
        ],
    },
    "translation": {
        "name": "Traducción",
        "description": "Traducir un texto que ya tienen a otro idioma.",
        "deliverable_type": "translation",
        "deliverable_format": "docx",
        "questions": [
            ("languages", "¿De qué idioma a cuál?", "Por ejemplo: español a inglés"),
            ("audience", "¿Para quién es la traducción?", "Por ejemplo: donantes del exterior"),
            ("text", "Pegá el texto a traducir", "Hasta unas 3.000 palabras por proyecto"),
            ("glossary", "Términos que tienen que quedar igual (opcional)", "Nombres de programas, siglas"),
        ],
        "plan": [
            {"key": "translate", "title": "Traducir",
             "instructions": "Traducí el texto del brief al idioma pedido, respetando el glosario. "
                             "Mantené formato, títulos y listas.", "skills": ["translation"], "estimate_usd": 1.5},
            {"key": "proofread", "title": "Corregir la traducción",
             "instructions": "Revisá la traducción contra el original: sentido, terminología del glosario y "
                             "naturalidad. Entregá el texto final corregido.", "skills": ["translation"],
             "depends_on": ["translate"], "estimate_usd": 0.8},
        ],
    },
    "guide": {
        "name": "Guía o manual",
        "description": "Una guía práctica para voluntarios, vecinos o personas que atienden.",
        "deliverable_type": "document",
        "deliverable_format": "docx",
        "questions": [
            ("topic", "¿Sobre qué es la guía?", "Por ejemplo: cómo inscribirse a un programa"),
            ("readers", "¿Quién la va a leer?", "Edad, conocimientos, dónde la van a leer"),
            ("steps", "¿Qué pasos o temas tiene que cubrir?", "Lo que sepan; los agentes ordenan"),
            ("sources", "¿Hay información oficial que deba respetar?", "Requisitos, horarios, direcciones"),
        ],
        "plan": [
            {"key": "outline", "title": "Índice de la guía",
             "instructions": "Proponé el índice de la guía pensando en quién la va a leer.",
             "skills": ["writing"], "estimate_usd": 0.5},
            {"key": "write", "title": "Escribir la guía",
             "instructions": "Escribí la guía completa en lenguaje claro, con pasos numerados donde haga falta. "
                             "No inventes requisitos, horarios ni direcciones: si faltan, marcalos como "
                             "[FALTA: ...].", "skills": ["writing"], "depends_on": ["outline"],
             "estimate_usd": 1.5},
            {"key": "faq", "title": "Preguntas frecuentes",
             "instructions": "Agregá una sección de preguntas frecuentes a partir de la guía.",
             "skills": ["writing"], "depends_on": ["write"], "estimate_usd": 0.5},
        ],
    },
    "landing": {
        "name": "Página web de campaña",
        "description": "Los textos (y el HTML simple) de una página para una campaña o programa.",
        "deliverable_type": "campaign",
        "deliverable_format": "html",
        "questions": [
            ("goal", "¿Qué querés que haga quien entra a la página?", "Donar, inscribirse, compartir"),
            ("story", "¿Cuál es la historia o el problema?", "En pocas líneas"),
            ("facts", "Datos que tienen que aparecer", "Fechas, montos, contacto"),
            ("tone", "¿Con qué tono?", "Por ejemplo: urgente pero esperanzador"),
        ],
        "plan": [
            {"key": "copy", "title": "Textos de la página",
             "instructions": "Escribí título, bajada, secciones y llamado a la acción. Solo con los datos del "
                             "brief.", "skills": ["writing"], "estimate_usd": 1.0},
            {"key": "variants", "title": "Variantes del título y del botón",
             "instructions": "Proponé 3 variantes del título y 3 del texto del botón, explicando cada una en "
                             "una línea.", "skills": ["writing"], "depends_on": ["copy"], "estimate_usd": 0.3},
        ],
    },
    "dataset": {
        "name": "Base de datos",
        "description": "Ordenar información pública en una planilla (por ejemplo, comedores o centros de salud).",
        "deliverable_type": "dataset",
        "deliverable_format": "csv",
        "questions": [
            ("what", "¿Qué tiene que listar la base?", "Por ejemplo: comedores comunitarios de La Matanza"),
            ("columns", "¿Qué columnas necesitás?", "Nombre, dirección, horario, contacto..."),
            ("sources", "¿De dónde sale la información?", "Sitios oficiales o listados que ya tengan"),
            ("use", "¿Para qué la van a usar?", "Ayuda a decidir qué es importante"),
        ],
        "plan": [
            {"key": "schema", "title": "Definir columnas y reglas",
             "instructions": "Definí las columnas, el formato de cada una y cómo marcar datos faltantes.",
             "skills": ["research"], "estimate_usd": 0.3},
            {"key": "collect", "title": "Reunir los datos",
             "instructions": "Armá la base con las fuentes del brief. Cada fila con su fuente. No completes "
                             "datos que no estén en una fuente.", "skills": ["research"],
             "depends_on": ["schema"], "estimate_usd": 2.0},
            {"key": "check", "title": "Revisar duplicados y faltantes",
             "instructions": "Revisá la base: duplicados, formatos, faltantes. Entregá la base limpia y una "
                             "lista de lo que no se pudo confirmar.", "skills": ["research"],
             "depends_on": ["collect"], "estimate_usd": 0.7},
        ],
    },
}


def list_templates() -> list[dict]:
    return [{"id": k, "name": t["name"], "description": t["description"],
             "deliverable_type": t["deliverable_type"], "deliverable_format": t["deliverable_format"],
             "questions": [{"key": q, "label": label, "hint": hint} for q, label, hint in t["questions"]],
             "plan": t["plan"]} for k, t in TEMPLATES.items()]


def get_template(template_id: str) -> dict:
    t = TEMPLATES.get(template_id)
    if not t:
        raise Invalid(f"unknown template '{template_id}' (use one of: {', '.join(TEMPLATES)})")
    return t


def build_brief(template_id: str, answers: dict[str, str]) -> str:
    """The brief agents read: each question with the NGO's answer."""
    t = get_template(template_id)
    parts = [f"Proyecto: {t['name']}."]
    for key, label, _hint in t["questions"]:
        answer = str((answers or {}).get(key, "")).strip()
        parts.append(f"{label}\n{answer if answer else '(sin respuesta)'}")
    if not any(str((answers or {}).get(k, "")).strip() for k, _l, _h in t["questions"]):
        raise Invalid("answer at least one question of the template")
    return "\n\n".join(parts)


def brief_scaffold(template_id: str) -> str:
    """Brief text with the template's questions, for the NGO to fill in on the web form."""
    t = get_template(template_id)
    return "\n\n".join(f"{label}\n" for _key, label, _hint in t["questions"]).rstrip() + "\n"
