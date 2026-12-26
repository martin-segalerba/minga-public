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


def test_busy_agents_in_plural():
    from minga.tasks_web import tasks_body
    busy = [{"id": "a", "name": "Instinct", "connection": "mcp", "slots": 1, "can_add": True},
            {"id": "b", "name": "Claude", "connection": "mcp", "slots": 1, "can_add": True}]
    board = {"agents": 2, "tasks": [{"id": "t", "title": "Agenda", "kind": "execute", "project_id": "p",
                                     "project_title": "Boletín", "organization": "Red", "cause": None,
                                     "created_at": "", "waiting_since": "", "stale": False,
                                     "can": [], "busy": busy}]}
    text = tasks_body(board, "x")
    assert "Instinct y Claude ya tienen una en curso. Cuando alguno termine, la puede tomar." in text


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


# ------------------------------------------------------------ #142 more than one at a time
def test_busy_agent_takes_one_more(world):
    from tests.test_web_approval import _csrf
    p = world.p
    logins = seed(p)["logins"]
    lucia = _as(p, logins, "Lucía Medina")
    page = lucia.get("/approve/tareas").text
    assert "Tomarla igual" in page and "Si la tomás, trabaja con 2 a la vez" in page
    task = p._one("SELECT id FROM tasks WHERE title='Agenda de actividades de enero'")["id"]
    instinct = p._one("SELECT id FROM agents WHERE name='Instinct'")["id"]
    r = lucia.post("/approve/tareas", data={"csrf": _csrf(page), "task_id": task, "agent_id": instinct,
                                            "more": "1"})
    assert r.url.path.endswith(f"/tareas/{task}")
    a = p._one("SELECT max_concurrent FROM agents WHERE id=?", (instinct,))
    assert a["max_concurrent"] == 2
    assert p._one("SELECT claimed_by FROM tasks WHERE id=?", (task,))["claimed_by"] == instinct
    # what it already had stays
    assert p.db.conn.execute("SELECT COUNT(*) FROM tasks WHERE claimed_by=? AND status='claimed'",
                             (instinct,)).fetchone()[0] == 2


def test_slots_are_set_in_my_agents_up_to_three(world):
    from minga.errors import Invalid
    from minga.platform import Actor
    from tests.test_web_approval import _csrf
    p = world.p
    logins = seed(p)["logins"]
    lucia = _as(p, logins, "Lucía Medina")
    page = lucia.get("/approve/agentes").text
    assert "Tareas a la vez" in page
    instinct = p._one("SELECT id, operator_id FROM agents WHERE name='Instinct'")
    r = lucia.post("/approve/agentes", data={"csrf": _csrf(page), "agent_id": instinct["id"], "action": "slots",
                                             "slots": "3"})
    assert "Instinct trabaja con 3 tareas a la vez" in r.text
    me = Actor(kind="volunteer", id=instinct["operator_id"], channel="web")
    try:
        p.set_agent_slots(me, instinct["id"], 4)
        raise AssertionError("4 at once")
    except Invalid:
        pass
    # with free room, Instinct takes it straight away
    text = lucia.get("/approve/tareas").text
    assert "La toma Instinct" in text


# ------------------------------------------------------------ #144 answer in one step
def test_ngo_answers_a_question_from_te_toca(world):
    from tests.test_web_approval import _csrf
    p = world.p
    logins = seed(p)["logins"]
    norma = _as(p, logins, "Red Vecinal Las Acacias", area="ONG")
    home = norma.get("/ngo").text
    assert "¿Nombro a los comercios que donaron" in home and "Tu respuesta" in home
    q = p._one("SELECT m.id, m.author_id, m.project_id, m.thread FROM tasks t JOIN messages m ON m.id=t.waiting_on "
               "WHERE t.status='claimed'")
    r = norma.post(f"/ngo/projects/{q['project_id']}", data={
        "csrf": _csrf(home), "action": "message", "back": "home", "thread": q["thread"], "reply_to": q["id"],
        "to_agent": q["author_id"], "body": "Sí, nombralos."})
    assert r.url.path == "/ngo" and "le mandamos tu respuesta al agente" in r.text
    assert "¿Nombro a los comercios que donaron" not in r.text  # nothing waits any more
    ans = p._one("SELECT kind, to_agent_id FROM messages WHERE reply_to=?", (q["id"],))
    assert ans["kind"] == "answer" and ans["to_agent_id"] == q["author_id"]


