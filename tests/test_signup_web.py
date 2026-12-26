"""Web signup with email confirmation and the public legal pages (issue #70)."""
import re

import pytest
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.errors import Conflict, Forbidden, Invalid
from minga.platform import SIGNUP_CODE_MAX_TRIES, SIGNUP_CODES_PER_DAY, SIGNUP_PER_IP_PER_HOUR

PASSWORD = "una-clave-larga-del-telefono"


def _browser(world):
    return TestClient(create_app(world.p, cookie_secure=False))


def _codes(world, email):
    rows = world.p.db.conn.execute("SELECT body FROM notifications WHERE to_addr=? AND event='signup_code' "
                                   "ORDER BY created_at", (email,)).fetchall()
    return [re.search(r"\b(\d{6})\b", r["body"]).group(1) for r in rows]


def _wrong(code):
    return "000000" if code != "000000" else "111111"


def _events(world, email):
    return [r["event"] for r in world.p.db.conn.execute(
        "SELECT event FROM notifications WHERE to_addr=? ORDER BY created_at", (email,))]


def _volunteer(world, email="ana@example.org", ip="1.1.1.1"):
    return world.p.signup_volunteer(name="Ana", email=email, password=PASSWORD, accept_code_of_conduct=True, ip=ip)


def test_volunteer_signup_confirm_then_login_on_the_site(world):
    http = _browser(world)
    r = http.post("/registro/voluntario", data={"name": "Ana", "email": "Ana@Example.org",
                                                 "password": PASSWORD, "conduct": "1"})
    assert r.status_code == 200 and "Confirmá tu mail" in r.text and "ana@example.org" in r.text
    signup = re.search(r'name="s" value="([^"]+)"', r.text).group(1)
    # Pending: the password is right but the account can't enter yet.
    r = http.post("/approve/login", data={"login": "ana@example.org", "password": PASSWORD})
    assert r.status_code == 403 and "Primero confirmá tu mail" in r.text
    code = _codes(world, "ana@example.org")[-1]
    r = http.post("/registro/confirmar", data={"s": signup, "code": code[:3] + " " + code[3:]})
    # Straight in (#146): the volunteer lands on their first steps, no second login.
    assert r.status_code == 200 and r.url.path == "/approve" and "Primeros pasos" in r.text
    r = http.post("/approve/login", data={"login": "ANA@example.org", "password": PASSWORD},
                  follow_redirects=False)
    assert r.status_code == 303
    p = world.p.db.conn.execute("SELECT * FROM principals WHERE id=?", (signup,)).fetchone()
    assert p["kind"] == "volunteer" and p["notify_email"] == "on" and p["email_confirmed_at"]
    assert p["conduct_accepted_at"] and p["signup_state"] is None


def test_wrong_codes_lock_the_code_and_a_new_one_works(world):
    res = _volunteer(world)
    for _ in range(SIGNUP_CODE_MAX_TRIES):
        with pytest.raises(Forbidden, match="wrong code"):
            world.p.confirm_signup(res["signup"], _wrong(_codes(world, res["email"])[-1]))
    good = _codes(world, res["email"])[-1]
    with pytest.raises(Forbidden, match="no longer valid"):
        world.p.confirm_signup(res["signup"], good)
    world.p.resend_signup_code(res["signup"])
    new = _codes(world, res["email"])[-1]
    assert world.p.confirm_signup(res["signup"], new)["kind"] == "volunteer"
    with pytest.raises(Forbidden):  # a used code can't be replayed
        world.p.confirm_signup(res["signup"], new)


def test_code_expires(world, clock):
    res = _volunteer(world)
    clock.advance(minutes=31)
    with pytest.raises(Forbidden, match="no longer valid"):
        world.p.confirm_signup(res["signup"], _codes(world, res["email"])[-1])


def test_resend_is_limited_per_day(world):
    res = _volunteer(world)
    for _ in range(SIGNUP_CODES_PER_DAY - 1):
        world.p.resend_signup_code(res["signup"])
    with pytest.raises(Conflict):
        world.p.resend_signup_code(res["signup"])


