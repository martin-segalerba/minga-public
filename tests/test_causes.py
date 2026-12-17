"""Causas que seguís (#83): the volunteer picks causes from the web; their
agents take tasks only from those, plus projects without a cause."""
import pytest
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.errors import Conflict, Invalid
from tests.test_ngo_web import _browser as _ngo_browser, _member
from tests.test_web_approval import PASSWORD, _browser, _csrf, _login


def _titles(world, agent):
    return sorted(t["project_title"] if "project_title" in t else t["title"] for t in world.p.available_tasks(agent))


def test_followed_causes_filter_tasks_and_causeless_projects_stay_open(world):
    _, member = world.org()
    world.manual_project(member, title="Escuela", cause="education")
    world.manual_project(member, title="Hospital", cause="health")
    world.manual_project(member, title="General", cause=None)
    d, pledge = world.donor()
    a, _ = world.agent(["writing"], donor=(d, pledge))
    assert len(world.p.available_tasks(a)) == 3
    assert world.p.set_followed_causes(d, ["health", "health"]) == ["health"]
    assert world.p.followed_causes(d) == ["health"]
    projects = {world.p._get("tasks", t["id"])["project_id"] for t in world.p.available_tasks(a)}
    titles = sorted(world.p._get("projects", pid)["title"] for pid in projects)
    assert titles == ["General", "Hospital"]
    assert world.p.set_followed_causes(d, []) == [] and world.p.followed_causes(d) == []
    assert len(world.p.available_tasks(a)) == 3
    with pytest.raises(Invalid):
        world.p.set_followed_causes(d, ["astrologia"])
    _, token = world.p.register_donor("Sin agente", None)
    with pytest.raises(Conflict):
        world.p.set_followed_causes(world.p.authenticate(token), ["health"])
    with pytest.raises(Invalid):
        world.manual_project(member, cause="astrologia")
    counts = world.p.open_tasks_by_cause()
    assert counts["education"] == 1 and counts["health"] == 1 and counts[None] == 1


def test_volunteer_picks_causes_on_the_web(world):
    _, member = world.org()
    world.manual_project(member, cause="health")
    _, vtoken = world.p.register_donor("Voluntaria", "vol@example.org")
    vol = world.p.authenticate(vtoken)
    world.p.enroll_web_approval(vol, PASSWORD)
    http = _browser(world)
    _login(http, "vol@example.org")
    assert "Cuando conectes un agente" in http.get("/approve/perfil").text
    assert "Conectá uno primero" in http.get("/approve/causas").text
    world.p.create_pledge(vol, provider="other", monthly_cap_usd=10, per_task_cap_usd=2)
    prof = http.get("/approve/perfil").text
    assert "Causas que seguís" in prof and "Todas. Tu agente toma tareas de cualquier causa." in prof
    page = http.get("/approve/causas").text
    assert "<script" not in page and "1 tarea abierta" in page and 'name="cause_health"' in page
    r = http.post("/approve/causas", data={"csrf": _csrf(page), "cause_health": "1", "cause_animals": "1"})
    assert "Listo: tu agente toma tareas de Salud, Animales." in r.text
    assert 'name="cause_health" value="1" checked' in r.text
    assert "Salud, Animales" in http.get("/approve/perfil").text
    r = http.post("/approve/causas", data={"csrf": _csrf(r.text)})
    assert "todas las causas" in r.text and world.p.followed_causes(vol) == []
    assert http.post("/approve/causas", data={"csrf": "x", "cause_health": "1"}).status_code == 403


def test_api_and_ngo_form(world):
    api = TestClient(create_app(world.p, cookie_secure=False))
    catalog = api.get("/causes").json()
    assert {"id": "health", "label": "Salud"} in catalog
    d, _ = world.donor()
    _, token = world.p.register_donor("Por API", None)
    world.p.create_pledge(world.p.authenticate(token), provider="other", monthly_cap_usd=5, per_task_cap_usd=1)
    h = {"Authorization": f"Bearer {token}"}
    assert api.put("/volunteer/causes", json={"causes": ["gender"]}, headers=h).json() == {"causes": ["gender"]}
    assert api.get("/volunteer/causes", headers=h).json() == {"causes": ["gender"]}
    assert api.put("/volunteer/causes", json={"causes": ["nada"]}, headers=h).status_code == 422
    member = _member(world)
    form = _ngo_browser(world, member).get("/ngo/new").text
    assert '<select name="cause">' in form and '<option value="health">Salud</option>' in form
