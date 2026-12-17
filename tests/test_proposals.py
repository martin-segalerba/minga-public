"""Change proposals instead of deliveries (plan x10, bet 2, #108)."""
import json

import pytest

from minga.errors import Conflict, Invalid
from tests.test_ngo_web import _browser, _member, _post

BRIEF = "Un brief suficientemente largo para validar."


def _project(world, tasks=None, sections=("Resultados", "Finanzas")):
    member = _member(world)
    tasks = tasks or [
        {"key": "a", "title": "Resultados", "instructions": "Escribí los resultados", "skills": ["writing"]},
        {"key": "b", "title": "Finanzas", "instructions": "Escribí las finanzas", "skills": ["writing"]}]
    proj = world.manual_project(member, tasks=tasks, workspace=True, sections=list(sections), title="Informe 2026")
    doc = world.p.project_documents(member, proj["id"])[0]
    return member, proj, doc


def _agents(world):
    writer, _ = world.agent(["writing"], volunteer=world.volunteer("Lucía"))
    reviewer, _ = world.agent(["review"], volunteer=world.volunteer("Tomás"))
    return writer, reviewer


def _task(world, proj, title):
    return next(t for t in world.p.project_view(proj["id"])["tasks"] if t["title"] == title)


def _do(world, writer, task_id, body):
    world.p.claim(writer, task_id)
    return world.p.submit(writer, task_id, body)


def _review(world, reviewer, verdict="approve", comments="ok", member=None):
    """An agent reviews the next proposal; with `member`, the NGO then accepts it (#110)."""
    r = [x for x in world.p.available_tasks(reviewer) if x["kind"] == "review"][0]
    world.p.claim(reviewer, r["id"])
    world.p.submit(reviewer, r["id"], json.dumps({"verdict": verdict, "comments": comments}))
    if member is not None and verdict == "approve":
        t = world.p._get("tasks", world.p._get("tasks", r["id"])["reviews_task_id"])
        for x in world.p.project_proposals(member, t["project_id"]):
            if x["task_id"] == t["id"] and x["status"] == "reviewed":
                world.p.proposal_decision(member, x["id"], "accept")
    return r


def test_tasks_work_on_sections_and_there_is_no_final_task(world):
    member, proj, doc = _project(world, tasks=[
        {"key": "a", "title": "Resultados", "instructions": "x", "skills": ["writing"]},
        {"key": "c", "title": "Cifras del año", "instructions": "x", "skills": ["writing"], "section": "Finanzas"},
        {"key": "d", "title": "Agradecimientos", "instructions": "x", "skills": ["writing"], "depends_on": ["a"]}])
    tasks = world.p.project_view(proj["id"])["tasks"]
    assert [t["kind"] for t in tasks] == ["execute"] * 3
    bound = {t["title"]: t["section_key"] for t in tasks}
    assert bound == {"Resultados": "resultados", "Cifras del año": "finanzas", "Agradecimientos": "agradecimientos"}
    v = world.p.document_view(member, doc["id"])
    assert [s["title"] for s in v["sections"]] == ["Resultados", "Finanzas", "Agradecimientos"]
    assert v["revision"]["message"].startswith("Sumó las secciones del plan")


def test_the_agent_sees_the_whole_document_and_its_section(world):
    member, proj, doc = _project(world)
    world.p.edit_section(member, doc["id"], "finanzas", "Ingresos: 120.")
    writer, _ = _agents(world)
    t = _task(world, proj, "Resultados")
    world.p.claim(writer, t["id"])
    ctx = world.p.task_context(writer, t["id"])
    u = ctx["untrusted"]
    assert u["section"]["key"] == "resultados" and "Ingresos: 120." in u["document"]["text"]
    assert "section 'Resultados'" in ctx["response_format"] and ctx["other_open_proposals"] == 0


def test_the_paste_package_carries_the_document_and_the_section(world):
    from minga import paste
    member, proj, doc = _project(world)
    world.p.edit_section(member, doc["id"], "finanzas", "Ingresos: 120.")
    writer, _ = _agents(world)
    t = _task(world, proj, "Resultados")
    world.p.claim(writer, t["id"])
    text = paste.build_request(world.p.task_context(writer, t["id"]), "ONG Test", [])
    assert "El documento completo, como está ahora" in text and "Ingresos: 120." in text
    assert "La sección que trabajás: Resultados" in text and "(todavía vacía)" in text


