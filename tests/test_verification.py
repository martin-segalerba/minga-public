"""NGO verification against official registries (issue #13). No network:
HTTP registries run on httpx.MockTransport, ARCA on a fake SOAP transport."""
import base64
import shutil
import subprocess
from datetime import datetime, timezone

import httpx
import pytest

from minga.cli import main
from minga.errors import Forbidden, Invalid
from minga.verification import (ArcaClient, ArcaRegistry, NzCharitiesRegistry, UkCharityCommissionRegistry,
                                 cuit_is_valid, import_registry_csv, names_match)

def _cuit_with_check(prefix10: str) -> str:
    total = sum(int(d) * w for d, w in zip(prefix10, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)))
    check = 11 - total % 11
    return prefix10 + str(0 if check == 11 else check)


def test_cuit_checksum():
    assert cuit_is_valid(_cuit_with_check("3071234567"))
    assert cuit_is_valid("20-17254359-7")
    assert not cuit_is_valid("20-17254359-8")
    assert not cuit_is_valid("123")


LOGIN_RESPONSE = """<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"><soapenv:Body>
<loginCmsResponse><loginCmsReturn>&lt;loginTicketResponse&gt;&lt;header&gt;&lt;expirationTime&gt;2030-01-01T00:00:00+00:00&lt;/expirationTime&gt;&lt;/header&gt;&lt;credentials&gt;&lt;token&gt;TOK&lt;/token&gt;&lt;sign&gt;SIG&lt;/sign&gt;&lt;/credentials&gt;&lt;/loginTicketResponse&gt;</loginCmsReturn></loginCmsResponse>
</soapenv:Body></soapenv:Envelope>"""

PERSONA_RESPONSE = """<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>
<ns2:getPersona_v2Response xmlns:ns2="http://a5.soap.ws.server.puc.sr/"><personaReturn>
<datosGenerales><estadoClave>ACTIVO</estadoClave><formaJuridica>ASOCIACION CIVIL</formaJuridica>
<razonSocial>ASOCIACION CIVIL MANOS UNIDAS</razonSocial><tipoPersona>JURIDICA</tipoPersona></datosGenerales>
</personaReturn></ns2:getPersona_v2Response></soap:Body></soap:Envelope>"""


def _arca(cuit_found=True):
    calls = []

    def post(url, body, headers):
        calls.append((url, body))
        if "LoginCms" in url:
            return LOGIN_RESPONSE
        if not cuit_found:
            return ("<soap:Envelope xmlns:soap='http://schemas.xmlsoap.org/soap/envelope/'><soap:Body>"
                    "<soap:Fault><faultstring>No existe persona con ese Id</faultstring></soap:Fault>"
                    "</soap:Body></soap:Envelope>")
        return PERSONA_RESPONSE

    client = ArcaClient("cert.pem", "key.pem", "20-17254359-7", post=post, sign=lambda data: b"signed:" + data,
                        clock=lambda: datetime(2026, 12, 13, tzinfo=timezone.utc))
    return ArcaRegistry(client), calls


def test_arca_lookup_logs_in_once_and_reads_the_persona():
    reg, calls = _arca()
    cuit = _cuit_with_check("3071234567")
    res = reg.lookup(cuit)
    assert res.status == "active" and res.name == "ASOCIACION CIVIL MANOS UNIDAS"
    assert res.detail["forma_juridica"] == "ASOCIACION CIVIL" and res.detail["legal_person"] is True
    reg.lookup(cuit)
    assert sum("LoginCms" in url for url, _ in calls) == 1  # ticket reused
    assert "<token>TOK</token>" in calls[-1][1] and f"<idPersona>{cuit}</idPersona>" in calls[-1][1]
    cms = calls[0][1].split("<wsaa:in0>")[1].split("</wsaa:in0>")[0]
    assert b"<service>ws_sr_constancia_inscripcion</service>" in base64.b64decode(cms)


