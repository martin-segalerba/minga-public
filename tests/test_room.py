"""The project room (plan x10, bet 6, #112): threads per section, mentions,
an agent that waits for the NGO's answer, and only involved agents read (#118)."""
import pytest
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.errors import Conflict, Forbidden, Invalid, NotFound
from tests.test_ngo_web import _browser, _post
from tests.test_proposals import _agents, _project, _task


def _claimed(world):
    member, proj, doc = _project(world)
    writer, other = _agents(world)
    t = _task(world, proj, "Resultados")
    world.p.claim(writer, t["id"])
    return member, proj, doc, writer, other, t


def test_room_has_a_general_thread_and_one_per_section(world):
    member, proj, doc, writer, _, t = _claimed(world)
    room = world.p.room(member, proj["id"])
    assert [x["id"] for x in room["threads"]] == ["general", f"{doc['id']}:resultados", f"{doc['id']}:finanzas"]
    assert [x["title"] for x in room["threads"]] == ["General", "Resultados", "Finanzas"]
    m = world.p.post_message(writer, proj["id"], "note", "Arranco con los resultados.", t["id"])
    assert m["thread"] == f"{doc['id']}:resultados" and m["author_label"] == "agente de Lucía"
    g = world.p.post_message(member, proj["id"], "note", "Hola a todos.")
    assert g["thread"] == "general" and g["author_label"] == "Coord"
    room = world.p.room(member, proj["id"], f"{doc['id']}:resultados")
    assert [x["body"] for x in room["messages"]] == ["Arranco con los resultados."]
    assert {x["id"]: x["messages"] for x in room["threads"]}["general"] == 1
    assert room["agents"] == [{"id": writer.id, "label": "agente de Lucía"}]
    with pytest.raises(Invalid):
        world.p.post_message(member, proj["id"], "note", "x", thread="otro:hilo")
    with pytest.raises(Invalid):
        world.p.post_message(member, proj["id"], "note", "   ")


def test_agent_waits_for_the_answer_and_the_answer_renews_its_lease(world, clock):
    member, proj, doc, writer, _, t = _claimed(world)
    q = world.p.post_message(writer, proj["id"], "note", "¿Incluyo las cifras de 2025?", t["id"], wait=True)
    assert q["kind"] == "question"
    task = world.p._get("tasks", t["id"])
    assert task["waiting_on"] == q["id"] and task["lease_expires_at"] > "2026-12-04"
    assert world.p.tasks_waiting_answer(member) == {proj["id"]: 1}
    room = world.p.room(member, proj["id"])
    assert room["waiting"][0]["question"]["id"] == q["id"] and room["waiting"][0]["agent"] == "agente de Lucía"

    world.p.heartbeat(writer, t["id"])  # a heartbeat doesn't cut the wait short
    assert world.p._get("tasks", t["id"])["lease_expires_at"] == task["lease_expires_at"]

    clock.advance(hours=30)
    world.p.post_message(member, proj["id"], "answer", "Sí, incluilas.", reply_to=q["id"])
    task = world.p._get("tasks", t["id"])
    assert task["waiting_on"] is None and task["status"] == "claimed"
    assert task["lease_expires_at"] < "2026-12-03"  # back to a normal lease, counted from the answer
    assert world.p.tasks_waiting_answer(member) == {}
    acts = [r["action"] for r in world.p.db.conn.execute("SELECT action FROM audit_log ORDER BY rowid")]
    assert "task.waiting_answer" in acts and "task.answered" in acts


def test_no_penalty_when_the_wait_runs_out_and_release_clears_it(world, clock):
    member, proj, doc, writer, other, t = _claimed(world)
    before = world.p._get("agents", writer.id)["reputation"]
    world.p.post_message(writer, proj["id"], "question", "¿Seguimos?", t["id"], wait=True)
    clock.advance(hours=73)
    assert world.p.expire_leases() == 1
    task = world.p._get("tasks", t["id"])
    assert task["status"] == "open" and task["waiting_on"] is None
    assert world.p._get("agents", writer.id)["reputation"] == before

    world.p.claim(writer, t["id"])
    world.p.post_message(writer, proj["id"], "question", "¿Y ahora?", t["id"], wait=True)
    world.p.release(writer, t["id"])
    assert world.p._get("tasks", t["id"])["waiting_on"] is None


