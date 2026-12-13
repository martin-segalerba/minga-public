"""Side-by-side (co-pilot) mode: the agent drafts, the volunteer verifies,
corrects and submits."""
import argparse
import io
import json

import pytest
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.cli import _volunteer
from minga.client import MingaClient
from minga.errors import Conflict, Forbidden
from minga.mcp_server import Session, handle, serve_stdio


def _pair(world, supervision="supervised"):
    """A donor (volunteer) with their raw token, plus an agent they operate."""
    _, vtoken = world.p.register_donor("Voluntaria", None)
    vol = world.p.authenticate(vtoken)
    pledge = world.p.create_pledge(vol, provider="anthropic", monthly_cap_usd=20, per_task_cap_usd=2, causes=[])
    _, atoken = world.p.register_agent(vol, pledge_id=pledge["id"], name="copiloto", capabilities=["writing"],
                                       accept_code_of_conduct=True, supervision=supervision)
    return vol, vtoken, world.p.authenticate(atoken), atoken


def _claimed(world, supervision="supervised", **project_kw):
    _, member = world.org()
    proj = world.manual_project(member, **project_kw)
    vol, vtoken, agent, atoken = _pair(world, supervision)
    task = world.p.available_tasks(agent)[0]
    world.p.claim(agent, task["id"])
    return proj, task, vol, vtoken, agent, atoken


def test_supervised_agent_cannot_submit_and_saves_versioned_drafts(world):
    _, task, vol, _, agent, _ = _claimed(world)
    with pytest.raises(Forbidden):
        world.p.submit(agent, task["id"], "texto final")
    assert world.p.save_draft(agent, task["id"], "borrador 1")["version"] == 1
    assert world.p.save_draft(agent, task["id"], "borrador 2")["version"] == 2
    assert world.p.get_draft(agent, task["id"])["content"] == "borrador 2"
    ctx = world.p.task_context(agent, task["id"])
    assert ctx["supervision"] == "supervised" and ctx["latest_draft"]["version"] == 2


def test_volunteer_corrects_and_submits_exactly_the_version_they_read(world):
    _, task, vol, _, agent, _ = _claimed(world)
    world.p.save_draft(agent, task["id"], "borrador del agente")
    assert world.p.volunteer_tasks(vol)[0]["draft_version"] == 1
    world.p.volunteer_edit_draft(vol, task["id"], "borrador corregido por la voluntaria")
    world.p.save_draft(agent, task["id"], "el agente cambió algo después")  # v3
    with pytest.raises(Conflict):
        world.p.volunteer_submit(vol, task["id"], 2)  # read v2, latest is v3
    world.p.volunteer_submit(vol, task["id"], 3)
    sub = world.p.db.conn.execute("SELECT verified_by, human_edited, content FROM submissions WHERE task_id=?",
                                  (task["id"],)).fetchone()
    assert sub["verified_by"] == vol.id and sub["human_edited"] == 1
    assert sub["content"] == "el agente cambió algo después"


def test_other_donor_cannot_verify_someone_elses_agent(world):
    _, task, _, _, agent, _ = _claimed(world)
    world.p.save_draft(agent, task["id"], "borrador")
    other, _, _, _ = _pair(world)
    with pytest.raises(Forbidden):
        world.p.volunteer_submit(other, task["id"], 1)


def test_project_requiring_human_verification_hides_tasks_from_autonomous_agents(world):
    _, member = world.org()
    world.manual_project(member, require_human_verified=True)
    _, _, auto, _ = _pair(world, "autonomous")
    _, _, sup, _ = _pair(world, "supervised")
    assert world.p.available_tasks(auto) == []
    assert len(world.p.available_tasks(sup)) == 1


class FakeElicitingClient:
    """Simulates an MCP client (e.g. Claude Code) that supports elicitation:
    it answers the server's elicitation/create with a scripted human answer."""

    def __init__(self, requests, answer):
        self.requests, self.answer, self.out, self.asked = list(requests), answer, [], []

    def lines(self):
        for r in self.requests:
            yield json.dumps(r) + "\n"
            while self.out and self.out[-1].get("method") == "elicitation/create":
                req = self.out.pop()
                self.asked.append(req)
                key = "error" if "code" in self.answer else "result"
                yield json.dumps({"jsonrpc": "2.0", "id": req["id"], key: self.answer}) + "\n"

    def write(self, s):
        self.out.append(json.loads(s))

    def flush(self):
        pass


