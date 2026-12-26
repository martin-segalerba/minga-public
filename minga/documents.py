"""Living documents with history (plan x10, bet 1, issue #107).

A project in document mode has one or more documents. A document is a list
of sections (Markdown) or a single sheet (CSV). Every change is a revision
with a parent, an author (agent and/or person), a message and the date, the
same model git uses, kept in SQLite. Nothing is ever overwritten: going
back to an old version writes a new revision with the old content.

The model follows Civigent's design (people edit, agents propose, every
change has an author). No code from Civigent (MPL-2.0) is used.
"""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
import uuid
from datetime import timedelta, timezone

from . import security
from .errors import Conflict, Invalid, NotFound
from .labels import titulo_tarea

MAX_SECTIONS = 40
MAX_BODY = 50_000
MAX_TITLE = 200
DOC_KINDS = ("markdown", "csv")
SECTION_STATUS = ("draft", "review", "approved")


def _id() -> str:
    return uuid.uuid4().hex


def slug(title: str) -> str:
    t = unicodedata.normalize("NFKD", title or "").encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return t[:48] or "seccion"


def unique_key(title: str, taken: set[str]) -> str:
    base = slug(title)
    key, n = base, 2
    while key in taken:
        key, n = f"{base}-{n}", n + 1
    return key


def lines(text: str) -> list[str]:
    return (text or "").splitlines()


def blocks(body: str) -> list[str]:
    """A section split the way the page shows it: paragraphs, lists and
    subtitles, separated by a blank line. Used to say who wrote each one."""
    out = []
    for block in (body or "").replace("\r\n", "\n").split("\n\n"):
        rows = [r for r in block.split("\n") if r.strip()]
        if rows:
            out.append("\n".join(r.rstrip() for r in rows))
    return out


def blame(revisions: list[dict]) -> dict[str, list[tuple[str, int]]]:
    """For each section, its paragraphs and the version that wrote each one,
    walking the revisions in order. A paragraph that stays the same keeps
    its version; one that changes takes the version that changed it."""
    state: dict[str, list[tuple[str, int]]] = {}
    for rev in revisions:
        nxt: dict[str, list[tuple[str, int]]] = {}
        for sec in rev["snapshot"]:
            old, new = state.get(sec["key"], []), blocks(sec["body"])
            out: list[tuple[str, int]] = []
            sm = difflib.SequenceMatcher(a=[t for t, _ in old], b=new, autojunk=False)
            for op, i1, i2, j1, j2 in sm.get_opcodes():
                if op == "equal":
                    out += old[i1:i2]
                else:
                    out += [(t, rev["number"]) for t in new[j1:j2]]
            nxt[sec["key"]] = out
        state = nxt
    return state


def line_diff(old: str, new: str) -> list[tuple[str, str]]:
    """The change between two texts, line by line: ' ' kept, '+' added, '-' removed."""
    a, b = lines(old), lines(new)
    out: list[tuple[str, str]] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            out += [(" ", x) for x in a[i1:i2]]
        else:
            out += [("-", x) for x in a[i1:i2]]
            out += [("+", x) for x in b[j1:j2]]
    return out


def compare(old: list[dict], new: list[dict]) -> dict:
    """Section by section change between two snapshots."""
    before = {s["key"]: s for s in old}
    after = {s["key"]: s for s in new}
    order = [s["key"] for s in new] + [k for k in before if k not in after]
    sections, added, removed = [], 0, 0
    for key in order:
        a, b = before.get(key), after.get(key)
        diff = line_diff(a["body"] if a else "", b["body"] if b else "")
        plus = sum(1 for op, _ in diff if op == "+")
        minus = sum(1 for op, _ in diff if op == "-")
        state = ("added" if a is None else "removed" if b is None else
                 "changed" if plus or minus or a["title"] != b["title"] else "same")
        added, removed = added + plus, removed + minus
        sections.append({"key": key, "title": (b or a)["title"], "state": state, "lines": diff,
                         "added": plus, "removed": minus})
    return {"sections": sections, "added": added, "removed": removed}