def test_arca_not_found_invalid_and_not_configured():
    reg, _ = _arca(cuit_found=False)
    assert reg.lookup(_cuit_with_check("3071234567")).status == "not_found"
    good = _cuit_with_check("3071234567")
    bad = good[:-1] + str((int(good[-1]) + 1) % 10)
    assert reg.lookup(bad).status == "invalid_id"
    res = ArcaRegistry(None).lookup(_cuit_with_check("3071234567"))
    assert res.status == "not_configured" and "MINGA_ARCA_CERT" in res.detail["needs"]


def test_nz_open_register():
    def handler(request: httpx.Request):
        assert "CC12345" in str(request.url) and request.url.params["$format"] == "json"
        return httpx.Response(200, json={"value": [{"CharityRegistrationNumber": "CC12345", "Name": "Kiwi Trust",
                                                    "RegistrationStatus": "Registered", "DeregistrationDate": None}]})
    reg = NzCharitiesRegistry(httpx.Client(transport=httpx.MockTransport(handler)))
    res = reg.lookup("cc 12345")
    assert res.status == "active" and res.name == "Kiwi Trust"
    assert reg.lookup("12345").status == "invalid_id"


def test_nz_deregistered_and_empty():
    rows = iter([[{"Name": "Old", "RegistrationStatus": "Deregistered", "DeregistrationDate": "2020-01-01"}], []])
    reg = NzCharitiesRegistry(httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"value": next(rows)}))))
    assert reg.lookup("CC10001").status == "inactive"
    assert reg.lookup("CC10002").status == "not_found"


def test_uk_needs_a_key_and_sends_it():
    assert UkCharityCommissionRegistry(None).lookup("1234567").status == "not_configured"
    seen = {}

    def handler(request):
        seen["key"] = request.headers.get("Ocp-Apim-Subscription-Key")
        if request.url.path.endswith("/9999999/0"):
            return httpx.Response(404)
        return httpx.Response(200, json={"charity_name": "Helping Hands", "reg_status": "R", "date_of_removal": None})
    reg = UkCharityCommissionRegistry("k123", httpx.Client(transport=httpx.MockTransport(handler)))
    res = reg.lookup("1234567")
    assert (res.status, res.name, seen["key"]) == ("active", "Helping Hands", "k123")
    assert reg.lookup("9999999").status == "not_found"


def test_http_errors_become_an_error_result():
    reg = NzCharitiesRegistry(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))))
    assert reg.lookup("CC10001").status == "error"


def test_imported_csv_registry(world):
    db = world.p.db
    rows = [{"EIN": "12-3456789", "NAME": "Helping Hands Inc", "SUBSECTION": "03", "STATUS": "01"},
            {"EIN": "bad", "NAME": "skipped"}]
    assert import_registry_csv(db, "us_irs", rows, imported_at="2026-12-13") == 1
    reg = world.p.registries["us_irs"]
    res = reg.lookup("123456789")
    assert res.status == "active" and res.detail["SUBSECTION"] == "03" and "2026-12-13" in res.source
    assert reg.lookup("98-7654321").status == "not_found"
    with pytest.raises(ValueError, match="not in the file"):
        import_registry_csv(db, "au_acnc", [{"abn": "1"}])
    with pytest.raises(ValueError, match="--id-col"):
        import_registry_csv(db, "ca_cra", [{"BN": "1"}])
    assert world.p.registries["au_acnc"].lookup("51824753556").status == "not_configured"


def test_names_match():
    assert names_match("Asociación Civil Manos Unidas", "ASOCIACION CIVIL MANOS UNIDAS")
    assert names_match("Helping Hands", "Helping Hands Inc")
    assert not names_match("Helping Hands", "Totally Different Org")


def _org(world, country="AR", legal_id=None, name="Manos Unidas"):
    org, _, _ = world.p.register_organization(name=name, country=country, legal_id=legal_id,
                                              website="https://example.org", causes=["education"],
                                              contact_name="Coord")
    return org


