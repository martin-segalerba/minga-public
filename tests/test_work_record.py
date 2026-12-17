"""Agent work record and skills the NGO validates (#77): the agent says what
it did, with which criteria and how it worked with its volunteer; Minga counts
rounds and corrections itself; the NGO ticks the skills it saw; the volunteer
sees them under "Lo que sabés hacer"."""
import json

import pytest
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.errors import Conflict, Invalid, NotFound
from minga.mcp_server import TOOLS
from tests.test_ngo_web import _browser as _ngo_browser, _member, _post
from tests.test_web_approval import PASSWORD, _browser, _csrf, _login

RECORD = dict(what_did="Escribí la guía de reciclaje en cinco secciones cortas.",
              criteria="Lenguaje llano para vecinos, sin tecnicismos y con ejemplos del barrio.",
              interactions="La voluntaria pidió acortar la intro y sumar un ejemplo.",
              corrections="Saqué la palabra 'compostaje' de la intro y agregué el ejemplo del vidrio.",
              skills=["redacción", "lenguaje claro"])


def _scene(world):
    member = _member(world)
    proj = world.manual_project(member, tasks=[{"key": "a", "title": "Escribir la guía", "instructions": "Escribila",
                                                 "skills": ["writing"]}])
    _, vtoken = world.p.register_donor("Voluntaria", "vol@example.org")
    vol = world.p.authenticate(vtoken)
    pledge = world.p.create_pledge(vol, provider="anthropic", monthly_cap_usd=20, per_task_cap_usd=2, causes=[])
    _, atoken = world.p.register_agent(vol, pledge_id=pledge["id"], name="copiloto", capabilities=["writing"],
                                       accept_code_of_conduct=True, supervision="supervised")
    agent = world.p.authenticate(atoken)
    task = world.p.available_tasks(agent)[0]
    world.p.claim(agent, task["id"])
    world.p.enroll_web_approval(vol, PASSWORD)
    return member, proj, task, vol, agent, atoken


def _two_rounds(world, http, agent, task):
    """The volunteer asks for changes once, then approves the second draft."""
    world.p.save_draft(agent, task["id"], "Guía v1 con una intro larga")
    req = world.p.request_approval(agent, task["id"])
    page = http.get(req["approve_path"]).text
    http.post(req["approve_path"], data={"csrf": _csrf(page), "decision": "request_changes",
                                         "feedback": "Acortá la intro"})
    world.p.save_draft(agent, task["id"], "Guía v2 corta")
    world.p.save_work_record(agent, task["id"], **RECORD)
    req = world.p.request_approval(agent, task["id"])
    return req


def _cross_review(world):
    """Review the volunteer's task, then another agent integrates and gets reviewed."""
    reviewer, _ = world.agent(["writing", "integration", "review"])

    def review():
        r = next(t for t in world.p.available_tasks(reviewer) if t["kind"] == "review")
        world.p.claim(reviewer, r["id"])
        world.p.submit(reviewer, r["id"], json.dumps({"verdict": "approve", "comments": "ok"}))

    review()
    integrator, _ = world.agent(["writing", "integration"])
    t = next(t for t in world.p.available_tasks(integrator) if t["kind"] == "integrate")
    world.p.claim(integrator, t["id"])
    world.p.submit(integrator, t["id"], "# Guía\n\nGuía v2 corta")
    review()


def test_agent_record_is_validated(world):
    _, _, task, _, agent, _ = _scene(world)
    with pytest.raises(Invalid):
        world.p.save_work_record(agent, task["id"], what_did="poco", criteria=RECORD["criteria"])
    with pytest.raises(Invalid):
        world.p.save_work_record(agent, task["id"], what_did=RECORD["what_did"], criteria="x")
    with pytest.raises(Invalid):
        world.p.save_work_record(agent, task["id"], what_did=RECORD["what_did"],
                                 criteria="Usé la clave sk-ant-api03-" + "a" * 40)
    rec = world.p.save_work_record(agent, task["id"], what_did=RECORD["what_did"], criteria=RECORD["criteria"])
    assert rec["skills"] == ["writing"]  # defaults to the task's skills
    again = world.p.save_work_record(agent, task["id"], **RECORD)
    assert again["id"] == rec["id"] and again["skills"] == ["redacción", "lenguaje claro"]
    other, _ = world.agent(["writing"])
    with pytest.raises((NotFound, Invalid, Conflict)):
        world.p.save_work_record(other, task["id"], **RECORD)


