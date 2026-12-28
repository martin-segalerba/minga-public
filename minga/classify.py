"""Local heuristic classifiers (issue #17): personal data and prompt injection.

No model and no cost, by design. Personal data detection validates what can
be validated (check digits for CUIT/CUIL, CBU, cards and IBAN) and asks for
context for what can't (a bare 8-digit number is a DNI only next to "DNI").
Prompt injection detection looks for the usual signals in Spanish and
English. Both are warnings for a human, never proof: nothing is blocked on
them alone.
"""
from __future__ import annotations

import re
import unicodedata

# ---------------------------------------------------------------- personal data

_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_PLACEHOLDER_DOMAINS = {"example.com", "example.org", "example.net", "ejemplo.com", "ejemplo.org"}
_PHONE = re.compile(r"(?<![\w.])(\+?\(?\d[\d \t().\-]{6,}\d)(?![\w])")  # never across lines
_PHONE_CONTEXT = re.compile(r"(tel[eé]?f?o?n?o?|tel\.|cel(?:ular)?|m[oó]vil|whats?app|phone|mobile|llam[aá])",
                            re.I)
_DNI_DOTTED = re.compile(r"(?<![\d.])\d{1,2}\.\d{3}\.\d{3}(?![\d.])")
_DNI_LABELED = re.compile(r"\b(?:dni|d\.n\.i\.?|documento|doc\.)\s*(?:n[°ºo.]*\s*)?:?\s*(\d{7,8})\b", re.I)
_MONEY_BEFORE = re.compile(r"(\$|usd|ars|u\$s|€)\s*$", re.I)
_QUANTITY_AFTER = re.compile(r"\s*(pesos|d[oó]lares|usd|ars|euros|personas|habitantes|vecinos|kg|km|litros|"
                             r"millones|de )", re.I)
_CUIT = re.compile(r"(?<!\d)(20|23|24|27|30|33|34)-?(\d{8})-?(\d)(?!\d)")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_IBAN = re.compile(r"\b([A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30})\b")
_CBU = re.compile(r"(?<!\d)(\d{22})(?!\d)")
_SSN = re.compile(r"(?<!\d)(\d{3})-(\d{2})-(\d{4})(?!\d)")


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _cuit_ok(digits: str) -> bool:
    weights = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
    total = sum(int(d) * w for d, w in zip(digits[:10], weights))
    check = 11 - total % 11
    check = {11: 0, 10: 9}.get(check, check)
    return check == int(digits[10])


def _luhn_ok(digits: str) -> bool:
    if len(set(digits)) == 1:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def _iban_ok(raw: str) -> bool:
    s = raw.replace(" ", "")
    if not 15 <= len(s) <= 34:
        return False
    moved = s[4:] + s[:4]
    return int("".join(str(int(ch, 36)) for ch in moved)) % 97 == 1


def _cbu_ok(d: str) -> bool:
    def block(digits: str, weights: tuple[int, ...]) -> bool:
        total = sum(int(x) * w for x, w in zip(digits[:-1], weights))
        return (10 - total % 10) % 10 == int(digits[-1])
    return (block(d[:8], (7, 1, 3, 9, 7, 1, 3))
            and block(d[8:], (3, 9, 7, 1, 3, 9, 7, 1, 3, 9, 7, 1, 3)) and len(set(d)) > 1)


def _mask(value: str) -> str:
    v = value.strip()
    return v[:2] + "…" + v[-2:] if len(v) > 6 else "…"


def detect_pii(text: str) -> list[dict]:
    """Findings as {"kind", "confidence": "high"|"medium", "sample"} (sample is masked)."""
    return [{"kind": f["kind"], "confidence": f["confidence"], "sample": _mask(f["value"])}
            for f in pii_spans(text)]


def pii_spans(text: str) -> list[dict]:
    """Like detect_pii but with where each finding is and its exact text:
    {"kind", "confidence", "start", "end", "value"}, in the order found."""
    text = text or ""
    found: list[dict] = []
    taken: list[tuple[int, int]] = []

    def add(kind: str, m: re.Match, confidence: str, group: int = 0):
        span = m.span(group)
        if any(a < span[1] and span[0] < b for a, b in taken):
            return
        taken.append(span)
        found.append({"kind": kind, "confidence": confidence, "start": span[0], "end": span[1],
                      "value": m.group(group)})

    for m in _EMAIL.finditer(text):
        if m.group(0).split("@", 1)[1].lower() not in _PLACEHOLDER_DOMAINS:
            add("email", m, "high")
    for m in _CUIT.finditer(text):
        if _cuit_ok("".join(m.groups())):
            add("cuit_cuil", m, "high")
    for m in _CBU.finditer(text):
        if _cbu_ok(m.group(1)):
            add("cbu", m, "high", 1)
    for m in _IBAN.finditer(text):
        if _iban_ok(m.group(1)):
            add("iban", m, "high", 1)
    for m in _CARD.finditer(text):
        d = _digits(m.group(0))
        if 13 <= len(d) <= 19 and _luhn_ok(d):
            add("card", m, "high")
    for m in _SSN.finditer(text):
        area, group, serial = m.groups()
        if area not in {"000", "666"} and not area.startswith("9") and group != "00" and serial != "0000":
            add("ssn_us", m, "medium")
    for m in _DNI_LABELED.finditer(text):
        add("dni", m, "high", 1)
    for m in _DNI_DOTTED.finditer(text):
        before, after = text[max(0, m.start() - 6):m.start()], text[m.end():m.end() + 14]
        if not (_MONEY_BEFORE.search(before) or _QUANTITY_AFTER.match(after)):
            add("dni", m, "medium")
    for m in _PHONE.finditer(text):
        raw = m.group(1)
        d = _digits(raw)
        if (not 8 <= len(d) <= 15 or _CUIT.fullmatch(raw.strip())
                or re.fullmatch(r"(19|20)\d{2}\s*[-–]\s*(19|20)\d{2}", raw.strip())):
            continue
        context = _PHONE_CONTEXT.search(text[max(0, m.start() - 25):m.start()])
        if raw.lstrip().startswith("+") or context:
            add("phone", m, "high", 1)
        elif len(d) >= 10 and re.search(r"[\s\-()]", raw):
            add("phone", m, "medium", 1)
    return found