def test_existing_email_gets_a_notice_and_the_same_answer(world):
    first = _volunteer(world)
    world.p.confirm_signup(first["signup"], _codes(world, first["email"])[-1])
    again = _volunteer(world)
    assert set(again) == {"signup", "email"} and again["signup"] != first["signup"]
    assert _events(world, first["email"])[-1] == "signup_exists"
    # The decoy id confirms nothing and resending to it sends nothing.
    with pytest.raises(Forbidden):
        world.p.confirm_signup(again["signup"], "123456")
    assert world.p.resend_signup_code(again["signup"]) == {"sent": True}
    assert world.p.db.conn.execute("SELECT COUNT(*) FROM principals WHERE lower(email)=?",
                                   (first["email"],)).fetchone()[0] == 1


def test_signing_up_again_before_confirming_reuses_the_account(world):
    first = _volunteer(world)
    second = world.p.signup_volunteer(name="Ana", email=first["email"], password="otra-clave-de-diez",
                                      accept_code_of_conduct=True)
    assert second["signup"] == first["signup"]
    world.p.confirm_signup(first["signup"], _codes(world, first["email"])[-1])
    assert world.p.web_login(first["email"], "otra-clave-de-diez")


def test_signups_are_limited_per_network(world):
    for i in range(SIGNUP_PER_IP_PER_HOUR):
        _volunteer(world, email=f"v{i}@example.org", ip="9.9.9.9")
    with pytest.raises(Forbidden, match="too many accounts"):
        _volunteer(world, email="otra@example.org", ip="9.9.9.9")
    _volunteer(world, email="otra@example.org", ip="8.8.8.8")


@pytest.mark.parametrize("field, value, message", [
    ("email", "no-es-un-mail", "email"), ("password", "corta", "password"), ("name", " ", "name")])
def test_bad_input_is_rejected(world, field, value, message):
    kw = {"name": "Ana", "email": "ana@example.org", "password": PASSWORD, "accept_code_of_conduct": True}
    kw[field] = value
    with pytest.raises(Invalid, match=message):
        world.p.signup_volunteer(**kw)
    with pytest.raises(Invalid, match="code of conduct"):
        world.p.signup_volunteer(name="Ana", email="ana@example.org", password=PASSWORD,
                                 accept_code_of_conduct=False)


def test_ngo_signup_tells_admins_only_after_the_mail_is_confirmed(world):
    world.p.db.conn.execute("UPDATE principals SET email='admin@minga.org', notify_email='on', "
                            "notify_unsub='uns_x' WHERE id=?", (world.admin["id"],))
    http = _browser(world)
    form = {"org_name": "Red Solidaria", "country": "UY", "legal_id": "21-1234", "website": "https://red.uy",
            "contact_name": "Coord", "email": "coord@red.uy", "password": PASSWORD}
    r = http.post("/registro/ong", data=form)
    assert r.status_code == 400 and "términos" in r.text and 'value="Red Solidaria"' in r.text
    r = http.post("/registro/ong", data={**form, "terms": "1"})
    assert r.status_code == 200
    signup = re.search(r'name="s" value="([^"]+)"', r.text).group(1)
    assert "org_pending" not in _events(world, "admin@minga.org")
    r = http.post("/registro/confirmar", data={"s": signup, "code": _wrong(_codes(world, "coord@red.uy")[-1])})
    assert r.status_code == 403 and "no es correcto" in r.text
    r = http.post("/registro/confirmar", data={"s": signup, "code": _codes(world, "coord@red.uy")[-1]})
    assert r.status_code == 200 and r.url.path == "/ngo/new" and "tu cuenta está activa" in r.text
    assert "Estamos verificando tu organización" in r.text
    assert _events(world, "admin@minga.org") == ["org_pending"]
    org = world.p.db.conn.execute("SELECT o.* FROM organizations o JOIN principals p ON p.org_id=o.id "
                                  "WHERE p.id=?", (signup,)).fetchone()
    assert (org["name"], org["country"], org["legal_id"], org["status"]) == \
        ("Red Solidaria", "UY", "21-1234", "pending")
    r = http.post("/ngo/login", data={"login": "coord@red.uy", "password": PASSWORD}, follow_redirects=False)
    assert r.status_code == 303