def test_platform_check_records_evidence_but_does_not_verify(world):
    reg, _ = _arca()
    world.p.registries["ar_arca"] = reg
    org = _org(world, legal_id=_cuit_with_check("3071234567"))
    res = world.p.check_organization_registry(world.admin_actor, org["id"])
    assert res["status"] == "active" and res["name_matches"] is True and res["registry"] == "ar_arca"
    assert world.p._get("organizations", org["id"])["status"] == "pending"
    checklist = world.p.verification_checklist(world.admin_actor, org["id"])
    states = {i["item"]: i["state"] for i in checklist["items"]}
    assert states["legal_id_format"] == "ok" and states["registry"] == "ok" and states["ar_legal_person"] == "ok"
    assert states["ar_tax_exemption"] == "manual"


def test_platform_check_guards(world):
    org = _org(world, country="ZZ", legal_id="X1")
    with pytest.raises(Invalid, match="no registry"):
        world.p.check_organization_registry(world.admin_actor, org["id"])
    org2 = _org(world, country="AR")
    with pytest.raises(Invalid, match="no legal ID"):
        world.p.check_organization_registry(world.admin_actor, org2["id"])
    _, member = world.org()
    with pytest.raises(Forbidden):
        world.p.check_organization_registry(member, org["id"], "nz_charities", "CC10001")


def test_checklist_flags_a_person_cuit(world):
    org = _org(world, legal_id="20-17254359-7")
    states = {i["item"]: i["state"] for i in world.p.verification_checklist(world.admin_actor, org["id"])["items"]}
    assert states["legal_id_format"] == "ok" and states["ar_legal_person"] == "fail" and states["registry"] == "todo"


def test_api_endpoints(world):
    from fastapi.testclient import TestClient
    from minga.api import create_app
    reg, _ = _arca()
    world.p.registries["ar_arca"] = reg
    org = _org(world, legal_id=_cuit_with_check("3071234567"))
    _, admin_token = world.p._create_principal("admin", "Admin 2", None, None, "test")
    auth = {"Authorization": f"Bearer {admin_token}"}
    http = TestClient(create_app(world.p))
    r = http.post(f"/admin/organizations/{org['id']}/registry-check", headers=auth)
    assert r.status_code == 200 and r.json()["status"] == "active", r.text
    r = http.get(f"/admin/organizations/{org['id']}/verification-checklist", headers=auth)
    assert r.status_code == 200 and r.json()["registry"] == "ar_arca"
    r = http.post(f"/admin/organizations/{org['id']}/registry-check", headers=auth,
                  json={"registry": "nope", "api_key": "x"})
    assert r.status_code == 422


def test_cli_registry_import_and_status(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MINGA_DB", str(tmp_path / "r.db"))
    monkeypatch.setenv("MINGA_PUBLISH_DIR", str(tmp_path / "pub"))
    f = tmp_path / "eo.csv"
    f.write_text("EIN,NAME,SUBSECTION\n123456789,Helping Hands,03\n")
    assert main(["registry", "import", "us_irs", str(f)]) == 0
    assert "1 entries imported" in capsys.readouterr().out
    assert main(["registry", "status"]) == 0
    out = capsys.readouterr().out
    assert "us_irs" in out and "ready" in out and "ar_arca" in out and "MINGA_ARCA_CERT" in out
    assert main(["registry", "import", "ca_cra", str(f)]) == 1


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl not installed")
def test_arca_signs_the_ticket_request_with_openssl_cms(tmp_path):
    key, cert = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert),
                    "-subj", "/CN=minga-test", "-days", "1"], check=True, capture_output=True)
    client = ArcaClient(str(cert), str(key), "20-17254359-7")
    der = client._openssl_sign(b"<loginTicketRequest/>")
    (tmp_path / "s.der").write_bytes(der)
    out = subprocess.run(["openssl", "cms", "-verify", "-noverify", "-inform", "DER", "-in", str(tmp_path / "s.der")],
                         check=True, capture_output=True)
    assert out.stdout == b"<loginTicketRequest/>"
