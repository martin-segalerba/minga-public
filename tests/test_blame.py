"""Who wrote each paragraph, and what the certificate says was published
(plan x10, bet 5, #111)."""
import pytest

from minga import documents as docs
from minga.certificate_web import certificate_html
from minga.errors import Forbidden
from tests.test_ngo_web import _browser
from tests.test_proposals import _project, _review, _task

RECORD = dict(what_did="Redacté la sección con los datos del año.",
              criteria="Usé solo los números que dio la ONG.", skills=["writing"])


def _rev(number, **sections):
    return {"number": number, "snapshot": [{"key": k, "title": k, "body": b} for k, b in sections.items()]}


def test_each_paragraph_keeps_the_version_that_wrote_it():
    revs = [_rev(1, a="Uno.\n\nDos."), _rev(2, a="Uno.\n\nDos bis.\n\nTres."), _rev(3, a="Cero.\n\nUno.\n\nDos bis.\n\nTres.", b="Otra.")]
    out = docs.blame(revs)
    assert out["a"] == [("Cero.", 3), ("Uno.", 1), ("Dos bis.", 2), ("Tres.", 2)]
    assert out["b"] == [("Otra.", 3)]
    assert docs.blame([_rev(1, a="x"), _rev(2)]) == {}  # a removed section leaves nothing
    assert docs.blocks("Uno.\r\n\r\n\n\n  \n\n- a\n- b  \n") == ["Uno.", "- a\n- b"]


def _done(world):
    """Lucía's agent writes Resultados; the NGO accepts it, then rewrites
    one paragraph; Lucía's agent writes Finanzas; the NGO publishes."""
    member, proj, doc = _project(world)
    vol = world.volunteer("Lucía")
    writer, _ = world.agent(["writing"], volunteer=vol)
    reviewer, _ = world.agent(["review"], volunteer=world.volunteer("Tomás"))
    t = _task(world, proj, "Resultados")
    world.p.claim(writer, t["id"])
    world.p.save_work_record(writer, t["id"], **RECORD)
    world.p.submit(writer, t["id"], "Ayudamos a 300 familias.\n\nAbrimos dos sedes.\n\nSumamos 40 voluntarios.")
    _review(world, reviewer, member=member)
    world.p.edit_section(member, doc["id"], "resultados",
                         "Ayudamos a 300 familias.\n\nAbrimos tres sedes.\n\nSumamos 40 voluntarios.")
    f = _task(world, proj, "Finanzas")
    world.p.claim(writer, f["id"])
    world.p.submit(writer, f["id"], "Ingresos: 120.")
    _review(world, reviewer, member=member)
    record = world.p.work_record(t["id"], writer.id)["record"]
    world.p.delivery_decision(member, proj["id"], "approve", validated_skills={record["id"]: ["writing"]})
    world.p.publish(member, proj["id"])
    return member, proj, doc, vol


def test_the_document_says_who_wrote_each_paragraph(world):
    member, proj, doc, vol = _done(world)
    b = world.p.document_blame(member, doc["id"])
    first, second, third = b["resultados"]
    assert first["by"] == "agente de Lucía" and first["accepted_by"] == "Coord" and first["volunteer_id"] == vol[0].id
    assert second["text"] == "Abrimos tres sedes." and second["by"] == "Coord" and second["accepted_by"] is None
    assert third["version"] == first["version"] < second["version"]
    # an old version has its own blame
    old = world.p.document_blame(member, doc["id"], first["version"])
    assert [x["text"] for x in old["resultados"]][1] == "Abrimos dos sedes."
    _, other = world.org()
    with pytest.raises(Forbidden):
        world.p.document_blame(other, doc["id"])

    page = _browser(world, member).get(f"/ngo/projects/{proj['id']}/docs/{doc['id']}").text
    assert page.count('class="parrafo" tabindex="0"') == 4
    assert "Lo escribió el agente de Lucía. Lo aceptó Coord. Versión" in page
    assert "Lo escribió Coord. Versión" in page and "Ver esa versión" in page
    assert "para ver quién lo escribió" in page


def test_the_certificate_says_what_was_published_and_skills_point_at_the_change(world):
    member, proj, doc, vol = _done(world)
    paras = world.p.volunteer_paragraphs(vol[0].id)
    assert paras == [{"document": "Informe 2026", "project": "Informe 2026", "organization": "ONG Test",
                      "paragraphs": 3, "published": True, "reserved": False}]
    skill = world.p.volunteer_skills(vol[0].id)[0]
    ch = skill["evidence"][0]["change"]
    assert ch["document"] == "Informe 2026" and ch["section"] == "Resultados" and ch["paragraphs"] == 3

    data = world.p._certificate_data(vol[0])
    assert data["documents"] == [{"document": "Informe 2026", "organization": "ONG Test", "paragraphs": 3}]
    assert data["skills"][0]["change"]["section"] == "Resultados"
    html = certificate_html({"valid": True, "created_at": data["issued_at"], "code": "MNG-X", "data": data})
    assert "3 párrafos de Lucía están en «Informe 2026», de ONG Test." in html
    assert "Por ejemplo, la sección «Resultados» de «Informe 2026», versión" in html
    # certificates issued before #111 still render
    old = {**data, "documents": None, "skills": [{"skill": "writing", "orgs": 1, "tasks": 1}]}
    assert "Lo que quedó publicado" not in certificate_html({"valid": True, "created_at": data["issued_at"],
                                                             "code": "MNG-X", "data": old})


def test_reserved_projects_do_not_name_the_document(world):
    member, proj, doc, vol = _done(world)
    world.p.db.conn.execute("UPDATE projects SET sensitivity='internal' WHERE id=?", (proj["id"],))
    data = world.p._certificate_data(vol[0])
    assert data["documents"] == [{"document": None, "organization": "ONG Test", "paragraphs": 3}]
    assert data["skills"][0]["change"] is None
    html = certificate_html({"valid": True, "created_at": data["issued_at"], "code": "MNG-X", "data": data})
    assert "un documento reservado, de ONG Test" in html and "Informe 2026" not in html


def test_the_profile_shows_the_paragraphs_and_the_change_behind_a_skill(world):
    from fastapi.testclient import TestClient
    from minga.api import create_app
    from tests.test_web_approval import PASSWORD, _login
    member, proj, doc, vol = _done(world)
    world.p.enroll_web_approval(vol[0], PASSWORD)
    world.p.db.conn.execute("UPDATE principals SET email='lucia@example.org' WHERE id=?", (vol[0].id,))
    http = TestClient(create_app(world.p, cookie_secure=False))
    _login(http, "lucia@example.org")
    page = http.get("/approve/perfil").text
    assert "3 párrafos tuyos en «Informe 2026», de ONG Test. Ya está publicado." in page
    assert "<b>Cambio:</b> versión" in page and "sección «Resultados» (3 párrafos)" in page
