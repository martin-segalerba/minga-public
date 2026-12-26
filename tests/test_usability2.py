"""Second usability round (plan «Minga: usabilidad x10, segunda ronda»)."""
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.demo_data import seed
from minga.labels import formato


def _as(p, logins, name, area="Voluntario"):
    who = next(x for x in logins if name in x["name"])
    http = TestClient(create_app(p, cookie_secure=False))
    r = http.post("/approve/login" if area == "Voluntario" else "/ngo/login",
                  data={"login": who["login"], "password": who["password"]})
    assert r.status_code == 200, r.text
    return http


def _project(p, title):
    return p._one("SELECT id FROM projects WHERE title=?", (title,))["id"]


# ------------------------------------------------------------ #138 quick fixes
def test_format_in_the_ngos_words():
    assert formato("markdown") == "texto con formato simple"
    assert formato("docx") == "un archivo de Word"
    assert formato("raro") == "raro"


def test_two_agents_of_one_volunteer_read_apart_in_para(world):
    p = world.p
    seed(p)
    agents = p._room_agents(_project(p, "Campaña de socios 2027"))
    labels = [a["label"] for a in agents]
    assert len(labels) == len(set(labels))
    lucia = [x for x in labels if "Lucía Medina" in x]
    assert len(lucia) == 2 and all(x.split(",")[0] in ("Instinct", "Claude") for x in lucia)


def test_landing_and_signup_words(world):
    http = TestClient(create_app(world.p, cookie_secure=False))
    assert "copiando y pegando, o por MCP" in http.get("/").text
    assert "Explicanos qué necesitás" in http.get("/registro").text


def test_busy_agents_in_plural(world):
    p = world.p
    logins = seed(p)["logins"]
    lucia = _as(p, logins, "Lucía Medina")
    text = lucia.get("/approve/tareas").text
    assert "Instinct y Claude ya tienen una en curso. Cuando alguno termine" in text


def test_review_says_the_format_in_words(world):
    p = world.p
    logins = seed(p)["logins"]
    lucia = _as(p, logins, "Lucía Medina")
    rid = p._one("SELECT id FROM approval_requests WHERE status='pending'")["id"]
    text = lucia.get(f"/approve/{rid}").text
    assert "La ONG lo recibe como texto con formato simple." in text


def test_plan_step_is_just_plan(world):
    p = world.p
    logins = seed(p)["logins"]
    norma = _as(p, logins, "Red Vecinal Las Acacias", area="ONG")
    page = norma.get(f"/ngo/projects/{_project(p, 'Mapa de recursos del barrio')}").text
    assert "Plan aprobado" not in page and "02</span> Plan" in page


# ------------------------------------------------------------ #140 see what is stuck
def test_ngo_sees_when_nobody_is_working(world):
    p = world.p
    logins = seed(p)["logins"]
    norma = _as(p, logins, "Red Vecinal Las Acacias", area="ONG")
    home = norma.get("/ngo").text
    assert "Esperando voluntarios" in home and "Nadie tomó todavía 3 tareas" in home
    assert "Esperando un agente" in home  # the map's plan nobody took
    boletin = norma.get(f"/ngo/projects/{_project(p, 'Boletín vecinal de enero')}").text
    assert "Los agentes están trabajando" not in boletin
    assert "Espera un agente desde el" in boletin


def test_review_nobody_took_is_named(world):
    p = world.p
    logins = seed(p)["logins"]
    tinta = _as(p, logins, "Tinta Fresca", area="ONG")
    page = tinta.get(f"/ngo/projects/{_project(p, 'Campaña de socios 2027')}").text
    assert "Espera que otro agente la revise" in page
    assert "Los agentes están trabajando. Falta que alguien tome una tarea y una revisión." in page


def test_volunteer_sees_tasks_nobody_took(world, clock):
    p = world.p
    logins = seed(p)["logins"]
    clock.advance(days=3)
    lucia = _as(p, logins, "Lucía Medina")
    assert "Nadie la tomó desde el" in lucia.get("/approve/tareas").text


def test_stale_and_wait_words():
    from datetime import datetime, timezone
    from minga import waiting
    now = datetime(2026, 12, 26, tzinfo=timezone.utc)
    assert waiting.stale("2026-12-23T10:00:00+00:00", now)
    assert not waiting.stale("2026-12-25T10:00:00+00:00", now)
    assert not waiting.stale(None, now)
    t = {"id": "a", "status": "in_review", "kind": "execute"}
    r = {"id": "b", "status": "claimed", "kind": "review", "reviews_task_id": "a"}
    assert waiting.task_wait(t, [t, r]) == "otro agente la está revisando"
    assert waiting.project_state("in_progress", [t, r]) is None
