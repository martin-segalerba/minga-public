"""Words Minga shows people: plurals, skill names and the titles of tasks
Minga builds itself. Pure functions, so the platform and the pages share them."""
from __future__ import annotations


def plural(n: int, one: str, many: str) -> str:
    """'1 tarea entregada' / '3 tareas entregadas': the word only, no number."""
    return one if n == 1 else many


# What the NGO gets, in its words (#130), for the volunteer too (#138).
FORMAT_WORDS = {"docx": "un archivo de Word", "google_doc": "un documento de Google Docs", "html": "una página web",
                "text": "texto sin formato", "markdown": "texto con formato simple", "csv": "una planilla",
                "json": "datos para otro sistema"}


def formato(key: str) -> str:
    return FORMAT_WORDS.get(str(key or "").lower(), str(key or ""))


SKILL_LABEL = {"writing": "Redacción", "research": "Investigación", "translation": "Traducción",
               "review": "Revisión", "planning": "Planificación", "integration": "Integración"}


def habilidad(key: str) -> str:
    """The Spanish label for a skill key. Free text an agent wrote stays as it came."""
    k = str(key).strip()
    return SKILL_LABEL.get(k.lower(), k[:1].upper() + k[1:])


_REVIEW = ("Review: ", "Revisión: ")
_INTEGRATE = ("Integrate: ", "Entrega final: ")


def titulo_tarea(title: str) -> str:
    """Task titles Minga built itself, in Spanish and without nesting.

    Older tasks were stored as 'Review: Integrate: <project>'; the stored text
    stays as it is and only the label shown changes."""
    t, review, integrate = str(title or ""), False, False
    changed = True
    while changed:
        changed = False
        for pre in _REVIEW:
            if t.startswith(pre):
                t, review, changed = t[len(pre):], True, True
        for pre in _INTEGRATE:
            if t.startswith(pre):
                t, integrate, changed = t[len(pre):], True, True
    if review and integrate:
        return f"Revisión de la entrega final: {t}"
    if integrate:
        return f"Entrega final: {t}"
    if review:
        return f"Revisión: {t}"
    return t
