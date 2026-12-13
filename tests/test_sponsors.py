"""Corporate sponsors and exportable impact (issue #12)."""
import json

import pytest
from fastapi.testclient import TestClient

from minga import impact_export
from minga.api import create_app
from minga.errors import Conflict, Forbidden, NotFound


def _do_task(world, proj_id, donor_pair, cost=0.5):
    """An agent of this donor does one open execute task; another agent approves it."""
    agent, _ = world.agent(["writing"], donor=donor_pair)
    reviewer, _ = world.agent(["review"])
    t = [x for x in world.p.available_tasks(agent) if x["kind"] == "execute" and x["project_id"] == proj_id][0]
    world.p.claim(agent, t["id"])
    world.p.report_usage(agent, t["id"], cost_usd=cost)
    world.p.submit(agent, t["id"], "Listo")
    r = [x for x in world.p.available_tasks(reviewer) if x["kind"] == "review"][0]
    world.p.claim(reviewer, r["id"])
    world.p.submit(reviewer, r["id"], json.dumps({"verdict": "approve", "comments": "ok"}))


def _tasks(n):
    return [{"key": f"t{i}", "title": f"Tarea {i}", "instructions": "Hacelo", "skills": ["writing"]}
            for i in range(n)]


def test_company_program_counts_only_while_members_belong(world, clock):
    _, member = world.org()
    proj = world.manual_project(member, title="Guía de reciclaje", tasks=_tasks(4))
    ana = world.donor("Ana")
    beto = world.donor("Beto")
    outsider = world.donor("Otra")

    _do_task(world, proj["id"], beto, cost=1.0)  # before Beto joins: not the company's
    sp = world.p.create_sponsor(ana[0], "Acme SA")
    assert sp["members"] == 1 and sp["invite_code"].startswith("spn_")
    clock.advance(minutes=1)
    world.p.join_sponsor(beto[0], sp["invite_code"])
    assert world.p.my_sponsor(beto[0])["role"] == "member"
    with pytest.raises(Conflict):
        world.p.create_sponsor(beto[0], "Otra empresa")

    clock.advance(minutes=1)
    _do_task(world, proj["id"], ana, cost=0.5)
    _do_task(world, proj["id"], beto, cost=0.25)
    _do_task(world, proj["id"], outsider, cost=1.5)

    report = world.p.sponsor_impact(ana[0], sp["id"])
    assert report["cost_usd"] == 0.75 and report["tasks_accepted"] == 2 and report["members"] == 2
    assert report["projects"][0]["title"] == "Guía de reciclaje" and report["organizations"] == 1
    members = world.p.sponsor_members(ana[0], sp["id"])
    assert [m["name"] for m in members] == ["Ana", "Beto"] and "cost_usd" not in members[0]
    with pytest.raises(Forbidden):
        world.p.sponsor_impact(beto[0], sp["id"])  # members do not see the company report
    with pytest.raises(Forbidden):
        world.p.sponsor_impact(outsider[0], sp["id"])

    clock.advance(minutes=1)
    world.p.leave_sponsor(beto[0])
    assert world.p.sponsor_impact(ana[0], sp["id"])["cost_usd"] == 0.75  # history stays
    assert world.p.sponsor_impact(world.admin_actor, sp["id"])["members"] == 1
    assert world.p.sponsor_impact(ana[0], sp["id"], since="2026-12-02")["cost_usd"] == 0


def test_private_project_titles_stay_with_the_ngo(world):
    _, member = world.org()
    proj = world.manual_project(member, title="Asistencia a víctimas", sensitivity="internal")
    ana = world.donor("Ana")
    sp = world.p.create_sponsor(ana[0], "Acme SA")
    _do_task(world, proj["id"], ana)
    assert world.p.sponsor_impact(ana[0], sp["id"])["projects"][0]["title"] == "Proyecto privado"


def test_invites_roles_and_leaving(world):
    ana, beto = world.donor("Ana")[0], world.donor("Beto")[0]
    sp = world.p.create_sponsor(ana, "Acme SA")
    new = world.p.rotate_sponsor_invite(ana, sp["id"])["invite_code"]
    with pytest.raises(NotFound):
        world.p.join_sponsor(beto, sp["invite_code"])  # the old code stopped working
    world.p.join_sponsor(beto, new)
    with pytest.raises(Conflict):
        world.p.leave_sponsor(ana)  # the only manager, with people still in
    with pytest.raises(Conflict):
        world.p.set_sponsor_role(ana, sp["id"], ana.id, "member")
    world.p.set_sponsor_role(ana, sp["id"], beto.id, "manager")
    world.p.leave_sponsor(ana)
    world.p.leave_sponsor(beto)
    assert world.p.list_sponsors(world.admin_actor)[0]["status"] == "closed"
    _, member = world.org()
    with pytest.raises(Forbidden):
        world.p.create_sponsor(member, "ONG")
    assert world.p.verify_audit_chain()


def test_exports_are_valid_and_safe():
    report = {"sponsor": {"id": "s", "name": "Acme (Argentina) SA"}, "members": 3, "cost_usd": 12.5,
              "tasks_accepted": 4, "organizations": 1, "published": 1, "since": None, "until": None,
              "projects": [{"title": "=HYPERLINK(\"http://x\")", "organization": "ONG Ñandú", "status": "published",
                            "tasks_accepted": 4}]}
    csv_text = impact_export.to_csv(report).decode("utf-8-sig")
    assert "'=HYPERLINK" in csv_text and "ONG Ñandú" in csv_text and "Publicado" in csv_text
    pdf = impact_export.to_pdf(report, generated_at="2026-12-13T12:00:00")
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    assert b"Acme \\(Argentina\\) SA" in pdf and "Ñandú".encode("cp1252") in pdf
    xref = int(pdf.rsplit(b"startxref\n", 1)[1].split(b"\n")[0])
    assert pdf[xref:xref + 4] == b"xref"
    long = dict(report, projects=report["projects"] * 80)
    assert impact_export.to_pdf(long).count(b"/Type /Page ") > 1


def test_api_sponsor_flow_and_exports(world):
    http = TestClient(create_app(world.p))
    ana = http.post("/donors/register", json={"name": "Ana"}).json()["token"]
    beto = http.post("/donors/register", json={"name": "Beto"}).json()["token"]
    ha, hb = {"Authorization": f"Bearer {ana}"}, {"Authorization": f"Bearer {beto}"}
    sp = http.post("/sponsors", headers=ha, json={"name": "Acme SA"}).json()
    assert http.post("/sponsors/join", headers=hb, json={"invite_code": sp["invite_code"]}).json()["role"] == "member"
    assert http.get("/sponsors/mine", headers=hb).json()["name"] == "Acme SA"
    assert http.get(f"/sponsors/{sp['id']}/impact", headers=hb).status_code == 403
    r = http.get(f"/sponsors/{sp['id']}/impact?format=csv&since=2026-01-01&until=2026-12-31", headers=ha)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "del 2026-01-01 al 2026-12-31" in r.content.decode("utf-8-sig")
    pdf = http.get(f"/sponsors/{sp['id']}/impact?format=pdf", headers=ha)
    assert pdf.content.startswith(b"%PDF") and "attachment" in pdf.headers["content-disposition"]
    assert http.get("/impact?format=pdf", headers=hb).content.startswith(b"%PDF")
    assert http.get(f"/sponsors/{sp['id']}/impact?since=ayer", headers=ha).status_code == 422
