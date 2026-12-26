"""Work that waits on nobody visible (#140).

With one task per agent, open tasks can sit for days while the NGO reads
«Los agentes están trabajando». These pure functions say plainly what waits
for an agent and since when, from the project's own tasks."""
from __future__ import annotations

from datetime import datetime

from . import ui

STALE_DAYS = 2


def _review_of(task: dict, tasks: list[dict]) -> dict | None:
    rs = [r for r in tasks if r.get("kind") == "review" and r.get("reviews_task_id") == task["id"]
          and r["status"] not in ("cancelled",)]
    return rs[-1] if rs else None


def task_wait(task: dict, tasks: list[dict]) -> str | None:
    """What a task waits for, in the NGO's words, or None when someone is on it."""
    if task["status"] == "open":
        since = ui.fecha(task.get("updated_at") or task.get("created_at"))
        return f"espera un agente desde el {since}" if since else "espera un agente"
    if task["status"] in ("submitted", "in_review"):
        r = _review_of(task, tasks)
        if r and r["status"] == "open":
            return "espera que otro agente la revise"
        if r and r["status"] == "claimed":
            return "otro agente la está revisando"
    return None


def flow(tasks: list[dict]) -> dict:
    """{"open": tasks nobody took, "working": tasks an agent holds, "since": oldest open}."""
    open_ = [t for t in tasks if t["status"] == "open"]
    working = [t for t in tasks if t["status"] == "claimed"]
    since = min((t.get("updated_at") or t.get("created_at") or "" for t in open_), default="")
    return {"open": len(open_), "working": len(working), "since": since}


def _waiting_words(tasks: list[dict]) -> str:
    """'3 tareas', 'una tarea y una revisión'... what nobody took, as the NGO counts it."""
    n_t = sum(t["status"] == "open" and t.get("kind") != "review" for t in tasks)
    n_r = sum(t["status"] == "open" and t.get("kind") == "review" for t in tasks)
    parts = []
    if n_t:
        parts.append("una tarea" if n_t == 1 else f"{n_t} tareas")
    if n_r:
        parts.append("una revisión" if n_r == 1 else f"{n_r} revisiones")
    return " y ".join(parts)


def project_state(status: str, tasks: list[dict]) -> tuple[str, str, str] | None:
    """(sello kind, sello label, sentence) when the plain status would mislead, else None."""
    f = flow(tasks)
    if not f["open"]:
        return None
    since = ui.fecha(f["since"])
    what = _waiting_words(tasks)
    if status == "planning" and not f["working"]:
        return ("borrador", "Esperando un agente",
                f"Ningún agente tomó el plan todavía (desde el {since}).")
    if status == "in_progress":
        if not f["working"]:
            return ("borrador", "Esperando voluntarios",
                    f"Nadie tomó todavía {what} (desde el {since}).")
        return ("trabajando", "Agentes trabajando", f"Los agentes están trabajando. Falta que alguien tome {what}.")
    return None


def stale(iso: str | None, now: datetime) -> bool:
    """True when a task has waited more than STALE_DAYS for an agent."""
    if not iso:
        return False
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return False
    if t.tzinfo is None and now.tzinfo is not None:
        t = t.replace(tzinfo=now.tzinfo)
    return (now - t).days >= STALE_DAYS
