"""Remote MCP (#81): the volunteer connects an agent from the web, sees its
token once, and the agent works through POST /mcp with that token."""
import json
import re

from tests.test_web_approval import PASSWORD, _browser, _csrf, _login

URL = "http://127.0.0.1:8000/mcp"


def _rpc(http, token, method, params=None, rid=1, **headers):
    body = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
    return http.post("/mcp", json=body, headers={"Authorization": f"Bearer {token}", **headers})


def _call(http, token, name, **args):
    r = _rpc(http, token, "tools/call", {"name": name, "arguments": args})
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    return res["isError"], (res["content"][0]["text"] if res["isError"] else json.loads(res["content"][0]["text"]))


def _connect(world):
    _, member = world.org()
    proj = world.manual_project(member, tasks=[{"key": "a", "title": "Escribir la guía", "instructions": "Corta",
                                                 "skills": ["writing"]}])
    _, vtoken = world.p.register_volunteer("Voluntaria", "vol@example.org")
    vol = world.p.authenticate(vtoken)
    world.p.enroll_web_approval(vol, PASSWORD)
    world.p.db.conn.execute("UPDATE principals SET notify_email='on' WHERE id=?", (vol.id,))
    http = _browser(world)
    _login(http, "vol@example.org")
    page = http.get("/approve/conectar")
    assert 'name="via" value="mcp"' in page.text  # one form (#150)
    r = http.post("/approve/conectar", data={"csrf": _csrf(page.text), "via": "mcp", "name": "Claude",
                                             "skill_writing": "1", "skill_planning": "1", "accept": "1"})
    assert r.status_code == 201 and "no lo vas a volver a ver" in r.text
    token = re.search(r"(agt_[A-Za-z0-9_\-]+)", r.text).group(1)
    assert f"claude mcp add --transport http minga {URL}" in r.text
    agent = world.p.volunteer_agents(world.p.web_authenticate(http.cookies.get("minga_web"), "volunteer")[0])[0]
    assert agent["connection"] == "mcp" and agent["supervision"] == "supervised"
    assert sorted(agent["capabilities"]) == ["planning", "writing"]
    return proj, vol, agent, token, http


def test_token_is_shown_once_and_agent_works_through_mcp(world):
    proj, vol, agent, token, http = _connect(world)
    later = http.get(f"/approve/agentes/{agent['id']}").text
    assert token not in later and "Todavía no se conectó" in later and "TU_TOKEN" in later

    r = _rpc(http, token, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}},
             **{"MCP-Protocol-Version": "2025-06-18"})
    assert r.status_code == 200 and r.json()["result"]["protocolVersion"] == "2025-06-18"
    assert "Only your volunteer approves" in r.json()["result"]["instructions"]
    assert http.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                     headers={"Authorization": f"Bearer {token}"}).status_code == 202
    _rpc(http, token, "initialize")  # second time: no second notice
    mails = world.p.db.conn.execute("SELECT subject FROM notifications WHERE event='agent_connected'").fetchall()
    assert [m["subject"] for m in mails] == ["Tu agente Claude se conectó a Minga"]
    assert "Conectado el" in http.get(f"/approve/agentes/{agent['id']}").text
    assert "MCP, conectado el" in http.get("/approve/agentes").text

    tools = {t["name"] for t in _rpc(http, token, "tools/list").json()["result"]["tools"]}
    assert {"minga_list_tasks", "minga_save_draft", "minga_request_volunteer_approval"} <= tools
    err, tasks = _call(http, token, "minga_list_tasks")
    task_id = tasks[0]["id"]
    assert not _call(http, token, "minga_claim_task", task_id=task_id)[0]
    err, ctx = _call(http, token, "minga_get_context", task_id=task_id)
    assert not err and ctx["untrusted"]["instructions"] == "Corta"
    assert not _call(http, token, "minga_save_draft", task_id=task_id, content="# Guía\n\nSeparar residuos.")[0]
    assert not _call(http, token, "minga_save_work_record", task_id=task_id, what_did="Escribí una guía corta",
                     criteria="Lenguaje llano para vecinos", skills=["redacción"])[0]
    err, ap = _call(http, token, "minga_request_volunteer_approval", task_id=task_id)
    assert ap["status"] == "pending_volunteer" and ap["approve_url"].startswith("http://127.0.0.1:8000/approve/")
    # The agent can't submit for itself, and bad input comes back as a tool error.
    err, msg = _call(http, token, "minga_submit", task_id=task_id, content="x")
    assert err
    err, msg = _call(http, token, "minga_post_message", project_id=proj["id"], kind="orden", body="hola")
    assert err and "kind must be one of" in msg
    assert _rpc(http, token, "tools/call", {"name": "minga_nada"}).json()["error"]["code"] == -32602


def test_endpoint_rejects_what_it_should(world):
    proj, vol, agent, token, http = _connect(world)
    r = http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 401 and "Bearer" in r.headers["www-authenticate"]
    assert _rpc(http, "agt_nope", "ping").status_code == 401
    _, vtoken = world.p.register_volunteer("Otra", "otra@example.org")
    assert _rpc(http, vtoken, "ping").status_code == 403  # a person's token
    assert _rpc(http, token, "ping", Origin="https://malo.example").status_code == 403
    assert _rpc(http, token, "ping", Origin="http://127.0.0.1:8000").status_code == 200
    assert _rpc(http, token, "ping", **{"MCP-Protocol-Version": "1999-01-01"}).status_code == 400
    assert http.get("/mcp").status_code == 405
    batch = http.post("/mcp", json=[{"jsonrpc": "2.0", "id": 1, "method": "ping"}],
                      headers={"Authorization": f"Bearer {token}"})
    assert batch.status_code == 400
    bad = http.post("/mcp", content=b"{no", headers={"Authorization": f"Bearer {token}"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == -32700
    # Paused: still connects, finds nothing new.
    world.p.pause_agent(world.p.web_authenticate(http.cookies.get("minga_web"), "volunteer")[0], agent["id"], True)
    assert _call(http, token, "minga_list_tasks")[1] == []


def test_new_token_replaces_the_old_one(world):
    proj, vol, agent, token, http = _connect(world)
    page = http.get(f"/approve/agentes/{agent['id']}").text
    r = http.post(f"/approve/agentes/{agent['id']}/token", data={"csrf": _csrf(page)})
    new = re.search(r"(agt_[A-Za-z0-9_\-]+)", r.text).group(1)
    assert new != token
    assert _rpc(http, token, "ping").status_code == 401
    assert _rpc(http, new, "ping").status_code == 200
    # Someone else's agent: no page, no token.
    other, _ = world.agent(["writing"])
    assert "conexión por MCP" not in http.get(f"/approve/agentes/{other.id}").text
    r = http.post(f"/approve/agentes/{other.id}/token", data={"csrf": _csrf(page)})
    assert r.status_code == 404 and "agt_" not in r.text
