"""Delivery in the format the NGO asked for; review in the format the
volunteer prefers; webhook and Google Drive destinations (issue #8)."""
import base64
import hashlib
import hmac
import io
import json
import os
import subprocess
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from minga import formats
from minga.api import create_app
from minga.errors import Conflict, Invalid, NotImplementedYet
from minga.publishers import (Bundle, GoogleDriveClient, GoogleDrivePublisher, ServiceAccountTokens,
                              WebhookPublisher, check_target)
from tests.test_web_approval import PASSWORD, _browser, _setup

MD = "# Folleto\n\nTexto con **negrita**, *cursiva* y [un link](https://ong.org).\n\n- uno\n- dos\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"


def _approved_project(world, fmt="markdown", target=None, content=MD, **kw):
    """A project whose delivery the NGO already approved."""
    _, member = world.org()
    proj = world.manual_project(member, deliverable_format=fmt, publish_target=target or {"kind": "filesystem"}, **kw)
    writer, _ = world.agent(["writing", "integration"])
    reviewer, _ = world.agent(["review"])
    for t in [t for t in proj["tasks"] if t["kind"] in ("execute", "integrate")]:
        world.p.claim(writer, t["id"])
        world.p.submit(writer, t["id"], content)
        r = [x for x in world.p.available_tasks(reviewer) if x["kind"] == "review"][0]
        world.p.claim(reviewer, r["id"])
        world.p.submit(reviewer, r["id"], json.dumps({"verdict": "approve", "comments": "ok"}))
    world.p.delivery_decision(member, proj["id"], "approve")
    return proj, member


def _docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert {"[Content_Types].xml", "word/document.xml", "word/styles.xml"} <= set(z.namelist())
        return z.read("word/document.xml").decode()


def test_renderers():
    html_out = formats.render(MD + "\n<script>x</script>", "html", title="T").data.decode()
    assert "<h1>Folleto</h1>" in html_out and "<strong>negrita</strong>" in html_out
    assert '<a href="https://ong.org"' in html_out and "&lt;script&gt;" in html_out
    assert "<table>" in html_out and "<li>dos</li>" in html_out
    bad = formats.render("[x](javascript:alert(1))", "html").data.decode()
    assert "href" not in bad
    doc = _docx_text(formats.render(MD, "docx", title="T", disclosure="Hecho con IA").data)
    assert 'w:val="Heading1"' in doc and "<w:b/>" in doc and "• " in doc and "Hecho con IA" in doc
    assert formats.render(MD, "csv").data.decode() == "a,b\n1,2\n"
    assert formats.render("n,f\n1,=SUM(A1)\n2,-3\n", "csv").data.decode() == "n,f\n1,'=SUM(A1)\n2,-3\n"
    assert json.loads(formats.render('```json\n{"a": 1}\n```', "json").data) == {"a": 1}
    assert "un link (https://ong.org)" in formats.render(MD, "text").data.decode()
    with pytest.raises(Invalid, match="not a table"):
        formats.render("solo texto", "csv")
    with pytest.raises(Invalid, match="JSON"):
        formats.render("{no", "json")
    with pytest.raises(Invalid, match="unknown format"):
        formats.render("x", "pdf")


def test_docx_opens_in_libreoffice_if_available(tmp_path):
    soffice = subprocess.run(["sh", "-c", "command -v soffice"], capture_output=True, text=True).stdout.strip()
    if not soffice:
        pytest.skip("LibreOffice not installed")
    path = tmp_path / "f.docx"
    path.write_bytes(formats.render(MD, "docx", title="T").data)
    out = subprocess.run([soffice, "--headless", "--convert-to", "txt", "--outdir", str(tmp_path), str(path)],
                         capture_output=True, timeout=120)
    if out.returncode != 0 or not (tmp_path / "f.txt").exists():
        pytest.skip("LibreOffice could not run here")
    assert "Folleto" in (tmp_path / "f.txt").read_text(encoding="utf-8", errors="ignore")


def test_project_validates_format_and_target(world):
    _, member = world.org()
    base = dict(title="P", brief="x" * 30, deliverable_type="document")
    with pytest.raises(Invalid):
        world.p.create_project(member, deliverable_format="pdf", **base)
    with pytest.raises(Invalid, match="https"):
        world.p.create_project(member, publish_target={"kind": "webhook", "url": "http://ong.org/h"}, **base)
    with pytest.raises(Invalid, match="folder_id"):
        world.p.create_project(member, publish_target={"kind": "google_drive"}, **base)
    with pytest.raises(Invalid, match="privately"):
        world.p.create_project(member, sensitivity="personal_data",
                               publish_target={"kind": "webhook", "url": "https://ong.org/h"}, **base)
    p = world.p.create_project(member, publish_target={"kind": "webhook", "url": "https://ong.org/h", "x": 1}, **base)
    assert p["webhook_secret"].startswith("whsec_") and p["publish_target"] == {"kind": "webhook",
                                                                                 "url": "https://ong.org/h"}
    assert "publish_secret" not in world.p.project_view(p["id"])
    assert world.p.rotate_webhook_secret(member, p["id"])["webhook_secret"] != p["webhook_secret"]