def render(title: str, sections: list[dict], kind: str = "markdown") -> str:
    """The document as one text, the way it is published."""
    if kind == "csv":
        return sections[0]["body"] if sections else ""
    parts = [f"# {title}"]
    for s in sections:
        parts.append(f"## {s['title']}")
        if s["body"].strip():
            parts.append(s["body"].strip())
    return "\n\n".join(parts) + "\n"


def _snapshot(sections: list[dict]) -> list[dict]:
    return [{"key": s["key"], "title": s["title"], "body": s["body"]} for s in sections]


class DocumentsMixin:
    """Platform methods for living documents. Mixed into Platform."""

    # ------------------------------------------------------------ helpers
    def _principal_name(self, principal_id: str | None) -> str:
        if not principal_id:
            return ""
        r = self.db.conn.execute("SELECT name FROM principals WHERE id=?", (principal_id,)).fetchone()
        return r["name"] if r else ""

    def _actor_author(self, actor) -> dict:
        """Who a change is by: an agent (with its volunteer) or a person."""
        if actor.kind == "agent":
            a = self._get("agents", actor.id)
            return {"agent_id": a["id"], "principal_id": None,
                    "label": f"agente de {self._principal_name(a['operator_id']) or a['name']}"}
        return {"agent_id": None, "principal_id": actor.id, "label": self._principal_name(actor.id) or actor.kind}

    def _doc(self, doc_id: str) -> dict:
        r = self.db.conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
        if not r:
            raise NotFound(f"document {doc_id} not found")
        return dict(r)

    def _doc_for_member(self, actor, doc_id: str) -> tuple[dict, dict]:
        d = self._doc(doc_id)
        return d, self._project_for_member(actor, d["project_id"])

    def _sections(self, doc_id: str, c=None) -> list[dict]:
        conn = c or self.db.conn
        return [dict(r) for r in conn.execute("SELECT * FROM doc_sections WHERE document_id=? ORDER BY position, rowid",
                                              (doc_id,)).fetchall()]

    def _head(self, doc_id: str, c=None) -> dict | None:
        conn = c or self.db.conn
        r = conn.execute("SELECT * FROM doc_revisions WHERE document_id=? ORDER BY number DESC LIMIT 1",
                         (doc_id,)).fetchone()
        return self._rev_out(r) if r else None

    def _revision(self, doc_id: str, number: int) -> dict:
        r = self.db.conn.execute("SELECT * FROM doc_revisions WHERE document_id=? AND number=?",
                                 (doc_id, number)).fetchone()
        if not r:
            raise NotFound(f"version {number} not found")
        return self._rev_out(r)

    @staticmethod
    def _rev_out(r) -> dict:
        d = dict(r)
        d["snapshot"] = json.loads(d["snapshot"])
        return d

    @staticmethod
    def _check_body(body: str, kind: str = "markdown") -> str:
        body = (body or "").replace("\r\n", "\n")
        if len(body) > MAX_BODY:
            raise Invalid(f"section too long ({MAX_BODY} characters max)")
        if security.scan_for_secrets(body):
            raise Invalid("blocked: looks like it contains credentials")
        if kind == "csv" and body.strip():
            import csv
            import io
            try:
                rows = list(csv.reader(io.StringIO(body)))
            except csv.Error as exc:
                raise Invalid(f"not a valid CSV: {exc}") from exc
            if rows and len({len(r) for r in rows if r}) > 1:
                raise Invalid("not a valid CSV: rows have different numbers of columns")
        return body

    @staticmethod
    def _check_title(title: str) -> str:
        title = " ".join((title or "").split())
        if not title:
            raise Invalid("a title is needed")
        return title[:MAX_TITLE]

    def _commit(self, c, doc_id: str, sections: list[dict], message: str, author: dict, *,
                verified_by: str | None = None, proposal_id: str | None = None) -> dict:
        """Write `sections` as the document's new state and record the revision."""
        head = self._head(doc_id, c)
        number = (head["number"] if head else 0) + 1
        rid = _id()
        now = self.now()
        snap = _snapshot(sections)
        c.execute("INSERT INTO doc_revisions(id,document_id,number,parent_id,message,author_label,agent_id,"
                  "principal_id,verified_by,proposal_id,snapshot,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (rid, doc_id, number, head["id"] if head else None, (message or "")[:500], author["label"],
                   author.get("agent_id"), author.get("principal_id"), verified_by, proposal_id,
                   json.dumps(snap, ensure_ascii=False), now))
        current = {s["key"]: s for s in self._sections(doc_id, c)}
        for pos, s in enumerate(sections):
            old = current.pop(s["key"], None)
            if old:
                c.execute("UPDATE doc_sections SET title=?, body=?, position=?, updated_at=? WHERE id=?",
                          (s["title"], s["body"], pos, now, old["id"]))
            else:
                c.execute("INSERT INTO doc_sections(id,document_id,key,title,position,status,body,updated_at) "
                          "VALUES (?,?,?,?,?,?,?,?)", (_id(), doc_id, s["key"], s["title"], pos,
                                                       s.get("status", "draft"), s["body"], now))
        for gone in current.values():
            c.execute("DELETE FROM doc_sections WHERE id=?", (gone["id"],))
        c.execute("UPDATE documents SET updated_at=? WHERE id=?", (now, doc_id))
        self._audit(c, author["label"], "document.revised", "document", doc_id,
                    {"number": number, "message": (message or "")[:200]})
        return {"id": rid, "number": number}

    def _create_document(self, c, project_id: str, title: str, section_titles: list[str], author: dict, *,
                         kind: str = "markdown", body: str = "", message: str = "") -> str:
        if kind not in DOC_KINDS:
            raise Invalid("kind must be markdown or csv")
        title = self._check_title(title)
        if kind == "csv":
            sections = [{"key": "datos", "title": "Datos", "body": self._check_body(body, "csv")}]
        else:
            if len(section_titles) > MAX_SECTIONS:
                raise Invalid(f"at most {MAX_SECTIONS} sections")
            taken: set[str] = set()
            sections = []
            for st in section_titles:
                st = self._check_title(st)
                key = unique_key(st, taken)
                taken.add(key)
                sections.append({"key": key, "title": st, "body": ""})
        did = _id()
        now = self.now()
        pos = c.execute("SELECT COUNT(*) FROM documents WHERE project_id=?", (project_id,)).fetchone()[0]
        c.execute("INSERT INTO documents(id,project_id,kind,title,position,created_at,updated_at) "
                  "VALUES (?,?,?,?,?,?,?)", (did, project_id, kind, title, pos, now, now))
        self._commit(c, did, sections, message or "Documento creado", author)
        return did

    def _doc_out(self, d: dict, sections: list[dict], revision: dict | None) -> dict:
        return {"id": d["id"], "project_id": d["project_id"], "kind": d["kind"], "title": d["title"],
                "sections": sections, "revision": revision and {k: v for k, v in revision.items() if k != "snapshot"},
                "text": render(d["title"], sections, d["kind"])}

    def _editable(self, project: dict):
        if project["status"] in ("published", "cancelled"):
            raise Conflict("this project is closed: start a new edition to keep working on its documents")

    # ---------------------------------------------------------------- reads
    def project_documents(self, actor, project_id: str) -> list[dict]:
        self._project_for_member(actor, project_id)
        return self._project_documents(project_id)

    def _project_documents(self, project_id: str) -> list[dict]:
        out = []
        for r in self.db.conn.execute("SELECT * FROM documents WHERE project_id=? ORDER BY position, created_at",
                                      (project_id,)).fetchall():
            d = dict(r)
            head = self._head(d["id"])
            d["head"] = head and {k: v for k, v in head.items() if k != "snapshot"}
            d["sections"] = len(head["snapshot"]) if head else 0
            out.append(d)
        return out

    def document_view(self, actor, doc_id: str, number: int | None = None) -> dict:
        d, _ = self._doc_for_member(actor, doc_id)
        return self._document_view(d, number)

    def _document_view(self, d: dict, number: int | None = None) -> dict:
        head = self._head(d["id"])
        if number is None or number == head["number"]:
            sections = self._sections(d["id"])
            rev = head
        else:
            rev = self._revision(d["id"], number)
            status = {s["key"]: s["status"] for s in self._sections(d["id"])}
            sections = [{**s, "status": status.get(s["key"], "draft")} for s in rev["snapshot"]]
        out = self._doc_out(d, sections, rev)
        out["head_number"] = head["number"]
        out["is_head"] = rev["number"] == head["number"]
        return out

    def document_history(self, actor, doc_id: str) -> list[dict]:
        d, _ = self._doc_for_member(actor, doc_id)
        revs = [self._rev_out(r) for r in self.db.conn.execute(
            "SELECT * FROM doc_revisions WHERE document_id=? ORDER BY number", (d["id"],)).fetchall()]
        out, prev = [], []
        for r in revs:
            ch = compare(prev, r["snapshot"])
            item = {k: v for k, v in r.items() if k != "snapshot"}
            item.update(added=ch["added"], removed=ch["removed"],
                        sections_changed=[s["title"] for s in ch["sections"] if s["state"] != "same"])
            out.append(item)
            prev = r["snapshot"]
        return list(reversed(out))

    def _revisions_upto(self, doc_id: str, number: int | None = None) -> list[dict]:
        sql, args = "SELECT * FROM doc_revisions WHERE document_id=?", [doc_id]
        if number is not None:
            sql += " AND number<=?"
            args.append(number)
        return [self._rev_out(r) for r in self.db.conn.execute(sql + " ORDER BY number", args).fetchall()]

    def _blame(self, doc_id: str, number: int | None = None) -> dict[str, list[dict]]:
        """Who wrote each paragraph of each section (bet 5, #111): the agent
        or person, the volunteer who checked it, the NGO person who accepted
        it, and the version."""
        revs = self._revisions_upto(doc_id, number)
        info = {}
        for r in revs:
            accepted_by = None
            if r["proposal_id"]:
                p = self.db.conn.execute("SELECT decided_by FROM doc_proposals WHERE id=?",
                                         (r["proposal_id"],)).fetchone()
                accepted_by = p and self._principal_name(p["decided_by"])
            operator = None
            if r["agent_id"]:
                a = self.db.conn.execute("SELECT operator_id FROM agents WHERE id=?", (r["agent_id"],)).fetchone()
                operator = a and a["operator_id"]
            info[r["number"]] = {"version": r["number"], "at": r["created_at"], "by": r["author_label"],
                                 "agent_id": r["agent_id"], "volunteer_id": operator,
                                 "verified_by": self._principal_name(r["verified_by"]) or None,
                                 "accepted_by": accepted_by or None}
        return {key: [{"text": t, **info[n]} for t, n in rows] for key, rows in blame(revs).items()}

    def document_blame(self, actor, doc_id: str, number: int | None = None) -> dict[str, list[dict]]:
        d, _ = self._doc_for_member(actor, doc_id)
        return {} if d["kind"] != "markdown" else self._blame(doc_id, number)

    def volunteer_paragraphs(self, volunteer_id: str, published_only: bool = False) -> list[dict]:
        """The documents where paragraphs the volunteer's agents wrote are
        still there today, with how many. Published projects first."""
        docs_ = self._all(
            "SELECT DISTINCT d.id, d.title, p.title AS project_title, p.status AS project_status, p.sensitivity, "
            "o.name AS organization FROM doc_revisions r JOIN agents a ON a.id=r.agent_id "
            "JOIN documents d ON d.id=r.document_id JOIN projects p ON p.id=d.project_id "
            "JOIN organizations o ON o.id=p.org_id WHERE a.operator_id=? AND d.kind='markdown'", (volunteer_id,))
        out = []
        for d in docs_:
            if published_only and d["project_status"] != "published":
                continue
            n = sum(1 for rows in self._blame(d["id"]).values() for x in rows if x["volunteer_id"] == volunteer_id)
            if n:
                out.append({"document": d["title"], "project": d["project_title"],
                            "organization": d["organization"], "paragraphs": n,
                            "published": d["project_status"] == "published",
                            "reserved": d["sensitivity"] != "public"})
        out.sort(key=lambda x: (not x["published"], -x["paragraphs"], x["document"]))
        return out

    def document_compare(self, actor, doc_id: str, a: int, b: int) -> dict:
        d, _ = self._doc_for_member(actor, doc_id)
        ra, rb = self._revision(d["id"], a), self._revision(d["id"], b)
        out = compare(ra["snapshot"], rb["snapshot"])
        out.update(document={"id": d["id"], "title": d["title"], "kind": d["kind"]},
                   a={k: v for k, v in ra.items() if k != "snapshot"},
                   b={k: v for k, v in rb.items() if k != "snapshot"})
        return out

    def project_timeline(self, actor, project_id: str, hours: int = 24) -> list[dict]:
        """What happened in the project lately: document versions and project events, newest first."""
        self._project_for_member(actor, project_id)
        since = self._iso_since(hours)
        events = []
        for r in self.db.conn.execute(
                "SELECT r.number, r.message, r.author_label, r.created_at, d.title AS doc, d.id AS doc_id "
                "FROM doc_revisions r JOIN documents d ON d.id=r.document_id "
                "WHERE d.project_id=? AND r.created_at>=? ORDER BY r.created_at DESC, r.number DESC",
                (project_id, since)).fetchall():
            events.append({"at": r["created_at"], "kind": "revision", "who": r["author_label"],
                           "what": f"Versión {r['number']} de «{r['doc']}»: {r['message']}",
                           "document_id": r["doc_id"], "number": r["number"]})
        task_ids = [r[0] for r in self.db.conn.execute("SELECT id FROM tasks WHERE project_id=?", (project_id,))]
        marks = ",".join("?" * (len(task_ids) + 1))
        tasks = {r["id"]: r for r in self.db.conn.execute("SELECT id, title, kind FROM tasks WHERE project_id=?",
                                                              (project_id,))}
        for r in self.db.conn.execute(
                f"SELECT ts, actor, action, entity_id FROM audit_log WHERE entity_id IN ({marks}) AND ts>=? "
                "ORDER BY seq DESC", (project_id, *task_ids, since)).fetchall():
            what = self._timeline_line(r, tasks.get(r["entity_id"]))
            if what:
                events.append({"at": r["ts"], "kind": "event", "who": "", "what": what})
        events.sort(key=lambda e: e["at"], reverse=True)
        return events

    def _timeline_line(self, r, task: dict | None) -> str:
        """One audited event, with who did it and on what (#132): «El agente de Tomás Ríos entregó …»."""
        tpl = TIMELINE_ACTIONS.get(r["action"])
        if not tpl:
            return ""
        kind, _, ident = (r["actor"] or "").partition(":")
        if kind == "agent":
            who = "El " + self._author_label("agent", ident)
        elif kind in ("ngo_member", "volunteer", "admin"):
            who = self._principal_name(ident) or "Alguien de la ONG"
        else:
            who = "Minga"
        title = titulo_tarea(task["title"]) if task else ""
        if task and task["kind"] == "review":
            tpl = REVIEW_TIMELINE.get(r["action"], tpl)
            title = re.sub(r"^(Revisión|Review):\s*", "", task["title"])
        return tpl.format(who=who, task=title)

    def _iso_since(self, hours: int) -> str:
        return (self.clock() - timedelta(hours=hours)).astimezone(timezone.utc).isoformat(timespec="seconds")

    # --------------------------------------------------------------- writes
    def create_document(self, actor, project_id: str, title: str, sections: list[str] | None = None, *,
                        kind: str = "markdown", body: str = "") -> dict:
        p = self._project_for_member(actor, project_id)
        self._editable(p)
        with self.db.tx() as c:
            did = self._create_document(c, project_id, title, list(sections or []), self._actor_author(actor),
                                        kind=kind, body=body)
        return self._document_view(self._doc(did))

    def edit_section(self, actor, doc_id: str, key: str, body: str, message: str = "",
                     title: str | None = None) -> dict:
        """A person edits a section directly."""
        d, p = self._doc_for_member(actor, doc_id)
        self._editable(p)
        body = self._check_body(body, d["kind"])
        with self.db.tx() as c:
            sections = self._sections(d["id"], c)
            target = next((s for s in sections if s["key"] == key), None)
            if not target:
                raise NotFound(f"section {key} not found")
            if target["body"] == body and (title is None or title == target["title"]):
                raise Conflict("nothing changed")
            target["body"] = body
            if title is not None:
                target["title"] = self._check_title(title)
            self._commit(c, d["id"], sections, message or f"Editó «{target['title']}»", self._actor_author(actor))
        return self._document_view(d)

    def add_section(self, actor, doc_id: str, title: str, body: str = "") -> dict:
        d, p = self._doc_for_member(actor, doc_id)
        self._editable(p)
        if d["kind"] != "markdown":
            raise Invalid("a sheet has no sections")
        title = self._check_title(title)
        body = self._check_body(body)
        with self.db.tx() as c:
            sections = self._sections(d["id"], c)
            if len(sections) >= MAX_SECTIONS:
                raise Invalid(f"at most {MAX_SECTIONS} sections")
            key = unique_key(title, {s["key"] for s in sections})
            sections.append({"key": key, "title": title, "body": body})
            self._commit(c, d["id"], sections, f"Sumó la sección «{title}»", self._actor_author(actor))
        return self._document_view(d)

    def revert_document(self, actor, doc_id: str, number: int, message: str = "") -> dict:
        """Go back to version `number`. Writes a new version; history keeps everything."""
        d, p = self._doc_for_member(actor, doc_id)
        self._editable(p)
        old = self._revision(d["id"], number)
        with self.db.tx() as c:
            head = self._head(d["id"], c)
            if head["number"] == number:
                raise Conflict("that is already the current version")
            status = {s["key"]: s["status"] for s in self._sections(d["id"], c)}
            sections = [{**s, "status": status.get(s["key"], "draft")} for s in old["snapshot"]]
            self._commit(c, d["id"], sections, message or f"Volvió a la versión {number}", self._actor_author(actor))
        return self._document_view(d)

    def new_edition(self, actor, project_id: str, title: str) -> dict:
        """A new project that starts from the last version of this one's documents."""
        src = self._project_for_member(actor, project_id)
        docs = self._project_documents(project_id)
        if not docs:
            raise Conflict("this project has no documents to start from")
        title = self._check_title(title)
        view = self.create_project(actor, title=title, brief=src["brief"], deliverable_type=src["deliverable_type"],
                                   cause=src["cause"], sensitivity=src["sensitivity"],
                                   publish_target=src["publish_target"], output_license=src["output_license"],
                                   require_human_verified=bool(src["require_human_verified"]),
                                   deliverable_format=src["deliverable_format"], workspace=True, sections=[])
        author = self._actor_author(actor)
        with self.db.tx() as c:
            c.execute("DELETE FROM doc_revisions WHERE document_id IN (SELECT id FROM documents WHERE project_id=?)",
                      (view["id"],))
            c.execute("DELETE FROM doc_sections WHERE document_id IN (SELECT id FROM documents WHERE project_id=?)",
                      (view["id"],))
            c.execute("DELETE FROM documents WHERE project_id=?", (view["id"],))
            for doc in docs:
                head = self._head(doc["id"], c)
                did = _id()
                now = self.now()
                c.execute("INSERT INTO documents(id,project_id,kind,title,position,created_at,updated_at) "
                          "VALUES (?,?,?,?,?,?,?)", (did, view["id"], doc["kind"], doc["title"], doc["position"],
                                                    now, now))
                self._commit(c, did, head["snapshot"],
                             f"Edición nueva desde «{src['title']}», versión {head['number']}", author)
            c.execute("UPDATE projects SET edition_of=? WHERE id=?", (project_id, view["id"]))
            self._audit(c, actor.label, "project.new_edition", "project", view["id"], {"from": project_id})
        return self.project_view(view["id"])


# Project events worth showing on the timeline, in the NGO's words.
TIMELINE_ACTIONS = {
    "project.created": "{who} creó el pedido",
    "project.opened": "{who} abrió el pedido a los agentes",
    "plan.submitted": "{who} propuso el plan",
    "plan.approve": "{who} aprobó el plan",
    "task.claimed": "{who} tomó «{task}»",
    "task.submitted": "{who} entregó «{task}»",
    "review.approved": "{who} aprobó «{task}» en la revisión",
    "review.changes_requested": "{who} pidió cambios en «{task}»",
    "project.awaiting_approval": "La entrega quedó lista para aprobar",
    "delivery.approve": "Se aprobó la entrega",
    "project.published": "Se publicó",
    "project.new_edition": "Empezó como edición nueva de otro pedido",
}
# A review task is the agents' own check of someone else's work (#132).
REVIEW_TIMELINE = {"task.claimed": "{who} empezó a revisar «{task}»",
                   "task.submitted": "{who} terminó de revisar «{task}»"}