def _mcp_flow(world, answer, capabilities=None, with_volunteer=True):
    _, task, vol, vtoken, agent, atoken = _claimed(world)
    http = TestClient(create_app(world.p))
    client = MingaClient(atoken, http=http)
    volunteer = MingaClient(vtoken, http=http) if with_volunteer else None
    call = lambda i, name, args: {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                  "params": {"name": name, "arguments": args}}
    fake = FakeElicitingClient([
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"capabilities": capabilities if capabilities is not None else {"elicitation": {}}}},
        call(2, "minga_save_draft", {"task_id": task["id"], "content": "Guía: no compartas códigos."}),
        call(3, "minga_request_volunteer_approval", {"task_id": task["id"]}),
    ], answer)
    serve_stdio(client, fake.lines(), fake, volunteer=volunteer)
    result = json.loads(fake.out[-1]["result"]["content"][0]["text"])
    return result, fake, task


def test_mcp_elicitation_approval_submits(world):
    result, fake, task = _mcp_flow(world, {"action": "accept", "content": {"approve": True}})
    assert result["status"] == "submitted" and len(fake.asked) == 1
    assert "Guía: no compartas códigos." in fake.asked[0]["params"]["message"]
    assert world.p.db.conn.execute("SELECT verified_by FROM submissions WHERE task_id=?",
                                   (task["id"],)).fetchone()["verified_by"]


def test_mcp_elicitation_feedback_goes_back_to_agent(world):
    result, _, task = _mcp_flow(world, {"action": "accept", "content": {"approve": False,
                                                                        "feedback": "Más corto"}})
    assert result == {"status": "changes_requested", "feedback": "Más corto",
                      "message": "Apply the volunteer's feedback, save a new draft and ask again."}
    assert world.p.db.conn.execute("SELECT COUNT(*) n FROM submissions WHERE task_id=?",
                                   (task["id"],)).fetchone()["n"] == 0


def test_mcp_decline_and_no_elicitation_never_submit(world):
    result, _, _ = _mcp_flow(world, {"action": "decline"})
    assert result["status"] == "not_approved"
    result, fake, task = _mcp_flow(world, {}, capabilities={})
    assert result["status"] == "pending_volunteer" and "minga volunteer review" in result["message"]
    assert fake.asked == []
    result, _, _ = _mcp_flow(world, {"action": "accept", "content": {"approve": True}}, with_volunteer=False)
    assert result["status"] == "pending_volunteer"


def test_mcp_elicitation_error_never_submits(world):
    result, fake, task = _mcp_flow(world, {"code": -32600, "message": "user closed the dialog"})
    assert result["status"] == "pending_volunteer" and "user closed the dialog" in result["message"]
    assert len(fake.asked) == 1
    assert world.p.db.conn.execute("SELECT COUNT(*) n FROM submissions WHERE task_id=?",
                                   (task["id"],)).fetchone()["n"] == 0


def test_mcp_tools_include_draft_and_approval(world):
    _, _, _, _, _, atoken = _claimed(world)
    client = MingaClient(atoken, http=TestClient(create_app(world.p)))
    tools = {t["name"] for t in handle(client, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
             ["result"]["tools"]}
    assert {"minga_save_draft", "minga_get_draft", "minga_request_volunteer_approval"} <= tools


def test_volunteer_cli_review_edit_and_submit(world):
    _, task, _, vtoken, agent, _ = _claimed(world)
    world.p.save_draft(agent, task["id"], "borrador")
    client = MingaClient(vtoken, http=TestClient(create_app(world.p)))
    printed = []
    args = argparse.Namespace(action="list")
    _volunteer(args, client=client, out=printed.append)
    assert task["id"] in printed[0]
    args = argparse.Namespace(action="review", task_id=task["id"], edit=True)
    _volunteer(args, client=client, inp=lambda _: "n", out=printed.append, edit=lambda s: s + " (corregido)")
    assert world.p.db.conn.execute("SELECT COUNT(*) n FROM submissions").fetchone()["n"] == 0
    args = argparse.Namespace(action="review", task_id=task["id"], edit=False)
    _volunteer(args, client=client, inp=lambda _: "y", out=printed.append)
    sub = world.p.db.conn.execute("SELECT content, human_edited FROM submissions").fetchone()
    assert sub["content"] == "borrador (corregido)" and sub["human_edited"] == 1