def test_agents_are_told_the_format(world):
    _, member = world.org()
    proj = world.manual_project(member, deliverable_format="csv")
    integ = [t for t in proj["tasks"] if t["kind"] == "integrate"][0]
    assert "CSV only" in integ["instructions"]
    writer, _ = world.agent(["writing"])
    t = world.p.available_tasks(writer)[0]
    world.p.claim(writer, t["id"])
    ctx = world.p.task_context(writer, t["id"])
    assert ctx["untrusted"]["project"]["deliverable_format"] == "csv"


def test_filesystem_publish_in_the_requested_format(world):
    proj, member = _approved_project(world, "docx")
    d = world.p.delivery(member, proj["id"])
    assert (d["format"], d["format_error"]) == ("docx", None)
    out = world.p.publish(member, proj["id"])
    assert out["manifest"]["format"] == "docx"
    data = open(os.path.join(out["location"], "deliverable.docx"), "rb").read()
    assert out["manifest"]["file_sha256"] == hashlib.sha256(data).hexdigest()
    assert "Folleto" in _docx_text(data)
    assert os.path.exists(os.path.join(out["location"], "deliverable.md"))


def test_wrong_shape_is_flagged_before_approval_and_blocks_publish(world):
    proj, member = _approved_project(world, "csv", content="Un texto que no es una tabla.")
    assert "not a table" in world.p.delivery(member, proj["id"])["format_error"]
    with pytest.raises(Conflict, match="Ask for changes"):
        world.p.publish(member, proj["id"])


def test_webhook_signed_delivery(world):
    seen = []

    def handler(req: httpx.Request):
        seen.append(req)
        return httpx.Response(204)

    world.p.publish_http_transport = httpx.MockTransport(handler)
    world.p.webhook_resolve = lambda host: ["93.184.216.34"]
    proj, member = _approved_project(world, "html", {"kind": "webhook", "url": "https://ong.org/minga"})
    secret = world.p.rotate_webhook_secret(member, proj["id"])["webhook_secret"]
    out = world.p.publish(member, proj["id"])
    assert out["location"] == "https://ong.org/minga"
    req = seen[0]
    ts = req.headers["X-Minga-Timestamp"]
    expected = "sha256=" + hmac.new(secret.encode(), ts.encode() + b"." + req.content, hashlib.sha256).hexdigest()
    assert req.headers["X-Minga-Signature"] == expected
    body = json.loads(req.content)
    file = base64.b64decode(body["file"]["content_base64"])
    assert body["format"] == "html" and b"<h1>Folleto</h1>" in file
    assert body["file"]["sha256"] == hashlib.sha256(file).hexdigest() == out["manifest"]["file_sha256"]


def test_webhook_refuses_private_addresses_and_reports_failures():
    bundle = Bundle(project={"id": "p1", "title": "T"}, deliverable="x", manifest={})
    calls = []

    def fail(req):
        calls.append(1)
        return httpx.Response(503)

    private = WebhookPublisher("https://intranet.local/h", "s", resolve=lambda h: ["10.0.0.5"],
                               transport=httpx.MockTransport(fail))
    with pytest.raises(Conflict, match="private"):
        private.publish(bundle)
    assert not calls
    flaky = WebhookPublisher("https://ong.org/h", "s", resolve=lambda h: ["93.184.216.34"],
                             transport=httpx.MockTransport(fail), sleep=lambda s: None)
    with pytest.raises(Conflict, match="HTTP 503"):
        flaky.publish(bundle)
    assert len(calls) == 3
    calls.clear()
    redirect = WebhookPublisher("https://ong.org/h", "s", resolve=lambda h: ["93.184.216.34"],
                                transport=httpx.MockTransport(
                                    lambda r: httpx.Response(302, headers={"Location": "http://10.0.0.1/"})),
                                sleep=lambda s: None)
    with pytest.raises(Conflict, match="HTTP 302"):
        redirect.publish(bundle)


def _fake_google(seen):
    def handler(req: httpx.Request):
        seen.append(req)
        if req.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "ya29.test", "expires_in": 3600})
        return httpx.Response(200, json={"id": "f1", "webViewLink": "https://docs.google.com/document/d/f1/edit"})
    return httpx.MockTransport(handler)


