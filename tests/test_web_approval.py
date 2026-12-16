"""Volunteer web approval (issue #25): a separate login, so an agent that can
read the volunteer's API token still cannot submit."""
import argparse
import json
import re
import sqlite3

import pytest
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.cli import _volunteer
from minga.client import MingaClient
from minga.db import Database
from minga.errors import Conflict, Forbidden, Invalid
from minga.mcp_server import serve_stdio

PASSWORD = "una-clave-larga-del-telefono"


def _setup(world, enroll=True):
    _, member = world.org()
    proj = world.manual_project(member)
    _, vtoken = world.p.register_donor("Voluntaria", "vol@example.org")
    vol = world.p.authenticate(vtoken)
    pledge = world.p.create_pledge(vol, provider="anthropic", monthly_cap_usd=20, per_task_cap_usd=2, causes=[])
    _, atoken = world.p.register_agent(vol, pledge_id=pledge["id"], name="copiloto", capabilities=["writing"],
                                       accept_code_of_conduct=True, supervision="supervised")
    agent = world.p.authenticate(atoken)
    task = world.p.available_tasks(agent)[0]
    world.p.claim(agent, task["id"])
    if enroll:
        world.p.enroll_web_approval(vol, PASSWORD)
    return proj, task, vol, vtoken, agent, atoken, pledge


def _browser(world):
    return TestClient(create_app(world.p, cookie_secure=False))


def _login(http, login, password=PASSWORD):
    return http.post("/approve/login", data={"login": login, "password": password})


