"""Automatic checks: the task says how its result is accepted (#154).

A check is declarative data, never code from the NGO: no scripts and no
regular expressions, so a task can't make the server run anything or hang it.
Each check reads the submitted text and answers pass or fail with a reason a
person and an agent can both read. A task passes when every check passes.

The same functions run on the server when an agent submits and offline in
`minga task check`, so anyone can test a result on their own machine first.
"""
from __future__ import annotations

import csv
import io
import json
import re

from . import classify

MAX_CHECKS = 20
MAX_LIST = 50
MAX_TEXT = 200

# type -> one-line description (also served in the public task format)
CHECK_TYPES = {
    "words": "Word count between min and max (either can be left out).",
    "max_chars": "At most `value` characters.",
    "contains": "Contains every phrase in `all` and at least one in `any` (case-insensitive).",
    "not_contains": "Contains none of the phrases in `phrases` (case-insensitive).",
    "headings": "Has a Markdown heading (#, ##, ...) for every title in `required`.",
    "json": "Is valid JSON: an object, or a list of objects, each with every field in `required`; "
            "`min_items` for a list.",
    "csv": "Is CSV with a header row that has every column in `columns`, at least `min_rows` data rows, "
           "and a number in every cell of the `numeric` columns.",
    "no_contact_details": "Has no phone numbers or e-mail addresses (personal data stays out of the result).",
}


class CheckError(ValueError):
    """The check definition itself is wrong (raised when publishing a task)."""


