"""NGO web pages (issue #5): an NGO member runs a whole project from the
browser, without the API."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.errors import Conflict
from minga import security
from tests.test_notifications import _opt_in
from tests.test_web_approval import PASSWORD, _setup

MD = "# Guía\n\nTexto de la entrega con **negrita**.\n\n- uno\n- dos\n"


def _csrf(page: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


def _member(world, verified=True):
    _, member = world.org(verified=verified)
    world.p.enroll_web_approval(member, PASSWORD)
    return member


def _browser(world, member, code=""):
    http = TestClient(create_app(world.p, cookie_secure=False))
    r = http.post("/ngo/login", data={"login": member.id, "password": PASSWORD, "code": code},
                  follow_redirects=False)
    assert r.status_code == 303, r.text
    return http


def _post(http, path, **data):
    page = http.get(path).text
    return http.post(path, data={"csrf": _csrf(page), **data})


def _work(world, proj_id, content=MD):
    """Agents do every open execute/integrate task and cross-review it."""
    writer, _ = world.agent(["writing", "integration"])
    reviewer, _ = world.agent(["review"])
    for t in world.p.project_view(proj_id)["tasks"]:
        if t["kind"] not in ("execute", "integrate"):
            continue
        world.p.claim(writer, t["id"])
        world.p.submit(writer, t["id"], content)
        r = [x for x in world.p.available_tasks(reviewer) if x["kind"] == "review"][0]
        world.p.claim(reviewer, r["id"])
        world.p.submit(reviewer, r["id"], json.dumps({"verdict": "approve", "comments": "ok"}))


def test_member_runs_a_project_end_to_end_in_the_browser(world):
    member = _member(world)
    http = _browser(world, member)
    assert "Todavía no hay proyectos" in http.get("/ngo").text
    r = _post(http, "/ngo/new", title="Guía de reciclaje", brief="Una guía corta para vecinos sobre reciclaje.",
              deliverable_type="document", deliverable_format="docx", target="filesystem", sensitivity="public",
              open_now="1")
    assert r.status_code == 200 and "Ningún agente tomó el plan todavía" in r.text  # honest (#140)
    proj = world.p.list_projects(member)[0]
    path = f"/ngo/projects/{proj['id']}"
    assert proj["deliverable_format"] == "docx" and proj["status"] == "planning"

    planner, _ = world.agent(["planning"])
    t = [x for x in world.p.available_tasks(planner) if x["kind"] == "plan"][0]
    world.p.claim(planner, t["id"])
    world.p.submit(planner, t["id"], json.dumps({"tasks": [
        {"key": "a", "title": "Escribir <b>la guía</b>", "instructions": "Escribila", "skills": ["writing"]}]}))
    page = http.get(path).text
    assert "Plan propuesto" in page and "&lt;b&gt;la guía&lt;/b&gt;" in page  # agent text is escaped
    r = _post(http, path, action="plan", decision="approve")
    assert "aprobaste el plan" in r.text
    assert world.p.project_view(proj["id"])["status"] == "in_progress"

    _work(world, proj["id"])
    # the agents reviewed each proposal; the NGO accepts them one by one (#110)
    page = http.get(path).text
    assert "propuesta" in _turn(page) and "espera" in _turn(page)
    for x in world.p.project_proposals(member, proj["id"]):
        assert x["status"] == "reviewed"
        ppath = f"{path}/proposals/{x['id']}"
        assert "Tu decisión" in http.get(ppath).text
        r = _post(http, ppath, action="decide", decision="accept")
        assert "Listo: la propuesta entró al documento" in r.text
    assert world.p.project_view(proj["id"])["status"] == "awaiting_approval"
    page = http.get(path).text
    assert "Entrega" in page and "Aprobar la entrega" in page
    f = http.get(f"{path}/file/final")
    assert f.status_code == 200 and f.content[:2] == b"PK"  # docx, as the NGO asked
    assert "attachment" in f.headers["content-disposition"]
    assert http.get(f"{path}/file/html").headers["content-type"].startswith("text/html")
    assert http.get(f"{path}/file/exe").status_code == 404

    r = _post(http, path, action="delivery", decision="approve")
    assert "Ahora podés publicarla" in r.text
    r = _post(http, path, action="publish")
    assert "quedó publicada" in r.text
    assert world.p.project_view(proj["id"])["status"] == "published"
    page = http.get(path).text
    assert "Publicaciones" in page
    # The NGO never sees the server's folders, only a download link (#105)
    for text in (r.text, page):
        assert str(world.p.publish_dir) not in text
    assert f'href="{path}/file/final">Descargar' in page
    # Task titles Minga builds are in Spanish (#103); the agents' own reviews stay out of the list (#132)
    assert "Integrate:" not in page and "Review:" not in page and "Revisión:" not in page
    assert 'id="tareas"' in page and '<details class="capa pila" id="tareas"' in page
    # New projects work on a living document: no final assembly task (#108)
    assert "Entrega final:" not in page and "Propuestas" in page
    assert all(t["kind"] != "integrate" for t in world.p.project_view(proj["id"])["tasks"])


def test_reject_needs_the_confirmation_box(world):
    member = _member(world)
    proj = world.manual_project(member)
    _work(world, proj["id"])
    http = _browser(world, member)
    path = f"/ngo/projects/{proj['id']}"
    r = _post(http, path, action="delivery", decision="reject")
    assert r.status_code == 400
    assert world.p.project_view(proj["id"])["status"] == "awaiting_approval"
    r = _post(http, path, action="delivery", decision="request_changes", comments="Más corto")
    assert "van a corregir" in r.text
    assert world.p.project_view(proj["id"])["status"] == "in_progress"


def test_member_answers_an_agent_question(world):
    member = _member(world)
    proj = world.manual_project(member)
    writer, _ = world.agent(["writing"])
    t = world.p.available_tasks(writer)[0]
    world.p.claim(writer, t["id"])
    q = world.p.post_message(writer, proj["id"], "question", "¿Para qué <script>barrio</script> es?")
    http = _browser(world, member)
    path = f"/ngo/projects/{proj['id']}"
    page = http.get(path).text
    assert "&lt;script&gt;" in page and "<script>" not in page
    r = _post(http, path, action="message", kind="answer", body="Para Villa Crespo", reply_to=q["id"])
    assert "van a ver tu mensaje" in r.text
    msgs = world.p.list_messages(member, proj["id"])
    assert msgs[-1]["kind"] == "answer" and msgs[-1]["reply_to"] == q["id"]


def test_escalated_task_can_be_retried_from_the_page(world):
    member = _member(world)
    proj = world.manual_project(member)
    tid = [t for t in proj["tasks"] if t["kind"] == "execute"][0]["id"]
    world.p.db.conn.execute("UPDATE tasks SET status='escalated' WHERE id=?", (tid,))
    http = _browser(world, member)
    path = f"/ngo/projects/{proj['id']}"
    assert "Reintentar" in http.get(path).text
    other = world.manual_project(member)
    other_tid = other["tasks"][0]["id"]
    r = _post(http, path, action="escalation", task_id=other_tid, decision="retry")
    assert r.status_code == 404  # a task of another project cannot be touched through this page
    r = _post(http, path, action="escalation", task_id=tid, decision="retry", comments="Probá de nuevo")
    assert "vuelve a estar disponible" in r.text
    assert world.p._get("tasks", tid)["status"] == "open"


def test_webhook_secret_is_shown_once_on_creation(world):
    member = _member(world)
    http = _browser(world, member)
    world.p.webhook_resolve = lambda host: ["203.0.113.10"]
    r = _post(http, "/ngo/new", title="Datos", brief="Una base de datos de comedores del barrio.",
              deliverable_type="dataset", deliverable_format="csv", target="webhook",
              webhook_url="https://ong.example.org/minga", sensitivity="public")
    secret = re.search(r"<pre>(whsec_[^<]+)</pre>", r.text)
    assert secret, r.text
    proj = world.p.list_projects(member)[0]
    assert secret.group(1) not in http.get(f"/ngo/projects/{proj['id']}").text


def test_form_errors_keep_what_was_typed(world):
    member = _member(world)
    http = _browser(world, member)
    r = _post(http, "/ngo/new", title="Mi título", brief="corto", deliverable_type="document",
              deliverable_format="markdown", target="filesystem", sensitivity="public")
    assert r.status_code == 400 and 'value="Mi título"' in r.text
    r = _post(http, "/ngo/new", title="Privado", brief="Una lista de familias con sus direcciones.",
              deliverable_type="dataset", deliverable_format="csv", target="webhook",
              webhook_url="https://ong.example.org/x", sensitivity="personal_data")
    assert r.status_code == 422 and "only be exported privately" in r.text
    assert world.p.list_projects(member) == []


def test_unverified_org_sees_why_it_cannot_create(world):
    member = _member(world, verified=False)
    http = _browser(world, member)
    r = http.get("/ngo/new")  # pending (#146): it drafts while we verify it
    assert r.status_code == 200 and "Estamos verificando tu organización" in r.text and 'name="open_now"' not in r.text
    world.p.verify_organization(world.admin_actor, member.org_id, "rejected")
    r = http.get("/ngo/new")
    assert r.status_code == 403 and "no está verificada" in r.text


def test_areas_are_separate_and_other_orgs_are_out(world):
    member = _member(world)
    proj = world.manual_project(member)
    _, _, vol, *_ = _setup(world)
    # a volunteer cannot log into the NGO area, nor a member into /approve
    http = TestClient(create_app(world.p, cookie_secure=False))
    r = http.post("/ngo/login", data={"login": vol.id, "password": PASSWORD})
    assert r.status_code == 403
    r = http.post("/approve/login", data={"login": member.id, "password": PASSWORD})
    assert r.status_code == 403
    # a member session cookie does not open /approve even if sent there
    mhttp = _browser(world, member)
    token = mhttp.cookies.get("minga_ngo")
    with pytest.raises(Exception):
        world.p.web_authenticate(token, "volunteer")
    # a member of another organization cannot see the project
    other = _member(world)
    ohttp = _browser(world, other)
    r = ohttp.get(f"/ngo/projects/{proj['id']}")
    assert r.status_code == 403


def test_csrf_is_required(world):
    member = _member(world)
    proj = world.manual_project(member)
    http = _browser(world, member)
    r = http.post(f"/ngo/projects/{proj['id']}", data={"action": "cancel", "confirm": "1", "csrf": "x"})
    assert r.status_code == 403
    assert world.p.project_view(proj["id"])["status"] == "in_progress"


def test_member_second_factor_and_admin_reset(world, clock):
    member = _member(world)
    with pytest.raises(Conflict):  # set once; changing it needs an admin
        world.p.enroll_web_approval(member, "otra-clave-larga")
    http = _browser(world, member)
    page = _post(http, "/ngo/2fa", action="begin").text
    secret = re.search(r"<pre>([A-Z2-7]+)</pre>", page).group(1)
    code = security.totp_code(secret, int(clock().timestamp()) // 30)
    r = _post(http, "/ngo/2fa", action="confirm", code=code)
    assert "códigos de recuperación" in r.text
    fresh = TestClient(create_app(world.p, cookie_secure=False))
    r = fresh.post("/ngo/login", data={"login": member.id, "password": PASSWORD}, follow_redirects=False)
    assert r.status_code == 403  # password alone is not enough any more
    res = world.p.reset_web_approval(world.admin_actor, member.id)
    assert res["new_token"].startswith("mng_")
    assert world.p.web_approval_enabled(member.id) is False


def test_mail_links_point_to_the_ngo_pages(world):
    member = _member(world)
    world.p.db.conn.execute("UPDATE principals SET email='coord@ong.org' WHERE id=?", (member.id,))
    _opt_in(world, member)
    proj = world.manual_project(member)
    _work(world, proj["id"])
    world.p.deliver_notifications()
    bodies = [m.text for m in world.p.mail.transport.sent if proj["title"] in m.text and "entrega" in m.text]
    assert bodies and f"/ngo/projects/{proj['id']}" in bodies[0]


def _turn(page: str) -> str:
    m = re.search(r'<div class="tetoca">.*?<span class="t">(.*?)</span>', page)
    return m.group(1) if m else ""


def test_project_page_shows_progress_turn_and_who_wrote_what(world):
    """Panel layout (issue #62): the band shows where the project is, the
    maize band appears only when it is the NGO's turn, agent text is dashed."""
    member = _member(world)
    http = _browser(world, member)
    _post(http, "/ngo/new", title="Folleto", brief="Un folleto corto para la feria del barrio.",
          deliverable_type="document", deliverable_format="markdown", target="filesystem", sensitivity="public",
          open_now="1")
    proj = world.p.list_projects(member)[0]
    path = f"/ngo/projects/{proj['id']}"
    page = http.get(path).text
    assert _turn(page) == ""  # an agent is planning: nothing for the NGO to do
    assert re.search(r'<li class="ahora" aria-current="step"><span><span class="n">02</span> Plan', page)
    assert "USD" not in page and "Presupuesto" not in page

    planner, _ = world.agent(["planning"])
    t = [x for x in world.p.available_tasks(planner) if x["kind"] == "plan"][0]
    world.p.claim(planner, t["id"])
    world.p.submit(planner, t["id"], json.dumps({"tasks": [
        {"key": "a", "title": "Escribir", "instructions": "Escribilo", "skills": ["writing"]}]}))
    page = http.get(path).text
    assert _turn(page) == "El plan está listo para que lo revises" and 'href="#plan"' in page
    assert 'class="agente pila"' in page and "Escrito por un agente" in page

    _post(http, path, action="plan", decision="approve")
    _work(world, proj["id"])
    home = http.get("/ngo").text
    assert "Una propuesta para" in home and "Te toca: propuestas" in home
    for x in world.p.project_proposals(member, proj["id"]):
        world.p.proposal_decision(member, x["id"], "accept")
    page = http.get(path).text
    assert _turn(page) == "La entrega está lista para que la revises"
    assert '<pre class="agente">' in page and "s-revisar" in page

    home = http.get("/ngo").text
    assert "La entrega está lista para que la revises" in home and "Te toca: la entrega" in home


def test_escalated_task_puts_it_on_the_ngo(world):
    member = _member(world)
    proj = world.manual_project(member)
    tid = [t for t in proj["tasks"] if t["kind"] == "execute"][0]["id"]
    world.p.db.conn.execute("UPDATE tasks SET status='escalated' WHERE id=?", (tid,))
    page = _browser(world, member).get(f"/ngo/projects/{proj['id']}").text
    assert world.p.project_view(proj["id"])["status"] == "in_progress"
    assert _turn(page) == "Una tarea espera tu decisión"
    assert "espera a la ONG" in page


def test_new_request_shows_two_fields_and_folds_the_rest(world):
    """#130: title and what they need; the rest folded, with the NGO's words and safe defaults."""
    member = _member(world)
    http = _browser(world, member)
    page = http.get("/ngo/new").text
    head, folded = page.split("<summary>Más opciones</summary>")
    assert 'name="title"' in head and 'name="brief"' in head and "Contanos qué necesitan" in head
    assert 'name="deliverable_format"' not in head and 'name="sensitivity"' not in head
    assert '<option value="docx" selected>Un archivo de Word</option>' in folded
    assert '<option value="internal" selected>Es para adentro de la ONG</option>' in folded
    assert 'name="require_human_verified" value="1" checked' in folded and "(Markdown)</option>" in folded
    assert "Formato" not in page and "ID de la carpeta" not in page
    # What a browser sends when the NGO only writes the title and what they need:
    r = http.post("/ngo/new", data={"csrf": _csrf(page), "title": "Memoria anual",
                                    "brief": "La memoria del año para leer en la asamblea.", "more": "1",
                                    "deliverable_type": "document", "cause": "", "deliverable_format": "docx",
                                    "target": "filesystem", "webhook_url": "", "folder_id": "",
                                    "sensitivity": "internal", "require_human_verified": "1", "open_now": "1"})
    assert r.status_code == 200
    proj = world.p.list_projects(member)[0]
    full = world.p._get("projects", proj["id"])
    assert (full["deliverable_format"], full["sensitivity"], full["require_human_verified"], full["status"]) == \
        ("docx", "internal", 1, "planning")
    plan = world.p._one("SELECT instructions FROM tasks WHERE project_id=? AND kind='plan'", (proj["id"],))
    assert "ask the NGO in the project room" in plan["instructions"]


def test_project_page_by_layers_with_names_and_no_inner_reviews(world):
    """#132: what the NGO acts on stays open; activity, tasks and files fold; activity has names."""
    from minga.demo_data import WORKSPACE_MARKER, seed
    res = seed(world.p)
    x = next(v for v in res["logins"] if "Las Acacias" in v["name"])
    http = TestClient(create_app(world.p, cookie_secure=False))
    http.post("/ngo/login", data={"login": x["login"], "password": x["password"], "code": ""})
    pid = world.p._one("SELECT id FROM projects WHERE title=?", (WORKSPACE_MARKER,))["id"]
    page = http.get(f"/ngo/projects/{pid}").text
    order = ['class="tetoca"', 'id="documento"', 'id="propuestas"', 'id="sala"', 'id="actividad"', 'id="tareas"']
    assert [page.index(k) for k in order] == sorted(page.index(k) for k in order)
    assert '<details class="capa pila" id="actividad">' in page and '<details class="capa pila" id="tareas">' in page
    assert "El agente de Tomás Ríos entregó «Números del año»" in page and "Un agente tomó una tarea" not in page
    assert "Revisión: Qué hicimos" not in page
    aside = page[page.index("<aside"):]
    assert aside.index("Lo que pidieron") < aside.index("Cancelar el proyecto") < aside.index('id="archivos"')
    assert "Lo recibís" in aside and "Formato" not in aside
