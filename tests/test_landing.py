"""Public landing at / (issue #65)."""
from fastapi.testclient import TestClient

from minga.api import create_app


def test_landing_explains_the_flow_and_links_each_area(world):
    http = TestClient(create_app(world.p, cookie_secure=False))
    r = http.get("/")
    assert r.status_code == 200
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    page = r.text
    assert page.count("<main") == 1 and page.count("<h1") == 1
    assert "Una persona lo revisa" in page
    assert page.count('<li class="ag">') == 2 and page.count('<li class="pe">') == 3
    assert 'href="/ngo"' in page and 'href="/approve"' in page
    assert "<script" not in page


def test_landing_needs_no_session_and_is_not_in_the_api_schema(world):
    http = TestClient(create_app(world.p, cookie_secure=False))
    assert http.get("/").status_code == 200
    assert "/" not in http.get("/openapi.json").json()["paths"]