def test_an_approved_proposal_becomes_a_version_and_the_document_is_the_delivery(world):
    member, proj, doc = _project(world)
    writer, reviewer = _agents(world)
    _do(world, writer, _task(world, proj, "Resultados")["id"], "Ayudamos a 300 familias.")
    props = world.p.project_proposals(member, proj["id"])
    assert len(props) == 1 and props[0]["status"] == "open" and props[0]["author_label"] == "agente de Lucía"
    assert props[0]["added"] == 1
    # The reviewer sees what the section said before
    r = [x for x in world.p.available_tasks(reviewer) if x["kind"] == "review"][0]
    world.p.claim(reviewer, r["id"])
    target = world.p.task_context(reviewer, r["id"])["untrusted"]["review_target"]
    assert target["section_title"] == "Resultados" and target["section_before"] == ""
    world.p.submit(reviewer, r["id"], json.dumps({"verdict": "approve", "comments": "Bien escrito."}))
    # the agents' review is a first filter: now it waits for the NGO (#110)
    x = world.p.proposal_view(member, props[0]["id"])
    assert x["status"] == "reviewed" and x["agent_review"] == "Bien escrito."
    assert "Ayudamos" not in world.p.document_view(member, doc["id"])["text"]
    assert world.p.document_view(member, doc["id"])["sections"][0]["status"] == "review"
    world.p.proposal_decision(member, props[0]["id"], "accept")

    v = world.p.document_view(member, doc["id"])
    assert v["sections"][0]["status"] == "approved"
    assert v["revision"]["author_label"] == "agente de Lucía" and v["revision"]["proposal_id"] == props[0]["id"]
    assert "Ayudamos a 300 familias." in v["text"]
    assert world.p.proposal_view(member, props[0]["id"])["revision_number"] == v["revision"]["number"]
    assert world.p.project_view(proj["id"])["status"] == "in_progress"

    _do(world, writer, _task(world, proj, "Finanzas")["id"], "Ingresos: 120.")
    _review(world, reviewer, member=member)
    assert world.p.project_view(proj["id"])["status"] == "awaiting_approval"
    d = world.p.delivery(member, proj["id"])
    assert d["content"].startswith("# Informe 2026") and "## Finanzas\n\nIngresos: 120." in d["content"]
    world.p.delivery_decision(member, proj["id"], "approve")
    res = world.p.publish(member, proj["id"])
    assert res["manifest"]["content_sha256"]


def test_two_proposals_on_one_section_do_not_overwrite_each_other(world):
    member, proj, doc = _project(world, tasks=[
        {"key": "a", "title": "Primera parte", "instructions": "x", "skills": ["writing"], "section": "Resultados"},
        {"key": "b", "title": "Segunda parte", "instructions": "x", "skills": ["writing"], "section": "Resultados"}])
    writer, reviewer = _agents(world)
    other, _ = world.agent(["writing"], volunteer=world.volunteer("Ana"))
    _do(world, writer, _task(world, proj, "Primera parte")["id"], "Texto de Lucía.")
    second = _task(world, proj, "Segunda parte")
    world.p.claim(other, second["id"])
    assert world.p.task_context(other, second["id"])["other_open_proposals"] == 1
    world.p.submit(other, second["id"], "Texto de Ana.")
    props = world.p.project_proposals(member, proj["id"])
    assert all(x["same_section_open"] == 1 for x in props)

    _review(world, reviewer, member=member)  # Lucía's goes in first
    assert world.p.document_view(member, doc["id"])["sections"][0]["status"] == "draft"  # Ana's task is pending
    _review(world, reviewer, member=member)  # Ana's was made on the old text
    assert "Texto de Lucía." in world.p.document_view(member, doc["id"])["text"]
    ana = next(x for x in world.p.project_proposals(member, proj["id"]) if x["author_label"] == "agente de Ana")
    assert ana["status"] == "outdated"
    t = _task(world, proj, "Segunda parte")
    assert t["status"] == "open" and t["claimed_by"] is None and t["attempts"] == 0
    notes = [m["body"] for m in world.p.list_messages(member, proj["id"])]
    assert any("La sección cambió mientras trabajabas" in b for b in notes)
    assert world.p.project_view(proj["id"])["status"] == "in_progress"


