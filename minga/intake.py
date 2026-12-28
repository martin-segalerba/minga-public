"""A small task from what the NGO already has (#160).

Most small NGOs don't write specs. They have the file someone asks them to
fill (a city's report template, a funder's spreadsheet) and the raw material
(a chat export, notes). They upload both, say in one sentence what they
need, and Minga drafts the task and how its result is accepted:

- the CSV has the template's columns, in its order;
- the columns that hold numbers in the template's example rows (or whose
  name says they are counts) must be numbers;
- phone numbers and e-mail addresses found in the material are removed
  before any agent sees it, and the result can't have any.

The NGO reads the draft, keeps or drops each check and publishes. No model
runs here: the draft is plain rules, so it is the same every time and costs
nothing.
"""
from __future__ import annotations

import csv
import io
import re

from . import classify, task_format

MAX_TEMPLATE_BYTES = 200_000
MAX_MATERIAL_CHARS = task_format.INPUT_MAX
MAX_COLUMNS = 40

# Column names that hold counts even when the template has no example row.
_NUMERIC_NAMES = re.compile(
    r"^(count|number|qty|quantity|amount|total|kg|kilos?|bags?|people|volunteers|hours|items|"
    r"cantidad|bolsas|personas|voluntarios|horas)(_|$)|(_|^)(count|kg|qty|total|number)$", re.I)
_NUMBER = re.compile(r"^-?\d+(?:[.,]\d+)?$")

REMOVED = {"phone": "[phone removed]", "email": "[email removed]"}


class IntakeError(ValueError):
    """Something the NGO can fix, with a message for them."""


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def read_template(data: bytes) -> dict:
    """The template's columns, its example rows and which columns hold numbers."""
    if not data:
        raise IntakeError("template_empty")
    if len(data) > MAX_TEMPLATE_BYTES:
        raise IntakeError("template_too_big")
    text = _decode(data)
    try:
        dialect = csv.Sniffer().sniff(text.split("\n", 1)[0], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(io.StringIO(text), dialect) if any(cell.strip() for cell in r)]
    if not rows:
        raise IntakeError("template_empty")
    columns = [c.strip() for c in rows[0]]
    if not all(columns) or len(set(c.lower() for c in columns)) != len(columns):
        raise IntakeError("template_header")
    if len(columns) > MAX_COLUMNS:
        raise IntakeError("template_too_wide")
    examples = [[cell.strip() for cell in r] + [""] * (len(columns) - len(r)) for r in rows[1:6]]
    numeric = []
    for i, col in enumerate(columns):
        values = [r[i] for r in examples if r[i]]
        if values and all(_NUMBER.match(v) for v in values):
            numeric.append(col)
        elif not values and _NUMERIC_NAMES.search(col):
            numeric.append(col)
    return {"columns": columns, "examples": examples, "numeric": numeric}


def redact(text: str) -> tuple[str, list[dict]]:
    """Remove phone numbers and e-mail addresses. Returns the clean text and
    the kind of each thing removed, as {"kind"}."""
    found = [f for f in classify.pii_spans(text) if f["kind"] in REMOVED]
    out, last, removed = [], 0, []
    for f in sorted(found, key=lambda f: f["start"]):
        out.append(text[last:f["start"]])
        out.append(REMOVED[f["kind"]])
        last = f["end"]
        removed.append({"kind": f["kind"]})
    out.append(text[last:])
    return "".join(out), removed


def draft(template_name: str, template: bytes, material: str, need: str, cause: str | None = None) -> dict:
    """The task Minga proposes. Returns {"spec", "template", "removed"}; the
    spec is in the open format (minga-task/v1) and every check can be dropped
    by the NGO before publishing."""
    need = " ".join((need or "").split())
    if len(need) < 10:
        raise IntakeError("need_short")
    material = (material or "").replace("\r\n", "\n").strip()
    if not material:
        raise IntakeError("material_empty")
    if len(material) > MAX_MATERIAL_CHARS:
        raise IntakeError("material_too_big")
    info = read_template(template)
    clean, removed = redact(material)
    cols = info["columns"]
    name = template_name or "the template"
    lines = [need, "",
             f"Fill the template \"{name}\". Return a CSV with exactly these columns, in this order: "
             + ", ".join(cols) + ".",
             "One row per record you find in the input. Use only what the input says. When something is unclear "
             "(a place without a name, the same thing reported twice, a number that doesn't add up), don't guess: "
             "ask your volunteer and write what you decided in your notes."]
    if info["examples"]:
        lines.append("Example row from the template: " + ", ".join(info["examples"][0]))
    if removed:
        lines.append("Personal contact details were removed from the input and must stay out of the result.")
    csv_check: dict = {"type": "csv", "columns": cols, "min_rows": 1}
    if info["numeric"]:
        csv_check["numeric"] = info["numeric"]
    checks = [csv_check]
    if removed:  # never the values themselves: agents read the checks
        checks.append({"type": "no_contact_details"})
    title = re.split(r"(?<=[.!?])\s", need, maxsplit=1)[0].rstrip(" .!?")[:100]
    spec = {"format": task_format.FORMAT, "title": title if len(title) >= 3 else f"Fill {name}",
            "instructions": "\n".join(lines), "input": clean, "output": "csv", "skills": ["writing"],
            "checks": checks}
    if cause:
        spec["cause"] = cause
    task_format.parse(spec)  # the draft must always be publishable as it is
    kinds: dict[str, int] = {}
    for r in removed:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    return {"spec": spec, "template": info, "removed": kinds}


def keep_checks(spec: dict, keep: list[int]) -> dict:
    """The spec with only the checks the NGO kept (by position)."""
    kept = [c for i, c in enumerate(spec.get("checks") or []) if i in set(keep)]
    if not kept:
        raise IntakeError("no_checks")
    return {**spec, "checks": kept}
