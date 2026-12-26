"""Web approval hardening (issue #27): second factor with recovery codes,
login limits per IP, and which credential made each correction."""
import re

import pytest

from minga import security
from minga.errors import Conflict, Forbidden, Invalid
from minga.platform import WEB_MAX_FAILS_PER_ACCOUNT, WEB_MAX_FAILS_PER_IP
from tests.test_web_approval import PASSWORD, _browser, _csrf, _setup, _subs


def _web_actor(world, vol, code=""):
    token = world.p.web_login(vol.id, PASSWORD, code)["token"]
    return world.p.web_authenticate(token)[0]


def _now_code(world, secret, steps_ahead=0):
    step = int(world.p.clock().timestamp() // 30) + steps_ahead
    return security.totp_code(secret, step)


def _turn_on(world, vol):
    actor = _web_actor(world, vol)
    secret = world.p.web_totp_begin(actor)["secret"]
    codes = world.p.web_totp_confirm(actor, _now_code(world, secret))["recovery_codes"]
    return secret, codes


def test_totp_matches_rfc6238_vectors():
    secret = security.base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    assert security.totp_code(secret, 59 // 30) == "287082"
    assert security.totp_code(secret, 1111111109 // 30) == "081804"
    assert security.totp_match(secret, "287 082", 59) == 1
    assert security.totp_match(secret, "000000", 59) is None


def test_second_factor_only_from_the_web_session(world):
    _, _, vol, _, _, _, _ = _setup(world)
    with pytest.raises(Forbidden):
        world.p.web_totp_begin(vol)  # API token: an agent could add a factor it controls


def test_login_needs_the_code_once_on_and_each_code_works_once(world, clock):
    _, _, vol, _, _, _, _ = _setup(world)
    secret, _ = _turn_on(world, vol)
    assert world.p.volunteer_me(vol)["second_factor"] is True
    with pytest.raises(Forbidden, match="invalid login, password or code"):
        world.p.web_login(vol.id, PASSWORD)
    clock.advance(seconds=30)
    code = _now_code(world, secret)
    assert world.p.web_login(vol.id, PASSWORD, code)["token"]
    with pytest.raises(Forbidden):
        world.p.web_login(vol.id, PASSWORD, code)  # replay of the same code
    clock.advance(seconds=30)
    assert world.p.web_login(vol.id, PASSWORD, _now_code(world, secret))["token"]


def test_recovery_codes_are_one_time(world):
    _, _, vol, _, _, _, _ = _setup(world)
    _, codes = _turn_on(world, vol)
    assert len(codes) == 8 and len(set(codes)) == 8
    assert world.p.web_login(vol.id, PASSWORD, codes[0].upper())["token"]
    with pytest.raises(Forbidden):
        world.p.web_login(vol.id, PASSWORD, codes[0])
    actor = _web_actor(world, vol, codes[1])
    assert world.p.web_recovery_codes_left(actor) == 6


def test_confirm_and_disable_need_a_valid_code(world):
    _, _, vol, _, _, _, _ = _setup(world)
    actor = _web_actor(world, vol)
    with pytest.raises(Conflict):
        world.p.web_totp_confirm(actor, "123456")
    secret = world.p.web_totp_begin(actor)["secret"]
    with pytest.raises(Invalid):
        world.p.web_totp_confirm(actor, "000000" if _now_code(world, secret) != "000000" else "111111")
    world.p.web_totp_confirm(actor, _now_code(world, secret))
    with pytest.raises(Conflict):
        world.p.web_totp_begin(actor)
    with pytest.raises(Invalid):
        world.p.web_totp_disable(actor, "nope")
    assert world.p.web_totp_disable(actor, _now_code(world, secret, 1)) == {"second_factor": False}
    assert world.p.web_login(vol.id, PASSWORD)["token"]


def test_admin_reset_clears_the_second_factor(world):
    _, _, vol, _, _, _, _ = _setup(world)
    _turn_on(world, vol)
    world.p.reset_web_approval(world.admin_actor, vol.id)
    assert world.p.db.conn.execute("SELECT COUNT(*) FROM web_recovery_codes WHERE principal_id=?",
                                   (vol.id,)).fetchone()[0] == 0


def test_attacker_cannot_lock_the_volunteer_out_of_her_own_network(world, clock):
    _, _, vol, _, _, _, _ = _setup(world)
    for _ in range(5):
        with pytest.raises(Forbidden):
            world.p.web_login(vol.id, "mal", ip="203.0.113.9")
    with pytest.raises(Forbidden, match="too many"):
        world.p.web_login(vol.id, PASSWORD, ip="203.0.113.9")
    assert world.p.web_login(vol.id, PASSWORD, ip="198.51.100.7")["token"]


def test_account_limit_across_many_ips(world):
    _, _, vol, _, _, _, _ = _setup(world)
    for i in range(WEB_MAX_FAILS_PER_ACCOUNT):
        with pytest.raises(Forbidden):
            world.p.web_login(vol.id, "mal", ip=f"10.0.{i // 4}.{i}")
    with pytest.raises(Forbidden, match="too many"):
        world.p.web_login(vol.id, PASSWORD, ip="198.51.100.7")


def test_ip_limit_across_accounts_including_unknown_ones(world, clock):
    _setup(world)
    for i in range(WEB_MAX_FAILS_PER_IP):
        with pytest.raises(Forbidden):
            world.p.web_login(f"nadie{i}@example.org", "x", ip="203.0.113.9")
    with pytest.raises(Forbidden, match="this network"):
        world.p.web_login("otra@example.org", "x", ip="203.0.113.9")
    clock.advance(minutes=16)
    with pytest.raises(Forbidden, match="invalid login"):
        world.p.web_login("otra@example.org", "x", ip="203.0.113.9")


def test_only_web_edits_count_as_corrections_when_web_approval_is_on(world):
    _, task, vol, _, agent, _, _ = _setup(world)
    world.p.save_draft(agent, task["id"], "borrador del agente")
    # Someone with the API token (maybe the agent itself) edits the draft.
    world.p.volunteer_edit_draft(vol, task["id"], "texto cambiado con el token")
    req = world.p.request_approval(agent, task["id"])
    actor = _web_actor(world, vol)
    world.p.decide_approval(actor, req["request_id"], "approve")
    sub = _subs(world, task["id"])[0]
    assert sub["approval_channel"] == "web" and sub["human_edited"] == 0
    channels = [r["channel"] for r in world.p.db.conn.execute(
        "SELECT channel FROM drafts WHERE task_id=? ORDER BY version", (task["id"],))]
    assert channels == ["token", "token"]


def test_trusted_proxy_uses_the_last_forwarded_address(world):
    from fastapi.testclient import TestClient
    from minga.api import create_app
    _, _, vol, _, _, _, _ = _setup(world)
    http = TestClient(create_app(world.p, cookie_secure=False, trust_proxy=True))
    http.post("/approve/login", data={"login": vol.id, "password": "mal"},
              headers={"X-Forwarded-For": "1.2.3.4, 198.51.100.7"})
    ips = [r[0] for r in world.p.db.conn.execute("SELECT ip FROM web_login_failures")]
    assert ips == ["198.51.100.7"]


def test_platform_header_names_the_client(world, monkeypatch):
    """On Fly.io the last X-Forwarded-For entry is the app's own address; the
    proxy sets Fly-Client-IP itself (MINGA_CLIENT_IP_HEADER)."""
    from fastapi.testclient import TestClient
    from minga.api import _trust_proxy_from_env, create_app
    monkeypatch.setenv("MINGA_CLIENT_IP_HEADER", "Fly-Client-IP")
    monkeypatch.setenv("MINGA_TRUST_PROXY", "1")
    assert _trust_proxy_from_env() == "fly-client-ip"
    monkeypatch.delenv("MINGA_CLIENT_IP_HEADER")
    assert _trust_proxy_from_env() is True
    _, _, vol, _, _, _, _ = _setup(world)
    http = TestClient(create_app(world.p, cookie_secure=False, trust_proxy="fly-client-ip"))
    http.post("/approve/login", data={"login": vol.id, "password": "mal"},
              headers={"Fly-Client-IP": "203.0.113.9", "X-Forwarded-For": "1.2.3.4, 66.241.124.1"})
    ips = [r[0] for r in world.p.db.conn.execute("SELECT ip FROM web_login_failures")]
    assert ips == ["203.0.113.9"]


def test_web_pages_set_up_the_second_factor(world):
    _, _, vol, _, _, _, _ = _setup(world)
    http = _browser(world)
    assert http.post("/approve/login", data={"login": vol.id, "password": PASSWORD}).status_code == 200
    home = http.get("/approve").text
    assert "segundo factor" not in home.lower()  # #124: no longer in the bar or on top of the inbox
    assert "Activar el segundo factor" in http.get("/approve/perfil").text
    page = http.get("/approve/2fa").text
    page = http.post("/approve/2fa", data={"csrf": _csrf(page), "action": "begin"}).text
    secret = re.search(r"<pre>([A-Z2-7]+)</pre>", page).group(1)
    assert "otpauth://totp/" in page
    bad = http.post("/approve/2fa", data={"csrf": "x", "action": "confirm", "code": _now_code(world, secret)})
    assert bad.status_code == 403
    page = http.post("/approve/2fa", data={"csrf": _csrf(page), "action": "confirm",
                                            "code": _now_code(world, secret)}).text
    codes = re.search(r"<pre>(.*?)</pre>", page, re.S).group(1).split("\n")
    assert len(codes) == 8
    http.post("/approve/logout", data={"csrf": _csrf(http.get("/approve").text)})
    login = http.post("/approve/login", data={"login": vol.id, "password": PASSWORD})
    assert login.status_code == 403
    login = http.post("/approve/login", data={"login": vol.id, "password": PASSWORD, "code": codes[0]})
    assert login.status_code == 200 and "Borradores para aprobar" in login.text


def test_lockout_answer_does_not_reveal_which_logins_exist(world):
    _setup(world)
    for _ in range(5):
        with pytest.raises(Forbidden, match="invalid login"):
            world.p.web_login("nadie@example.org", "x", ip="203.0.113.9")
    with pytest.raises(Forbidden, match="too many failed attempts; try again later"):
        world.p.web_login("nadie@example.org", "x", ip="203.0.113.9")


def test_turning_on_the_second_factor_ends_other_sessions(world):
    _, _, vol, _, _, _, _ = _setup(world)
    other = world.p.web_login(vol.id, PASSWORD)["token"]
    mine = world.p.web_login(vol.id, PASSWORD)["token"]
    actor = world.p.web_authenticate(mine)[0]
    secret = world.p.web_totp_begin(actor)["secret"]
    world.p.web_totp_confirm(actor, _now_code(world, secret), current_session=mine)
    assert world.p.web_authenticate(mine)
    with pytest.raises(Forbidden):
        world.p.web_authenticate(other)


def test_login_and_second_factor_pages_use_the_shared_forms(world):
    _, _, vol, _, _, _, _ = _setup(world)
    http = _browser(world)
    for path in ("/approve", "/ngo"):
        page = http.get(path).text
        assert 'class="campo"' in page and 'autocomplete="one-time-code"' in page
    http.post("/approve/login", data={"login": vol.id, "password": PASSWORD})
    page = http.get("/approve/2fa").text
    assert '<a href="/approve/perfil" aria-current=page>Mi perfil</a>' in page  # #124: the account lives in the profile
