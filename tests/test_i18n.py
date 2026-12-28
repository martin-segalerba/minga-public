"""The web pages in English (#161)."""
import re

import pytest
from fastapi.testclient import TestClient

from minga import i18n
from minga.api import create_app
from tests.test_intake import CHAT, GOOD, NEED, TEMPLATE


@pytest.mark.parametrize("query,cookie,accept,env,expected", [
    ("en", "es", "es-AR", "es", "en"),       # the link wins
    (None, "en", "es-AR", "es", "en"),       # then what the reader chose before
    (None, None, "es-AR", "en", "en"),       # then the server
    (None, None, "en-US,en;q=0.9", "", "en"),  # then the browser
    (None, None, "fr-FR,fr", "", "es"),      # Spanish when nothing says otherwise
    ("de", "xx", None, "", "es"),            # unknown values are ignored
])
def test_language_choice(monkeypatch, query, cookie, accept, env, expected):
    monkeypatch.setenv("MINGA_LANG", env)
    assert i18n.choose(query, cookie, accept) == expected


def test_only_mingas_own_words_change():
    page = ('<html lang="es"><title>Tareas para vos · Minga</title><p>Te toca</p>'
            '<textarea placeholder="Notas, mensajes, una lista...">Te toca</textarea>'
            '<pre>Te toca</pre><p>Una frase que escribió una ONG</p><input type="submit" value="Guardar">'
            '<input name="title" value="Guardar"><p>Nadie la tomó desde el 25 dic</p>')
    out = i18n.translate_html(page, "en")
    assert '<html lang="en">' in out and "<title>Tasks for you · Minga</title>" in out
    assert "<p>Your turn</p>" in out
    assert '<textarea placeholder="Notes, messages, a list...">Te toca</textarea>' in out  # what people wrote stays
    assert "<pre>Te toca</pre>" in out and "Una frase que escribió una ONG" in out
    assert 'type="submit" value="Save"' in out and 'name="title" value="Guardar"' in out
    assert "Nobody has taken it since Dec 25" in out
    assert i18n.translate_html(page, "es") == page


def test_lists_and_parts_are_translated_only_when_known():
    assert i18n.text("Educación, Cultura") == "Education, Culture"
    assert i18n.text("Educación, Ajedrez") == "Educación, Ajedrez"  # someone's own list stays
    assert i18n.text("Red Vecinal · Plan · 26 dic") == "Red Vecinal · Plan · Dec 26"
    assert i18n.text("1 ronda de revisión, 2 pedidos de cambios y 0 ediciones directas.") == (
        "1 review round, 2 change requests and 0 direct edits.")


def test_link_sets_the_language_and_the_api_is_untouched(world):
    http = TestClient(create_app(world.p, cookie_secure=False))
    r = http.get("/?lang=en")
    assert r.status_code == 200 and 'lang="en"' in r.text and "Your NGO asks" in r.text
    assert 'href="?lang=es"' in r.text and r.cookies.get(i18n.COOKIE) == "en"
    assert "Your NGO asks" in http.get("/").text  # the cookie keeps it
    assert "Tu ONG pide" in http.get("/?lang=es").text
    assert http.get("/health").json()  # JSON is never touched

    from fastapi.responses import HTMLResponse
    app = create_app(world.p, cookie_secure=False)

    @app.get("/test-download")
    def download():
        return HTMLResponse('<html lang="es"><p>Te toca</p></html>',
                            headers={"Content-Disposition": 'attachment; filename="entrega.html"'})
    assert "Te toca" in TestClient(app).get("/test-download?lang=en").text  # the NGO's file stays as it is
    assert int(http.get("/?lang=en").headers["content-length"]) == len(http.get("/?lang=en").content)


@pytest.mark.parametrize("path", ["/", "/ngo", "/approve", "/registro", "/registro/ong", "/registro/voluntario",
                                  "/terminos", "/privacidad", "/codigo-de-conducta"])
def test_public_pages_have_no_spanish_left(world, path):
    r = TestClient(create_app(world.p, cookie_secure=False)).get(path + "?lang=en")
    if r.status_code == 404:
        pytest.skip(f"{path} isn't a page here")
    assert r.status_code == 200
    assert i18n.spanish_left(r.text) == []


def test_ngo_flow_from_template_to_accepted_task_is_all_english(world):
    from tests.test_intake import _multipart
    from tests.test_ngo_web import _browser, _member
    member = _member(world)
    http = _browser(world, member)
    pages = [http.get("/ngo?lang=en").text, http.get("/ngo/pedido").text]
    r = _multipart(http, "/ngo/pedido", {"need": NEED, "cause": "environment"},
                   {"template": ("city-cleanup-report.csv", TEMPLATE, "text/csv"),
                    "material_file": ("chat.txt", CHAT.encode(), "text/plain")})
    pages.append(r.text)
    import html
    draft = html.unescape(re.search(r'name="draft" value="([^"]+)"', r.text).group(1))
    csrf = re.search(r'name="csrf" value="([^"]+)"', r.text).group(1)
    r = http.post("/ngo/pedido/publicar", data={"csrf": csrf, "draft": draft, "title": "Weekend cleanup report",
                                                 "keep": ["0", "1"]})
    pages.append(r.text)
    pid = re.search(r"/ngo/projects/([0-9a-f]+)", str(r.url)).group(1)
    task = [t for t in world.p.project_view(pid)["tasks"] if t["kind"] == "execute"][0]
    agent, _ = world.agent(["writing"])
    world.p.claim(agent, task["id"])
    world.p.submit(agent, task["id"], GOOD.replace("16", "sixteen"))
    world.p.submit(agent, task["id"], GOOD, notes="North Beach counted once.")
    pages.append(http.get(f"/ngo/projects/{pid}").text)
    assert "Attempt 2" in pages[-1] and "isn't a number" in pages[-1]
    for page in pages:
        assert i18n.spanish_left(page) == []
