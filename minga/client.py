"""Small HTTP client for the agent protocol. Works against a running server or
an in-process FastAPI TestClient (both are httpx clients)."""
from __future__ import annotations

from urllib.parse import quote

from typing import Any

import httpx


class MingaError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message


class MingaClient:
    def __init__(self, token: str, base_url: str | None = None, http: httpx.Client | None = None):
        self.http = http or httpx.Client(base_url=base_url or "http://127.0.0.1:8000", timeout=30)
        self.headers = {"Authorization": f"Bearer {token}"}

    @property
    def base_url(self) -> str:
        return str(self.http.base_url).rstrip("/")

    def _call(self, method: str, path: str, json: Any = None) -> Any:
        r = self.http.request(method, path, json=json, headers=self.headers)
        if r.status_code >= 400:
            try:
                msg = r.json().get("error") or r.json().get("detail")
            except ValueError:
                msg = r.text
            raise MingaError(r.status_code, str(msg))
        return r.json()

    # agent protocol
    def publish_task(self, spec: dict):
        """An NGO member publishes one task in the open task format (#153)."""
        return self._call("POST", "/tasks/publish", spec)

    def task_checks(self, task_id: str):
        return self._call("GET", f"/tasks/{task_id}/checks")

    def me(self):
        return self._call("GET", "/agent/me")

    def list_tasks(self, limit: int = 20):
        return self._call("GET", f"/agent/tasks?limit={limit}")

    def claim(self, task_id: str, expected_version: int | None = None):
        return self._call("POST", f"/agent/tasks/{task_id}/claim", {"expected_version": expected_version})

    def heartbeat(self, task_id: str):
        return self._call("POST", f"/agent/tasks/{task_id}/heartbeat")

    def release(self, task_id: str, handoff_note: str = ""):
        return self._call("POST", f"/agent/tasks/{task_id}/release", {"handoff_note": handoff_note})

    def context(self, task_id: str):
        return self._call("GET", f"/agent/tasks/{task_id}/context")

    def submit(self, task_id: str, content: str, notes: str = ""):
        return self._call("POST", f"/agent/tasks/{task_id}/submit", {"content": content, "notes": notes})

    def save_draft(self, task_id: str, content: str, notes: str = ""):
        return self._call("POST", f"/agent/tasks/{task_id}/draft", {"content": content, "notes": notes})

    def get_draft(self, task_id: str):
        return self._call("GET", f"/agent/tasks/{task_id}/draft")

    def document(self, task_id: str):
        return self._call("GET", f"/agent/tasks/{task_id}/document")

    def propose(self, task_id: str, content: str, notes: str = ""):
        return self._call("POST", f"/agent/tasks/{task_id}/proposal", {"content": content, "notes": notes})

    def comments(self, task_id: str, all_sections: bool = False):
        return self._call("GET", f"/agent/tasks/{task_id}/comments?all_sections={'true' if all_sections else 'false'}")

    def comment(self, task_id: str, body: str, reply_to: str | None = None, on_document: bool = False):
        return self._call("POST", f"/agent/tasks/{task_id}/comments",
                          {"body": body, "reply_to": reply_to, "on_document": on_document})

    def apply_suggestion(self, task_id: str, comment_id: str):
        return self._call("POST", f"/agent/tasks/{task_id}/suggestions/{comment_id}/apply")

    def save_work_record(self, task_id: str, what_did: str, criteria: str, interactions: str = "",
                         corrections: str = "", skills: list[str] | None = None):
        return self._call("PUT", f"/agent/tasks/{task_id}/work-record",
                          {"what_did": what_did, "criteria": criteria, "interactions": interactions,
                           "corrections": corrections, "skills": skills or []})

    def request_approval(self, task_id: str):
        return self._call("POST", f"/agent/tasks/{task_id}/approval")

    # volunteer (human) side — uses the volunteer's own mng_ token, never the agent's
    def volunteer_tasks(self):
        return self._call("GET", "/volunteer/tasks")

    def volunteer_view(self, task_id: str):
        return self._call("GET", f"/volunteer/tasks/{task_id}")

    def volunteer_edit_draft(self, task_id: str, content: str, notes: str = ""):
        return self._call("PUT", f"/volunteer/tasks/{task_id}/draft", {"content": content, "notes": notes})

    def volunteer_submit(self, task_id: str, draft_version: int):
        return self._call("POST", f"/volunteer/tasks/{task_id}/submit", {"draft_version": draft_version})

    def volunteer_me(self):
        return self._call("GET", "/volunteer/me")

    def enroll_web_approval(self, password: str):
        return self._call("POST", "/volunteer/web-approval", {"password": password})

    def volunteer_release(self, task_id: str, note: str = ""):
        return self._call("POST", f"/volunteer/tasks/{task_id}/release", {"handoff_note": note})

    def post_message(self, project_id: str, kind: str, body: str, task_id: str | None = None, *,
                     thread: str | None = None, to_agent: str | None = None, reply_to: str | None = None,
                     wait: bool = False):
        return self._call("POST", f"/projects/{project_id}/messages",
                          {"kind": kind, "body": body, "task_id": task_id, "thread": thread, "to_agent": to_agent,
                           "reply_to": reply_to, "wait": wait})

    def room(self, project_id: str, thread: str | None = None):
        return self._call("GET", f"/projects/{project_id}/room" + (f"?thread={quote(thread)}" if thread else ""))

    def mentions(self, since: str | None = None):
        return self._call("GET", "/agent/mentions" + (f"?since={quote(since)}" if since else ""))

    def report(self, entity_type: str, entity_id: str, reason: str, details: str = ""):
        return self._call("POST", "/reports", {"entity_type": entity_type, "entity_id": entity_id,
                                               "reason": reason, "details": details})

    def messages(self, project_id: str):
        return self._call("GET", f"/projects/{project_id}/messages")
