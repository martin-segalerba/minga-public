"""Project templates (issue #18): an NGO starts a common project from a
guided brief and a base plan, without waiting for a planner agent."""
import pytest
from fastapi.testclient import TestClient

from minga import templates
from minga.api import create_app
from minga.errors import Invalid
from tests.test_ngo_web import _browser, _member, _post


def test_every_template_has_a_valid_plan_and_known_format(world):
    from minga import formats
    for t in templates.list_templates():
        assert world.p._validate_plan({"tasks": t["plan"]})["tasks"]
        formats.check_format(t["deliverable_format"])
        assert t["questions"] and all(q["label"] for q in t["questions"])
    assert {"donor_report", "translation", "guide", "landing", "dataset"} <= set(templates.TEMPLATES)


def test_create_from_template_opens_with_the_base_plan(world):
    _, member = world.org()
    view = world.p.create_project_from_template(
        member, "translation", title="Traducir el informe",
        answers={"languages": "español a inglés", "text": "Hola mundo."})
    assert view["status"] == "in_progress" and view["template"] == "translation"
    assert view["deliverable_type"] == "translation" and view["deliverable_format"] == "docx"
    kinds = [t["kind"] for t in view["tasks"]]
    assert kinds.count("execute") == 2 and "integrate" in kinds and "plan" not in kinds
    assert "español a inglés" in view["brief"] and "(sin respuesta)" in view["brief"]


def test_create_from_template_without_opening_and_errors(world):
    _, member = world.org()
    view = world.p.create_project_from_template(member, "dataset", title="Comedores", open_now=False,
                                                answers={"what": "Comedores de La Matanza"},
                                                deliverable_format="json")
    assert view["status"] == "draft" and view["deliverable_format"] == "json"
    with pytest.raises(Invalid):
        world.p.create_project_from_template(member, "nope", title="x", answers={"a": "b"})
    with pytest.raises(Invalid):
        world.p.create_project_from_template(member, "guide", title="Guía", answers={})


def test_api_lists_templates_and_creates_from_one(world):
    http = TestClient(create_app(world.p))
    listed = http.get("/templates").json()
    assert any(t["id"] == "donor_report" and t["questions"] for t in listed)
    r = http.post("/organizations/register", json={"name": "ONG", "country": "AR", "contact_name": "x"})
    org_id, token = r.json()["organization"]["id"], r.json()["token"]
    world.p.verify_organization(world.admin_actor, org_id, "verified")
    r = http.post("/projects/from-template", headers={"Authorization": f"Bearer {token}"},
                  json={"template": "donor_report", "title": "Informe 2026", "answers": {"period": "2026"}})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "in_progress" and r.json()["deliverable_format"] == "docx"


def test_ngo_web_template_picker_prefills_and_creates(world):
    member = _member(world)
    http = _browser(world, member)
    assert "/ngo/new?template=landing" in http.get("/ngo/new").text
    page = http.get("/ngo/new?template=landing").text
    assert "Página web de campaña" in page and "¿Con qué tono?" in page and 'name="deliverable_type"' not in page
    scaffold = templates.brief_scaffold("landing")
    r = _post(http, "/ngo/new?template=landing", template="landing", title="Campaña", brief=scaffold,
              deliverable_format="html", target="filesystem", sensitivity="public", budget_cap_usd="10",
              open_now="1")
    assert r.status_code == 400 and "Completá al menos una" in r.text
    r = _post(http, "/ngo/new?template=landing", template="landing", title="Campaña de invierno",
              brief=scaffold.replace("¿Con qué tono?\n", "¿Con qué tono?\nUrgente pero esperanzador"),
              deliverable_format="html", target="filesystem", sensitivity="public", budget_cap_usd="10",
              open_now="1")
    assert r.status_code == 200, r.text
    proj = world.p.list_projects(member)[0]
    view = world.p.project_view(proj["id"])
    assert view["status"] == "in_progress" and view["deliverable_type"] == "campaign"
    assert [t["title"] for t in view["tasks"] if t["kind"] == "execute"] == [
        "Textos de la página", "Variantes del título y del botón"]