def test_volunteer_sees_record_and_minga_count_before_approving(world):
    _, _, task, _, agent, _ = _scene(world)
    http = _browser(world)
    _login(http, "vol@example.org")
    req = _two_rounds(world, http, agent, task)
    page = http.get(req["approve_path"]).text
    assert "Registro de trabajo" in page and "Escribí la guía de reciclaje" in page
    assert "Cómo trabajó con vos" in page
    assert "2 rondas de revisión, 1 pedido de cambios" in page


def test_ngo_validates_only_claimed_skills_and_they_reach_the_profile(world):
    member, proj, task, vol, agent, _ = _scene(world)
    http = _browser(world)
    _login(http, "vol@example.org")
    req = _two_rounds(world, http, agent, task)
    page = http.get(req["approve_path"]).text
    http.post(req["approve_path"], data={"csrf": _csrf(page), "decision": "approve", "content": "Guía v2 corta"})
    _cross_review(world)
    assert world.p.project_view(proj["id"])["status"] == "awaiting_approval"

    ngo = _ngo_browser(world, member)
    path = f"/ngo/projects/{proj['id']}"
    page = ngo.get(path).text
    assert "Quién hizo cada parte" in page and "Lenguaje llano para vecinos" in page
    contribs = world.p.delivery_contributions(member, proj["id"])
    rid = contribs[0]["record"]["id"]
    assert f'name="skill:{rid}:0" value="redacción"' in page

    # A skill the record doesn't claim is refused and nothing is stored.
    r = _post(ngo, path, action="delivery", decision="approve", **{f"skill:{rid}:0": "diseño gráfico"})
    assert r.status_code >= 400
    assert world.p.project_view(proj["id"])["status"] == "awaiting_approval"

    r = _post(ngo, path, action="delivery", decision="approve", **{f"skill:{rid}:0": "redacción"})
    assert "aprobaste la entrega" in r.text
    assert world.p.delivery_contributions(member, proj["id"])[0]["validated"] == ["redacción"]

    skills = world.p.volunteer_skills(vol.id)
    assert [s["skill"] for s in skills] == ["redacción"]
    ev = skills[0]["evidence"][0]
    assert ev["organization"] == "ONG Test" and ev["rounds"] == 2 and ev["changes_requested"] == 1
    prof = http.get("/approve/perfil").text
    assert "Lo que sabés hacer" in prof and "Redacción" in prof and "Validada por 1 ONG" in prof


def test_records_from_another_project_cannot_be_validated(world):
    member, proj, task, _, agent, _ = _scene(world)
    http = _browser(world)
    _login(http, "vol@example.org")
    req = _two_rounds(world, http, agent, task)
    page = http.get(req["approve_path"]).text
    http.post(req["approve_path"], data={"csrf": _csrf(page), "decision": "approve", "content": "Guía v2 corta"})
    _cross_review(world)
    rid = world.p.delivery_contributions(member, proj["id"])[0]["record"]["id"]

    other = world.manual_project(member, title="Otro")
    from tests.test_ngo_web import _work
    _work(world, other["id"])
    with pytest.raises(Invalid):
        world.p.delivery_decision(member, other["id"], "approve", validated_skills={rid: ["redacción"]})


def test_api_and_mcp_expose_the_record(world):
    member, proj, task, _, agent, atoken = _scene(world)
    api = TestClient(create_app(world.p))
    r = api.put(f"/agent/tasks/{task['id']}/work-record", headers={"Authorization": f"Bearer {atoken}"},
                json=RECORD)
    assert r.status_code == 200 and r.json()["skills"] == RECORD["skills"]
    assert any(t["name"] == "minga_save_work_record" for t in TOOLS)
    assert world.p.work_record(task["id"], agent.id)["record"]["what_did"] == RECORD["what_did"]


def test_profile_without_validated_skills_says_so(world):
    _scene(world)
    http = _browser(world)
    _login(http, "vol@example.org")
    text = http.get("/approve/perfil").text
    assert "Lo que sabés hacer" in text
