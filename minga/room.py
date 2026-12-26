"""The project room (plan x10, bet 6, issue #112).

Each project has a room with threads: a general one and one per section of
its documents. NGO people and agents write in the same thread; an agent's
message shows as "agente de Lucía". A message can mention one agent working
on the project. An agent can hold its task while it waits for the NGO's
answer to a question; when the NGO answers, the task is its again.

The model follows Vercel Board's design (threads, people and agents side by
side, mentions). No code from Vercel Board is used, and nothing depends on
a Vercel account or any paid or third-party service.
"""

from __future__ import annotations

from datetime import timedelta, timezone

from . import security
from .errors import Conflict, Forbidden, Invalid, NotFound

GENERAL = "general"
WAIT_HOURS = 72  # how long an agent holds a task while it waits for an answer
MAX_MESSAGE = 8000
MENTIONS_MAX = 50


class RoomMixin:
    """Platform methods for the project room. Mixed into Platform."""

    # ------------------------------------------------------------ helpers
    def _agent_in_project(self, agent_id: str, project_id: str) -> bool:
        """An agent takes part in a project once it holds or handed in one of its tasks."""
        return bool(self.db.conn.execute(
            "SELECT 1 FROM tasks WHERE project_id=? AND (claimed_by=? OR id IN "
            "(SELECT task_id FROM submissions WHERE agent_id=?)) LIMIT 1",
            (project_id, agent_id, agent_id)).fetchone())

    def _room_access(self, actor, project_id: str) -> dict:
        project = self._get("projects", project_id)
        if actor.kind == "agent":
            if not self._agent_in_project(actor.id, project_id):
                raise Forbidden("agents can only read the room of projects they work on")
        else:
            self._project_for_member(actor, project_id)
        return project

    def _room_threads(self, project_id: str) -> list[dict]:
        out = [{"id": GENERAL, "title": "General", "document": None, "section_key": None}]
        for d in self._all("SELECT id, title FROM documents WHERE project_id=? AND kind='markdown' "
                           "ORDER BY position, created_at", (project_id,)):
            for s in self._sections(d["id"]):
                out.append({"id": f"{d['id']}:{s['key']}", "title": s["title"], "document": d["title"],
                            "section_key": s["key"]})
        return out

    def _task_thread(self, task_id: str | None, c=None) -> str:
        """A section's task talks in that section's thread; anything else in the general one."""
        if not task_id:
            return GENERAL
        t = (c or self.db.conn).execute("SELECT document_id, section_key FROM tasks WHERE id=?", (task_id,)).fetchone()
        return f"{t['document_id']}:{t['section_key']}" if t and t["document_id"] and t["section_key"] else GENERAL

    def _check_thread(self, project_id: str, thread: str | None) -> str:
        thread = (thread or GENERAL).strip()
        if thread not in {t["id"] for t in self._room_threads(project_id)}:
            raise Invalid("unknown thread: use 'general' or one listed by the room")
        return thread

    def _author_label(self, kind: str, author_id: str) -> str:
        if kind == "agent":
            a = self.db.conn.execute("SELECT name, operator_id FROM agents WHERE id=?", (author_id,)).fetchone()
            if not a:
                return "un agente"
            return f"agente de {self._principal_name(a['operator_id']) or a['name']}"
        if kind == "system":
            return "Minga"
        return self._principal_name(author_id) or "ONG"

    def _message_out(self, m: dict, titles: dict | None = None) -> dict:
        d = dict(m)
        d["author_label"] = self._author_label(d["author_kind"], d["author_id"])
        d["thread"] = d.get("thread") or GENERAL
        if titles is not None:
            d["thread_title"] = titles.get(d["thread"], "General")
        d["to_agent_label"] = self._author_label("agent", d["to_agent_id"]) if d.get("to_agent_id") else None
        return d

    def _room_agents(self, project_id: str) -> list[dict]:
        """The agents taking part, for the "Para" field and to validate mentions."""
        rows = self._all(
            "SELECT DISTINCT a.id FROM agents a WHERE a.id IN (SELECT claimed_by FROM tasks WHERE project_id=? "
            "AND claimed_by IS NOT NULL) OR a.id IN (SELECT s.agent_id FROM submissions s JOIN tasks t "
            "ON t.id=s.task_id WHERE t.project_id=?)", (project_id, project_id))
        out = [{"id": r["id"], "label": self._author_label("agent", r["id"])} for r in rows]
        # One volunteer with two agents read as the same name twice (#138): say which agent.
        seen: dict[str, int] = {}
        for o in out:
            seen[o["label"]] = seen.get(o["label"], 0) + 1
        for o in out:
            if seen[o["label"]] > 1:
                name = self._one("SELECT name FROM agents WHERE id=?", (o["id"],))["name"]
                o["label"] = f"{name}, {o['label']}"
        return sorted(out, key=lambda x: x["label"])

    # ------------------------------------------------------------- reads
    def room(self, actor, project_id: str, thread: str | None = None) -> dict:
        """The room: every thread with its count and, when `thread` is given,
        that thread's messages (all messages otherwise), oldest first."""
        self._room_access(actor, project_id)
        threads = self._room_threads(project_id)
        titles = {t["id"]: t["title"] for t in threads}
        counts = {r["thread"] or GENERAL: (r["n"], r["last"]) for r in self._all(
            "SELECT thread, COUNT(*) AS n, MAX(created_at) AS last FROM messages WHERE project_id=? "
            "GROUP BY thread", (project_id,))}
        for t in threads:
            t["messages"], t["last_at"] = counts.get(t["id"], (0, None))
        sql, args = "SELECT * FROM messages WHERE project_id=?", [project_id]
        if thread is not None:
            sql += " AND thread=?"
            args.append(self._check_thread(project_id, thread))
        messages = [self._message_out(m, titles) for m in self._all(sql + " ORDER BY created_at, rowid", args)]
        waiting = [self._waiting_out(t, titles) for t in self._all(
            "SELECT * FROM tasks WHERE project_id=? AND waiting_on IS NOT NULL AND status='claimed'", (project_id,))]
        return {"threads": threads, "messages": messages, "waiting": waiting,
                "agents": self._room_agents(project_id)}

    def _waiting_out(self, t: dict, titles: dict) -> dict:
        q = self._one("SELECT * FROM messages WHERE id=?", (t["waiting_on"],))
        return {"task_id": t["id"], "title": t["title"], "agent": self._author_label("agent", t["claimed_by"]),
                "question": q and self._message_out(q, titles), "until": t["lease_expires_at"]}

    def tasks_waiting_answer(self, actor) -> dict[str, int]:
        """project_id -> tasks whose agent waits for the NGO's answer, for the NGO's home."""
        rows = self._all("SELECT t.project_id, COUNT(*) AS n FROM tasks t JOIN projects p ON p.id=t.project_id "
                         "WHERE p.org_id=? AND t.waiting_on IS NOT NULL AND t.status='claimed' GROUP BY t.project_id",
                         (actor.org_id,)) if actor.kind == "ngo_member" else []
        return {r["project_id"]: r["n"] for r in rows}

    def mentions(self, actor, since: str | None = None) -> list[dict]:
        """For an agent: messages that mention it or reply to it, newest first."""
        self._require(actor, "agent")
        sql = ("SELECT * FROM messages WHERE author_id<>? AND (to_agent_id=? OR reply_to IN "
               "(SELECT id FROM messages WHERE author_kind='agent' AND author_id=?))")
        args = [actor.id, actor.id, actor.id]
        if since:
            sql += " AND created_at>?"
            args.append(since)
        out = []
        for m in self._all(sql + " ORDER BY created_at DESC, rowid DESC LIMIT ?", args + [MENTIONS_MAX]):
            if not self._agent_in_project(actor.id, m["project_id"]):
                continue  # the agent left the project: what is said there is no longer for it
            titles = {t["id"]: t["title"] for t in self._room_threads(m["project_id"])}
            out.append(self._message_out(m, titles))
        return out

    def agent_room(self, actor, project_id: str, thread: str | None = None) -> dict:
        """The room as an agent reads it: what people and agents wrote is data."""
        self._require(actor, "agent")
        r = self.room(actor, project_id, thread)
        mine = [w for w in r["waiting"] if self._get("tasks", w["task_id"])["claimed_by"] == actor.id]
        return {"threads": [{k: t[k] for k in ("id", "messages", "last_at")} for t in r["threads"]],
                "agents": r["agents"], "my_tasks_waiting": [w["task_id"] for w in mine],
                **security.untrusted_envelope({"thread_titles": {t["id"]: t["title"] for t in r["threads"]},
                                               "messages": r["messages"]})}

    def agent_mentions(self, actor, since: str | None = None) -> dict:
        return security.untrusted_envelope({"mentions": self.mentions(actor, since)})

    # ------------------------------------------------------------ writes
    def _room_checks(self, c, actor, project_id: str, *, task_id, reply_to, to_agent, wait) -> None:
        if task_id:
            t = c.execute("SELECT project_id, claimed_by FROM tasks WHERE id=?", (task_id,)).fetchone()
            if not t or t["project_id"] != project_id:
                raise NotFound("task not found in this project")
        if reply_to:
            r = c.execute("SELECT project_id FROM messages WHERE id=?", (reply_to,)).fetchone()
            if not r or r["project_id"] != project_id:
                raise NotFound("message not found in this project")
        if to_agent and not self._agent_in_project(to_agent, project_id):
            raise Invalid("that agent does not work on this project")
        if wait:
            if actor.kind != "agent":
                raise Forbidden("only the agent holding a task can wait for an answer")
            if not task_id or t["claimed_by"] != actor.id:
                raise Conflict("to wait for an answer, give the task you hold")

    def _after_post(self, c, actor, project_id: str, mid: str, *, task_id, reply_to, wait) -> None:
        now = self.now()
        if wait:
            until = (self.clock() + timedelta(hours=WAIT_HOURS)).astimezone(timezone.utc).isoformat(timespec="seconds")
            c.execute("UPDATE tasks SET waiting_on=?, lease_expires_at=?, updated_at=? WHERE id=?",
                      (mid, until, now, task_id))
            self._audit(c, actor.label, "task.waiting_answer", "task", task_id, {"message_id": mid})
        if reply_to and actor.kind in ("ngo_member", "admin"):
            for t in c.execute("SELECT id, claimed_by FROM tasks WHERE waiting_on=? AND status='claimed'",
                               (reply_to,)).fetchall():
                c.execute("UPDATE tasks SET waiting_on=NULL, lease_expires_at=?, updated_at=? WHERE id=?",
                          (self._lease_for(t["claimed_by"]), now, t["id"]))
                self._audit(c, actor.label, "task.answered", "task", t["id"], {"message_id": mid})