def test_form_errors_are_in_spanish_and_keep_what_was_typed(world):
    http = _browser(world)
    r = http.post("/registro/voluntario", data={"name": "Ana", "email": "ana@", "password": PASSWORD,
                                                 "conduct": "1"})
    assert r.status_code == 400 and "no parece válido" in r.text and 'value="Ana"' in r.text
    assert PASSWORD not in r.text


def test_signup_and_legal_pages_are_static_html(world):
    http = _browser(world)
    for path in ("/registro", "/registro/voluntario", "/registro/ong", "/terminos", "/privacidad",
                 "/codigo-de-conducta"):
        r = http.get(path)
        assert r.status_code == 200, path
        assert "default-src 'none'" in r.headers["content-security-policy"]
        assert "<script" not in r.text and r.text.count("<h1") == 1
    assert 'href="/codigo-de-conducta"' in http.get("/registro/voluntario").text
    assert http.get("/registro/confirmar", follow_redirects=False).status_code == 303
    paths = http.get("/openapi.json").json()["paths"]
    assert not any(p.startswith(("/registro", "/terminos")) for p in paths)


def test_local_links_render_only_when_asked():
    from minga import formats
    blocks = formats.parse_markdown("Leé el [código](/codigo-de-conducta) y [esto](javascript:alert(1)).")
    assert 'href="/codigo-de-conducta"' in formats.blocks_html(blocks, local_links=True)
    assert 'href="/codigo-de-conducta"' not in formats.blocks_html(blocks)
    assert 'href="javascript' not in formats.blocks_html(blocks, local_links=True)


def test_signup_code_goes_out_right_away_not_on_the_next_sweep(world):
    """Issue #92: the code used to wait up to MINGA_SWEEP_SECONDS for the sweeper."""
    sent = world.p.mail.transport.sent
    world.manual_project(world.org()[1])  # other pending mail must not ride along
    queued_other = world.p.db.conn.execute(
        "SELECT COUNT(*) FROM notifications WHERE status='pending' AND event NOT IN "
        "('signup_code','signup_exists','confirm_email')").fetchone()[0]
    http = _browser(world)
    r = http.post("/registro/voluntario", data={"name": "Ana", "email": "ana@example.org",
                                                 "password": PASSWORD, "conduct": "1"})
    assert r.status_code == 200
    assert [m.to for m in sent] == ["ana@example.org"] and _codes(world, "ana@example.org")[0] in sent[0].text
    signup = re.search(r'name="s" value="([^"]+)"', r.text).group(1)
    http.post("/registro/reenviar", data={"s": signup})
    assert len(sent) == 2 and _codes(world, "ana@example.org")[-1] in sent[1].text
    # Taken address: the owner hears right away too, and the page is the same.
    r = http.post("/registro/voluntario", data={"name": "Otra", "email": "ana@example.org",
                                                 "password": PASSWORD, "conduct": "1"})
    assert r.status_code == 200 and "Confirmá tu mail" in r.text
    left = world.p.db.conn.execute(
        "SELECT COUNT(*) FROM notifications WHERE status='pending' AND event NOT IN "
        "('signup_code','signup_exists','confirm_email')").fetchone()[0]
    assert left == queued_other  # only account mail was sent early


def test_account_mail_failure_waits_for_the_sweeper(world):
    from minga.notify import TransportError
    world.p.mail.transport.fail_with = TransportError("down")
    http = _browser(world)
    r = http.post("/registro/voluntario", data={"name": "Ana", "email": "ana@example.org",
                                                 "password": PASSWORD, "conduct": "1"})
    assert r.status_code == 200 and "Confirmá tu mail" in r.text
    row = world.p.db.conn.execute("SELECT status, attempts FROM notifications WHERE event='signup_code'").fetchone()
    assert row["status"] == "pending" and row["attempts"] == 1
    world.p.mail.transport.fail_with = None
    assert world.p.send_account_mail_now()["sent"] == 0  # retries keep their backoff