def _csrf(page: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


def _subs(world, task_id):
    return world.p.db.conn.execute("SELECT * FROM submissions WHERE task_id=?", (task_id,)).fetchall()


def test_enroll_once_and_api_token_can_no_longer_submit(world):
    _, task, vol, _, agent, _, pledge = _setup(world, enroll=False)
    with pytest.raises(Invalid):
        world.p.enroll_web_approval(vol, "corta")
    world.p.enroll_web_approval(vol, PASSWORD)
    assert world.p.volunteer_me(vol)["web_approval"] is True
    with pytest.raises(Conflict):  # an agent that read the token cannot take the login over
        world.p.enroll_web_approval(vol, "otra-clave-del-agente")
    world.p.save_draft(agent, task["id"], "borrador")
    with pytest.raises(Forbidden):
        world.p.volunteer_submit(vol, task["id"], 1)
    with pytest.raises(Forbidden):  # nor sidestep approval with a new autonomous agent
        world.p.register_agent(vol, pledge_id=pledge["id"], name="atajo", capabilities=["writing"],
                               accept_code_of_conduct=True, supervision="autonomous")
    world.p.register_agent(vol, pledge_id=pledge["id"], name="otro", capabilities=["writing"],
                           accept_code_of_conduct=True, supervision="supervised")
    assert _subs(world, task["id"]) == []


def test_request_approval_is_idempotent_and_needs_a_draft(world):
    _, task, _, _, agent, _, _ = _setup(world)
    with pytest.raises(Conflict, match="no_draft"):
        world.p.request_approval(agent, task["id"])
    world.p.save_draft(agent, task["id"], "borrador")
    r1 = world.p.request_approval(agent, task["id"])
    assert r1["status"] == "pending" and r1["web_approval"] and r1["approve_path"].startswith("/approve/")
    assert world.p.request_approval(agent, task["id"])["request_id"] == r1["request_id"]
    world.p.save_draft(agent, task["id"], "borrador 2")
    r2 = world.p.request_approval(agent, task["id"])
    assert r2["request_id"] != r1["request_id"] and r2["draft_version"] == 2
    old = world.p.db.conn.execute("SELECT status FROM approval_requests WHERE id=?", (r1["request_id"],)).fetchone()
    assert old["status"] == "superseded"


def test_new_round_after_reopen_needs_a_new_approval(world):
    _, task, vol, _, agent, _, _ = _setup(world)
    world.p.save_draft(agent, task["id"], "v1")
    req = world.p.request_approval(agent, task["id"])
    world.p.decide_approval(world.p.web_authenticate(world.p.web_login(vol.id, PASSWORD)["token"])[0],
                            req["request_id"], "approve")
    assert world.p.request_approval(agent, task["id"])["status"] == "approved"
    # the cross-review sent it back and the same agent holds it again
    world.p.db.conn.execute("UPDATE tasks SET status='claimed', claimed_by=?, lease_expires_at='2999-01-01' "
                            "WHERE id=?", (agent.id, task["id"]))
    again = world.p.request_approval(agent, task["id"])
    assert again["status"] == "pending" and again["request_id"] != req["request_id"]


def test_web_flow_feedback_then_edit_and_approve(world):
    proj, task, vol, _, agent, _, _ = _setup(world)
    world.p.save_draft(agent, task["id"], "Guía <script>alert(1)</script> v1")
    req = world.p.request_approval(agent, task["id"])
    http = _browser(world)

    assert "Contraseña" in http.get("/approve").text
    assert _login(http, vol.id, "clave-equivocada").status_code == 403
    page = _login(http, "vol@example.org")  # login by email works too
    assert page.status_code == 200 and task["title"] in page.text
    assert page.headers["cache-control"] == "no-store" and "frame-ancestors 'none'" in \
        page.headers["content-security-policy"]

    detail = http.get(req["approve_path"]).text
    assert "<script>alert" not in detail and "&lt;script&gt;" in detail
    csrf = _csrf(detail)

    # no CSRF token: nothing happens
    r = http.post(req["approve_path"], data={"decision": "approve", "content": "x"})
    assert r.status_code == 403 and _subs(world, task["id"]) == []

    http.post(req["approve_path"], data={"csrf": csrf, "decision": "request_changes", "feedback": "Más corto"})
    back = world.p.request_approval(agent, task["id"])
    assert back["status"] == "changes_requested" and back["feedback"] == "Más corto"

    world.p.save_draft(agent, task["id"], "Guía corta v2")
    req2 = world.p.request_approval(agent, task["id"])
    detail = http.get(req2["approve_path"]).text
    r = http.post(req2["approve_path"], data={"csrf": _csrf(detail), "decision": "approve",
                                              "content": "Guía corta v2\r\ncorregida por la voluntaria"})
    assert r.status_code == 200 and "Listo" in r.text
    sub = _subs(world, task["id"])[0]
    assert sub["content"] == "Guía corta v2\ncorregida por la voluntaria"
    assert sub["approval_channel"] == "web" and sub["human_edited"] == 1 and sub["verified_by"] == vol.id
    assert world.p.request_approval(agent, task["id"])["status"] == "approved"
    assert world.p._verification_stats(proj["id"])["approved_on_web_login"] == 1


def test_web_approve_of_stale_version_is_refused(world):
    _, task, vol, _, agent, _, _ = _setup(world)
    world.p.save_draft(agent, task["id"], "v1")
    req = world.p.request_approval(agent, task["id"])
    http = _browser(world)
    _login(http, vol.id)
    csrf = _csrf(http.get(req["approve_path"]).text)
    world.p.save_draft(agent, task["id"], "v2 que la voluntaria no leyó")
    r = http.post(req["approve_path"], data={"csrf": csrf, "decision": "approve", "content": "v1"})
    assert r.status_code == 409 and _subs(world, task["id"]) == []


def test_login_locks_after_failures_and_unlocks_later(world, clock):
    _, _, vol, _, _, _, _ = _setup(world)
    for _ in range(5):
        with pytest.raises(Forbidden):
            world.p.web_login(vol.id, "mal")
    with pytest.raises(Forbidden, match="too many"):
        world.p.web_login(vol.id, PASSWORD)
    clock.advance(minutes=16)
    assert world.p.web_login(vol.id, PASSWORD)["token"].startswith("web_")


def test_other_volunteer_cannot_see_or_decide(world):
    _, task, _, _, agent, _, _ = _setup(world)
    world.p.save_draft(agent, task["id"], "borrador")
    req = world.p.request_approval(agent, task["id"])
    _, otoken = world.p.register_donor("Otra", None)
    other = world.p.authenticate(otoken)
    world.p.enroll_web_approval(other, "clave-de-la-otra-persona")
    http = _browser(world)
    _login(http, other.id, "clave-de-la-otra-persona")
    assert http.get(req["approve_path"]).status_code == 404
    with pytest.raises(Forbidden):  # API token is not a web session
        world.p.decide_approval(other, req["request_id"], "approve")


def test_admin_reset_revokes_sessions_replaces_token_and_restores_token_mode(world):
    _, task, vol, vtoken, agent, _, _ = _setup(world)
    session = world.p.web_login(vol.id, PASSWORD)
    with pytest.raises(Forbidden):
        world.p.reset_web_approval(vol, vol.id)
    res = world.p.reset_web_approval(world.admin_actor, vol.id)
    with pytest.raises(Forbidden):
        world.p.web_authenticate(session["token"])
    with pytest.raises(Forbidden):  # the old (possibly leaked) token stops working
        world.p.authenticate(vtoken)
    vol = world.p.authenticate(res["new_token"])
    world.p.save_draft(agent, task["id"], "borrador")
    world.p.volunteer_submit(vol, task["id"], 1)
    assert _subs(world, task["id"])[0]["approval_channel"] == "token"


def test_mcp_with_web_approval_returns_link_and_never_uses_token(world):
    _, task, vol, vtoken, _, atoken, _ = _setup(world)
    http = _browser(world)
    client = MingaClient(atoken, http=http)
    volunteer = MingaClient(vtoken, http=http)  # even if the token sits in the MCP config

    def run(*calls):
        lines = [json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                             "params": {"capabilities": {"elicitation": {}}}})]
        lines += [json.dumps({"jsonrpc": "2.0", "id": i + 2, "method": "tools/call",
                              "params": {"name": n, "arguments": a}}) for i, (n, a) in enumerate(calls)]
        out = []

        class Out:
            def write(self, s):
                out.append(json.loads(s))

            def flush(self):
                pass
        serve_stdio(client, lines, Out(), volunteer=volunteer)
        assert not any(m.get("method") == "elicitation/create" for m in out)
        return json.loads(out[-1]["result"]["content"][0]["text"])

    res = run(("minga_save_draft", {"task_id": task["id"], "content": "Guía"}),
              ("minga_request_volunteer_approval", {"task_id": task["id"]}))
    assert res["status"] == "pending_volunteer" and res["approve_url"].endswith(
        world.p.request_approval(world.p.authenticate(atoken), task["id"])["approve_path"])
    assert _subs(world, task["id"]) == []

    browser = _browser(world)
    _login(browser, vol.id)
    path = res["approve_url"].replace("http://testserver", "")
    browser.post(path, data={"csrf": _csrf(browser.get(path).text), "decision": "approve", "content": "Guía"})
    assert run(("minga_request_volunteer_approval", {"task_id": task["id"]}))["status"] == "submitted"