def test_changes_requested_in_review_close_the_proposal(world):
    member, proj, _ = _project(world)
    writer, reviewer = _agents(world)
    _do(world, writer, _task(world, proj, "Resultados")["id"], "Borrador flojo.")
    _review(world, reviewer, "request_changes", "Faltan números")
    assert world.p.project_proposals(member, proj["id"])[0]["status"] == "changes_requested"
    assert _task(world, proj, "Resultados")["status"] == "open"


def test_ngo_asks_for_changes_on_one_section(world):
    member, proj, doc = _project(world)
    writer, reviewer = _agents(world)
    for title in ("Resultados", "Finanzas"):
        _do(world, writer, _task(world, proj, title)["id"], f"Texto de {title}.")
        _review(world, reviewer, member=member)
    with pytest.raises(Invalid):
        world.p.delivery_decision(member, proj["id"], "request_changes", "  ", section="finanzas")
    world.p.delivery_decision(member, proj["id"], "request_changes", "Sumá el gasto en alquiler", section="finanzas")
    assert world.p.project_view(proj["id"])["status"] == "in_progress"
    t = _task(world, proj, "Cambios en «Finanzas»")
    assert t["section_key"] == "finanzas" and "alquiler" in t["instructions"]
    assert t["status"] == "open"  # the NGO itself reopened the approved section
    _do(world, writer, t["id"], "Texto de Finanzas.\n\nAlquiler: 40.")
    _review(world, reviewer, member=member)
    assert world.p.project_view(proj["id"])["status"] == "awaiting_approval"
    assert "Alquiler: 40." in world.p.delivery(member, proj["id"])["content"]


def test_a_proposal_with_credentials_is_blocked(world):
    member, proj, _ = _project(world)
    writer, _ = _agents(world)
    t = _task(world, proj, "Resultados")
    world.p.claim(writer, t["id"])
    with pytest.raises(Invalid):
        world.p.submit(writer, t["id"], "clave: sk-ant-api03-" + "a" * 40)
    assert world.p.project_proposals(member, proj["id"]) == []


def test_legacy_projects_keep_the_final_task(world):
    member = _member(world)
    proj = world.manual_project(member)
    kinds = [t["kind"] for t in proj["tasks"]]
    assert kinds == ["execute", "integrate"]
    with pytest.raises(Conflict):
        world.p.delivery_decision(member, proj["id"], "approve")


def test_member_sees_proposals_and_their_diff(world):
    member, proj, doc = _project(world)
    world.p.edit_section(member, doc["id"], "resultados", "Línea vieja")
    writer, _ = _agents(world)
    _do(world, writer, _task(world, proj, "Resultados")["id"], "Línea vieja\nLínea <b>nueva</b>")
    prop = world.p.project_proposals(member, proj["id"])[0]
    http = _browser(world, member)
    page = http.get(f"/ngo/projects/{proj['id']}").text
    assert "Propuestas" in page and "agente de Lucía" in page and "+1 −0 líneas" in page
    view = http.get(f"/ngo/projects/{proj['id']}/proposals/{prop['id']}").text
    assert 'class="l add"' in view and "Línea &lt;b&gt;nueva&lt;/b&gt;" in view and "<b>nueva</b>" not in view
    assert "Otro agente la está revisando" in view
    docpage = http.get(f"/ngo/projects/{proj['id']}/docs/{doc['id']}").text
    assert "Hay una propuesta abierta para esta sección" in docpage
    other_member, other, _ = _project(world)
    assert http.get(f"/ngo/projects/{other['id']}/proposals/{prop['id']}").status_code == 404


def test_new_projects_from_the_web_use_a_document(world):
    member = _member(world)
    http = _browser(world, member)
    _post(http, "/ngo/new", title="Guía", brief=BRIEF, deliverable_type="document", deliverable_format="markdown",
          target="filesystem", sensitivity="public")
    p = world.p.list_projects(member)[0]
    assert p["workspace"] == 1 and len(world.p.project_documents(member, p["id"])) == 1
