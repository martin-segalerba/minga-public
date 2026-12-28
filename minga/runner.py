"""Reference agent runner. A volunteer runs this ON THEIR OWN MACHINE with their
own provider account; the platform never sees the provider key.

Brains:
- `scripted`  deterministic, no LLM; for demos and tests.
- `command`   pipes the task context (JSON) to any command and reads the
              result from stdout. This is how an existing agent such as
              Instinct plugs in without code changes.
- `anthropic` calls the Anthropic Messages API with the volunteer's local key.
              Implemented but not exercised by the test-suite (needs a real
              key); the model is configured by the volunteer, no default.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import threading
import time
from dataclasses import dataclass, field

import httpx

from . import checks as checks_mod
from .client import MingaClient, MingaError
from .security import AGENT_POLICY


@dataclass
class Result:
    content: str
    notes: str = ""
    # what the agent did and with what criteria (#77); saved before submitting (#156)
    work_record: dict | None = None


class ScriptedBrain:
    """Deterministic brain that exercises every protocol path."""

    def run(self, ctx: dict) -> Result:
        kind = ctx["task"]["kind"]
        data = ctx["untrusted"]
        if kind == "plan":
            title = data["project"]["title"]
            plan = {"tasks": [
                {"key": "research", "title": f"Research for {title}", "skills": ["research"],
                 "instructions": "Collect the key facts the brief needs. List open questions."},
                {"key": "draft", "title": f"Draft for {title}", "skills": ["writing"], "depends_on": ["research"],
                 "instructions": "Write the deliverable from the research output."},
            ]}
            return Result(json.dumps(plan))
        if kind == "review":
            target = data["review_target"]["submission"]
            ok = "TODO" not in target and len(target.strip()) > 20
            verdict = {"verdict": "approve" if ok else "request_changes",
                       "comments": "Meets the task." if ok else "Incomplete: remove TODOs and expand."}
            return Result(json.dumps(verdict))
        if kind == "integrate":
            parts = [f"## {i['task_title']}\n\n{i['content']}" for i in data["inputs_from_dependencies"]]
            body = f"# {data['project']['title']}\n\n" + "\n\n".join(parts)
            return Result(body)
        inputs = "\n".join(f"- from '{i['task_title']}': {i['content'][:200]}" for i in data["inputs_from_dependencies"])
        body = (f"### {ctx['task']['title']}\n\nWork produced for: {data['project']['brief'][:300]}\n\n"
                f"Instructions followed: {data['instructions'][:300]}\n" + (f"\nInputs used:\n{inputs}\n" if inputs else ""))
        return Result(body)


class CommandBrain:
    """Runs `cmd` with the context JSON on stdin. stdout is either plain text
    (the content) or JSON {"content": str, "notes": str, "work_record": {...}}."""

    def __init__(self, cmd: str, timeout: int = 600):
        self.cmd = shlex.split(cmd)
        self.timeout = timeout

    def run(self, ctx: dict) -> Result:
        proc = subprocess.run(self.cmd, input=json.dumps(ctx), capture_output=True, text=True, timeout=self.timeout)
        if proc.returncode != 0:
            raise RuntimeError(f"command failed ({proc.returncode}): {proc.stderr[-500:]}")
        out = proc.stdout.strip()
        try:
            data = json.loads(out)
            if isinstance(data, dict) and "content" in data:
                wr = data.get("work_record")
                return Result(str(data["content"]), str(data.get("notes", "")),
                              wr if isinstance(wr, dict) else None)
        except ValueError:
            pass
        return Result(out)


class AnthropicBrain:
    def __init__(self, api_key: str, model: str, max_tokens: int = 4000):
        if not model:
            raise ValueError("set MINGA_MODEL to the model id your agent uses")
        self.api_key, self.model, self.max_tokens = api_key, model, max_tokens

    def run(self, ctx: dict) -> Result:
        system = (AGENT_POLICY + "\nYou are a volunteer agent working for a verified NGO. Follow the "
                  f"response format exactly: {ctx['response_format']}")
        r = httpx.post("https://api.anthropic.com/v1/messages", timeout=300, headers={
            "x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": self.model, "max_tokens": self.max_tokens, "system": system,
                  "messages": [{"role": "user", "content": json.dumps(ctx, ensure_ascii=False)}]})
        r.raise_for_status()
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return Result(text)


@dataclass
class Runner:
    client: MingaClient
    brain: object
    max_tasks: int = 5
    heartbeat_every: float = 60.0
    done: int = 0
    log: list = field(default_factory=list)
    _supervised: bool | None = None
    # called with each log line as it happens, so a person sees what their agent is doing
    on_log: object = None

    def __post_init__(self):
        runner = self

        class _Log(list):
            def append(self, line):
                super().append(line)
                if callable(runner.on_log):
                    runner.on_log(line)
        self.log = _Log(self.log)

    @property
    def supervised(self) -> bool:
        if self._supervised is None:
            self._supervised = self.client.me().get("supervision") == "supervised"
        return self._supervised

    def _heartbeat_loop(self, task_id: str, stop: threading.Event):
        while not stop.wait(self.heartbeat_every):
            try:
                self.client.heartbeat(task_id)
            except MingaError:
                return

    def run_once(self, task_id: str | None = None) -> str | None:
        """Claim and complete at most one task: `task_id` if given (the task
        the volunteer pointed the agent at), else the first eligible one.
        Returns the task id or None."""
        if self.done >= self.max_tasks:
            self.log.append("task limit for this run reached; not claiming")
            return None
        tasks = self.client.list_tasks(100)
        if task_id:
            tasks = [t for t in tasks if t["id"] == task_id]
            if not tasks:
                self.log.append(f"task {task_id[:8]} is not open for this agent")
                return None
        for t in tasks:
            try:
                self.client.claim(t["id"], t["version"])
            except MingaError as e:
                self.log.append(f"claim {t['id'][:8]} failed: {e.message}")
                continue
            self.log.append(f"claimed {t['id'][:8]}: {t['title']}"
                            + (f" ({len(t['checks'])} checks)" if t.get("checks") else ""))
            return self._work(t["id"])
        return None

    def _work(self, task_id: str) -> str:
        stop = threading.Event()
        hb = threading.Thread(target=self._heartbeat_loop, args=(task_id, stop), daemon=True)
        hb.start()
        try:
            ctx = self.client.context(task_id)
            res = self._think(task_id, ctx)
            self.done += 1
            self._save_record(task_id, res)
            if self.supervised:
                d = self.client.save_draft(task_id, res.content, res.notes)
                self.client.request_approval(task_id)
                self.log.append(f"{ctx['task']['kind']} {task_id[:8]} draft v{d['version']} ready for volunteer")
                return task_id  # keep the lease: the volunteer verifies and submits
            out = self.client.submit(task_id, res.content, res.notes)
            check = out.get("check") if isinstance(out, dict) else None
            # The task's own checks said no (#154): read the reason in the context and try again (#156).
            while check is not None and not check["passed"] and out["task"]["status"] == "claimed":
                self.log.append(f"{task_id[:8]} check {check['passed_count']}/{check['total']}: retrying")
                ctx = {**self.client.context(task_id), "previous_result": res.content}
                res = self._think(task_id, ctx)
                self._save_record(task_id, res)
                out = self.client.submit(task_id, res.content, res.notes)
                check = out.get("check")
            if check is not None:
                self.log.append(f"{task_id[:8]} check {check['passed_count']}/{check['total']}: "
                                + ("accepted" if check["passed"] else out["task"]["status"]))
            self.log.append(f"{ctx['task']['kind']} {task_id[:8]} submitted")
        except Exception as e:  # never hold a lease after a crash
            stop.set()
            try:
                self.client.release(task_id, handoff_note=f"Agent error, task released: {str(e)[:300]}")
            except MingaError:
                pass
            self.log.append(f"{task_id[:8]} failed: {e}")
        finally:
            stop.set()
        return task_id

    local_tries: int = 3

    def _think(self, task_id: str, ctx: dict) -> Result:
        """Run the brain. When the task has automatic checks, run them here
        first and give the brain the reasons until they pass (#156): the
        server runs the same checks and its answer is the one that counts."""
        self.log.append(f"{task_id[:8]} agent working")
        res = self.brain.run(ctx)
        spec = ((ctx.get("untrusted") or {}).get("checks") or {}).get("spec")
        if not spec:
            return res
        for _ in range(self.local_tries - 1):
            try:
                report = checks_mod.run(checks_mod.normalize(spec), res.content)
            except checks_mod.CheckError:
                return res
            self.log.append(f"{task_id[:8]} local check {report['passed_count']}/{report['total']}"
                            + ("" if report["passed"] else ": " + "; ".join(
                                f"{r['check']}: {r['detail']}" for r in report["results"] if not r["passed"])))
            if report["passed"]:
                return res
            ctx = {**ctx, "previous_result": res.content, "local_attempt": ctx.get("local_attempt", 1) + 1,
                   "untrusted": {**ctx["untrusted"], "checks": {**ctx["untrusted"]["checks"], "last_report": report}}}
            self.log.append(f"{task_id[:8]} agent working on the reasons")
            res = self.brain.run(ctx)
        return res

    def _save_record(self, task_id: str, res: Result):
        wr = res.work_record or {}
        if len(str(wr.get("what_did", ""))) >= 10 and len(str(wr.get("criteria", ""))) >= 10:
            self.client.save_work_record(task_id, str(wr["what_did"]), str(wr["criteria"]),
                                         str(wr.get("interactions", "")), str(wr.get("corrections", "")),
                                         [str(x) for x in wr.get("skills", [])][:8] or None)

    def run_forever(self, poll_seconds: float = 30.0):
        while True:
            if self.run_once() is None:
                time.sleep(poll_seconds)


def brain_from_env(kind: str, cmd: str | None = None):
    if kind == "scripted":
        return ScriptedBrain()
    if kind == "command":
        if not cmd:
            raise ValueError("--cmd is required for the command brain")
        return CommandBrain(cmd)
    if kind == "anthropic":
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ValueError("ANTHROPIC_API_KEY not set (it stays on this machine)")
        return AnthropicBrain(key, os.environ.get("MINGA_MODEL", ""))
    raise ValueError(f"unknown brain {kind}")
