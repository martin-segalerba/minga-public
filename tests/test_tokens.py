"""Token lifetime, rotation and read-only tokens (issue #9)."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from minga.api import create_app
from minga.db import Database
from minga.errors import Conflict, Forbidden, Invalid, NotFound
from minga.platform import Platform


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_main_tokens_expire_after_the_configured_lifetime(clock, tmp_path):
    p = Platform(Database(":memory:"), clock=clock, publish_dir=str(tmp_path), token_ttl_days=10)
    _, token = p.register_donor("Ana", None)
    assert p.authenticate(token).token_expires_at.startswith("2026-12-11")
    clock.advance(days=10)
    with pytest.raises(Forbidden, match="token expired on 2026-12-11"):
        p.authenticate(token)


def test_agent_tokens_expire_and_rotation_renews_them(world, clock):
    donor, pledge = world.donor()
    agent, token = world.agent(["writing"], donor=(donor, pledge))
    clock.advance(days=179)
    world.p.authenticate(token)
    clock.advance(days=2)
    with pytest.raises(Forbidden, match="agent token expired"):
        world.p.authenticate(token)
    new = world.p.rotate_agent_token(donor, agent.id)  # the volunteer's own token still works
    assert world.p.authenticate(new).id == agent.id


def test_rotate_my_token_kills_the_old_one(world):
    _, token = world.p.register_donor("Ana", None)
    ana = world.p.authenticate(token)
    out = world.p.rotate_my_token(ana)
    with pytest.raises(Forbidden, match="invalid token"):
        world.p.authenticate(token)
    assert world.p.authenticate(out["token"]).id == ana.id


def test_admin_reset_replaces_the_token_and_revokes_read_only_ones(world):
    _, token = world.p.register_donor("Ana", None)
    ana = world.p.authenticate(token)
    ro = world.p.create_scoped_token(ana, label="dashboard")
    with pytest.raises(Forbidden):
        world.p.reset_principal_token(ana, ana.id)
    out = world.p.reset_principal_token(world.admin_actor, ana.id)
    assert out["read_only_tokens_revoked"] == 1
    for old in (token, ro["token"]):
        with pytest.raises(Forbidden):
            world.p.authenticate(old)
    assert world.p.authenticate(out["token"]).id == ana.id


def test_read_only_tokens_have_limits_and_can_be_revoked(world, clock):
    _, token = world.p.register_donor("Ana", None)
    ana = world.p.authenticate(token)
    with pytest.raises(Invalid):
        world.p.create_scoped_token(ana, days=91)
    with pytest.raises(Invalid):
        world.p.create_scoped_token(ana, scope="full")
    ro = world.p.create_scoped_token(ana, label="reportes", days=7)
    ro_actor = world.p.authenticate(ro["token"])
    assert (ro_actor.scope, ro_actor.id) == ("read", ana.id)
    with pytest.raises(Forbidden, match="read-only"):
        world.p.create_scoped_token(ro_actor)  # a read-only token cannot mint more
    with pytest.raises(Forbidden, match="read-only"):
        world.p.rotate_my_token(ro_actor)
    clock.advance(days=8)
    with pytest.raises(Forbidden, match="read-only token expired"):
        world.p.authenticate(ro["token"])
    ro2 = world.p.create_scoped_token(ana)
    world.p.revoke_scoped_token(ana, ro2["id"])
    with pytest.raises(NotFound):
        world.p.revoke_scoped_token(ana, ro2["id"])
    with pytest.raises(Forbidden):
        world.p.authenticate(ro2["token"])
    assert [t["active"] for t in world.p.list_scoped_tokens(ana)] == [False, False]
    for _ in range(10):
        world.p.create_scoped_token(ana)
    with pytest.raises(Conflict):
        world.p.create_scoped_token(ana)


def test_api_read_only_token_cannot_write_and_expiry_header(world, clock):
    http = TestClient(create_app(world.p))
    _, token = world.p.register_donor("Ana", None)
    r = http.post("/me/tokens", json={"label": "panel", "days": 5}, headers=_bearer(token))
    assert r.status_code == 201
    ro = r.json()["token"]
    assert http.get("/me", headers=_bearer(ro)).json()["scope"] == "read"
    r = http.post("/pledges", json={"provider": "anthropic", "monthly_cap_usd": 5, "per_task_cap_usd": 1},
                  headers=_bearer(ro))
    assert r.status_code == 403 and "read-only" in r.text
    assert "X-Minga-Token-Expires" not in http.get("/me", headers=_bearer(token)).headers
    clock.advance(days=80)
    r = http.get("/me", headers=_bearer(token))
    assert r.json()["expires_soon"] is True and r.headers["X-Minga-Token-Expires"].startswith("2027-03-01")
    new = http.post("/me/rotate-token", headers=_bearer(token)).json()["token"]
    assert http.get("/me", headers=_bearer(token)).status_code == 403
    assert http.get("/me", headers=_bearer(new)).json()["expires_soon"] is False


def test_migration_gives_existing_tokens_a_lifetime(tmp_path):
    path = str(tmp_path / "old.db")
    db = Database(path)
    _, token = Platform(db, publish_dir=str(tmp_path)).register_donor("Ana", None)
    db.conn.execute("UPDATE principals SET token_expires_at=NULL")
    db.conn.execute("DELETE FROM schema_migrations WHERE version=5")
    db.conn.execute("DROP TABLE principal_tokens")
    db.conn.commit()
    db.conn.close()
    db2 = Database(path)  # runs migration 5 again
    exp = db2.conn.execute("SELECT token_expires_at FROM principals").fetchone()[0]
    assert exp and exp > "2026"
    Platform(db2, publish_dir=str(tmp_path)).authenticate(token)
    with pytest.raises(sqlite3.OperationalError):
        db2.conn.execute("ALTER TABLE principals ADD COLUMN token_expires_at TEXT")
