"""«Te toca»: one inbox per person with everything that waits on them (#126).

Each item says what it is, where it comes from, since when it waits and the
link that opens it. Oldest first: what waited longest goes on top.
"""
from __future__ import annotations

from urllib.parse import quote

from .labels import titulo_tarea

# Project states that wait on the NGO, with what the item says and where it opens.
NGO_PROJECT_TURN = {
    "plan_review": ("plan", "El plan está listo para que lo revises", "#plan"),
    "awaiting_approval": ("entrega", "La entrega está lista para que la revises", "#entrega"),
    "approved": ("publicar", "Aprobaste la entrega: falta publicarla", "#entrega"),
}


class InboxMixin:
    def inbox(self, actor) -> list[dict]:
        """What waits on this person, oldest first. Items: kind, what, where,
        since (ISO time) and href (a path inside Minga)."""
        if actor.kind == "ngo_member":
            items = self._ngo_inbox(actor)
        elif actor.kind == "volunteer":
            items = self._volunteer_inbox(actor)
        else:
            return []
        return sorted(items, key=lambda x: (x["since"] or "", x["what"]))

    def _ngo_inbox(self, actor) -> list[dict]:
        base = "/ngo/projects/"
        out = []
        projects = self._all("SELECT id, title, status, updated_at FROM projects WHERE org_id=?", (actor.org_id,))
        titles = {p["id"]: p["title"] for p in projects}
        for p in projects:
            turn = NGO_PROJECT_TURN.get(p["status"])
            if turn:
                out.append({"kind": turn[0], "what": turn[1], "where": p["title"], "since": p["updated_at"],
                            "href": f"{base}{p['id']}{turn[2]}"})
        if not titles:
            return out
        marks = ",".join("?" * len(titles))
        ids = list(titles)
        for t in self._all(f"SELECT id, project_id, title, updated_at FROM tasks WHERE status='escalated' "
                           f"AND project_id IN ({marks})", ids):
            out.append({"kind": "trabada", "what": f"«{titulo_tarea(t['title'])}» necesita tu decisión",
                        "where": titles[t["project_id"]], "since": t["updated_at"],
                        "href": f"{base}{t['project_id']}#tareas"})
        for x in self._all(f"SELECT x.id, x.project_id, x.document_id, x.section_key, x.created_at FROM doc_proposals x "
                           f"WHERE x.status='reviewed' "
                           f"AND x.project_id IN ({marks})", ids):
            sec = self._section_title(x)
            out.append({"kind": "propuesta", "what": f"Una propuesta para «{sec}» espera tu decisión",
                        "where": titles[x["project_id"]], "since": x["created_at"],
                        "href": f"{base}{x['project_id']}/proposals/{x['id']}"})
        for t in self._all(f"SELECT t.id, t.project_id, t.claimed_by, m.id AS mid, m.thread, m.created_at, m.body, "
                           f"m.author_kind, m.author_id "
                           f"FROM tasks t JOIN messages m ON m.id=t.waiting_on WHERE t.status='claimed' "
                           f"AND t.project_id IN ({marks})", ids):
            who = self._author_label("agent", t["claimed_by"])
            if t["thread"] and t["thread"] != "general":
                href = f"{base}{t['project_id']}/sala?hilo={quote(t['thread'], safe='')}#m-{t['mid']}"
            else:
                href = f"{base}{t['project_id']}#sala"
            who = f"El {who}" if who.startswith("agente ") else who[:1].upper() + who[1:]
            # Answer right here (#144): the question, who asked and where, already picked.
            asker = t["author_id"] if t["author_kind"] == "agent" else t["claimed_by"]
            out.append({"kind": "pregunta", "what": f"{who} espera tu respuesta", "where": titles[t["project_id"]],
                        "since": t["created_at"], "href": href,
                        "reply": {"project_id": t["project_id"], "thread": t["thread"] or "general",
                                  "reply_to": t["mid"], "to_agent": asker, "question": t["body"]}})
        return out

    def _section_title(self, proposal: dict) -> str:
        sec = next((s for s in self._sections(proposal["document_id"]) if s["key"] == proposal["section_key"]), None)
        return sec["title"] if sec else proposal["section_key"]

    def _volunteer_inbox(self, actor) -> list[dict]:
        out = []
        for r in self.pending_approvals(actor):
            out.append({"kind": "borrador", "what": f"Tu agente {r['agent_name']} terminó un borrador de "
                        f"«{titulo_tarea(r['title'])}»", "where": r["project_title"], "since": r["created_at"],
                        "href": f"/approve/{r['id']}"})
        for s in self.volunteer_suggestions(actor):
            out.append({"kind": "sugerencia", "what": f"La ONG sugirió un cambio en «{titulo_tarea(s['task_title'])}»",
                        "where": f"{s['project_title']} · {s['organization']}", "since": s["created_at"],
                        "href": f"/approve#sugerencia-{s['id']}"})
        return out
