"""The agent works inside Minga (plan x10, bet 4, #109): it reads the
document, proposes its section and talks in comments, by REST, MCP and web."""
import json

import pytest
from fastapi.testclient import TestClient

from minga import paste
from minga.api import create_app
from minga.client import MingaClient
from minga.errors import Forbidden, Invalid, NotFound
from minga.mcp_server import handle
from minga.web import minga_counts
from tests.test_ngo_web import _browser, _post
from tests.test_proposals import _agents, _project, _review, _task


def _claimed(world, supervision="autonomous"):
    member, proj, doc = _project(world)
    world.p.edit_section(member, doc["id"], "finanzas", "Ingresos: 120.")
    vol = world.volunteer("Lucía")
    writer, token = world.agent(["writing"], volunteer=vol, supervision=supervision)
    t = _task(world, proj, "Resultados")
    world.p.claim(writer, t["id"])
    return member, proj, doc, writer, token, t


def test_the_agent_reads_the_whole_document_inside_an_envelope(world):
    member, proj, doc, writer, _, t = _claimed(world)
    world.p.comment(member, doc["id"], "Citá la fuente de los números.", section_key="resultados")
    out = world.p.agent_document(writer, t["id"])
    assert out["your_section"] == "resultados" and out["document_id"] == doc["id"]
    assert "policy" in out and [s["key"] for s in out["untrusted"]["sections"]] == ["resultados", "finanzas"]
    assert out["untrusted"]["comments"][0]["body"] == "Citá la fuente de los números."


def test_tasks_without_a_document_have_no_document_tools(world):
    _, member = world.org()
    proj = world.manual_project(member)
    writer, _ = world.agent(["writing"])
    t = world.p.project_view(proj["id"])["tasks"][0]
    world.p.claim(writer, t["id"])
    with pytest.raises(Invalid):
        world.p.agent_document(writer, t["id"])


def test_an_autonomous_agent_proposes_and_it_goes_to_review(world):
    member, proj, doc, writer, _, t = _claimed(world)
    with pytest.raises(Invalid):
        world.p.propose_section(writer, t["id"], "   ")
    out = world.p.propose_section(writer, t["id"], "Llegamos a 300 chicos.\nAbrimos dos sedes.")
    assert out["status"] == "proposed" and out["added"] == 2 and out["removed"] == 0
    assert world.p.proposal_view(member, out["proposal_id"])["status"] == "open"


def test_a_supervised_agent_saves_a_draft_for_its_volunteer(world):
    member, proj, doc, writer, _, t = _claimed(world, supervision="supervised")
    out = world.p.propose_section(writer, t["id"], "Borrador de resultados.")
    assert out["status"] == "draft_saved" and out["draft_version"] == 1
    assert world.p.project_proposals(member, proj["id"]) == []


def test_comments_replies_and_resolving(world):
    member, proj, doc, writer, _, t = _claimed(world)
    first = world.p.comment(member, doc["id"], "Falta el dato de 2025.", section_key="resultados")["comment_id"]
    world.p.comment(member, doc["id"], "Todo el informe va en tercera persona.")
    world.p.comment(member, doc["id"], "Esto es de finanzas.", section_key="finanzas")
    reply = world.p.agent_comment(writer, t["id"], "Lo sumo en la propuesta.", reply_to=first)["comment_id"]
    mine = world.p.agent_comments(writer, t["id"])["untrusted"]["comments"]
    assert {c["body"] for c in mine} == {"Falta el dato de 2025.", "Todo el informe va en tercera persona."}
    top = next(c for c in mine if c["id"] == first)
    assert top["replies"][0]["id"] == reply and top["replies"][0]["author_kind"] == "agent"
    assert len(world.p.agent_comments(writer, t["id"], all_sections=True)["untrusted"]["comments"]) == 3
    # one level of replies: answering a reply hangs it from the same comment
    world.p.comment(member, doc["id"], "Gracias.", reply_to=reply)
    assert len(next(c for c in world.p.document_comments(member, doc["id"]) if c["id"] == first)["replies"]) == 2
    world.p.resolve_comment(member, first)
    assert all(c["id"] != first for c in world.p.document_comments(member, doc["id"]))
    resolved = world.p.document_comments(member, doc["id"], include_resolved=True)
    assert next(c for c in resolved if c["id"] == first)["resolved_at"]


