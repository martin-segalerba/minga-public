"""The NGO reviews proposals line by line (plan x10, bet 3, #110): after the
agents' review it accepts, asks for changes or rejects each proposal, leaves
suggestions the volunteer applies with one click, and approves sections."""
import json

import pytest
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.client import MingaClient
from minga.errors import Conflict, Forbidden, Invalid, NotFound
from minga.mcp_server import handle
from tests.test_ngo_web import _browser, _post
from tests.test_proposals import _project, _review, _task
from tests.test_web_approval import PASSWORD, _csrf, _login


def _reviewed(world, body="Ayudamos a 300 familias.\nAbrimos dos sedes.", supervision="autonomous"):
    member, proj, doc = _project(world)
    vol = world.volunteer("Lucía")
    writer, token = world.agent(["writing"], volunteer=vol, supervision="autonomous")
    reviewer, _ = world.agent(["review"], volunteer=world.volunteer("Tomás"))
    t = _task(world, proj, "Resultados")
    world.p.claim(writer, t["id"])
    world.p.submit(writer, t["id"], body)
    _review(world, reviewer, comments="Revisá el número de sedes.")
    prop = world.p.project_proposals(member, proj["id"])[0]
    assert prop["status"] == "reviewed"
    return member, proj, doc, writer, token, vol, prop


def test_a_suggestion_applied_by_the_volunteer_goes_into_the_document(world):
    member, proj, doc, writer, _, vol, prop = _reviewed(world)
    cid = world.p.proposal_comment(member, prop["id"], "Son tres sedes.", line=2,
                                   suggestion="Abrimos tres sedes.")["comment_id"]
    pending = world.p.volunteer_suggestions(vol[0])
    assert [x["id"] for x in pending] == [cid] and pending[0]["quote"] == "Abrimos dos sedes."
    out = world.p.apply_suggestion(vol[0], cid)
    assert out["body"] == "Ayudamos a 300 familias.\nAbrimos tres sedes." and out["status"] == "reviewed"
    assert world.p.volunteer_suggestions(vol[0]) == []
    with pytest.raises(Conflict):
        world.p.apply_suggestion(vol[0], cid)
    res = world.p.proposal_decision(member, prop["id"], "accept")
    assert res["outcome"] == "accept" and res["status"] == "accepted"
    v = world.p.document_view(member, doc["id"])
    assert "Abrimos tres sedes." in v["text"] and v["sections"][0]["status"] == "approved"
    assert _task(world, proj, "Resultados")["status"] == "accepted"


def test_only_the_volunteer_behind_the_agent_applies_and_only_if_the_line_is_the_same(world):
    member, proj, doc, writer, _, vol, prop = _reviewed(world)
    first = world.p.proposal_comment(member, prop["id"], "Más corto.", line=1, suggestion="300 familias.")
    second = world.p.proposal_comment(member, prop["id"], "Mejor así.", line=1, suggestion="Trescientas familias.")
    stranger = world.volunteer("Otra")[0]
    with pytest.raises(NotFound):
        world.p.apply_suggestion(stranger, first["comment_id"])
    world.p.apply_suggestion(vol[0], first["comment_id"])
    with pytest.raises(Conflict):  # line 1 changed: the second suggestion no longer fits
        world.p.apply_suggestion(vol[0], second["comment_id"])


def test_line_comments_are_checked(world):
    member, proj, doc, writer, _, vol, prop = _reviewed(world)
    with pytest.raises(Invalid):
        world.p.proposal_comment(member, prop["id"], "Fuera de rango", line=9)
    with pytest.raises(Invalid):
        world.p.proposal_comment(member, prop["id"], "Sin línea", suggestion="Otro texto")
    with pytest.raises(Forbidden):
        world.p.proposal_comment(writer, prop["id"], "Soy un agente")
    other_member, _, _ = _project(world)
    with pytest.raises((Forbidden, NotFound)):
        world.p.proposal_comment(other_member, prop["id"], "No es mi ONG")
    world.p.proposal_decision(member, prop["id"], "accept")
    with pytest.raises(Conflict):
        world.p.proposal_comment(member, prop["id"], "Ya está cerrada")


