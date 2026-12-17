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
from .errors import Conflict, Invalid, NotFound

PROPOSAL_STATUS_ES = {"open": "Abierta", "accepted": "Aceptada", "changes_requested": "Con cambios pedidos",
                      "outdated": "Desactualizada", "rejected": "Rechazada"}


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

    def _merge_proposal(self, c, sub: dict, target: dict) -> bool:
        """Put an approved proposal into the document. False when the section
        changed since the agent started: the proposal is outdated and the task
        goes back to the agent with the current text."""
        prop = self._proposal_for_submission(c, sub["id"])
        if not prop:
            return True
        doc_id, key = prop["document_id"], prop["section_key"]
        base = self._section_at(doc_id, prop["base_number"], key)
        sections = self._sections(doc_id, c)
        sec = next((s for s in sections if s["key"] == key), None)
        if sec is None or (base is not None and sec["body"] != base["body"]):
            c.execute("UPDATE doc_proposals SET status='outdated', decided_at=? WHERE id=?", (self.now(), prop["id"]))
            c.execute("UPDATE submissions SET verdict='changes_requested' WHERE id=?", (sub["id"],))
            c.execute("UPDATE tasks SET status='open', claimed_by=NULL, lease_expires_at=NULL, version=version+1, "
                      "updated_at=? WHERE id=?", (self.now(), target["id"]))
            self._insert_message(c, target["project_id"], target["id"], "system", "system", "note",
                                 "La sección cambió mientras trabajabas. Tu propuesta no se aplicó encima del "
                                 "texto nuevo: rehacela sobre la versión actual del documento.")
            self._audit(c, "system", "proposal.outdated", "task", target["id"], {"proposal_id": prop["id"]})
            return False
        sec["body"] = prop["body"]
        author = {"label": prop["author_label"], "agent_id": prop["agent_id"], "principal_id": None}
        rev = self._commit(c, doc_id, sections, f"Propuesta de «{target['title']}» en «{sec['title']}»", author,
                           verified_by=sub.get("verified_by"), proposal_id=prop["id"])
        c.execute("UPDATE doc_proposals SET status='accepted', revision_number=?, decided_at=? WHERE id=?",
                  (rev["number"], self.now(), prop["id"]))
        self._audit(c, prop["author_label"], "proposal.accepted", "task", target["id"],
                    {"proposal_id": prop["id"], "number": rev["number"]})
        return True

    def _close_proposal(self, c, submission_id: str, status: str):
        c.execute("UPDATE doc_proposals SET status=?, decided_at=? WHERE submission_id=? AND status='open'",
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
            "SELECT COUNT(*) FROM doc_proposals WHERE document_id=? AND section_key=? AND status='open' "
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
            "SELECT COUNT(*) FROM doc_proposals WHERE document_id=? AND section_key=? AND status='open' AND id<>?",
            (d["document_id"], d["section_key"], d["id"])).fetchone()[0]
        return d

    def project_proposals(self, actor, project_id: str) -> list[dict]:
        """Proposals of the project, open ones first, then the newest."""
        self._project_for_member(actor, project_id)
        rows = self._all("SELECT * FROM doc_proposals WHERE project_id=? "
                         "ORDER BY status<>'open', created_at DESC, rowid DESC", (project_id,))
        return [self._proposal_out(r) for r in rows]

    def proposal_view(self, actor, proposal_id: str) -> dict:
        r = self._one("SELECT * FROM doc_proposals WHERE id=?", (proposal_id,))
        if not r:
            raise NotFound("proposal not found")
        self._project_for_member(actor, r["project_id"])
        return self._proposal_out(r, with_diff=True)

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
        return tid
