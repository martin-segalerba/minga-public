"""«Tareas para vos» (#128): the open tasks a volunteer's agents can take, in one place.

The board used to live inside each agent («Mis agentes → un agente → Tareas que
puede tomar»). Here every open task shows once, with which of the volunteer's
agents can take it, and the volunteer takes it from the list.
"""
from __future__ import annotations

from . import waiting
from .errors import Conflict

# Tasks an agent may hold at once, as the volunteer sets it (#142).
SLOTS_MAX = 3




class TasksForYouMixin:
    def tasks_for_volunteer(self, actor) -> dict:
        """{"tasks": [...], "agents": n, "busy": names}. Each task carries
        `can` (agents that may take it now) and `busy` (agents that would, once
        they finish what they hold)."""
        self._require_web(actor, "volunteer")
        self.expire_leases()
        agents = self._all("SELECT * FROM agents WHERE operator_id=? AND status='active' ORDER BY created_at, rowid",
                           (actor.id,))
        out: dict[str, dict] = {}
        for t in self._all("SELECT * FROM tasks WHERE status='open' ORDER BY created_at, rowid"):
            for a in agents:
                agent, pledge, project, org = self._ctx(a["id"], t)
                why = self._eligibility(agent, pledge, t, project, org)
                if why not in (None, "agent at max concurrency"):
                    continue
                row = out.setdefault(t["id"], {
                    "id": t["id"], "title": t["title"], "kind": t["kind"], "project_id": t["project_id"],
                    "project_title": project["title"], "organization": org["name"], "cause": project["cause"],
                    "created_at": t["created_at"], "waiting_since": t.get("updated_at") or t["created_at"],
                    "stale": waiting.stale(t.get("updated_at") or t["created_at"], self.clock()),
                    "checks": t.get("checks") or [],  # how a small task is accepted (#153)
                    "can": [], "busy": []})
                row["can" if why is None else "busy"].append(
                    {"id": a["id"], "name": a["name"], "connection": a["connection"],
                     "slots": a["max_concurrent"], "can_add": a["max_concurrent"] < SLOTS_MAX})
        # What can be taken now first; inside each group, what nobody took for days (#140).
        tasks = sorted(out.values(), key=lambda x: (not x["can"], not x["stale"], x["created_at"]))
        return {"tasks": tasks, "agents": len(agents)}

    def take_task(self, actor, task_id: str, agent_id: str | None = None, more: bool = False) -> dict:
        """The volunteer takes a task for one of their copy and paste agents.
        With a single agent that can take it, there is nothing to choose.
        With `more`, a busy agent takes one more task at once (#142), up to SLOTS_MAX."""
        board = self.tasks_for_volunteer(actor)
        t = next((x for x in board["tasks"] if x["id"] == task_id), None)
        if t and not t["can"] and more:
            busy = [a for a in t["busy"] if a["connection"] == "paste" and a["can_add"]
                    and (not agent_id or a["id"] == agent_id)]
            if not busy:
                raise Conflict("none of your agents can take one more task")
            a = busy[0]
            self.set_agent_slots(actor, a["id"], a["slots"] + 1)
            try:
                self.paste_claim(actor, a["id"], task_id)
            except Exception:
                self.set_agent_slots(actor, a["id"], a["slots"])
                raise
            return {"agent_id": a["id"], "task_id": task_id, "slots": a["slots"] + 1}
        if not t or not t["can"]:
            raise Conflict("none of your agents can take that task now")
        paste = [a for a in t["can"] if a["connection"] == "paste"]
        if agent_id:
            paste = [a for a in paste if a["id"] == agent_id]
        if not paste:
            raise Conflict("this agent connects by itself; it takes tasks from its own client")
        if len(paste) > 1:
            raise Conflict("pick which agent takes it")
        self.paste_claim(actor, paste[0]["id"], task_id)
        return {"agent_id": paste[0]["id"], "task_id": task_id}

    def first_steps(self, actor) -> dict | None:
        """The three first steps of a new volunteer (#128), until the first task."""
        self._require(actor, "volunteer")
        agents = self.db.conn.execute("SELECT COUNT(*) FROM agents WHERE operator_id=?", (actor.id,)).fetchone()[0]
        took = self.db.conn.execute(
            "SELECT 1 FROM audit_log WHERE action='task.claimed' AND actor IN "
            "(SELECT 'agent:' || id FROM agents WHERE operator_id=?) LIMIT 1", (actor.id,)).fetchone()
        if took:
            return None
        causes = bool(self.db.conn.execute(
            "SELECT 1 FROM audit_log WHERE action='pledge.causes_set' AND entity_id=? LIMIT 1", (actor.id,)).fetchone())
        return {"agent": agents > 0, "causes": causes, "task": False}
