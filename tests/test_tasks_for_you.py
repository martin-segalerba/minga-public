"""«Tareas para vos» and the first steps of a new volunteer (#128)."""
from minga.demo_data import seed
from minga.errors import Conflict
from minga.platform import Actor
from tests.test_paste import _volunteer
from tests.test_web_approval import _csrf


def test_new_volunteer_goes_agent_causes_first_task(world):
    proj, vol, web, http = _volunteer(world)
    home = http.get("/approve").text
    assert "Primeros pasos" in home and 'href="/approve/conectar">Empezar' in home
    assert '<a href="/approve/tareas"' in home  # «Tareas» in the bar
    page = http.get("/approve/conectar").text
    r = http.post("/approve/conectar", data={"csrf": _csrf(page), "name": "Instinct", "skill_writing": "1",
                                             "accept": "1"})
    assert "Causas que seguís" in r.text
    home = http.get("/approve").text
    assert 'href="/approve/causas">Empezar' in home
    r = http.post("/approve/causas", data={"csrf": _csrf(r.text)})
    assert r.url.path == "/approve/tareas" and "Tareas para vos" in r.text
    assert "Escribir la guía" in r.text and "La toma Instinct" in r.text
    task_id = proj["tasks"][0]["id"]
    r = http.post("/approve/tareas", data={"csrf": _csrf(r.text), "task_id": task_id})
    assert r.url.path.endswith(f"/tareas/{task_id}")
    assert "Primeros pasos" not in http.get("/approve").text
    # the task is taken: it no longer shows as open
    assert "Escribir la guía" not in http.get("/approve/tareas").text


def test_list_says_which_agent_can_take_each_task(world):
    p = world.p
    seed(p)
    lucia = p._one("SELECT id FROM principals WHERE name='Lucía Medina'")["id"]
    me = Actor(kind="volunteer", id=lucia, channel="web")
    board = p.tasks_for_volunteer(me)
    assert board["agents"] >= 1 and board["tasks"]
    can_now = [t for t in board["tasks"] if t["can"]]
    later = [t for t in board["tasks"] if not t["can"]]
    assert all(t["busy"] for t in later)
    assert board["tasks"] == can_now + later  # what can be taken now goes first
    if later:
        try:
            p.take_task(me, later[0]["id"])
            raise AssertionError("a busy agent took a task")
        except Conflict:
            pass


def test_two_paste_agents_ask_which_one(world):
    proj, vol, web, http = _volunteer(world)
    page = http.get("/approve/conectar").text
    for name in ("Instinct", "Hark"):
        http.post("/approve/conectar", data={"csrf": _csrf(page), "name": name, "skill_writing": "1",
                                             "accept": "1"})
    text = http.get("/approve/tareas").text
    assert '<select name="agent_id">' in text
    task_id = proj["tasks"][0]["id"]
    try:
        world.p.take_task(web, task_id)
        raise AssertionError("took without choosing")
    except Conflict as exc:
        assert "pick" in exc.message
    hark = world.p._one("SELECT id FROM agents WHERE name='Hark'")["id"]
    assert world.p.take_task(web, task_id, hark) == {"agent_id": hark, "task_id": task_id}