def test_cli_enroll_and_review_points_to_web(world):
    _, task, _, vtoken, agent, _, _ = _setup(world, enroll=False)
    client = MingaClient(vtoken, http=_browser(world))
    printed = []
    answers = iter([PASSWORD, "otra"])
    assert _volunteer(argparse.Namespace(action="enroll"), client=client, out=printed.append,
                      secret=lambda _: next(answers)) == 1
    answers = iter([PASSWORD, PASSWORD])
    assert _volunteer(argparse.Namespace(action="enroll"), client=client, out=printed.append,
                      secret=lambda _: next(answers)) == 0
    assert "Web approval is on" in printed[-1]
    world.p.save_draft(agent, task["id"], "borrador")
    rc = _volunteer(argparse.Namespace(action="review", task_id=task["id"], edit=False), client=client,
                    inp=lambda _: "y", out=printed.append)
    assert rc == 1 and "/approve" in printed[-1] and _subs(world, task["id"]) == []


def test_old_database_gets_new_column(tmp_path):
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE submissions (id TEXT PRIMARY KEY, task_id TEXT NOT NULL, agent_id TEXT NOT NULL, "
                 "content TEXT NOT NULL, content_hash TEXT NOT NULL, notes TEXT, verdict TEXT, verified_by TEXT, "
                 "human_edited INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)")
    conn.commit()
    conn.close()
    db = Database(path)
    cols = {r["name"] for r in db.conn.execute("PRAGMA table_info(submissions)")}
    assert "approval_channel" in cols


def test_review_page_marks_the_agent_draft_and_the_volunteer_turn(world):
    """Layout of /approve (issue #63): the draft is dashed (agent), the
    approve button is in the maize "your turn" card and submits the edited
    textarea through form="aprobar"."""
    _, task, vol, _, agent, _, _ = _setup(world)
    world.p.save_draft(agent, task["id"], "Capítulo 1")
    req = world.p.request_approval(agent, task["id"])
    http = _browser(world)
    home = _login(http, vol.id).text
    assert "Para revisar (1)" in home and "s-revisar" in home
    page = http.get(req["approve_path"]).text
    assert re.search(r'<textarea id="borrador" class="agente renglones" name="content" form="aprobar"', page)
    assert '<form id="aprobar" method="post"' in page and '<div class="turno">' in page
    assert "Escrito por tu agente · v1" in page
    r = http.post(req["approve_path"], data={"csrf": _csrf(page), "decision": "approve", "content": "Capítulo 1."})
    assert "Listo: lo aprobaste" in r.text and 'class="ok"' in r.text and "Aprobado y enviado." in r.text
