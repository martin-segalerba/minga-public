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
