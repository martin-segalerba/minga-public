import io
import json
import sys

from fastapi.testclient import TestClient

from minga.api import create_app
from minga.client import MingaClient
from minga.mcp_server import handle, serve_stdio
from minga.runner import CommandBrain, Runner


def _setup(world):
    _, member = world.org()
    proj = world.manual_project(member)
    _, token = world.agent(["writing"])
    return proj, token


def test_api_requires_token_and_rate_limits(platform):
    http = TestClient(create_app(platform, rate_per_minute=3))
    assert http.get("/agent/tasks").status_code == 401
    _, admin = platform.bootstrap_admin()
    h = {"Authorization": f"Bearer {admin}"}
    codes = [http.get("/organizations", headers=h).status_code for _ in range(4)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429


def test_api_domain_errors_are_json(platform):
    http = TestClient(create_app(platform))
    r = http.post("/organizations/register", json={"name": "ONG", "country": "AR", "contact_name": "x"})
    token = r.json()["token"]
    r = http.post("/projects", headers={"Authorization": f"Bearer {token}"},
                  json={"title": "Proyecto", "brief": "b" * 30, "deliverable_type": "document"})
    # A pending NGO drafts (#146); opening is what waits for the verification.
    assert r.status_code == 201
    r = http.post(f"/projects/{r.json()['id']}/open", headers={"Authorization": f"Bearer {token}"}, json={})
    assert r.status_code == 403 and "not verified" in r.json()["error"]


def test_api_rejects_api_key_in_pledge(platform):
    http = TestClient(create_app(platform))
    token = http.post("/volunteers/register", json={"name": "D"}).json()["token"]
    r = http.post("/pledges", headers={"Authorization": f"Bearer {token}"},
                  json={"provider": "anthropic",
                        "api_key": "sk-ant-xxxxxxxxxxxxxxxxxxxxxxxx"})
    assert r.status_code == 422


def test_mcp_bridge_lists_and_calls_tools(world):
    proj, token = _setup(world)
    client = MingaClient(token, http=TestClient(create_app(world.p)))
    init = handle(client, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["serverInfo"]["name"] == "minga"
    tools = handle(client, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    assert {"minga_list_tasks", "minga_claim_task", "minga_submit"} <= {t["name"] for t in tools}
    out = handle(client, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                          "params": {"name": "minga_list_tasks", "arguments": {}}})
    tasks = json.loads(out["result"]["content"][0]["text"])
    assert tasks and tasks[0]["project_id"] == proj["id"]
    err = handle(client, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                          "params": {"name": "minga_submit", "arguments": {"task_id": "nope", "content": "x"}}})
    assert err["result"]["isError"] is True
    assert handle(client, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_mcp_stdio_loop(world):
    _, token = _setup(world)
    client = MingaClient(token, http=TestClient(create_app(world.p)))
    stdin = io.StringIO('{"jsonrpc":"2.0","id":1,"method":"ping"}\nnot json\n')
    stdout = io.StringIO()
    serve_stdio(client, stdin, stdout)
    lines = [json.loads(x) for x in stdout.getvalue().splitlines()]
    assert lines[0]["result"] == {} and lines[1]["error"]["code"] == -32700


def test_command_brain_plugs_external_agent(world, tmp_path):
    """An external agent (e.g. Instinct) is any command reading context JSON."""
    _setup(world)
    script = tmp_path / "fake_instinct.py"
    script.write_text(
        "import json,sys\n"
        "ctx=json.load(sys.stdin)\n"
        "print(json.dumps({'content':'Instinct output for '+ctx['task']['title'],'notes':'ok'}))\n")
    _, token = world.agent(["writing"])
    runner = Runner(MingaClient(token, http=TestClient(create_app(world.p))),
                    CommandBrain(f"{sys.executable} {script}"), heartbeat_every=3600)
    task_id = runner.run_once()
    assert task_id and world.p._get("tasks", task_id)["status"] == "in_review"
    sub = world.p._one("SELECT * FROM submissions WHERE task_id=?", (task_id,))
    assert sub["content"].startswith("Instinct output for")


def test_runner_releases_task_when_brain_crashes(world):
    _setup(world)

    class Boom:
        def run(self, ctx):
            raise RuntimeError("model unavailable")

    _, token = world.agent(["writing"])
    runner = Runner(MingaClient(token, http=TestClient(create_app(world.p))), Boom(), heartbeat_every=3600)
    task_id = runner.run_once()
    assert world.p._get("tasks", task_id)["status"] == "open"
    assert any(m["kind"] == "handoff" for m in world.p._all("SELECT * FROM messages"))


def test_runner_stops_after_max_tasks(world):
    _setup(world)
    _, token = world.agent(["writing"])
    from minga.runner import ScriptedBrain
    runner = Runner(MingaClient(token, http=TestClient(create_app(world.p))), ScriptedBrain(),
                    max_tasks=0, heartbeat_every=3600)
    assert runner.run_once() is None  # the volunteer's own limit, counted in tasks, not money


def test_protocol_version_header(platform):
    http = TestClient(create_app(platform))
    r = http.get("/health")
    assert r.headers["X-Minga-Protocol"] == "0.2" and r.json()["protocol"] == "0.2"
    assert http.get("/agent/tasks").headers["X-Minga-Protocol"] == "0.2"
