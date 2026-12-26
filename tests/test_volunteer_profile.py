"""Volunteer profile at /approve/perfil: what waits first, work under way and accepted, totals."""
import json
import re

from tests.test_web_approval import _browser, _csrf, _login, _setup


def _review(world, approve=True):
    reviewer, _ = world.agent(["writing", "review"])
    task = next(t for t in world.p.available_tasks(reviewer) if t["kind"] == "review")
    world.p.claim(reviewer, task["id"])
    verdict = {"verdict": "approve" if approve else "request_changes", "comments": "ok"}
    world.p.submit(reviewer, task["id"], json.dumps(verdict))


def test_profile_puts_pending_review_first_then_work_and_totals(world):
    proj, task, vol, _, agent, _, pledge = _setup(world)
    http = _browser(world)
    _login(http, "vol@example.org")
    world.p.save_draft(agent, task["id"], "Borrador v1")
    world.p.request_approval(agent, task["id"])

    page = http.get("/approve/perfil")
    assert page.status_code == 200 and "<script" not in page.text
    text = page.text
    assert "Tu minga, Voluntaria" in text and 'aria-current=page>Mi perfil' in text
    assert "1 borrador de tu agente espera tu revisión" in text
    assert text.index('class="tetoca"') < text.index("tareas entregadas") < text.index("<h3>Para revisar")
    assert "Todavía no hay entregas aceptadas." in text

    # Approve it: the task leaves "Para revisar" and waits for the cross review.
    req = world.p.request_approval(agent, task["id"])
    detail = http.get(req["approve_path"]).text
    http.post(req["approve_path"], data={"csrf": _csrf(detail), "decision": "approve", "content": "Borrador v1"})
    text = http.get("/approve/perfil").text
    assert 'class="tetoca"' not in text and "Te toca (" not in text and "En revisión cruzada" in text

    _review(world)
    prof = world.p.volunteer_profile(world.p.web_authenticate(http.cookies.get("minga_web"), "volunteer")[0])
    assert prof["totals"]["tasks_accepted"] == 1 and prof["totals"]["organizations"] == 1
    assert [d["title"] for d in prof["delivered"]] == [task["title"]]
    assert prof["in_progress"] == [] and prof["to_review"] == []
    text = http.get("/approve/perfil").text
    assert "Aceptada" in text and "ONG ayudada" in text and "1 ONGs" not in text and "en 1 país" in text


def test_profile_shows_account_and_no_money(world):
    _, _, vol, _, _, _, pledge = _setup(world)
    http = _browser(world)
    _login(http, vol.id)
    text = http.get("/approve/perfil").text
    assert "vol@example.org" in text and "Tu cuenta" in text
    assert "USD" not in text and "donación" not in text and "donados" not in text and "Tope" not in text
    assert "Sin activar" in text and 'href="/approve/2fa"' in text
    assert re.search(r"Voluntario desde.*diciembre de 2026", text, re.S)


def test_profile_needs_the_web_login(world):
    *_, vtoken, _, _, _ = _setup(world)
    http = _browser(world)
    assert "Contraseña" in http.get("/approve/perfil").text
    http.cookies.set("minga_web", vtoken)  # an API token is not a web session
    assert "Contraseña" in http.get("/approve/perfil").text


def test_reviews_are_counted_apart_from_delivered_work(world):
    """A cross review is not work an NGO receives (#99)."""
    from minga.platform import Actor
    from minga.web import profile_body
    _, member = world.org()
    world.manual_project(member)
    author, _ = world.agent(["writing"])
    task = world.p.available_tasks(author)[0]
    world.p.claim(author, task["id"])
    world.p.submit(author, task["id"], "Texto")
    _, rtoken = world.p.register_volunteer("Revisora", "rev@example.org")
    rev = world.p.authenticate(rtoken)
    pledge = world.p.create_pledge(rev, provider="anthropic", causes=[])
    _, atoken = world.p.register_agent(rev, pledge_id=pledge["id"], name="revisora", capabilities=["review"],
                                       accept_code_of_conduct=True, supervision="autonomous")
    reviewer = world.p.authenticate(atoken)
    review = next(t for t in world.p.available_tasks(reviewer) if t["kind"] == "review")
    assert review["title"].startswith("Revisión: ")  # created in Spanish (#103)
    world.p.claim(reviewer, review["id"])
    world.p.submit(reviewer, review["id"], json.dumps({"verdict": "approve", "comments": "ok"}))

    web = Actor(kind="volunteer", id=rev.id, channel="web")
    world.p.enroll_web_approval(rev, "una-clave-larga-de-prueba")
    prof = world.p.volunteer_profile(web)
    assert prof["totals"] == {"tasks_accepted": 0, "organizations": 0, "countries": 0, "reviews": 1}
    assert prof["delivered"] == []
    assert prof["agents"][0]["accepted"] == 0 and prof["agents"][0]["reviews"] == 1
    text = profile_body(prof)
    assert "revisión hecha" in text and "revisiones hechas" not in text  # singular (#101)