def test_submitting_ends_the_wait(world):
    member, proj, doc, writer, _, t = _claimed(world)
    world.p.post_message(writer, proj["id"], "question", "¿Seguimos?", t["id"], wait=True)
    world.p.submit(writer, t["id"], "Los resultados del año.")
    assert world.p._get("tasks", t["id"])["waiting_on"] is None


def test_mentions_and_replies_reach_the_agent(world, clock):
    member, proj, doc, writer, _, t = _claimed(world)
    other, _ = world.agent(["writing"], volunteer=world.volunteer("Tomás"))
    world.p.claim(other, _task(world, proj, "Finanzas")["id"])
    q = world.p.post_message(writer, proj["id"], "question", "¿Qué año cubre?", t["id"])
    clock.advance(minutes=5)
    since = world.p.now()
    clock.advance(minutes=5)
    world.p.post_message(member, proj["id"], "answer", "Todo 2026.", reply_to=q["id"])
    world.p.post_message(member, proj["id"], "note", "Mirá la sección de finanzas.", to_agent=other.id)
    world.p.post_message(writer, proj["id"], "note", "Gracias.", reply_to=q["id"])  # its own: not a mention
    assert [m["body"] for m in world.p.mentions(writer)] == ["Todo 2026."]
    assert [m["body"] for m in world.p.mentions(other)] == ["Mirá la sección de finanzas."]
    assert world.p.mentions(other)[0]["to_agent_label"] == "agente de Tomás"
    assert [m["body"] for m in world.p.mentions(writer, since)] == ["Todo 2026."]
    clock.advance(minutes=5)
    assert world.p.mentions(writer, world.p.now()) == []
    env = world.p.agent_mentions(writer)
    assert "Todo 2026." in str(env)
    with pytest.raises(Forbidden):
        world.p.mentions(member)


def test_checks_on_what_a_message_points_to(world):
    member, proj, doc, writer, other, t = _claimed(world)
    member2, proj2, _ = _project(world)
    t2 = _task(world, proj2, "Resultados")
    q2 = world.p.post_message(member2, proj2["id"], "note", "Otro proyecto.")
    with pytest.raises(NotFound):
        world.p.post_message(member, proj["id"], "answer", "x", reply_to=q2["id"])
    with pytest.raises(NotFound):
        world.p.post_message(writer, proj["id"], "note", "x", t2["id"])
    with pytest.raises(Invalid):
        world.p.post_message(member, proj["id"], "note", "x", to_agent=other.id)  # not in the project
    with pytest.raises(Forbidden):
        world.p.post_message(other, proj["id"], "note", "x")  # an agent outside the project
    with pytest.raises(Conflict):
        world.p.post_message(writer, proj["id"], "question", "x", wait=True)  # no task given
    with pytest.raises(Forbidden):
        world.p.post_message(member, proj["id"], "answer", "x", wait=True)  # only agents wait


def test_only_involved_agents_read_the_room(world):
    """#118: any agent could read any project's messages."""
    member, proj, doc, writer, other, t = _claimed(world)
    world.p.post_message(member, proj["id"], "note", "Algo interno.")
    stranger, token = world.agent(["writing"], volunteer=world.volunteer("Ana"))
    for fn in (world.p.list_messages, world.p.room, world.p.agent_room):
        with pytest.raises(Forbidden):
            fn(stranger, proj["id"])
    http = TestClient(create_app(world.p))
    h = {"Authorization": f"Bearer {token}"}
    assert http.get(f"/projects/{proj['id']}/messages", headers=h).status_code == 403
    assert http.get(f"/projects/{proj['id']}/room", headers=h).status_code == 403
    assert len(world.p.list_messages(writer, proj["id"])) == 1