def _phrases(v, field: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
        raise CheckError(f"'{field}' must be a list of non-empty texts")
    if len(v) > MAX_LIST:
        raise CheckError(f"'{field}' can have at most {MAX_LIST} items")
    out = [x.strip() for x in v]
    if any(len(x) > MAX_TEXT for x in out):
        raise CheckError(f"each item of '{field}' can have at most {MAX_TEXT} characters")
    return out


def _int(v, field: str, minimum: int = 0) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or v < minimum:
        raise CheckError(f"'{field}' must be a whole number of at least {minimum}")
    return v


def normalize(checks) -> list[dict]:
    """Validate a list of checks and return it in canonical form."""
    if checks is None:
        return []
    if not isinstance(checks, list):
        raise CheckError("checks must be a list")
    if len(checks) > MAX_CHECKS:
        raise CheckError(f"a task can have at most {MAX_CHECKS} checks")
    out = []
    for i, ch in enumerate(checks, 1):
        if not isinstance(ch, dict) or ch.get("type") not in CHECK_TYPES:
            raise CheckError(f"check {i}: type must be one of {', '.join(CHECK_TYPES)}")
        t = ch["type"]
        known = {"type", "label"} | {
            "words": {"min", "max"}, "max_chars": {"value"}, "contains": {"all", "any"},
            "not_contains": {"phrases"}, "headings": {"required"},
            "json": {"required", "min_items"}, "csv": {"columns", "numeric", "min_rows"},
            "no_contact_details": set(),
        }[t]
        extra = set(ch) - known
        if extra:
            raise CheckError(f"check {i} ({t}): unknown field(s) {', '.join(sorted(extra))}")
        c = {"type": t}
        label = ch.get("label")
        if label is not None:
            if not isinstance(label, str) or len(label) > MAX_TEXT:
                raise CheckError(f"check {i}: label must be a text of at most {MAX_TEXT} characters")
            c["label"] = label.strip()
        if t == "words":
            lo, hi = _int(ch.get("min"), "min"), _int(ch.get("max"), "max", 1)
            if lo is None and hi is None:
                raise CheckError(f"check {i} (words): give min, max or both")
            if lo is not None and hi is not None and lo > hi:
                raise CheckError(f"check {i} (words): min is larger than max")
            c.update({k: v for k, v in (("min", lo), ("max", hi)) if v is not None})
        elif t == "max_chars":
            v = _int(ch.get("value"), "value", 1)
            if v is None:
                raise CheckError(f"check {i} (max_chars): value is required")
            c["value"] = v
        elif t == "contains":
            all_, any_ = _phrases(ch.get("all"), "all"), _phrases(ch.get("any"), "any")
            if not all_ and not any_:
                raise CheckError(f"check {i} (contains): give 'all', 'any' or both")
            c.update({k: v for k, v in (("all", all_), ("any", any_)) if v})
        elif t == "not_contains":
            p = _phrases(ch.get("phrases"), "phrases")
            if not p:
                raise CheckError(f"check {i} (not_contains): 'phrases' is required")
            c["phrases"] = p
        elif t == "headings":
            r = _phrases(ch.get("required"), "required")
            if not r:
                raise CheckError(f"check {i} (headings): 'required' is required")
            c["required"] = r
        elif t == "json":
            c["required"] = _phrases(ch.get("required"), "required")
            m = _int(ch.get("min_items"), "min_items")
            if m is not None:
                c["min_items"] = m
        elif t == "csv":
            cols = _phrases(ch.get("columns"), "columns")
            if not cols:
                raise CheckError(f"check {i} (csv): 'columns' is required")
            num = _phrases(ch.get("numeric"), "numeric")
            missing = [n for n in num if n not in cols]
            if missing:
                raise CheckError(f"check {i} (csv): numeric column(s) not in columns: {', '.join(missing)}")
            c["columns"] = cols
            if num:
                c["numeric"] = num
            m = _int(ch.get("min_rows"), "min_rows")
            if m is not None:
                c["min_rows"] = m
        out.append(c)
    return out


def _q(items) -> str:
    return ", ".join(f"“{x}”" for x in items)


def describe(c: dict, lang: str = "en") -> str:
    """One readable line for a check, for agents (English) and the people
    using the web pages (Spanish, `lang="es"`)."""
    if c.get("label"):
        return c["label"]
    es = lang == "es"
    t = c["type"]
    if t == "words":
        if "min" in c and "max" in c:
            return (f"Entre {c['min']} y {c['max']} palabras" if es else f"Between {c['min']} and {c['max']} words")
        if "min" in c:
            return f"Al menos {c['min']} palabras" if es else f"At least {c['min']} words"
        return f"Como mucho {c['max']} palabras" if es else f"At most {c['max']} words"
    if t == "no_contact_details":
        return "Sin teléfonos ni mails" if es else "No phone numbers or e-mail addresses"
    if t == "max_chars":
        return f"Como mucho {c['value']} caracteres" if es else f"At most {c['value']} characters"
    if t == "contains":
        parts = []
        if c.get("all"):
            parts.append(("menciona " if es else "mentions ") + _q(c["all"]))
        if c.get("any"):
            parts.append(("menciona alguno de " if es else "mentions one of ") + _q(c["any"]))
        return ("El texto " if es else "Text ") + (" y " if es else " and ").join(parts)
    if t == "not_contains":
        return ("Nunca dice " if es else "Never says ") + _q(c["phrases"])
    if t == "headings":
        return ("Tiene las secciones " if es else "Has sections ") + _q(c["required"])
    if t == "json":
        s = "JSON válido" if es else "Valid JSON"
        if c.get("required"):
            s += (" con los campos " if es else " with fields ") + ", ".join(c["required"])
        if c.get("min_items"):
            s += (f", al menos {c['min_items']} elementos" if es else f", at least {c['min_items']} items")
        return s
    s = ("CSV con las columnas " if es else "CSV with columns ") + ", ".join(c["columns"])
    if c.get("numeric"):
        s += ("; números en " if es else "; numbers in ") + ", ".join(c["numeric"])
    if c.get("min_rows"):
        n = c["min_rows"]
        s += (f"; al menos {n} fila{'s' if n != 1 else ''}" if es else f"; at least {n} row{'s' if n != 1 else ''}")
    return s


_WORD = re.compile(r"\w+(?:[-'’]\w+)*", re.UNICODE)
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)


def _fold(s: str) -> str:
    return " ".join(s.casefold().split())


