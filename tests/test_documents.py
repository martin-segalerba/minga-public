"""Living documents with history (plan x10, bet 1, #107)."""
import pytest

from minga import documents
from minga.errors import Conflict, Forbidden, Invalid


def _ws(world, sections=("Resultados del año", "Finanzas")):
    org, member = world.org()
    proj = world.p.create_project(member, title="Informe 2026", brief="Un brief suficientemente largo para validar.",
                                  deliverable_type="document", cause="education", workspace=True,
                                  sections=list(sections))
    doc = world.p.project_documents(member, proj["id"])[0]
    return member, proj, doc


def test_document_mode_creates_a_document_with_version_one(world):
    member, proj, doc = _ws(world)
    assert proj["workspace"] == 1
    v = world.p.document_view(member, doc["id"])
    assert [s["title"] for s in v["sections"]] == ["Resultados del año", "Finanzas"]
    assert [s["key"] for s in v["sections"]] == ["resultados-del-ano", "finanzas"]
    assert v["revision"]["number"] == 1 and v["is_head"]
    assert v["text"].startswith("# Informe 2026\n\n## Resultados del año")


def test_every_edit_is_a_version_with_author_and_message(world, clock):
    member, proj, doc = _ws(world)
    clock.advance(minutes=5)
    world.p.edit_section(member, doc["id"], "finanzas", "Ingresos: 100.\nGastos: 80.", "Primer borrador")
    clock.advance(minutes=5)
    world.p.edit_section(member, doc["id"], "finanzas", "Ingresos: 120.\nGastos: 80.")
    hist = world.p.document_history(member, doc["id"])
    assert [h["number"] for h in hist] == [3, 2, 1]
    assert hist[0]["author_label"] == "Coord" and hist[0]["message"] == "Editó «Finanzas»"
    assert hist[1]["message"] == "Primer borrador"
    assert (hist[0]["added"], hist[0]["removed"]) == (1, 1)
    assert hist[0]["sections_changed"] == ["Finanzas"]
    assert hist[0]["parent_id"] == hist[1]["id"]


def test_compare_two_versions_line_by_line(world):
    member, proj, doc = _ws(world)
    world.p.edit_section(member, doc["id"], "finanzas", "Ingresos: 100.\nGastos: 80.")
    world.p.edit_section(member, doc["id"], "finanzas", "Ingresos: 120.\nGastos: 80.")
    cmp = world.p.document_compare(member, doc["id"], 2, 3)
    fin = next(s for s in cmp["sections"] if s["key"] == "finanzas")
    assert fin["state"] == "changed"
    assert fin["lines"] == [("-", "Ingresos: 100."), ("+", "Ingresos: 120."), (" ", "Gastos: 80.")]
    assert next(s for s in cmp["sections"] if s["key"] == "resultados-del-ano")["state"] == "same"


def test_going_back_writes_a_new_version_and_keeps_history(world):
    member, proj, doc = _ws(world)
    world.p.edit_section(member, doc["id"], "finanzas", "uno")
    world.p.edit_section(member, doc["id"], "finanzas", "dos")
    v = world.p.revert_document(member, doc["id"], 2)
    assert v["revision"]["number"] == 4 and v["revision"]["message"] == "Volvió a la versión 2"
    assert next(s for s in v["sections"] if s["key"] == "finanzas")["body"] == "uno"
    assert world.p.document_view(member, doc["id"], 3)["sections"][1]["body"] == "dos"
    with pytest.raises(Conflict):
        world.p.revert_document(member, doc["id"], 4)


def test_sections_can_be_added_and_sheets_hold_csv(world):
    member, proj, doc = _ws(world, sections=[])
    world.p.add_section(member, doc["id"], "Resultados")
    world.p.add_section(member, doc["id"], "Resultados")
    keys = [s["key"] for s in world.p.document_view(member, doc["id"])["sections"]]
    assert keys == ["resultados", "resultados-2"]
    sheet = world.p.create_document(member, proj["id"], "Presupuesto", kind="csv", body="rubro,monto\nalquiler,10\n")
    assert sheet["text"] == "rubro,monto\nalquiler,10\n"
    with pytest.raises(Invalid):
        world.p.edit_section(member, sheet["id"], "datos", "a,b\n1,2,3\n")
    assert len(world.p.project_documents(member, proj["id"])) == 2


def test_edits_are_checked(world):
    member, proj, doc = _ws(world)
    with pytest.raises(Invalid):
        world.p.edit_section(member, doc["id"], "finanzas", "token sk-ant-api03-" + "a" * 90)
    with pytest.raises(Conflict):
        world.p.edit_section(member, doc["id"], "finanzas", "")
    other_org, other = world.p.register_organization(name="Otra", country="AR", causes=["education"],
                                                     contact_name="X")[0::2]
    world.p.verify_organization(world.admin_actor, other_org["id"], "verified")
    with pytest.raises(Forbidden):
        world.p.document_view(world.p.authenticate(other), doc["id"])


def test_timeline_shows_what_happened_lately(world, clock):
    member, proj, doc = _ws(world)
    clock.advance(hours=30)
    world.p.edit_section(member, doc["id"], "finanzas", "nuevo")
    events = world.p.project_timeline(member, proj["id"])
    assert [e["what"] for e in events] == ["Versión 2 de «Informe 2026»: Editó «Finanzas»"]
    assert any(e["what"].endswith(" creó el pedido") for e in world.p.project_timeline(member, proj["id"], hours=48))


def test_published_documents_live_on_as_a_new_edition(world):
    member, proj, doc = _ws(world)
    world.p.edit_section(member, doc["id"], "finanzas", "Ingresos 2026: 120.")
    world.p.cancel_project(member, proj["id"])
    with pytest.raises(Conflict):
        world.p.edit_section(member, doc["id"], "finanzas", "otro")
    ed = world.p.new_edition(member, proj["id"], "Informe 2027")
    assert ed["edition_of"] == proj["id"] and ed["workspace"] == 1 and ed["status"] == "draft"
    nd = world.p.project_documents(member, ed["id"])[0]
    v = world.p.document_view(member, nd["id"])
    assert v["revision"]["number"] == 1
    assert v["revision"]["message"] == "Edición nueva desde «Informe 2026», versión 2"
    assert v["sections"][1]["body"] == "Ingresos 2026: 120."


def test_templates_in_document_mode_start_with_their_sections(world):
    org, member = world.org()
    q = world.p.list_templates()[0]
    from minga import templates
    full = templates.get_template(q["id"])
    proj = world.p.create_project_from_template(member, q["id"], title="Desde plantilla",
                                                answers={full["questions"][0][0]: "Algo"}, workspace=True)
    doc = world.p.project_documents(member, proj["id"])[0]
    titles = [s["title"] for s in world.p.document_view(member, doc["id"])["sections"]]
    assert titles == [x["title"] for x in full["plan"]]


def test_pure_helpers():
    assert documents.slug("Ñandú: año 2026!") == "nandu-ano-2026"
    assert documents.unique_key("A", {"a", "a-2"}) == "a-3"
    assert documents.line_diff("a\nb", "a\nc") == [(" ", "a"), ("-", "b"), ("+", "c")]
    ch = documents.compare([{"key": "x", "title": "X", "body": "1"}], [{"key": "y", "title": "Y", "body": "2"}])
    assert [(s["key"], s["state"]) for s in ch["sections"]] == [("y", "added"), ("x", "removed")]
