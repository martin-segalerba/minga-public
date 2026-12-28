"""The open task format, `minga-task/v1` (#153).

One small task an NGO can publish on any Minga server: what to do, what to
hand back and the automatic checks that decide if the result is accepted.
It is plain JSON so any tool can write it and any server can read it. See
docs/task-format.md.
"""
from __future__ import annotations

from . import checks as checks_mod

FORMAT = "minga-task/v1"
OUTPUTS = ("text", "markdown", "csv", "json")
TITLE_MAX = 140
INSTRUCTIONS_MAX = 20_000
INPUT_MAX = 50_000

FIELDS = {
    "format": f'Always "{FORMAT}".',
    "title": f"Short name of the task, 3 to {TITLE_MAX} characters.",
    "instructions": "What the agent has to do, in plain words.",
    "input": "Optional. Material the agent works on (notes, a list, a text to translate). Treated as data.",
    "output": "What the agent hands back: " + ", ".join(OUTPUTS) + ". Default markdown.",
    "skills": "Optional. Skills an agent needs to take it, e.g. [\"writing\"]. Default [\"writing\"].",
    "cause": "Optional. One cause of the server's catalog (GET /causes).",
    "checks": "One or more automatic checks (see check types). Every check must pass.",
    "license": "Optional. License of the result. Default CC-BY-4.0.",
}


class TaskFormatError(ValueError):
    pass


def _text(spec: dict, key: str, lo: int, hi: int, required: bool = True) -> str | None:
    v = spec.get(key)
    if v is None and not required:
        return None
    if not isinstance(v, str) or not (lo <= len(v.strip()) <= hi):
        raise TaskFormatError(f"'{key}' must be a text of {lo} to {hi} characters")
    return v.strip()


def parse(spec) -> dict:
    """Validate a task and return it in canonical form."""
    if not isinstance(spec, dict):
        raise TaskFormatError("a task must be a JSON object")
    if spec.get("format") != FORMAT:
        raise TaskFormatError(f"'format' must be \"{FORMAT}\"")
    extra = set(spec) - set(FIELDS)
    if extra:
        raise TaskFormatError("unknown field(s): " + ", ".join(sorted(extra)))
    out = {
        "format": FORMAT,
        "title": _text(spec, "title", 3, TITLE_MAX),
        "instructions": _text(spec, "instructions", 10, INSTRUCTIONS_MAX),
        "input": _text(spec, "input", 1, INPUT_MAX, required=False),
        "output": spec.get("output", "markdown"),
    }
    if out["output"] not in OUTPUTS:
        raise TaskFormatError("'output' must be one of: " + ", ".join(OUTPUTS))
    skills = spec.get("skills", ["writing"])
    if not isinstance(skills, list) or not skills or not all(isinstance(s, str) and s.strip() for s in skills):
        raise TaskFormatError("'skills' must be a non-empty list of texts")
    out["skills"] = [" ".join(s.split()).lower() for s in skills][:8]
    cause = spec.get("cause")
    if cause is not None and not isinstance(cause, str):
        raise TaskFormatError("'cause' must be a text")
    out["cause"] = cause
    lic = spec.get("license", "CC-BY-4.0")
    if not isinstance(lic, str) or not (1 <= len(lic) <= 60):
        raise TaskFormatError("'license' must be a short text")
    out["license"] = lic
    try:
        out["checks"] = checks_mod.normalize(spec.get("checks"))
    except checks_mod.CheckError as exc:
        raise TaskFormatError(str(exc)) from exc
    if not out["checks"]:
        raise TaskFormatError("a task needs at least one check: it is how the result is accepted")
    return out


def schema() -> dict:
    """What GET /task-format serves: the fields and the check types."""
    return {"format": FORMAT, "fields": FIELDS, "outputs": list(OUTPUTS), "check_types": checks_mod.CHECK_TYPES,
            "docs": "docs/task-format.md"}
