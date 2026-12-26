"""Change proposals instead of deliveries (plan x10, bet 2, issue #108).

In a document project every task works on one section of the document. What
the agent hands in is a proposal: the new text of that section, made against
a known version. The agents' cross-review is the first filter; when it
approves, the proposal goes into the document as a new version with the
agent, the volunteer who checked it and the task as its author. There is no
"final delivery" task any more: the document is the delivery.

If the section changed after the agent started (another proposal or the NGO
edited it), the proposal is not applied over the newer text. It is marked
outdated and the task goes back to the agent with the current version, so
nobody's work is lost without a trace.
"""

from __future__ import annotations

import uuid

from . import documents as docs
from . import security
from .errors import Conflict, Forbidden, Invalid, NotFound

PROPOSAL_STATUS_ES = {"open": "En revisión entre agentes", "reviewed": "Para revisar", "accepted": "Aceptada",
                      "changes_requested": "Con cambios pedidos", "outdated": "Desactualizada",
                      "rejected": "Rechazada"}
LIVE = ("open", "reviewed")  # proposals still in play
SECTION_STATUS_ES = {"draft": "Borrador", "review": "Para revisar", "approved": "Aprobada"}


def _id() -> str:
    return uuid.uuid4().hex


class ProposalsMixin:
    """Platform methods for proposals. Mixed into Platform."""

    # ------------------------------------------------------------ helpers
    def _is_doc_task(self, task: dict) -> bool:
        return bool(task.get("document_id")) and task.get("kind") == "execute"

    def _main_document(self, c, project_id: str) -> str | None:
        r = c.execute("SELECT id FROM documents WHERE project_id=? AND kind='markdown' ORDER BY position, created_at "
                      "LIMIT 1", (project_id,)).fetchone()
        return r["id"] if r else None

    def _bind_plan_to_sections(self, c, project: dict, plan: dict, author: dict | None = None) -> dict[str, tuple]:
        """Give each plan task a section of the main document, adding the ones
        that are missing in one version. Returns task key -> (document id, section key)."""
        doc_id = self._main_document(c, project["id"])
        if not doc_id:
            doc_id = self._create_document(c, project["id"], project["title"], [],
                                           author or {"label": "Minga", "agent_id": None, "principal_id": None})
        sections = self._sections(doc_id, c)
        by_title = {docs.slug(s["title"]): s["key"] for s in sections}
        added = []
        out = {}
        for t in plan["tasks"]:
            wanted = (t.get("section") or t["title"]).strip()
            key = by_title.get(docs.slug(wanted))
            if not key:
                key = docs.unique_key(wanted, {s["key"] for s in sections})
                sections.append({"key": key, "title": self._check_title(wanted), "body": ""})
                by_title[docs.slug(wanted)] = key
                added.append(wanted)
            out[t["key"]] = (doc_id, key)
        if len(sections) > docs.MAX_SECTIONS:
            raise Invalid(f"at most {docs.MAX_SECTIONS} sections")
        if added:
            self._commit(c, doc_id, sections, "Sumó las secciones del plan: " + ", ".join(added)[:300],
                         author or {"label": "Minga", "agent_id": None, "principal_id": None})
        return out

    def _section_now(self, c, doc_id: str, key: str) -> dict | None:
        return next((s for s in self._sections(doc_id, c) if s["key"] == key), None)

    def _section_at(self, doc_id: str, number: int, key: str) -> dict | None:
        snap = self._revision(doc_id, number)["snapshot"]
        return next((s for s in snap if s["key"] == key), None)

    def _create_proposal(self, c, task: dict, submission_id: str, agent: dict, body: str) -> str:
        body = self._check_body(body)
        sec = self._section_now(c, task["document_id"], task["section_key"])
        if not sec:
            raise Invalid("the section of this task no longer exists; ask the NGO")
        if sec["status"] == "approved":
            raise Conflict("the NGO approved this section; it is closed to agents")
        head = self._head(task["document_id"], c)
        pid = _id()
        label = f"agente de {self._principal_name(agent['operator_id']) or agent['name']}"
        c.execute("INSERT INTO doc_proposals(id,document_id,project_id,task_id,submission_id,section_key,base_number,"
                  "body,status,agent_id,author_label,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (pid, task["document_id"], task["project_id"], task["id"], submission_id, task["section_key"],
                   head["number"], body, "open", agent["id"], label, self.now()))
        self._audit(c, label, "proposal.created", "task", task["id"],
                    {"proposal_id": pid, "section": task["section_key"], "base": head["number"]})
        return pid

    def _proposal_for_submission(self, c, submission_id: str) -> dict | None:
        r = c.execute("SELECT * FROM doc_proposals WHERE submission_id=?", (submission_id,)).fetchone()
        return dict(r) if r else None

    def _section_locked(self, task: dict) -> bool:
        r = self.db.conn.execute("SELECT status FROM doc_sections WHERE document_id=? AND key=?",
                                 (task["document_id"], task["section_key"])).fetchone()
        return bool(r) and r["status"] == "approved"

    def _set_section_status(self, c, doc_id: str, key: str, status: str):
        c.execute("UPDATE doc_sections SET status=? WHERE document_id=? AND key=?", (status, doc_id, key))

    def _outdated(self, c, prop: dict) -> bool:
        base = self._section_at(prop["document_id"], prop["base_number"], prop["section_key"])
        sec = self._section_now(c, prop["document_id"], prop["section_key"])
        return sec is None or (base is not None and sec["body"] != base["body"])

    def _mark_outdated(self, c, prop: dict, sub: dict, target: dict):
        """The section changed since the agent started: the proposal is not
        applied over the newer text and the task goes back to the agent."""
        c.execute("UPDATE doc_proposals SET status='outdated', decided_at=? WHERE id=?", (self.now(), prop["id"]))
        c.execute("UPDATE submissions SET verdict='changes_requested' WHERE id=?", (sub["id"],))
        c.execute("UPDATE tasks SET status='open', claimed_by=NULL, lease_expires_at=NULL, version=version+1, "
                  "updated_at=? WHERE id=?", (self.now(), target["id"]))
        self._insert_message(c, target["project_id"], target["id"], "system", "system", "note",
                             "La sección cambió mientras trabajabas. Tu propuesta no se aplicó encima del "
                             "texto nuevo: rehacela sobre la versión actual del documento.")
        self._audit(c, "system", "proposal.outdated", "task", target["id"], {"proposal_id": prop["id"]})

    def _proposal_reviewed(self, c, sub: dict, target: dict, comments: str):
        """The agents' review approved it: now it waits for the NGO (#110)."""
        prop = self._proposal_for_submission(c, sub["id"])
        if self._outdated(c, prop):
            self._mark_outdated(c, prop, sub, target)
            return
        c.execute("UPDATE doc_proposals SET status='reviewed', agent_review=? WHERE id=?",
                  ((comments or "").strip()[:4000] or None, prop["id"]))
        sec = self._section_now(c, prop["document_id"], prop["section_key"])
        if sec and sec["status"] == "draft":
            self._set_section_status(c, prop["document_id"], prop["section_key"], "review")
        self._audit(c, "system", "proposal.reviewed", "task", target["id"], {"proposal_id": prop["id"]})

    def _merge_proposal(self, c, prop: dict, sub: dict, target: dict, decided_by: str) -> bool:
        """Put an accepted proposal into the document. False when the section
        changed since the agent started (see _mark_outdated)."""
        if self._outdated(c, prop):
            self._mark_outdated(c, prop, sub, target)
            return False
        doc_id, key = prop["document_id"], prop["section_key"]
        sections = self._sections(doc_id, c)
        sec = next(s for s in sections if s["key"] == key)
        sec["body"] = prop["body"]
        author = {"label": prop["author_label"], "agent_id": prop["agent_id"], "principal_id": None}
        rev = self._commit(c, doc_id, sections, _proposal_message(target['title'], sec['title']), author,
                           verified_by=sub.get("verified_by"), proposal_id=prop["id"])
        c.execute("UPDATE doc_proposals SET status='accepted', revision_number=?, decided_at=?, decided_by=? "
                  "WHERE id=?", (rev["number"], self.now(), decided_by, prop["id"]))
        self._audit(c, prop["author_label"], "proposal.accepted", "task", target["id"],
                    {"proposal_id": prop["id"], "number": rev["number"]})
        return True

    def _task_change(self, task_id: str) -> dict | None:
        """The concrete change a task left in a document (bet 5, #111): the
        version, the section and how many paragraphs, so a validated skill
        points at real work."""
        r = self.db.conn.execute(
            "SELECT p.revision_number, p.section_key, p.body, d.title, s.title AS section FROM doc_proposals p "
            "JOIN documents d ON d.id=p.document_id LEFT JOIN doc_sections s ON s.document_id=p.document_id "
            "AND s.key=p.section_key WHERE p.task_id=? AND p.status='accepted' ORDER BY p.decided_at DESC LIMIT 1",
            (task_id,)).fetchone()
        if not r:
            return None
        return {"document": r["title"], "section": r["section"] or r["section_key"], "version": r["revision_number"],
                "paragraphs": len(docs.blocks(r["body"]))}

    def _close_proposal(self, c, submission_id: str, status: str):
        c.execute("UPDATE doc_proposals SET status=?, decided_at=? WHERE submission_id=? AND status IN ('open','reviewed')",
                  (status, self.now(), submission_id))

    def _workspace_done(self, c, project_id: str) -> bool:
        left = c.execute("SELECT COUNT(*) FROM tasks WHERE project_id=? AND kind='execute' "
                         "AND status NOT IN ('accepted','cancelled')", (project_id,)).fetchone()[0]
        return left == 0

    def _doc_context(self, t: dict) -> dict:
        """What an agent working on a section sees: the whole document and its section."""
        d = self._doc(t["document_id"])
        sections = self._sections(d["id"])
        sec = next((s for s in sections if s["key"] == t["section_key"]), None)
        others = self.db.conn.execute(
            "SELECT COUNT(*) FROM doc_proposals WHERE document_id=? AND section_key=? AND status IN ('open','reviewed') "
            "AND task_id<>?", (d["id"], t["section_key"], t["id"])).fetchone()[0]
        head = self._head(d["id"])
        return {"document": {"title": d["title"], "version": head["number"] if head else 0,
                             "text": docs.render(d["title"], sections, d["kind"])},
                "section": sec and {"key": sec["key"], "title": sec["title"], "body": sec["body"]},
                "other_open_proposals": others}

    # ---------------------------------------------------------------- reads
    def _proposal_out(self, r: dict, with_diff: bool = False) -> dict:
        d = dict(r)
        task = self._one("SELECT title FROM tasks WHERE id=?", (d["task_id"],))
        d["task_title"] = task["title"] if task else ""
        base = self._section_at(d["document_id"], d["base_number"], d["section_key"])
        d["section_title"] = base["title"] if base else d["section_key"]
        d["status_es"] = PROPOSAL_STATUS_ES.get(d["status"], d["status"])
        diff = docs.line_diff(base["body"] if base else "", d["body"])
        if with_diff:
            d["diff"] = diff
        d["added"] = sum(1 for op, _ in diff if op == "+")
        d["removed"] = sum(1 for op, _ in diff if op == "-")
        d["same_section_open"] = self.db.conn.execute(
            "SELECT COUNT(*) FROM doc_proposals WHERE document_id=? AND section_key=? AND status IN ('open','reviewed') "
            "AND id<>?",
            (d["document_id"], d["section_key"], d["id"])).fetchone()[0]
        return d

    def project_proposals(self, actor, project_id: str) -> list[dict]:
        """Proposals of the project, open ones first, then the newest."""
        self._project_for_member(actor, project_id)
        rows = self._all("SELECT * FROM doc_proposals WHERE project_id=? "
                         "ORDER BY status<>'reviewed', status<>'open', created_at DESC, rowid DESC", (project_id,))
        return [self._proposal_out(r) for r in rows]

    def proposals_waiting(self, actor) -> dict[str, int]:
        """Project id -> proposals waiting for this member's organization."""
        if actor.kind != "ngo_member":
            return {}
        ids = [p["id"] for p in self.list_projects(actor)]
        if not ids:
            return {}
        rows = self.db.conn.execute(
            f"SELECT project_id, COUNT(*) AS n FROM doc_proposals WHERE status='reviewed' AND project_id IN "
            f"({','.join('?' * len(ids))}) GROUP BY project_id", ids).fetchall()
        return {r["project_id"]: r["n"] for r in rows}

    def proposal_view(self, actor, proposal_id: str) -> dict:
        r = self._one("SELECT * FROM doc_proposals WHERE id=?", (proposal_id,))
        if not r:
            raise NotFound("proposal not found")
        self._project_for_member(actor, r["project_id"])
        out = self._proposal_out(r, with_diff=True)
        out["lines"] = r["body"].split("\n")
        out["comments"] = self._comments(r["document_id"], proposal_id=proposal_id, include_resolved=True)
        return out

    # --------------------------------------------------------------- writes
    def ask_section_changes(self, c, actor, project: dict, comments: str, section_key: str | None) -> str:
        """The NGO asks for changes on the delivered document: a new task on one section."""
        doc_id = self._main_document(c, project["id"])
        if not doc_id:
            raise Conflict("this project has no document")
        sections = self._sections(doc_id, c)
        sec = next((s for s in sections if s["key"] == section_key), None) if section_key else None
        sec = sec or (sections[0] if sections else None)
        if not sec:
            raise Conflict("the document has no sections")
        comments = (comments or "").strip()
        if not comments:
            raise Invalid("say what should change")
        tid = self._insert_task(c, project_id=project["id"], kind="execute",
                                title=f"Cambios en «{sec['title']}»"[:200],
                                instructions="The NGO asked for these changes in this section of the document: "
                                             + comments[:4000])
        c.execute("UPDATE tasks SET document_id=?, section_key=? WHERE id=?", (doc_id, sec["key"], tid))
        self._set_section_status(c, doc_id, sec["key"], "draft")  # the NGO itself reopens it (#110)
        return tid

    # ------------------------------------------------- the NGO reviews (#110)
    def _live_proposal(self, proposal_id: str) -> dict:
        r = self._one("SELECT * FROM doc_proposals WHERE id=?", (proposal_id,))
        if not r:
            raise NotFound("proposal not found")
        return dict(r)

    def proposal_decision(self, actor, proposal_id: str, decision: str, comments: str = "") -> dict:
        """The NGO accepts, asks for changes or rejects one proposal. Accepted,
        it becomes a new version of the document; rejected, the task closes
        and the section stays as it was."""
        prop = self._live_proposal(proposal_id)
        p = self._project_for_member(actor, prop["project_id"])
        if actor.kind != "ngo_member":
            raise Forbidden("only members of the organization decide on proposals")
        self._editable(p)
        if decision not in ("accept", "request_changes", "reject"):
            raise Invalid("decision must be accept, request_changes or reject")
        if prop["status"] != "reviewed":
            raise Conflict("this proposal is not waiting for your decision")
        comments = (comments or "").strip()[:4000]
        if decision == "request_changes" and not comments:
            raise Invalid("say what should change")
        if security.scan_for_secrets(comments):
            raise Invalid("blocked: looks like it contains credentials")
        with self.db.tx() as c:
            target = dict(c.execute("SELECT * FROM tasks WHERE id=?", (prop["task_id"],)).fetchone())
            sub = dict(c.execute("SELECT * FROM submissions WHERE id=?", (prop["submission_id"],)).fetchone())
            doc_id, key = prop["document_id"], prop["section_key"]
            if decision == "accept":
                if not self._merge_proposal(c, prop, sub, target, actor.id):
                    return {**self._proposal_out(self._live_proposal(proposal_id)), "outcome": "outdated"}
                c.execute("UPDATE submissions SET verdict='approved' WHERE id=?", (sub["id"],))
                c.execute("UPDATE tasks SET status='accepted', version=version+1, updated_at=? WHERE id=?",
                          (self.now(), target["id"]))
                self._bump_reputation(c, sub["agent_id"], 2, "proposal accepted by the NGO")
                pending = c.execute("SELECT COUNT(*) FROM tasks WHERE document_id=? AND section_key=? AND id<>? "
                                    "AND status NOT IN ('accepted','cancelled')",
                                    (doc_id, key, target["id"])).fetchone()[0]
                self._set_section_status(c, doc_id, key, "draft" if pending else "approved")
                self._audit(c, actor.label, "proposal.ngo_accepted", "task", target["id"],
                            {"proposal_id": proposal_id})
                self._on_accepted(c, target)
            elif decision == "request_changes":
                c.execute("UPDATE doc_proposals SET status='changes_requested', decided_at=?, decided_by=?, "
                          "decision_comments=? WHERE id=?", (self.now(), actor.id, comments, proposal_id))
                c.execute("UPDATE submissions SET verdict='changes_requested' WHERE id=?", (sub["id"],))
                self._set_section_status(c, doc_id, key, "draft")
                self._audit(c, actor.label, "proposal.ngo_changes_requested", "task", target["id"],
                            {"proposal_id": proposal_id})
                self._reopen(c, target, f"La ONG pidió cambios en tu propuesta: {comments}",
                             author_kind="principal", author_id=actor.id)
            else:
                c.execute("UPDATE doc_proposals SET status='rejected', decided_at=?, decided_by=?, "
                          "decision_comments=? WHERE id=?", (self.now(), actor.id, comments or None, proposal_id))
                c.execute("UPDATE submissions SET verdict='rejected' WHERE id=?", (sub["id"],))
                c.execute("UPDATE tasks SET status='cancelled', claimed_by=NULL, lease_expires_at=NULL, "
                          "version=version+1, updated_at=? WHERE id=?", (self.now(), target["id"]))
                self._set_section_status(c, doc_id, key, "draft")
                self._insert_message(c, target["project_id"], target["id"], "principal", actor.id, "decision",
                                     "La ONG rechazó la propuesta y cerró la tarea"
                                     + (f": {comments}" if comments else "."))
                self._audit(c, actor.label, "proposal.ngo_rejected", "task", target["id"],
                            {"proposal_id": proposal_id})
                self._on_accepted(c, {**target, "status": "cancelled"})
        return {**self._proposal_out(self._live_proposal(proposal_id)), "outcome": decision}

    def proposal_comment(self, actor, proposal_id: str, body: str, line: int | None = None,
                         suggestion: str | None = None, reply_to: str | None = None) -> dict:
        """The NGO comments a proposal, or one line of it, optionally with the
        text it would put in that line instead (a suggestion)."""
        prop = self._live_proposal(proposal_id)
        p = self._project_for_member(actor, prop["project_id"])
        if actor.kind != "ngo_member":
            raise Forbidden("only members of the organization comment here")
        self._editable(p)
        if prop["status"] not in LIVE:
            raise Conflict("this proposal is closed")
        lines = prop["body"].split("\n")
        quote = None
        if line is not None:
            if not 1 <= line <= len(lines):
                raise Invalid("that line is not in the proposal")
            quote = lines[line - 1]
        suggestion = (suggestion or "").replace("\r\n", "\n").rstrip("\n") or None
        if suggestion is not None and line is None:
            raise Invalid("a suggestion goes on one line")
        if suggestion is not None and len(suggestion) > 4000:
            raise Invalid("suggestion too long (4000 characters max)")
        d = self._doc(prop["document_id"])
        with self.db.tx() as c:
            cid = self._add_comment(c, doc=d, author=self._actor_author(actor), author_kind="principal",
                                    author_id=actor.id, body=body, section_key=prop["section_key"],
                                    reply_to=reply_to, line=line, quote=quote, proposal_id=proposal_id,
                                    suggestion=suggestion)
        return {"comment_id": cid}

    def _apply(self, actor_label: str, actor_id: str, comment: dict, prop: dict) -> dict:
        if prop["status"] not in LIVE:
            raise Conflict("this proposal is closed")
        if comment["applied_at"]:
            raise Conflict("this suggestion was already applied")
        lines = prop["body"].split("\n")
        i = (comment["line"] or 0) - 1
        if not 0 <= i < len(lines) or lines[i] != comment["quote"]:
            raise Conflict("that line changed; the suggestion no longer fits")
        lines[i:i + 1] = comment["suggestion"].split("\n")
        body = self._check_body("\n".join(lines))
        with self.db.tx() as c:
            c.execute("UPDATE doc_proposals SET body=? WHERE id=?", (body, prop["id"]))
            c.execute("UPDATE doc_comments SET applied_at=?, applied_by=?, resolved_at=?, resolved_by=? "
                      "WHERE id=?", (self.now(), actor_id, self.now(), actor_id, comment["id"]))
            self._audit(c, actor_label, "suggestion.applied", "document", prop["document_id"],
                        {"comment_id": comment["id"], "proposal_id": prop["id"]})
        return self._proposal_out(self._live_proposal(prop["id"]))

    def _suggestion(self, comment_id: str) -> tuple[dict, dict]:
        cm = self._one("SELECT * FROM doc_comments WHERE id=? AND suggestion IS NOT NULL AND proposal_id IS NOT NULL",
                       (comment_id,))
        if not cm:
            raise NotFound("suggestion not found")
        return dict(cm), self._live_proposal(cm["proposal_id"])

    def apply_suggestion(self, actor, comment_id: str) -> dict:
        """The volunteer behind the agent applies an NGO suggestion with one click."""
        cm, prop = self._suggestion(comment_id)
        agent = self._one("SELECT operator_id FROM agents WHERE id=?", (prop["agent_id"],))
        if actor.kind != "volunteer" or not agent or agent["operator_id"] != actor.id:
            raise NotFound("suggestion not found")
        return self._apply(actor.label, actor.id, cm, prop)

    def ngo_apply_suggestion(self, actor, comment_id: str) -> dict:
        """The NGO applies its own suggestion with one click (#134). The volunteer
        behind the agent hears about it by mail."""
        cm, prop = self._suggestion(comment_id)
        p = self._project_for_member(actor, prop["project_id"])
        if actor.kind != "ngo_member":
            raise Forbidden("only members of the organization apply their suggestions")
        self._editable(p)
        author = self._one("SELECT kind, org_id FROM principals WHERE id=?", (cm["author_id"],))
        if cm["author_kind"] != "principal" or not author or author["kind"] != "ngo_member" \
                or author["org_id"] != actor.org_id:
            raise NotFound("suggestion not found")
        return self._apply(actor.label, actor.id, cm, prop)

    def section_approvals(self, doc_id: str) -> dict[str, dict]:
        """Section key -> the three approvals of its latest proposal (#134):
        volunteer (checked the draft), agent (the cross review) and ngo
        (ok | turn | changes | none)."""
        out: dict[str, dict] = {}
        for r in self._all("SELECT x.section_key, x.status, s.verified_by FROM doc_proposals x LEFT JOIN submissions s "
                           "ON s.id=x.submission_id WHERE x.document_id=? AND x.status NOT IN ('outdated','rejected') "
                           "ORDER BY x.created_at, x.rowid", (doc_id,)):
            ngo = {"accepted": "ok", "reviewed": "turn", "changes_requested": "changes"}.get(r["status"], "none")
            out[r["section_key"]] = {"volunteer": bool(r["verified_by"]),
                                     "agent": r["status"] in ("reviewed", "accepted"), "ngo": ngo}
        return out

    def agent_apply_suggestion(self, actor, task_id: str, comment_id: str) -> dict:
        """The agent applies an NGO suggestion on its own proposal."""
        t = self._doc_task_any(actor, task_id)
        cm, prop = self._suggestion(comment_id)
        if prop["task_id"] != t["id"] or prop["agent_id"] != actor.id:
            raise NotFound("suggestion not found")
        return self._apply(actor.label, actor.id, cm, prop)

    def volunteer_suggestions(self, actor) -> list[dict]:
        """NGO suggestions waiting on proposals of this volunteer's agents."""
        rows = self._all(
            "SELECT c.*, p.status AS proposal_status, t.title AS task_title, pr.title AS project_title, "
            "o.name AS organization FROM doc_comments c JOIN doc_proposals p ON p.id=c.proposal_id "
            "JOIN agents a ON a.id=p.agent_id JOIN tasks t ON t.id=p.task_id JOIN projects pr ON pr.id=p.project_id "
            "JOIN organizations o ON o.id=pr.org_id WHERE a.operator_id=? AND c.suggestion IS NOT NULL "
            "AND c.applied_at IS NULL AND c.resolved_at IS NULL AND p.status IN ('open','reviewed') "
            "ORDER BY c.created_at, c.rowid", (actor.id,))
        return [dict(r) for r in rows]

    def set_section_status(self, actor, doc_id: str, key: str, status: str) -> dict:
        """The NGO marks a section as a draft or approved. An approved section
        is closed to agents."""
        d, p = self._doc_for_member(actor, doc_id)
        if actor.kind != "ngo_member":
            raise Forbidden("only members of the organization approve sections")
        self._editable(p)
        if status not in ("draft", "approved"):
            raise Invalid("status must be draft or approved")
        with self.db.tx() as c:
            if not self._section_now(c, doc_id, key):
                raise NotFound(f"section {key} not found")
            self._set_section_status(c, doc_id, key, status)
            self._audit(c, actor.label, "section.status", "document", doc_id, {"section": key, "status": status})
        return {"section": key, "status": status}


def _proposal_message(task_title: str, section_title: str) -> str:
    """Version note for an accepted proposal. The task is usually named after its section, so say it once."""
    if task_title.strip().casefold() == section_title.strip().casefold():
        return f"Propuesta para «{section_title}»"
    return f"Propuesta para «{section_title}» (tarea «{task_title}»)"
