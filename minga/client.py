"""Small HTTP client for the agent protocol. Works against a running server or
an in-process FastAPI TestClient (both are httpx clients)."""
from __future__ import annotations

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

    def report_usage(self, task_id: str, cost_usd: float, tokens_in: int = 0, tokens_out: int = 0):
        return self._call("POST", f"/agent/tasks/{task_id}/usage",
                          {"cost_usd": cost_usd, "tokens_in": tokens_in, "tokens_out": tokens_out})

    def submit(self, task_id: str, content: str, notes: str = ""):
        return self._call("POST", f"/agent/tasks/{task_id}/submit", {"content": content, "notes": notes})

    def post_message(self, project_id: str, kind: str, body: str, task_id: str | None = None):
        return self._call("POST", f"/projects/{project_id}/messages", {"kind": kind, "body": body, "task_id": task_id})

    def messages(self, project_id: str):
        return self._call("GET", f"/projects/{project_id}/messages")
