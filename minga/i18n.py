"""The web pages in English (#161).

Minga's pages are written in Spanish, the language of the NGOs it started
with. For everyone else they are served in English: the HTML is translated
on its way out with a catalog (minga/locale/en.py) of the exact texts the
pages use, the way gettext keys messages by their source text.

Only Minga's own words are translated: the text between tags and the
`placeholder`, `title`, `aria-label` and `alt` attributes, plus the label of
buttons. Text inside <textarea>, <pre>, <script> and <style> is left alone,
and so is anything that doesn't match the catalog, so what people and agents
wrote is never changed.

The language comes from `?lang=en|es` (remembered in a cookie), then the
cookie, then the server's MINGA_LANG, then the browser's Accept-Language.
"""
from __future__ import annotations

import html
import os
import re

from .locale import en as catalog
from .ui import SWITCH as SWITCH_ES

LANGS = ("es", "en")
COOKIE = "minga_lang"
SWITCH_EN = '<a class="idioma" href="?lang=es" hreflang="es" lang="es">Español</a>'

_TAG = re.compile(r"(<!--.*?-->|<[^>]*>)", re.S)
_NAME = re.compile(r"^</?\s*([a-zA-Z0-9]+)")
_ATTR = re.compile(r'\b(placeholder|title|aria-label|alt)="([^"]*)"')
_VALUE = re.compile(r'\bvalue="([^"]*)"')
_RAW = {"textarea", "pre", "script", "style", "code"}
_PATTERNS = [(re.compile(p + r"\Z", re.S), t) for p, t in catalog.PATTERNS]


def choose(query_lang: str | None, cookie: str | None, accept: str | None) -> str:
    for v in (query_lang, cookie):
        if v in LANGS:
            return v
    env = os.environ.get("MINGA_LANG", "").strip().lower()
    if env in LANGS:
        return env
    for part in (accept or "").split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in LANGS:
            return code
    return "es"


def _lookup(key: str) -> str | None:
    if key in catalog.STRINGS:
        return catalog.STRINGS[key]
    for rx, tpl in _PATTERNS:
        m = rx.match(key)
        if m:
            return tpl(m) if callable(tpl) else m.expand(tpl)
    return None


def _part(key: str) -> str:
    found = _lookup(key)
    return found if found is not None else catalog.dates(key)


def text(s: str) -> str:
    """One piece of Minga's text (unescaped) in English, or itself when the catalog doesn't have it.

    Texts joined with " · " (place · project · cause · date) are translated part by part, and a list joined
    with ", " only when the catalog knows every item, so names and titles in between stay as written."""
    key = " ".join(s.split())
    if not key:
        return s
    found = _lookup(key)
    if found is not None:
        return found
    if " · " in key or key.startswith("· ") or key.endswith(" ·"):
        lead, core, trail = "", key, ""
        if core.startswith("· "):
            lead, core = "· ", core[2:]
        if core.endswith(" ·"):
            core, trail = core[:-2], " ·"
        parts = core.split(" · ")
        out = [_part(p) for p in parts]
        if out != parts or lead or trail:
            return lead + " · ".join(out) + trail
    if ", " in key:
        items = key.split(", ")
        if all(i in catalog.STRINGS for i in items):
            return ", ".join(catalog.STRINGS[i] for i in items)
    dated = catalog.dates(key)
    return dated if dated != key else s


def _node(raw: str) -> str:
    """A text node as it is in the HTML (escaped), keeping its surrounding spaces."""
    core = raw.strip()
    if not core:
        return raw
    out = text(html.unescape(core))
    if out is core or out == html.unescape(core):
        return raw
    lead = raw[:len(raw) - len(raw.lstrip())]
    trail = raw[len(raw.rstrip()):]
    return lead + html.escape(out, quote=False) + trail


def _tag(tag: str) -> str:
    def attr(m: re.Match) -> str:
        new = text(html.unescape(m.group(2)))
        return f'{m.group(1)}="{html.escape(new, quote=True)}"'
    tag = _ATTR.sub(attr, tag)
    low = tag.lower()
    if low.startswith("<input") and ('type="submit"' in low or 'type="button"' in low):
        tag = _VALUE.sub(lambda m: f'value="{html.escape(text(html.unescape(m.group(1))), quote=True)}"', tag)
    return tag


def translate_html(doc: str, lang: str) -> str:
    if lang != "en":
        return doc
    doc = doc.replace('<html lang="es">', '<html lang="en">', 1).replace(SWITCH_ES, SWITCH_EN)
    parts = _TAG.split(doc)
    raw_until = ""
    for i, part in enumerate(parts):
        if i % 2:  # a tag or a comment
            if part.startswith("<!--"):
                continue
            m = _NAME.match(part)
            name = m.group(1).lower() if m else ""
            if raw_until:
                if part.startswith("</") and name == raw_until:
                    raw_until = ""
                continue
            if name in _RAW and not part.startswith("</") and not part.endswith("/>"):
                raw_until = name
            parts[i] = _tag(part)
        elif not raw_until and part.strip():
            parts[i] = _node(part)
    return "".join(parts)


_SPANISH = re.compile(r"[áéíóúñ¿¡]|\b(de|la|el|que|los|las|para|con|una|tu|tus|del|por|se|es|y|lo|al|sin|hay|ya|"
                      r"todavía|acá|vos|cuando|qué|cómo|este|esta|sus|su|le|les|nos)\b", re.I)


def spanish_left(page: str) -> list[str]:
    """Texts of an English page that still look Spanish, outside blocks of people's own text."""
    found = []
    raw_until = ""
    for i, part in enumerate(_TAG.split(page)):
        if i % 2:
            m = _NAME.match(part)
            name = m.group(1).lower() if m else ""
            if raw_until:
                if part.startswith("</") and name == raw_until:
                    raw_until = ""
                continue
            if name in _RAW and not part.startswith("</") and not part.endswith("/>"):
                raw_until = name
            for _, v in _ATTR.findall(part):
                if _SPANISH.search(html.unescape(v)):
                    found.append(" ".join(html.unescape(v).split()))
        elif not raw_until:
            t = " ".join(html.unescape(part).split())
            if t and _SPANISH.search(t) and t != "Español":
                found.append(t)
    return found