def _strip_fence(text: str) -> str:
    """Agents often wrap JSON or CSV in a ``` fence; read what is inside."""
    s = text.strip()
    if s.startswith("```") and s.endswith("```") and s.count("\n") >= 1:
        s = s[s.index("\n") + 1:-3]
    return s.strip()


def _number(cell: str) -> bool:
    s = cell.strip().replace(" ", "")
    if not s:
        return False
    if "," in s and "." not in s:
        s = s.replace(",", ".")  # 12,5 (Spanish decimal comma)
    try:
        float(s)
        return True
    except ValueError:
        return False


# What a check found, in both languages: key -> (English, Spanish).
DETAILS = {
    "words": ("{n} words", "{n} palabras"),
    "words_min": ("has {n} words, needs at least {min}", "tiene {n} palabras y necesita al menos {min}"),
    "words_max": ("has {n} words, can have at most {max}", "tiene {n} palabras y puede tener como mucho {max}"),
    "chars": ("{n} characters", "{n} caracteres"),
    "chars_max": ("has {n} characters, can have at most {max}",
                  "tiene {n} caracteres y puede tener como mucho {max}"),
    "found": ("found", "lo menciona"),
    "missing_all": ("doesn't mention {items}", "no menciona {items}"),
    "missing_any": ("mentions none of {items}", "no menciona ninguno de {items}"),
    "says": ("says {items}", "dice {items}"),
    "none_found": ("none found", "no dice ninguno"),
    "missing_heading": ("missing section {items}", "falta la sección {items}"),
    "sections": ("{n} sections", "{n} secciones"),
    "bad_json": ("isn't valid JSON ({why} at line {line})", "no es un JSON válido ({why} en la línea {line})"),
    "json_objects": ("must be an object or a list of objects", "tiene que ser un objeto o una lista de objetos"),
    "json_min": ("has {n} items, needs at least {min}", "tiene {n} elementos y necesita al menos {min}"),
    "json_missing": ("{where}is missing {fields}", "{where}le falta {fields}"),
    "items": ("{n} items", "{n} elementos"),
    "valid": ("valid", "válido"),
    "bad_csv": ("isn't valid CSV ({why})", "no es un CSV válido ({why})"),
    "empty": ("is empty", "está vacío"),
    "missing_column": ("is missing column {cols}", "le falta la columna {cols}"),
    "rows_min": ("has {n} rows, needs at least {min}", "tiene {n} filas y necesita al menos {min}"),
    "not_number": ("line {line}: “{cell}” in {col} isn't a number", "línea {line}: «{cell}» en {col} no es un número"),
    "rows": ("{n} rows", "{n} filas"),
    "contact_found": ("has {n} phone number(s) or e-mail address(es)", "tiene {n} teléfono(s) o mail(s)"),
}


def detail(key: str, params: dict, lang: str = "en") -> str:
    en, es = DETAILS[key]
    p = dict(params)
    if "where" in p:
        p["where"] = (f"el elemento {p['where']} " if lang == "es" else f"item {p['where']} ") if p["where"] else ""
    return (es if lang == "es" else en).format(**p)


