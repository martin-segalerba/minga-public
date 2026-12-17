"""Shared web look (issue #61): bundled fonts, strict CSP, components."""
import re

from fastapi.testclient import TestClient

from minga import ui
from minga.api import create_app


def _client(world):
    return TestClient(create_app(world.p, cookie_secure=False))


def test_fonts_are_served_from_minga_with_long_cache(world):
    c = _client(world)
    for name in sorted(ui.FONTS):
        r = c.get(f"/assets/fonts/{name}")
        assert r.status_code == 200 and r.content[:4] == b"wOF2"
        assert r.headers["content-type"] == "font/woff2"
        assert "immutable" in r.headers["cache-control"]
    assert c.get("/assets/fonts/../ui.py").status_code == 404
    assert c.get("/assets/fonts/otra.woff2").status_code == 404


def test_pages_load_nothing_from_other_origins(world):
    c = _client(world)
    for path in ("/approve", "/ngo"):
        r = c.get(path)
        csp = r.headers["content-security-policy"]
        assert "default-src 'none'" in csp and "font-src 'self'" in csp and "script-src" not in csp
        assert "<script" not in r.text
        external = re.findall(r'(?:src|href)=["\']?(https?:)?//', r.text) + re.findall(r"url\((https?:)?//", r.text)
        assert not external
        assert "/assets/fonts/inter-latin.woff2" in r.text and 'class="aguayo"' in r.text


def test_font_licences_ship_with_the_fonts():
    for name in ("OFL-BricolageGrotesque.txt", "OFL-Inter.txt"):
        assert "SIL Open Font License" in (ui.FONTS_DIR / name).read_text()


def test_components_escape_and_mark_state():
    s = ui.sello("revisar", "<b>Te toca</b>")
    assert "s-revisar" in s and "&lt;b&gt;" in s
    f = ui.faja([("Pedido", "hecho"), ("Revisión", "ahora"), ("Publicado", "falta")])
    assert f.count("<li") == 3 and 'aria-current="step"' in f and "(en curso)" in f