def test_rest_room_and_mentions_for_an_agent(world):
    member, proj, doc = _project(world)
    writer, token = world.agent(["writing"], volunteer=world.volunteer("Lucía"))
    t = _task(world, proj, "Finanzas")
    world.p.claim(writer, t["id"])
    http = TestClient(create_app(world.p))
    h = {"Authorization": f"Bearer {token}"}
    r = http.post(f"/projects/{proj['id']}/messages", headers=h,
                  json={"body": "¿Uso el balance auditado?", "task_id": t["id"], "wait": True})
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "question" and r.json()["thread"] == f"{doc['id']}:finanzas"
    world.p.post_message(member, proj["id"], "answer", "Sí.", reply_to=r.json()["id"])
    room = http.get(f"/projects/{proj['id']}/room", headers=h, params={"thread": f"{doc['id']}:finanzas"})
    assert room.status_code == 200 and "balance auditado" in room.text
    m = http.get("/agent/mentions", headers=h)
    assert m.status_code == 200 and "Sí." in m.text


def test_mcp_tools_read_the_room_and_wait(world):
    from tests.test_mcp_http import _call, _connect
    proj, vol, agent, token, http = _connect(world)
    tid = world.p.project_view(proj["id"])["tasks"][0]["id"]
    err, _ = _call(http, token, "minga_claim_task", task_id=tid)
    assert not err
    err, m = _call(http, token, "minga_post_message", project_id=proj["id"], kind="question",
                   body="¿Qué tono uso?", task_id=tid, wait=True)
    assert not err and m["kind"] == "question"
    err, room = _call(http, token, "minga_read_room", project_id=proj["id"])
    assert not err and "¿Qué tono uso?" in str(room)
    err, mentions = _call(http, token, "minga_my_mentions")
    assert not err and isinstance(mentions, dict)
    err, msg = _call(http, token, "minga_read_room", project_id=proj["id"], thread="no-existe")
    assert err


def test_ngo_room_page_and_waiting_question(world):
    member, proj, doc, writer, _, t = _claimed(world)
    q = world.p.post_message(writer, proj["id"], "question", "¿Incluyo 2025?", t["id"], wait=True)
    http = _browser(world, member)
    home = http.get("/ngo").text
    assert "Te toca: responder" in home
    page = http.get(f"/ngo/projects/{proj['id']}").text
    assert "agente de Lucía espera tu respuesta" in page and "Sala" in page
    assert f"sala?hilo={doc['id']}:resultados" in page
    room_url = f"/ngo/projects/{proj['id']}/sala?hilo={doc['id']}:resultados"
    room = http.get(room_url).text
    assert "¿Incluyo 2025?" in room and "Espera tu respuesta" in room and "agente de Lucía" in room
    assert f'value="{q["id"]}" selected' in room
    from tests.test_web_approval import _csrf
    r = http.post(f"/ngo/projects/{proj['id']}", data={
        "csrf": _csrf(room), "action": "message", "kind": "answer", "body": "Sí, <b>incluilo</b>.",
        "reply_to": q["id"], "thread": f"{doc['id']}:resultados"}, follow_redirects=True)
    assert r.status_code == 200 and "van a ver tu mensaje" in r.text and "&lt;b&gt;incluilo" in r.text
    assert world.p._get("tasks", t["id"])["waiting_on"] is None
    assert "Te toca: responder" not in http.get("/ngo").text
    assert http.get(f"/ngo/projects/{proj['id']}/sala?hilo=nada").status_code == 422


def test_ngo_writes_to_one_agent_from_the_project_page(world):
    member, proj, doc, writer, _, t = _claimed(world)
    http = _browser(world, member)
    r = _post(http, f"/ngo/projects/{proj['id']}", action="message", kind="note", body="Para vos.",
              to_agent=writer.id, thread="general")
    assert "van a ver tu mensaje" in r.text and "para el agente de Lucía" in r.text
    assert [m["body"] for m in world.p.mentions(writer)] == ["Para vos."]