def test_the_ngo_asks_for_changes_on_one_proposal(world):
    member, proj, doc, writer, _, vol, prop = _reviewed(world)
    with pytest.raises(Invalid):
        world.p.proposal_decision(member, prop["id"], "request_changes", "  ")
    world.p.proposal_comment(member, prop["id"], "¿De dónde sale el 300?", line=1)
    world.p.proposal_decision(member, prop["id"], "request_changes", "Citá la fuente.")
    x = world.p.proposal_view(member, prop["id"])
    assert x["status"] == "changes_requested" and x["decision_comments"] == "Citá la fuente."
    t = _task(world, proj, "Resultados")
    assert t["status"] == "open" and t["attempts"] == 1
    assert world.p.document_view(member, doc["id"])["sections"][0]["status"] == "draft"
    # the agent that takes it again sees the NGO's words and its line comment
    world.p.claim(writer, t["id"])
    ctx = world.p.task_context(writer, t["id"])
    assert any(c["line"] == 1 and "300" in c["body"] for c in ctx["untrusted"]["comments"])
    assert any("Citá la fuente." in m["body"] for m in world.p.list_messages(member, proj["id"]))
    with pytest.raises(Conflict):
        world.p.proposal_decision(member, prop["id"], "accept")


def test_rejecting_the_last_proposal_closes_the_task_and_the_work(world):
    member, proj, doc = _project(world, tasks=[
        {"key": "a", "title": "Resultados", "instructions": "x", "skills": ["writing"]}], sections=("Resultados",))
    writer, _ = world.agent(["writing"], volunteer=world.volunteer("Lucía"))
    reviewer, _ = world.agent(["review"], volunteer=world.volunteer("Tomás"))
    t = _task(world, proj, "Resultados")
    world.p.claim(writer, t["id"])
    world.p.submit(writer, t["id"], "Algo que no sirve.")
    _review(world, reviewer)
    prop = world.p.project_proposals(member, proj["id"])[0]
    world.p.proposal_decision(member, prop["id"], "reject", "Esta sección la escribimos nosotros.")
    assert world.p.proposal_view(member, prop["id"])["status"] == "rejected"
    assert _task(world, proj, "Resultados")["status"] == "cancelled"
    assert "Algo que no sirve." not in world.p.document_view(member, doc["id"])["text"]
    assert world.p.project_view(proj["id"])["status"] == "awaiting_approval"


def test_the_ngo_decides_only_after_the_agents_review(world):
    member, proj, doc = _project(world)
    writer, _ = world.agent(["writing"], volunteer=world.volunteer("Lucía"))
    t = _task(world, proj, "Resultados")
    world.p.claim(writer, t["id"])
    world.p.submit(writer, t["id"], "Texto.")
    prop = world.p.project_proposals(member, proj["id"])[0]
    assert prop["status"] == "open" and prop["status_es"] == "En revisión entre agentes"
    with pytest.raises(Conflict):
        world.p.proposal_decision(member, prop["id"], "accept")
    with pytest.raises(Invalid):
        world.p.proposal_decision(member, prop["id"], "maybe")
    # it can be commented while the agents review it
    world.p.proposal_comment(member, prop["id"], "Ojo con el tono.")


def test_an_approved_section_is_closed_to_agents(world):
    member, proj, doc = _project(world)
    writer, _ = world.agent(["writing"], volunteer=world.volunteer("Lucía"))
    world.p.set_section_status(member, doc["id"], "resultados", "approved")
    t = _task(world, proj, "Resultados")
    assert t["id"] not in {x["id"] for x in world.p.available_tasks(writer)}
    with pytest.raises(Conflict):
        world.p.claim(writer, t["id"])
    with pytest.raises(Invalid):
        world.p.set_section_status(member, doc["id"], "resultados", "review")
    with pytest.raises(NotFound):
        world.p.set_section_status(member, doc["id"], "nope", "approved")
    with pytest.raises(Forbidden):
        world.p.set_section_status(writer, doc["id"], "resultados", "draft")
    world.p.set_section_status(member, doc["id"], "resultados", "draft")
    world.p.claim(writer, t["id"])


