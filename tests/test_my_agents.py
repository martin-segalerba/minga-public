"""Mis agentes (#79): the volunteer pauses and resumes their agents and
changes the monthly cap of their donation from the web."""
import pytest
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.errors import Conflict, NotFound
from tests.test_web_approval import _browser, _csrf, _login, _setup


def test_pause_keeps_held_tasks_and_stops_new_ones(world):
    _, task, vol, _, agent, _, pledge = _setup(world)
    world.manual_project(world.org()[1], title="Otro")
    _, t2 = world.p.register_agent(vol, pledge_id=pledge["id"], name="segundo", capabilities=["writing"],
                                   accept_code_of_conduct=True, supervision="supervised")
    second = world.p.authenticate(t2)
    assert world.p.available_tasks(second)
    world.p.pause_agent(vol, second.id, True)
    assert world.p.available_tasks(second) == []
    world.p.pause_agent(vol, second.id, False)
    assert world.p.available_tasks(second)

    # A paused agent keeps the task it already holds.
    world.p.pause_agent(vol, agent.id, True)
    world.p.save_draft(agent, task["id"], "Sigue trabajando")
    states = {a["name"]: (a["state"], a["holding"]) for a in world.p.volunteer_agents(vol)}
    assert states == {"copiloto": ("paused", 1), "segundo": ("active", 0)}
    assert world.p.volunteer_agents(vol)[0]["pledge"]["shared_with"] == 1


def test_volunteer_cannot_lift_an_admin_suspension_or_touch_others(world):
    _, _, vol, _, agent, _, pledge = _setup(world)
    world.p.set_agent_status(world.admin_actor, agent.id, "suspended", "denuncia")
    with pytest.raises(Conflict):
        world.p.pause_agent(vol, agent.id, False)
    other, _ = world.donor("Otra")
    with pytest.raises(NotFound):
        world.p.pause_agent(other, agent.id, True)
    with pytest.raises(NotFound):
        world.p.set_pledge_cap(other, pledge["id"], 50)


def test_cap_change_lowers_the_per_task_cap_when_needed(world):
    _, _, vol, _, _, _, pledge = _setup(world)
    p = world.p.set_pledge_cap(vol, pledge["id"], 1.5)
    assert p["monthly_cap_usd"] == 1.5 and p["per_task_cap_usd"] == 1.5
    p = world.p.set_pledge_cap(vol, pledge["id"], 40)
    assert p["monthly_cap_usd"] == 40 and p["per_task_cap_usd"] == 1.5


def test_web_page_pauses_resumes_and_sets_the_cap(world):
    _, task, vol, _, agent, _, pledge = _setup(world)
    http = _browser(world)
    _login(http, "vol@example.org")
    page = http.get("/approve/agentes")
    assert page.status_code == 200 and "<script" not in page.text
    assert "aria-current=page>Mis agentes" in page.text and "copiloto" in page.text
    assert "1 tarea en curso" in page.text and "Supervisado" in page.text

    r = http.post("/approve/agentes", data={"csrf": _csrf(page.text), "action": "pause", "agent_id": agent.id})
    assert "copiloto está en pausa" in r.text and "Reanudar" in r.text
    r = http.post("/approve/agentes", data={"csrf": _csrf(r.text), "action": "resume", "agent_id": agent.id})
    assert "vuelve a tomar tareas" in r.text
    r = http.post("/approve/agentes", data={"csrf": _csrf(r.text), "action": "cap", "pledge_id": pledge["id"],
                                            "monthly_cap_usd": "35,50"})
    assert "USD 35,50 por mes" in r.text
    assert world.p.pledge_view(pledge["id"])["monthly_cap_usd"] == 35.5
    r = http.post("/approve/agentes", data={"csrf": _csrf(r.text), "action": "cap", "pledge_id": pledge["id"],
                                            "monthly_cap_usd": "mucho"})
    assert r.status_code == 400 and "como un número" in r.text
    r = http.post("/approve/agentes", data={"csrf": "x", "action": "pause", "agent_id": agent.id})
    assert r.status_code == 403
    assert world.p.volunteer_agents(vol)[0]["state"] == "active"

    world.p.set_agent_status(world.admin_actor, agent.id, "suspended", "denuncia")
    page = http.get("/approve/agentes").text
    assert "Suspendido por Minga" in page and "Pausar" not in page
    r = http.post("/approve/agentes", data={"csrf": _csrf(page), "action": "resume", "agent_id": agent.id})
    assert r.status_code == 409 and "Solo un admin puede reactivarlo" in r.text


def test_profile_lists_agents_and_needs_login(world):
    _setup(world)
    http = _browser(world)
    assert "Contraseña" in http.get("/approve/agentes").text
    _login(http, "vol@example.org")
    text = http.get("/approve/perfil").text
    assert "Tus agentes" in text and "copiloto" in text and "Tope USD 20,00/mes" in text


def test_api_endpoints(world):
    _, _, vol, vtoken, agent, _, pledge = _setup(world)
    api = TestClient(create_app(world.p))
    h = {"Authorization": f"Bearer {vtoken}"}
    assert api.post(f"/agents/{agent.id}/pause", headers=h, json={"paused": True}).json()["paused_at"]
    agents = api.get("/volunteer/agents", headers=h).json()
    assert agents[0]["state"] == "paused" and agents[0]["pledge"]["monthly_cap_usd"] == 20
    assert api.post(f"/pledges/{pledge['id']}/cap", headers=h, json={"monthly_cap_usd": 10}).json()[
        "monthly_cap_usd"] == 10