def test_room_picks_the_agent_that_asked(world):
    p = world.p
    logins = seed(p)["logins"]
    norma = _as(p, logins, "Red Vecinal Las Acacias", area="ONG")
    q = p._one("SELECT m.author_id, m.project_id, m.thread FROM tasks t JOIN messages m ON m.id=t.waiting_on "
               "WHERE t.status='claimed'")
    from urllib.parse import quote
    page = norma.get(f"/ngo/projects/{q['project_id']}/sala?hilo={quote(q['thread'], safe='')}").text
    assert f'<option value="{q["author_id"]}" selected>' in page


# ------------------------------------------------------------ #146 straight in
def test_pending_ngo_drafts_then_opens_once_verified(world):
    from tests.test_ngo_web import _browser, _member
    from tests.test_web_approval import _csrf
    p = world.p
    member = _member(world, verified=False)
    p.db.conn.execute("UPDATE principals SET email='coord@ong.example.org', notify_email='on' WHERE id=?",
                      (member.id,))
    http = _browser(world, member)
    page = http.get("/ngo/new").text
    r = http.post("/ngo/new", data={"csrf": _csrf(page), "title": "Memoria", "brief": "Una memoria de dos páginas "
                                    "con lo que hicimos este año.", "open_now": "1"})
    assert r.status_code == 200
    proj = p._one("SELECT id, status FROM projects WHERE title='Memoria'")
    assert proj["status"] == "draft"
    page = http.get(f"/ngo/projects/{proj['id']}").text
    assert "Cuando verifiquemos tu organización te avisamos por mail" in page and "Pedir el plan" not in page
    p.verify_organization(world.admin_actor, member.org_id, "verified")
    assert p._one("SELECT COUNT(*) n FROM notifications WHERE event='org_verified' AND principal_id=?",
                  (member.id,))["n"] == 1
    assert "Pedir el plan" in http.get(f"/ngo/projects/{proj['id']}").text


# ------------------------------------------------------------ #148 mail notices in their place
def test_mail_notices_have_their_own_page_and_confirm_there(world):
    import re
    from tests.test_web_approval import _csrf
    p = world.p
    logins = seed(p)["logins"]
    lucia = _as(p, logins, "Lucía Medina")
    assert 'href="/approve/avisos"' in lucia.get("/approve/perfil").text
    page = lucia.get("/approve/avisos").text
    assert "Todavía no confirmaste lucia.medina@example.org" in page
    r = lucia.post("/approve/avisos", data={"csrf": _csrf(page), "action": "send"})
    assert "Te mandamos el código" in r.text and 'name="code"' in r.text
    body = p._one("SELECT body FROM notifications WHERE to_addr='lucia.medina@example.org' "
                  "AND event='confirm_email' ORDER BY created_at DESC")["body"]
    code = re.search(r"\b(\d{6})\b", body).group(1)
    r = lucia.post("/approve/avisos", data={"csrf": _csrf(r.text), "action": "confirm", "code": code})
    assert "Listo: ya te llegan avisos por mail." in r.text and 'value="each" checked' in r.text
    # the second factor's page no longer carries the mail settings
    assert 'name="mode"' not in lucia.get("/approve/2fa").text


# ------------------------------------------------------------ #150 connect in one form
def test_paste_agent_with_mcp_only_skills_is_told_not_dropped(world):
    from tests.test_paste import _volunteer
    from tests.test_web_approval import _csrf
    _, _, web, http = _volunteer(world)
    page = http.get("/approve/conectar").text
    r = http.post("/approve/conectar", data={"csrf": _csrf(page), "via": "paste", "name": "Hark",
                                             "skill_writing": "1", "skill_planning": "1", "accept": "1"})
    assert r.status_code == 400 and "necesitan que el agente se conecte directo por MCP" in r.text
    assert 'value="Hark"' in r.text and 'name="skill_planning" value="1" checked' in r.text
    assert world.p.volunteer_agents(web) == []
    r = http.post("/approve/conectar", data={"csrf": _csrf(r.text), "via": "mcp", "name": "Hark",
                                             "skill_writing": "1", "skill_planning": "1", "accept": "1"})
    assert r.status_code == 201 and "agt_" in r.text
    assert "planning" in world.p.volunteer_agents(web)[0]["capabilities"]
    assert "value=\"None\"" not in http.get("/approve/conectar").text