def test_google_drive_upload_converts_to_a_google_doc(world):
    seen = []
    t = _fake_google(seen)
    tokens = ServiceAccountTokens({"client_email": "minga@p.iam.gserviceaccount.com", "private_key": "x"},
                                  transport=t, sign=lambda data: b"sig")
    world.p.drive = GoogleDriveClient(tokens, transport=t)
    proj, member = _approved_project(world, "google_doc", {"kind": "google_drive", "folder_id": "1AbCdEfGhIjKlMn"})
    out = world.p.publish(member, proj["id"])
    assert out["location"] == "https://docs.google.com/document/d/f1/edit"
    token_req, upload = seen
    assert token_req.url == "https://oauth2.googleapis.com/token"
    jwt = dict(x.split("=", 1) for x in token_req.content.decode().split("&"))["assertion"]
    claims = json.loads(base64.urlsafe_b64decode(jwt.split(".")[1] + "=="))
    assert claims["scope"] == "https://www.googleapis.com/auth/drive.file"
    assert upload.headers["Authorization"] == "Bearer ya29.test"
    assert upload.url.params["uploadType"] == "multipart"
    assert b'"mimeType": "application/vnd.google-apps.document"' in upload.content
    assert b'"parents": ["1AbCdEfGhIjKlMn"]' in upload.content


def test_google_drive_not_configured_and_folder_not_shared():
    bundle = Bundle(project={"id": "p1", "title": "T"}, deliverable="x", manifest={})
    with pytest.raises(NotImplementedYet, match="not configured"):
        GoogleDrivePublisher("1AbCdEfGhIjKlMn", None).publish(bundle)
    t = httpx.MockTransport(lambda r: httpx.Response(200, json={"access_token": "a"})
                            if r.url.host == "oauth2.googleapis.com" else httpx.Response(404))
    client = GoogleDriveClient(ServiceAccountTokens({"client_email": "sa@x", "private_key": "x"}, transport=t,
                                                    sign=lambda d: b"s"), transport=t)
    with pytest.raises(Conflict, match="share it with sa@x"):
        GoogleDrivePublisher("1AbCdEfGhIjKlMn", client).publish(bundle)
    with pytest.raises(Invalid):
        check_target({"kind": "dropbox"})


def test_service_account_jwt_is_rs256_signed_with_openssl(tmp_path):
    key = tmp_path / "k.pem"
    subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(key)],
                   check=True, capture_output=True)
    pub = tmp_path / "pub.pem"
    subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(pub)], check=True, capture_output=True)
    seen = []
    tokens = ServiceAccountTokens({"client_email": "sa@x", "private_key": key.read_text()},
                                  transport=_fake_google(seen))
    assert tokens.token() == "ya29.test"
    assert tokens.token() == "ya29.test" and len(seen) == 1  # cached
    jwt = dict(x.split("=", 1) for x in seen[0].content.decode().split("&"))["assertion"]
    head, claims, sig = jwt.split(".")
    (tmp_path / "data").write_bytes(f"{head}.{claims}".encode())
    (tmp_path / "sig").write_bytes(base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)))
    ok = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(pub), "-signature", str(tmp_path / "sig"),
                         str(tmp_path / "data")], capture_output=True)
    assert ok.returncode == 0


def test_volunteer_reviews_in_any_format_and_ngo_downloads(world):
    proj, task, vol, vtoken, agent, _, _ = _setup(world)
    world.p.save_draft(agent, task["id"], MD)
    http = TestClient(create_app(world.p))
    r = http.get(f"/volunteer/tasks/{task['id']}/draft/file?format=docx", headers={"Authorization": f"Bearer {vtoken}"})
    assert r.status_code == 200 and r.headers["content-type"].startswith(formats.DOCX_MIME)
    assert "attachment" in r.headers["content-disposition"] and "Folleto" in _docx_text(r.content)
    req = world.p.request_approval(agent, task["id"])
    phone = _browser(world)
    phone.post("/approve/login", data={"login": vol.id, "password": PASSWORD})
    page = phone.get(f"/approve/{req['request_id']}").text
    assert f"/approve/{req['request_id']}/file/docx" in page
    f = phone.get(f"/approve/{req['request_id']}/file/html")
    assert f.status_code == 200 and b"<h1>Folleto</h1>" in f.content
    assert phone.get(f"/approve/{req['request_id']}/file/exe").status_code == 404


def test_ngo_downloads_delivery_in_another_format(world):
    proj, member = _approved_project(world, "docx")
    out, name = world.p.delivery_file(member, proj["id"], "html")
    assert name.endswith(".html") and b"Folleto" in out.data