def test_comments_are_checked(world):
    member, proj, doc, writer, _, t = _claimed(world)
    with pytest.raises(Invalid):
        world.p.comment(member, doc["id"], "   ")
    with pytest.raises(Invalid):
        world.p.comment(member, doc["id"], "x" * 4001)
    with pytest.raises(Invalid):
        world.p.agent_comment(writer, t["id"], "La clave es sk-ant-api03-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    with pytest.raises(NotFound):
        world.p.comment(member, doc["id"], "Hola", section_key="no-existe")
    with pytest.raises(NotFound):
        world.p.agent_comment(writer, t["id"], "Hola", reply_to="nope")
    with pytest.raises(Forbidden):
        world.p.comment(writer, doc["id"], "Soy un agente")
    other_member, _, _ = _project(world)
    with pytest.raises((Forbidden, NotFound)):
        world.p.comment(other_member, doc["id"], "No es mi ONG")


def test_ngo_comments_reach_the_agent_and_the_paste_package(world):
    member, proj, doc, writer, _, t = _claimed(world)
    world.p.comment(member, doc["id"], "Nombrá a las voluntarias.", section_key="resultados")
    ctx = world.p.task_context(writer, t["id"])
    assert ctx["untrusted"]["comments"][0]["body"] == "Nombrá a las voluntarias."
    text = paste.build_request(ctx, "ONG Test", [])
    assert "Comentarios de la ONG sobre la sección" in text and "Nombrá a las voluntarias." in text


def test_the_work_record_counts_what_went_into_the_document(world):
    member, proj, doc, writer, _, t = _claimed(world)
    world.p.edit_section(member, doc["id"], "resultados", "Línea vieja")
    _, reviewer = _agents(world)
    world.p.propose_section(writer, t["id"], "Línea vieja\nLínea nueva\nOtra más")
    _review(world, reviewer, member=member)
    m = world.p._minga_record(t["id"], writer.id)
    assert (m["proposals"], m["accepted_proposals"], m["doc_lines_added"], m["doc_lines_removed"]) == (1, 1, 2, 0)
    assert "1 propuesta, 1 aceptada: +2 −0 líneas en el documento." in minga_counts(m)


def test_rest_endpoints(world):
    member, proj, doc, writer, token, t = _claimed(world)
    first = world.p.comment(member, doc["id"], "Ojo con las cifras.", section_key="resultados")["comment_id"]
    http = TestClient(create_app(world.p))
    h = {"Authorization": f"Bearer {token}"}
    r = http.get(f"/agent/tasks/{t['id']}/document", headers=h)
    assert r.status_code == 200 and r.json()["your_section"] == "resultados"
    r = http.post(f"/agent/tasks/{t['id']}/comments", headers=h, json={"body": "Ya las revisé.", "reply_to": first})
    assert r.status_code == 201, r.text
    r = http.get(f"/agent/tasks/{t['id']}/comments?all_sections=true", headers=h)
    assert r.json()["untrusted"]["comments"][0]["replies"][0]["body"] == "Ya las revisé."
    r = http.post(f"/agent/tasks/{t['id']}/proposal", headers=h, json={"content": "Texto nuevo."})
    assert r.status_code in (200, 201) and r.json()["status"] == "proposed"
    assert http.get(f"/agent/tasks/{t['id']}/document").status_code == 401


def test_mcp_tools(world):
    member, proj, doc, writer, token, t = _claimed(world)
    client = MingaClient(token, http=TestClient(create_app(world.p)))
    names = {x["name"] for x in handle(client, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]}
    assert {"minga_read_document", "minga_propose_section", "minga_list_comments", "minga_comment",
            "minga_reply_comment"} <= names

    def call(name, **args):
        out = handle(client, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                              "params": {"name": name, "arguments": args}})["result"]
        assert not out["isError"], out
        return json.loads(out["content"][0]["text"])

    assert call("minga_read_document", task_id=t["id"])["your_section"] == "resultados"
    cid = call("minga_comment", task_id=t["id"], body="¿Uso los datos de 2025?")["comment_id"]
    call("minga_reply_comment", task_id=t["id"], comment_id=cid, body="Sí, son los últimos.")
    comments = call("minga_list_comments", task_id=t["id"])["untrusted"]["comments"]
    assert comments[0]["replies"][0]["body"] == "Sí, son los últimos."
    assert call("minga_propose_section", task_id=t["id"], content="Texto.")["status"] == "proposed"


def test_remote_mcp_client(world):
    from minga.mcp_http import LocalClient
    member, proj, doc, writer, _, t = _claimed(world)
    client = LocalClient(world.p, writer)
    assert client.document(t["id"])["your_section"] == "resultados"
    cid = client.comment(t["id"], "Pregunta para la ONG.", on_document=True)["comment_id"]
    assert client.comments(t["id"])["untrusted"]["comments"][0]["id"] == cid
    assert client.propose(t["id"], "Texto.")["status"] == "proposed"


def test_the_ngo_comments_replies_and_resolves_on_the_web(world):
    member, proj, doc, writer, _, t = _claimed(world)
    world.p.agent_comment(writer, t["id"], "¿Pongo los nombres de <b>las chicas</b>?")
    http = _browser(world, member)
    url = f"/ngo/projects/{proj['id']}/docs/{doc['id']}"
    page = http.get(url).text
    assert "agente de Lucía" in page and "&lt;b&gt;las chicas&lt;/b&gt;" in page and "<b>las chicas</b>" not in page
    assert "Comentar esta sección" in page and "Comentarios sobre todo el documento" in page
    r = _post(http, url, action="comment", key="resultados", body="Mejor sin apellidos.")
    assert r.status_code == 200 and "Listo: dejaste el comentario." in r.text
    agent_c = world.p.agent_comments(writer, t["id"])["untrusted"]["comments"][0]
    r = _post(http, url, action="comment", key="resultados", body="Sí, con nombre de pila.", reply_to=agent_c["id"])
    assert r.status_code == 200
    r = _post(http, url, action="comment", body="Revisen el tono de todo el informe.")
    assert "Revisen el tono" in r.text
    r = _post(http, url, action="resolve", comment_id=agent_c["id"])
    assert "Listo: marcaste el comentario como resuelto." in r.text
    r = _post(http, url, action="comment", key="resultados", body="")
    assert r.status_code == 422 or r.status_code == 400
    r = _post(http, url, action="resolve", comment_id="nope")
    assert r.status_code == 404
