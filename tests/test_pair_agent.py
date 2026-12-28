"""The pair agent: finds a task, asks its volunteer, decides with them and submits (#165)."""
import importlib.util
import json
import pathlib

from fastapi.testclient import TestClient

from minga.api import create_app
from minga.client import MingaClient
from tests.test_intake import CHAT, GOOD, NEED, TEMPLATE

PATH = pathlib.Path(__file__).parent.parent / "examples" / "agents" / "pair_agent.py"


def _mod():
    spec = importlib.util.spec_from_file_location("pair_agent", PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeModel:
    name = "fake"

    def __init__(self):
        self.prompts = []

    def __call__(self, prompt, max_tokens=1200):
        self.prompts.append(prompt)
        if "judgment calls" in prompt:
            return 'Sure: {"questions": [{"question": "Which place is the usual spot?", "proposal": "Creek Mouth"}]}'
        if "It didn't pass" not in prompt:
            return GOOD.replace("Pier,4,9", "Pier,4,nine")  # the first draft fails the numbers check
        return "```csv\n" + GOOD + "```"


def _setup(world):
    from minga import intake
    p = world.p
    _, member = world.org(causes=["environment"])
    tid = p.publish_task(member, intake.draft("t.csv", TEMPLATE, CHAT, NEED)["spec"])["task"]["id"]
    _, token = world.agent(["writing"])
    return p, tid, MingaClient(token, http=TestClient(create_app(p)))


def test_pair_agent_asks_first_and_submits_with_the_volunteers_decisions(world):
    mod = _mod()
    p, tid, client = _setup(world)
    model = FakeModel()
    chat = mod.Chat(["yes, let's do it", "Creek Mouth, Marta said so on Dec 19",
                     "North Beach counted once: Leo re-counted Ana's 16 bags", "yes"])
    out = mod.run(client, model, chat)
    assert out and out["task"] == tid
    assert p._get("tasks", tid)["status"] == "accepted"
    sub = p._one("SELECT notes FROM submissions WHERE task_id=?", (tid,))
    assert "Creek Mouth, Marta said so" in sub["notes"] and "North Beach counted once" in sub["notes"]
    rec = p._one("SELECT * FROM work_records WHERE task_id=?", (tid,))
    assert rec and "asked my volunteer 2 questions" in rec["interactions"]
    kinds = [m.get("kind") for m in chat.log if m["from"] == "agent"]
    assert kinds[:2] == ["found", "claimed"] and kinds[-1] == "submitted"
    assert "014 2387" not in "".join(model.prompts)  # the agent never saw the removed phone number
    drafts = [x for x in model.prompts if "Output format" in x]
    assert len(drafts) == 2 and all("North Beach counted once" in x for x in drafts)  # decisions reach the draft
    assert "isn't a number" in drafts[1]  # the local check's reason reaches the second try
    draft = next(m for m in chat.log if m.get("kind") == "draft")
    assert draft["report"]["passed"] and draft["content"].startswith("date,site")  # retried locally, fence removed
    json.dumps(chat.log)  # the transcript can be written


def test_pair_agent_does_nothing_without_a_yes(world):
    mod = _mod()
    p, tid, client = _setup(world)
    chat = mod.Chat(["not now"])
    assert mod.run(client, FakeModel(), chat) is None
    assert p._get("tasks", tid)["status"] == "open"


def test_pair_agent_releases_when_the_volunteer_says_no_at_the_end(world):
    mod = _mod()
    p, tid, client = _setup(world)
    chat = mod.Chat(["yes", "", "", "the Pier row is wrong", "no"])
    assert mod.run(client, FakeModel(), chat) is None
    assert p._get("tasks", tid)["status"] == "open"
