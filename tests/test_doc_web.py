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
    assert "Documento" in page and f"/docs/{doc['id']}" in page and "Qué pasó" in page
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


def test_ngo_decides_from_the_document_and_applies_its_own_suggestion(world):
    """#134: accept a section without leaving the document, apply the NGO's own
    suggestion with one click, and one mark with the three approvals."""
    import re as _re
    from fastapi.testclient import TestClient as _TC
    from minga.api import create_app as _app
    from minga.demo_data import WORKSPACE_MARKER, seed
    p = world.p
    res = seed(p)
    p.db.conn.execute("UPDATE principals SET email=COALESCE(email, id || '@example.org'), notify_email='on', "
                      "notify_unsub=COALESCE(notify_unsub, 'uns_' || id)")
    x = next(v for v in res["logins"] if "Las Acacias" in v["name"])
    http = _TC(_app(p, cookie_secure=False))
    http.post("/ngo/login", data={"login": x["login"], "password": x["password"], "code": ""})
    pid = p._one("SELECT id FROM projects WHERE title=?", (WORKSPACE_MARKER,))["id"]
    doc = p._one("SELECT id FROM documents WHERE project_id=?", (pid,))["id"]
    prop = p._one("SELECT * FROM doc_proposals WHERE project_id=? AND status='reviewed'", (pid,))
    page = http.get(f"/ngo/projects/{pid}/docs/{doc}").text
    assert 'class="decidir pila"' in page and "Propuesta de agente de Tomás Ríos" in page
    assert "Otro agente ✓ · ONG: te toca" in page and "Otro agente ✓ · ONG ✓" in page

    # The NGO's own suggestion goes in with one click, and the volunteer hears about it.
    ppath = f"/ngo/projects/{pid}/proposals/{prop['id']}"
    ppage = http.get(ppath).text
    assert "Aplicarla ahora" in ppage
    sug = p._one("SELECT * FROM doc_comments WHERE proposal_id=? AND suggestion IS NOT NULL", (prop["id"],))
    csrf = _re.search(r'name="csrf" value="([^"]+)"', ppage).group(1)
    done = http.post(ppath, data={"csrf": csrf, "action": "apply_suggestion", "comment_id": sug["id"]}).text
    assert "Listo: aplicaste tu sugerencia" in done
    assert sug["suggestion"] in p._one("SELECT body FROM doc_proposals WHERE id=?", (prop["id"],))["body"]
    tomas = p._one("SELECT a.operator_id FROM agents a WHERE a.id=?", (prop["agent_id"],))["operator_id"]
    assert p._one("SELECT 1 FROM notifications WHERE event='suggestion_applied' AND principal_id=?", (tomas,))

    # Accept from the document: back on the document, with the new text in the section.
    r = http.post(ppath, data={"csrf": csrf, "action": "decide", "decision": "accept", "back": "doc"})
    assert r.status_code == 200 and "Historial (3 versiones)" in r.text and 'class="decidir pila"' not in r.text
    assert p._one("SELECT status FROM doc_proposals WHERE id=?", (prop["id"],))["status"] == "accepted"
    assert "1.270" in r.text  # the suggested figure is now in the document


def test_phone_first_where_people_decide(world):
    """#136: the bar fits one line, the decision stays at hand and a line number opens its comment."""
    from fastapi.testclient import TestClient as _TC
    from minga.api import create_app as _app
    from minga.demo_data import WORKSPACE_MARKER, seed
    from minga import ui
    p = world.p
    res = seed(p)
    assert "@media (max-width:700px){.top .in{flex-wrap:nowrap" in ui.CSS and ".barra-decision{display:flex" in ui.CSS
    x = next(v for v in res["logins"] if "Las Acacias" in v["name"])
    http = _TC(_app(p, cookie_secure=False))
    http.post("/ngo/login", data={"login": x["login"], "password": x["password"], "code": ""})
    home = http.get("/ngo").text
    assert "aria-current=page>Te toca (2)</a>" in home and ">Segundo factor<" not in home
    pid = p._one("SELECT id FROM projects WHERE title=?", (WORKSPACE_MARKER,))["id"]
    prop = p._one("SELECT id FROM doc_proposals WHERE project_id=? AND status='reviewed'", (pid,))["id"]
    page = http.get(f"/ngo/projects/{pid}/proposals/{prop}").text
    assert '<div class="barra-decision"><button form="aceptar" type="submit">Aceptar</button>' in page
    assert '<form id="aceptar"' in page and 'href="?linea=1#comentar"' in page
    picked = http.get(f"/ngo/projects/{pid}/proposals/{prop}?linea=3").text
    assert '<details class="pila" id="comentar" open>' in picked and '<option value="3" selected>' in picked

    lucia = next(v for v in res["logins"] if v["name"] == "Lucía Medina")
    v = _TC(_app(p, cookie_secure=False))
    v.post("/approve/login", data={"login": lucia["login"], "password": lucia["password"], "code": ""})
    draft = p._one("SELECT r.id FROM approval_requests r JOIN principals u ON u.id=r.volunteer_id "
                   "WHERE u.name='Lucía Medina' AND r.status='pending'")["id"]
    text = v.get(f"/approve/{draft}").text
    assert '<button form="aprobar" type="submit">Aprobar y enviar</button>' in text
    assert ">Mis agentes</a>" not in text.split("</header>")[0]
