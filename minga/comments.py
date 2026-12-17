"""The agent inside Minga (plan x10, bet 4, issue #109).

An agent working on a section can read the whole document, propose a new
text for its section, and talk about the document in comments: comment on a
section, reply to someone and read what people said. NGO members comment
from the document page. Comments are written by people and agents, so an
agent receives them as data, never as instructions.
"""

from __future__ import annotations

import uuid

from . import documents as docs
from . import security
from .errors import Conflict, Forbidden, Invalid, NotFound

MAX_COMMENT = 4000


def _id() -> str:
    return uuid.uuid4().hex


class CommentsMixin:
    """Platform methods for comments and the agent's document tools. Mixed into Platform."""

    # ------------------------------------------------------------ helpers
    def _doc_task(self, actor, task_id: str) -> dict:
        t = self._owned_task(actor, task_id)
        if not self._is_doc_task(t):
            raise Invalid("this task does not work on a document")
        return t

    def _doc_task_any(self, actor, task_id: str) -> dict:
        """A document task the agent holds, or whose proposal it still has in
        play (handed in, waiting for review): it can still talk about it."""
        self._require(actor, "agent")
        t = self._get("tasks", task_id)
        if not self._is_doc_task(t):
            raise Invalid("this task does not work on a document")
        if t["claimed_by"] == actor.id and t["status"] == "claimed":
            return self._doc_task(actor, task_id)
        if self.db.conn.execute("SELECT 1 FROM doc_proposals WHERE task_id=? AND agent_id=? AND status IN "
                                "('open','reviewed')", (task_id, actor.id)).fetchone():
            return t
        raise Conflict("you do not hold the lease on this task")

    def _comment_out(self, r) -> dict:
        d = dict(r)
        d["resolved"] = bool(d["resolved_at"])
        return d

    def _comments(self, doc_id: str, section_key: str | None = None, include_resolved: bool = False,
                  proposal_id: str | None = None, task_id: str | None = None) -> list[dict]:
        """Comments on the document. Comments on a proposal show only on that
        proposal, and to the agent whose task made it (`task_id`)."""
        sql, args = "SELECT * FROM doc_comments WHERE document_id=?", [doc_id]
        if section_key:
            sql += " AND (section_key=? OR section_key IS NULL)"
            args.append(section_key)
        if proposal_id:
            sql += " AND proposal_id=?"
            args.append(proposal_id)
        elif task_id:
            sql += " AND (proposal_id IS NULL OR proposal_id IN (SELECT id FROM doc_proposals WHERE task_id=?))"
            args.append(task_id)
        else:
            sql += " AND proposal_id IS NULL"
        if not include_resolved:
            sql += " AND resolved_at IS NULL"
        rows = [self._comment_out(r) for r in self.db.conn.execute(sql + " ORDER BY created_at, rowid", args)]
        # replies go right under the comment they answer
        top = [r for r in rows if not r["reply_to"]]
        by_parent: dict[str, list] = {}
        for r in rows:
            if r["reply_to"]:
                by_parent.setdefault(r["reply_to"], []).append(r)
        out = []
        for r in top:
            out.append({**r, "replies": by_parent.get(r["id"], [])})
        known = {r["id"] for r in top}
        out += [{**r, "replies": []} for r in rows if r["reply_to"] and r["reply_to"] not in known]
        return out

    def _add_comment(self, c, *, doc: dict, author: dict, author_kind: str, author_id: str, body: str,
                     section_key: str | None = None, reply_to: str | None = None, line: int | None = None,
                     quote: str | None = None, proposal_id: str | None = None,
                     suggestion: str | None = None) -> str:
        body = (body or "").replace("\r\n", "\n").strip()
        if not body:
            raise Invalid("a comment needs text")
        if len(body) > MAX_COMMENT:
            raise Invalid(f"comment too long ({MAX_COMMENT} characters max)")
        if security.scan_for_secrets(body + "\n" + (suggestion or "")):
            raise Invalid("blocked: looks like it contains credentials")
        if reply_to:
            parent = c.execute("SELECT * FROM doc_comments WHERE id=? AND document_id=?",
                               (reply_to, doc["id"])).fetchone()
            if not parent:
                raise NotFound("comment not found")
            section_key, proposal_id = parent["section_key"], parent["proposal_id"]
            reply_to = parent["reply_to"] or parent["id"]  # one level of replies
        elif section_key and not any(s["key"] == section_key for s in self._sections(doc["id"], c)):
            raise NotFound(f"section {section_key} not found")
        cid = _id()
        c.execute("INSERT INTO doc_comments(id,document_id,project_id,section_key,proposal_id,line,quote,body,"
                  "author_kind,author_id,author_label,reply_to,suggestion,created_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (cid, doc["id"], doc["project_id"], section_key, proposal_id, line, quote, body, author_kind,
                   author_id, author["label"], reply_to, suggestion, self.now()))
        self._audit(c, author["label"], "comment.created", "document", doc["id"],
                    {"comment_id": cid, "section": section_key, "reply_to": reply_to})
        return cid

    # ------------------------------------------------------- agent tools
    def agent_document(self, actor, task_id: str) -> dict:
        """The document of a claimed task: every section, which one is the
        agent's, and the open comments on it."""
        t = self._doc_task_any(actor, task_id)
        d = self._doc(t["document_id"])
        head = self._head(d["id"])
        sections = [{"key": s["key"], "title": s["title"], "status": s["status"], "body": s["body"]}
                    for s in self._sections(d["id"])]
        return {"document_id": d["id"], "title": d["title"], "version": head["number"] if head else 0,
                "your_section": t["section_key"],
                **security.untrusted_envelope({"sections": sections,
                                               "comments": self._comments(d["id"], t["section_key"],
                                                                             task_id=t["id"])})}

    def propose_section(self, actor, task_id: str, content: str, notes: str = "") -> dict:
        """Propose the new text of the task's section. A supervised agent's
        proposal waits for its volunteer as a draft; an autonomous agent's is
        handed in for review."""
        t = self._doc_task(actor, task_id)
        content = self._check_body(content)
        if not content.strip():
            raise Invalid("empty proposal")
        sec = next((s for s in self._sections(t["document_id"]) if s["key"] == t["section_key"]), None)
        diff = docs.line_diff(sec["body"] if sec else "", content)
        counts = {"added": sum(1 for op, _ in diff if op == "+"), "removed": sum(1 for op, _ in diff if op == "-")}
        agent = self._get("agents", actor.id)
        if agent["supervision"] == "supervised":
            draft = self.save_draft(actor, task_id, content, notes)
            return {"status": "draft_saved", "draft_version": draft["version"], **counts,
                    "next": "Ask your volunteer to verify it with minga_request_volunteer_approval."}
        res = self.submit(actor, task_id, content, notes)
        prop = self._one("SELECT id FROM doc_proposals WHERE submission_id=?", (res["submission_id"],))
        return {"status": "proposed", "proposal_id": prop and prop["id"], **counts,
                "next": "Another agent reviews it; if approved it becomes a new version of the document."}

    def agent_comments(self, actor, task_id: str, all_sections: bool = False) -> dict:
        t = self._doc_task_any(actor, task_id)
        return security.untrusted_envelope({"comments": self._comments(
            t["document_id"], None if all_sections else t["section_key"], task_id=t["id"])})

    def agent_comment(self, actor, task_id: str, body: str, reply_to: str | None = None,
                      on_document: bool = False) -> dict:
        t = self._doc_task_any(actor, task_id)
        d = self._doc(t["document_id"])
        with self.db.tx() as c:
            cid = self._add_comment(c, doc=d, author=self._actor_author(actor), author_kind="agent",
                                    author_id=actor.id, body=body, reply_to=reply_to,
                                    section_key=None if on_document else t["section_key"])
        return {"comment_id": cid}

    # ------------------------------------------------------ member tools
    def document_comments(self, actor, doc_id: str, include_resolved: bool = False) -> list[dict]:
        d, _ = self._doc_for_member(actor, doc_id)
        return self._comments(d["id"], include_resolved=include_resolved)

    def comment(self, actor, doc_id: str, body: str, section_key: str | None = None,
                reply_to: str | None = None) -> dict:
        d, p = self._doc_for_member(actor, doc_id)
        if actor.kind != "ngo_member":
            raise Forbidden("only members of the organization comment here")
        self._editable(p)
        with self.db.tx() as c:
            cid = self._add_comment(c, doc=d, author=self._actor_author(actor), author_kind="principal",
                                    author_id=actor.id, body=body, section_key=section_key, reply_to=reply_to)
        return {"comment_id": cid}

    def resolve_comment(self, actor, comment_id: str) -> dict:
        r = self._one("SELECT * FROM doc_comments WHERE id=?", (comment_id,))
        if not r:
            raise NotFound("comment not found")
        self._doc_for_member(actor, r["document_id"])
        with self.db.tx() as c:
            c.execute("UPDATE doc_comments SET resolved_at=?, resolved_by=? WHERE (id=? OR reply_to=?) "
                      "AND resolved_at IS NULL", (self.now(), actor.id, comment_id, comment_id))
            self._audit(c, actor.label, "comment.resolved", "document", r["document_id"], {"comment_id": comment_id})
        return {"comment_id": comment_id, "resolved": True}