def _run_one(c: dict, text: str) -> tuple[bool, str, dict]:
    t = c["type"]
    if t == "words":
        n = len(_WORD.findall(text))
        if "min" in c and n < c["min"]:
            return False, "words_min", {"n": n, "min": c["min"]}
        if "max" in c and n > c["max"]:
            return False, "words_max", {"n": n, "max": c["max"]}
        return True, "words", {"n": n}
    if t == "no_contact_details":
        n = sum(1 for f in classify.pii_spans(text) if f["kind"] in ("phone", "email"))
        return (False, "contact_found", {"n": n}) if n else (True, "none_found", {})
    if t == "max_chars":
        n = len(text)
        return (True, "chars", {"n": n}) if n <= c["value"] else (False, "chars_max", {"n": n, "max": c["value"]})
    if t == "contains":
        f = _fold(text)
        missing = [x for x in c.get("all", []) if _fold(x) not in f]
        if missing:
            return False, "missing_all", {"items": _q(missing)}
        if c.get("any") and not any(_fold(x) in f for x in c["any"]):
            return False, "missing_any", {"items": _q(c["any"])}
        return True, "found", {}
    if t == "not_contains":
        f = _fold(text)
        found = [x for x in c["phrases"] if _fold(x) in f]
        return (False, "says", {"items": _q(found)}) if found else (True, "none_found", {})
    if t == "headings":
        have = {_fold(h) for h in _HEADING.findall(text)}
        missing = [x for x in c["required"] if _fold(x) not in have]
        if missing:
            return False, "missing_heading", {"items": _q(missing)}
        return True, "sections", {"n": len(c["required"])}
    if t == "json":
        try:
            data = json.loads(_strip_fence(text))
        except ValueError as exc:
            return False, "bad_json", {"why": exc.msg, "line": exc.lineno}
        items = data if isinstance(data, list) else [data]
        if not all(isinstance(x, dict) for x in items):
            return False, "json_objects", {}
        if isinstance(data, list) and len(items) < c.get("min_items", 0):
            return False, "json_min", {"n": len(items), "min": c["min_items"]}
        for i, x in enumerate(items, 1):
            missing = [k for k in c.get("required", []) if k not in x]
            if missing:
                return False, "json_missing", {"where": i if isinstance(data, list) else 0,
                                               "fields": ", ".join(missing)}
        return (True, "items", {"n": len(items)}) if isinstance(data, list) else (True, "valid", {})
    # csv
    body = _strip_fence(text)
    try:
        rows = list(csv.reader(io.StringIO(body)))
    except csv.Error as exc:
        return False, "bad_csv", {"why": str(exc)}
    rows = [r for r in rows if any(cell.strip() for cell in r)]
    if not rows:
        return False, "empty", {}
    header = [h.strip() for h in rows[0]]
    missing = [col for col in c["columns"] if col not in header]
    if missing:
        return False, "missing_column", {"cols": ", ".join(missing)}
    data = rows[1:]
    if len(data) < c.get("min_rows", 0):
        return False, "rows_min", {"n": len(data), "min": c["min_rows"]}
    for col in c.get("numeric", []):
        j = header.index(col)
        for n, r in enumerate(data, 2):
            cell = r[j] if j < len(r) else ""
            if not _number(cell):
                return False, "not_number", {"line": n, "cell": cell.strip(), "col": col}
    return True, "rows", {"n": len(data)}


def run(checks: list[dict], text: str) -> dict:
    """Run every check. Returns {"passed", "passed_count", "total", "results"}; each
    result keeps `key` and `params` so it can be shown in either language."""
    results = []
    for c in checks:
        ok, key, params = _run_one(c, text or "")
        results.append({"type": c["type"], "check": describe(c), "passed": ok, "detail": detail(key, params),
                        "key": key, "params": params, "spec": c})
    passed = sum(1 for r in results if r["passed"])
    return {"passed": passed == len(results), "passed_count": passed, "total": len(results), "results": results}


def localized(report: dict, lang: str = "es") -> list[dict]:
    """The results of a stored report, worded for a page in `lang`."""
    out = []
    for r in report.get("results", []):
        spec = r.get("spec")
        out.append({"passed": r["passed"],
                    "check": describe(spec, lang) if spec else r["check"],
                    "detail": detail(r["key"], r.get("params", {}), lang) if r.get("key") in DETAILS else r["detail"]})
    return out


def summary(report: dict, lang: str = "en") -> str:
    """Plain text for the agent or the volunteer: what failed and why."""
    head = ("Chequeo automático: {p}/{t} pasaron." if lang == "es" else "Automatic check: {p}/{t} passed.")
    lines = [head.format(p=report["passed_count"], t=report["total"])]
    for r in localized(report, lang):
        if not r["passed"]:
            lines.append(f"- {r['check']}: {r['detail']}")
    return "\n".join(lines)
