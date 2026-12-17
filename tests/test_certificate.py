"""Constancia (#84): a PDF of accepted work with a code anyone can verify."""
import io
from dataclasses import replace

import pypdf
import pytest
from fastapi.testclient import TestClient

from minga import pdf, security
from minga.api import create_app
from minga.errors import Conflict, NotFound
from tests.test_volunteer_profile import _review
from tests.test_web_approval import _browser, _csrf, _login, _setup


def _accepted(world):
    proj, task, vol, _, agent, _, _ = _setup(world)
    http = _browser(world)
    _login(http, "vol@example.org")
    world.p.save_draft(agent, task["id"], "Borrador v1")
    req = world.p.request_approval(agent, task["id"])
    detail = http.get(req["approve_path"]).text
    http.post(req["approve_path"], data={"csrf": _csrf(detail), "decision": "approve", "content": "Borrador v1"})
    _review(world)
    web = world.p.web_authenticate(http.cookies.get("minga_web"), "volunteer")[0]
    return proj, task, web, http


def _text(data: bytes) -> str:
    return "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(data), strict=True).pages)


def test_pdf_writer_makes_a_valid_paginated_file():
    data = pdf.build([("h1", "Título con ñ y (paréntesis)"), ("rule", "")] + [("p", f"Línea {i}") for i in range(90)]
                     + [("p", "x" * 400)], title="Prueba", footer="pie")
    reader = pypdf.PdfReader(io.BytesIO(data), strict=True)
    assert len(reader.pages) >= 2 and data == pdf.build(
        [("h1", "Título con ñ y (paréntesis)"), ("rule", "")] + [("p", f"Línea {i}") for i in range(90)]
        + [("p", "x" * 400)], title="Prueba", footer="pie")
    assert "Título con ñ y (paréntesis)" in reader.pages[0].extract_text()


def test_codes_are_typed_loosely():
    code = security.certificate_code()
    assert security.normalize_certificate_code(code.lower().replace("-", " ")) == code
    assert security.normalize_certificate_code(code[4:]) == code
    assert security.normalize_certificate_code("MNG-00000-OOOOO") == ""


def test_volunteer_issues_downloads_and_voids_a_certificate(world):
    proj, task, web, http = _accepted(world)
    page = http.get("/approve/perfil").text
    assert 'href="/approve/constancia"' in page
    page = http.get("/approve/constancia").text
    r = http.post("/approve/constancia", data={"csrf": _csrf(page), "action": "issue"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith(".pdf")
    pdf_resp = http.get(r.headers["location"])
    assert pdf_resp.headers["content-type"] == "application/pdf"
    code = world.p.my_certificates(web)[0]["code"]
    text = _text(pdf_resp.content)
    assert "Constancia de voluntariado" in text and "Voluntaria" in text and task["title"] in text
    assert code in text and "1 tarea aceptada" in text

    public = TestClient(create_app(world.p, cookie_secure=False))  # no session
    v = public.get(f"/constancia/{code}")
    assert v.status_code == 200 and "Esta constancia es válida" in v.text and task["title"] in v.text
    assert "vol@example.org" not in v.text and "<script" not in v.text
    assert public.get(f"/constancia?codigo={code.lower()}", follow_redirects=False).headers["location"] \
        == f"/constancia/{code}"
    assert public.get("/constancia?codigo=MNG-AAAAA-AAAAA").status_code == 404
    assert public.get(f"/certificates/{code}").json()["valid"] is True
    assert "application/pdf" not in public.get(f"/approve/constancia/{code}.pdf").headers["content-type"]

    page = http.get("/approve/constancia").text
    r = http.post("/approve/constancia", data={"csrf": _csrf(page), "action": "revoke", "code": code})
    assert "Anulaste la constancia" in r.text and "Anulada" in r.text
    assert "fue anulada" in public.get(f"/constancia/{code}").text
    assert public.get(f"/certificates/{code}").json()["valid"] is False


def test_reserved_projects_hide_titles_and_nothing_to_certify(world):
    proj, task, web, http = _accepted(world)
    world.p.db.conn.execute("UPDATE projects SET sensitivity='personal_data' WHERE id=?", (proj["id"],))
    cert = world.p.issue_certificate(web)
    t = cert["data"]["tasks"][0]
    assert t["reserved"] and t["title"] is None and t["project"] is None and t["organization"] == "ONG Test"
    page = TestClient(create_app(world.p, cookie_secure=False)).get(f"/constancia/{cert['code']}").text
    assert "Tarea de un proyecto reservado" in page and task["title"] not in page and proj["title"] not in page
    # Someone else can't void it or download it.
    _, token = world.p.register_volunteer("Otra", None)
    other = world.p.authenticate(token)
    with pytest.raises(NotFound):
        world.p.revoke_certificate(replace(other, channel="web"), cert["code"])
    with pytest.raises(Conflict):
        world.p.issue_certificate(replace(other, channel="web"))
    with pytest.raises(NotFound):
        world.p.certificate("nada")
