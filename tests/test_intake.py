"""A small task from the NGO's own template and raw material (#160)."""
import pathlib
import re

import pytest

from minga import checks, classify, intake

EX = pathlib.Path(__file__).parent.parent / "examples" / "intake"
TEMPLATE = (EX / "city-cleanup-report.csv").read_bytes()
CHAT = (EX / "riverside-group-chat.txt").read_text()
NEED = "The city needs our weekend cleanup report in this template. Fill it with what the volunteers sent."
GOOD = ("date,site,volunteers,bags,top_item,notes\n"
        "2026-12-26,North Beach,6,16,plastic bottles,\n"
        "2026-12-26,Pier,4,9,cigarette butts,\n"
        "2026-12-26,Creek Mouth,3,7,fishing line,\n"
        "2026-12-27,Boat Ramp,5,11,plastic bags,Tire and fridge door left by the sign for city pickup\n")


def test_template_columns_and_numbers_come_from_the_header_and_example_row():
    info = intake.read_template(TEMPLATE)
    assert info["columns"] == ["date", "site", "volunteers", "bags", "top_item", "notes"]
    assert info["numeric"] == ["volunteers", "bags"]
    # with no example row, names that are counts are numbers; semicolons work too
    assert intake.read_template(b"fecha;sitio;bolsas;kg\n")["numeric"] == ["bolsas", "kg"]


@pytest.mark.parametrize("bad,why", [(b"", "template_empty"), (b"a,,b\n", "template_header"),
                                     (b"a,A\n", "template_header"), (b"x" * 300_000, "template_too_big")])
def test_template_errors_are_named(bad, why):
    with pytest.raises(intake.IntakeError, match=why):
        intake.read_template(bad)


def test_contact_details_are_removed_line_by_line():
    clean, removed = intake.redact("call me at +1 555 014 2387\n12/26/26 Ana: mail ana@river.example.com")
    assert "555" not in clean and "ana@" not in clean
    assert clean.startswith("call me at [phone removed]\n12/26/26 Ana")  # the next line's date stays
    assert [r["kind"] for r in removed] == ["phone", "email"]


def test_draft_is_a_publishable_task_with_the_template_checks():
    d = intake.draft("city-cleanup-report.csv", TEMPLATE, CHAT, NEED)
    spec = d["spec"]
    assert spec["title"] == "The city needs our weekend cleanup report in this template"
    assert spec["output"] == "csv" and "[phone removed]" in spec["input"] and "014 2387" not in spec["input"]
    assert "date, site, volunteers, bags, top_item, notes" in spec["instructions"]
    assert spec["checks"] == [
        {"type": "csv", "columns": ["date", "site", "volunteers", "bags", "top_item", "notes"], "min_rows": 1,
         "numeric": ["volunteers", "bags"]},
        {"type": "no_contact_details"}]
    assert "014" not in str(spec["checks"])  # agents read the checks: never the removed values
    assert d["removed"] == {"phone": 1}
    report = checks.run(checks.normalize(spec["checks"]), GOOD)
    assert report["passed"], report
    leak = checks.run(checks.normalize(spec["checks"]), GOOD.replace(",\n2026-12-26,Pier", ",call +1 555 014 2387\n"
                                                                                      "2026-12-26,Pier"))
    assert not leak["passed"] and leak["results"][1]["detail"] == "has 1 phone number(s) or e-mail address(es)"


def test_draft_needs_a_sentence_and_material():
    with pytest.raises(intake.IntakeError, match="need_short"):
        intake.draft("t.csv", TEMPLATE, CHAT, "csv")
    with pytest.raises(intake.IntakeError, match="material_empty"):
        intake.draft("t.csv", TEMPLATE, "  ", NEED)
    with pytest.raises(intake.IntakeError, match="no_checks"):
        intake.keep_checks(intake.draft("t.csv", TEMPLATE, CHAT, NEED)["spec"], [])


def test_phone_numbers_never_span_two_lines():
    found = classify.pii_spans("call me at +1 555 014 2387\n12/26/26, 11:42 AM - Leo")
    assert [f["value"] for f in found] == ["+1 555 014 2387"]


def _multipart(http, path, fields, files):
    page = http.get(path).text
    csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    return http.post(path, data={"csrf": csrf, **fields}, files=files)


def test_ngo_uploads_template_and_chat_then_accepts_the_drafted_checks(world):
    from tests.test_ngo_web import _browser, _member
    member = _member(world)
    http = _browser(world, member)
    assert "/ngo/pedido" in http.get("/ngo").text
    r = _multipart(http, "/ngo/pedido", {"need": NEED, "cause": ""},
                   {"template": ("city-cleanup-report.csv", TEMPLATE, "text/csv"),
                    "material_file": ("chat.txt", CHAT.encode(), "text/plain")})
    assert r.status_code == 200, r.text
    assert "Sacamos 1 dato de contacto" in r.text
    assert "CSV con las columnas date, site, volunteers, bags, top_item, notes" in r.text
    assert "Sin teléfonos ni mails" in r.text and "014 2387" not in r.text
    draft = re.search(r'name="draft" value="([^"]+)"', r.text).group(1)
    csrf = re.search(r'name="csrf" value="([^"]+)"', r.text).group(1)
    import html
    r = http.post("/ngo/pedido/publicar", data={"csrf": csrf, "draft": html.unescape(draft),
                                                 "title": "Weekend cleanup report for the city", "keep": ["0", "1"]})
    assert r.status_code == 200 and "la tarea está publicada" in r.text
    assert "Weekend cleanup report for the city" in r.text
    pid = re.search(r"/ngo/projects/([0-9a-f]+)", str(r.url)).group(1)
    task = [t for t in world.p.project_view(pid)["tasks"] if t["kind"] == "execute"][0]
    assert [c["type"] for c in task["checks"]] == ["csv", "no_contact_details"]

    # an agent does it; what the volunteer decided reaches the NGO with the result
    agent, _ = world.agent(["writing"])
    world.p.claim(agent, task["id"])
    world.p.submit(agent, task["id"], GOOD, notes="North Beach counted once: Leo re-counted Ana's 16 bags.")
    page = http.get(f"/ngo/projects/{pid}").text
    assert "Aceptado" in page and "2/2 chequeos" in page
    assert "North Beach counted once" in page
    assert "<th>volunteers</th>" in page and "<td>Creek Mouth</td>" in page  # a spreadsheet shows as a table (#166)
    assert "Word (.docx)" not in page and "Bajar Planilla CSV" in page


def test_ngo_form_errors_keep_the_page(world):
    from tests.test_ngo_web import _browser, _member
    http = _browser(world, _member(world))
    empty = {"template": ("", b"", "application/octet-stream")}  # what a browser sends with no file chosen
    r = _multipart(http, "/ngo/pedido", {"need": NEED, "material": CHAT}, empty)
    assert r.status_code == 400 and "Subí la planilla" in r.text
    r = _multipart(http, "/ngo/pedido", {"need": "x", "material": CHAT},
                   {"template": ("t.csv", TEMPLATE, "text/csv")})
    assert r.status_code == 400 and "en una frase" in r.text
