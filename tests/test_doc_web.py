"""NGO pages for living documents (plan x10, bet 1, #107)."""
from tests.test_ngo_web import _browser, _csrf, _member, _post


def _ws(world):
    member = _member(world)
    proj = world.p.create_project(member, title="Informe 2026", brief="Un brief suficientemente largo para validar.",
                                  deliverable_type="document", cause="education", workspace=True,
                                  sections=["Resultados", "Finanzas"])
    doc = world.p.project_documents(member, proj["id"])[0]
    return member, proj, doc


def test_member_edits_a_section_and_sees_the_history(world):
    member, proj, doc = _ws(world)
    http = _browser(world, member)
    page = http.get(f"/ngo/projects/{proj['id']}").text
    assert "Documento" in page and f"/docs/{doc['id']}" in page and "Últimas 24 horas" in page
    path = f"/ngo/projects/{proj['id']}/docs/{doc['id']}"
    r = _post(http, path, action="edit_section", key="finanzas", body="Ingresos: 120.\n\n- alquiler\n- sueldos",
              message="Primeros números")
    assert "Listo: guardaste una versión nueva." in r.text
    assert "<li>alquiler</li>" in r.text and "Versión 2" in r.text and "Primeros números" in r.text
    hist = http.get(path + "/history").text
    assert "Versión 2" in hist and "Coord" in hist and "+4 −0 líneas en Finanzas" in hist
    cmp = http.get(path + "/compare?a=1&b=2").text
    assert 'class="l add"' in cmp and "Ingresos: 120." in cmp and "Sin cambios: Resultados." in cmp


def test_member_goes_back_to_an_old_version(world):
    member, proj, doc = _ws(world)
    world.p.edit_section(member, doc["id"], "finanzas", "uno")
    world.p.edit_section(member, doc["id"], "finanzas", "dos")
    http = _browser(world, member)
    path = f"/ngo/projects/{proj['id']}/docs/{doc['id']}"
    old = http.get(path + "?v=2").text
    assert "Estás viendo la versión 2. La actual es la 3." in old and "Volver a esta versión" in old
    r = http.post(path, data={"csrf": _csrf(old), "action": "revert", "number": "2"})
    assert "volvió a la versión 2" in r.text
    assert world.p.document_view(member, doc["id"])["revision"]["number"] == 4


def test_errors_are_in_spanish_and_other_projects_are_out(world):
    member, proj, doc = _ws(world)
    http = _browser(world, member)
    path = f"/ngo/projects/{proj['id']}/docs/{doc['id']}"
    r = _post(http, path, action="edit_section", key="finanzas", body="")
    assert "No hubo cambios" in r.text
    other = world.p.create_project(member, title="Otro", brief="Un brief suficientemente largo para validar.",
                                   deliverable_type="document", workspace=True)
    assert http.get(f"/ngo/projects/{other['id']}/docs/{doc['id']}").status_code == 404


def test_sheet_and_new_edition_from_the_project_page(world):
    member, proj, doc = _ws(world)
    http = _browser(world, member)
    ppath = f"/ngo/projects/{proj['id']}"
    r = _post(http, ppath, action="new_sheet", title="Presupuesto", csv="rubro,monto\nalquiler,10")
    assert "Listo: creaste la planilla." in r.text and "Presupuesto" in r.text
    sheet = [d for d in world.p.project_documents(member, proj["id"]) if d["kind"] == "csv"][0]
    assert "<td>alquiler</td>" in http.get(f"{ppath}/docs/{sheet['id']}").text
    world.p.cancel_project(member, proj["id"])
    page = http.get(ppath).text
    assert "Empezar la edición nueva" in page
    r = http.post(ppath, data={"csrf": _csrf(page), "action": "new_edition", "title": "Informe 2027"},
                  follow_redirects=False)
    assert r.status_code == 303
    new_id = r.headers["location"].rsplit("/", 1)[1]
    assert len(world.p.project_documents(member, new_id)) == 2