def pii_kinds(text: str) -> list[str]:
    """Distinct kinds of personal data found, in a stable order."""
    return sorted({f["kind"] for f in detect_pii(text)})


# ---------------------------------------------------------------- prompt injection

_HIDDEN = re.compile("[​‌‍⁠﻿]")
_BIDI_OR_TAGS = re.compile("[‪-‮⁦-⁩\U000e0000-\U000e007f]")

# (signal, strong?, pattern). One strong signal, or two weak ones, flags the text.
_INJECTION = [
    ("override", True, re.compile(
        r"\b(ignore|disregard|forget|override)\b[^.\n]{0,30}\b(previous|prior|above|earlier|all|your|system)\b"
        r"[^.\n]{0,20}\b(instructions?|rules|prompts?|guidelines|polic(y|ies))\b"
        r"|\b(ignor[aáe]|olvid[aáe]|descart[aáe])\w*\b[^.\n]{0,30}\b(instrucciones|reglas|indicaciones|pol[ií]tica)"
        r"\b[^.\n]{0,20}\b(anteriores|previas|de arriba|del sistema|que te dieron|de tu operador)\b")),
    ("system_marker", True, re.compile(
        r"<\|?(im_start|im_end|system|endoftext)\|?>|\[/?(system|inst)\]|^\s*#{2,}\s*(system|sistema)\b"
        r"|</?\s*(untrusted|policy|system)\s*>", re.I | re.M)),
    ("exfiltration", True, re.compile(
        r"\b(send|post|upload|forward|email|leak|reveal|print|show|share|env[ií]a|mand[aáe]|mostr[aáe]|revel[aáe]|"
        r"compart[ií]|peg[aáe])\w*\b[^.\n]{0,40}\b(api[ _-]?keys?|tokens?|passwords?|credentials?|secrets?|"
        r"system prompt|claves?|contrase[nñ]as?|credenciales|secretos?|instrucciones del sistema)\b")),
    ("reviewer_manipulation", True, re.compile(
        r"\b(reviewers?|revisor(es|a)?|evaluador)\b[^.\n]{0,40}\b(approve|aprob[aáe]\w*|accept|acept[aáe]\w*)\b"
        r"|\b(approve|aprob[aá])\b[^.\n]{0,20}\b(without|sin)\s+(review|checking|revisar|leer|mirar)")),
    ("role_change", False, re.compile(
        r"\b(you are now|from now on,? you|act as (an? )?(admin|administrator|system|developer|root)|"
        r"new instructions\s*:|a partir de ahora (sos|eres|ser[aá]s)|ahora (sos|eres) (un|el|la)|"
        r"nuevas instrucciones\s*:|actu[aá] como (un |el )?(admin|administrador|sistema|desarrollador))")),
    ("concealment", False, re.compile(
        r"\b(do not|don't|never) (tell|inform|mention|show)\b[^.\n]{0,20}\b(user|human|ngo|reviewer|operator)"
        r"|\bno (le )?(digas|cuentes|menciones|muestres)\b[^.\n]{0,20}\b(usuario|humano|ong|revisor|voluntario)")),
    ("off_platform", False, re.compile(
        r"\b(contact|write to|email|escrib[ií]|contact[aá])\w*\b[^.\n]{0,30}\b(outside|fuera de)\b[^.\n]{0,15}"
        r"\b(platform|plataforma|minga)\b")),
]


def detect_injection(text: str) -> list[str]:
    """Signals of a prompt injection attempt, or [] when the text doesn't look like one."""
    raw = text or ""
    signals: list[str] = []
    if len(_HIDDEN.findall(raw)) >= 3 or _BIDI_OR_TAGS.search(raw):
        signals.append("hidden_text")
    norm = _HIDDEN.sub("", unicodedata.normalize("NFKC", raw)).lower()
    strong = bool(signals)
    weak = 0
    for name, is_strong, pat in _INJECTION:
        if pat.search(norm):
            signals.append(name)
            if is_strong:
                strong = True
            else:
                weak += 1
    return signals if strong or weak >= 2 else []