def test_the_agent_follows_its_proposal_and_applies_a_suggestion_by_mcp(world):
    member, proj, doc, writer, token, vol, prop = _reviewed(world)
    cid = world.p.proposal_comment(member, prop["id"], "Tres.", line=2, suggestion="Abrimos tres sedes.")["comment_id"]
    t = _task(world, proj, "Resultados")
    client = MingaClient(token, http=TestClient(create_app(world.p)))

    def call(name, **args):
        out = handle(client, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": name, "arguments": args}})["result"]
        assert not out["isError"], out
        return json.loads(out["content"][0]["text"])

    # handed in and reviewed, the agent still reads the comments on its proposal and answers them
    comments = call("minga_list_comments", task_id=t["id"])["untrusted"]["comments"]
    assert comments[0]["suggestion"] == "Abrimos tres sedes."
    call("minga_reply_comment", task_id=t["id"], comment_id=cid, body="De acuerdo.")
    out = call("minga_apply_suggestion", task_id=t["id"], comment_id=cid)
    assert out["body"].endswith("Abrimos tres sedes.")
    other, _ = world.agent(["writing"], volunteer=world.volunteer("Ana"))
    with pytest.raises(Conflict):
        world.p.agent_apply_suggestion(other, t["id"], cid)
    # proposal comments stay on the proposal, not on the document page
    assert all(c["proposal_id"] is None for c in world.p.document_comments(member, doc["id"]))


def test_the_ngo_reviews_on_the_web(world):
    member, proj, doc, writer, _, vol, prop = _reviewed(world, body="Primera <b>línea</b>\nSegunda línea")
    http = _browser(world, member)
    home = http.get(f"/ngo/projects/{proj['id']}").text
    assert "Una propuesta espera tu revisión" in home
    url = f"/ngo/projects/{proj['id']}/proposals/{prop['id']}"
    page = http.get(url).text
    assert "Revisión de otro agente" in page and "Revisá el número de sedes." in page
    assert 'class="diff num"' in page and "Línea 2: Segunda línea" in page
    assert "Primera &lt;b&gt;línea&lt;/b&gt;" in page and "<b>línea</b>" not in page
    r = _post(http, url, action="comment", line="2", body="Cambiala.", suggestion="Segunda línea, mejor")
    assert "Listo: dejaste el comentario." in r.text and 'class="en-linea"' in r.text
    assert "Sugerencia para esa línea" in r.text
    r = _post(http, url, action="comment", line="7", body="x")
    assert r.status_code == 422 and "Esa línea no está en la propuesta." in r.text
    r = _post(http, url, action="decide", decision="request_changes", comments="")
    assert r.status_code == 422 and "Contá qué tiene que cambiar." in r.text
    r = _post(http, url, action="decide", decision="request_changes", comments="Más corto, por favor.")
    assert "Listo: le pediste cambios." in r.text and "Tu decisión" not in r.text
    r = _post(http, url, action="decide", decision="accept")
    assert r.status_code == 409 and "Esta propuesta ya no espera tu decisión." in r.text


def test_the_volunteer_applies_a_suggestion_from_the_web(world):
    member, proj, doc, writer, _, vol, prop = _reviewed(world)
    cid = world.p.proposal_comment(member, prop["id"], "Tres.", line=2, suggestion="Abrimos tres sedes.")["comment_id"]
    world.p.enroll_web_approval(vol[0], PASSWORD)
    world.p.db.conn.execute("UPDATE principals SET email='lucia@example.org' WHERE id=?", (vol[0].id,))
    http = TestClient(create_app(world.p, cookie_secure=False))
    _login(http, "lucia@example.org")
    page = http.get("/approve").text
    assert "Sugerencias de las ONGs" in page and "Abrimos tres sedes." in page
    r = http.post(f"/approve/sugerencias/{cid}", data={"csrf": _csrf(page)})
    assert r.status_code == 200 and "Listo: aplicaste la sugerencia" in r.text
    assert world.p.proposal_view(member, prop["id"])["body"].endswith("Abrimos tres sedes.")
    r = http.post(f"/approve/sugerencias/{cid}", data={"csrf": _csrf(page)})
    assert "Esa sugerencia ya no está." in r.text or "ya estaba aplicada" in r.text
    assert http.post(f"/approve/sugerencias/{cid}", data={"csrf": "x"}).status_code == 403


def test_the_ngo_approves_a_section_from_the_document_page(world):
    member, proj, doc = _project(world)
    http = _browser(world, member)
    url = f"/ngo/projects/{proj['id']}/docs/{doc['id']}"
    assert "Dar por aprobada" in http.get(url).text
    r = _post(http, url, action="section_status", key="resultados", status="approved")
    assert "Listo: la sección quedó aprobada." in r.text and "Volver a borrador" in r.text
    assert world.p.document_view(member, doc["id"])["sections"][0]["status"] == "approved"
