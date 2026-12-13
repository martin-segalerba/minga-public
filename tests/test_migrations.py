"""Versioned migrations and the lease sweeper (issue #4, local part)."""
import json
import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from minga import db as dbmod
from minga.api import create_app
from minga.cli import main
from minga.db import LATEST_VERSION, Database, SchemaTooNew


def _claimed_task(world):
    _, member = world.org()
    world.manual_project(member)
    agent, _ = world.agent(["writing"])
    task = world.p.available_tasks(agent)[0]
    world.p.claim(agent, task["id"])
    return task


def test_fresh_database_is_at_latest_version():
    database = Database(":memory:")
    assert database.schema_version() == LATEST_VERSION
    assert database.pending_migrations() == []
    assert database.migrate() == []  # idempotent


def test_pre_migration_database_is_adopted(tmp_path):
    """A file created before schema_migrations existed (no version table,
    no approval_channel) is brought to the latest version without data loss."""
    path = str(tmp_path / "legacy.db")
    conn = sqlite3.connect(path)
    conn.executescript(dbmod.SCHEMA.replace("    approval_channel TEXT,\n", ""))
    conn.execute("INSERT INTO principals(id,kind,name,token_hash,created_at) VALUES ('p1','donor','Ana','h','t')")
    conn.commit()
    conn.close()
    database = Database(path)
    assert database.schema_version() == LATEST_VERSION
    cols = {r["name"] for r in database.conn.execute("PRAGMA table_info(submissions)")}
    assert "approval_channel" in cols
    assert database.conn.execute("SELECT name FROM principals WHERE id='p1'").fetchone()["name"] == "Ana"


def test_migrate_false_reports_pending_and_migrate_applies(tmp_path):
    path = str(tmp_path / "m.db")
    database = Database(path, migrate=False)
    assert [v for v, _ in database.pending_migrations()] == [v for v, _, _ in dbmod.MIGRATIONS]
    assert database.migrate() == [v for v, _, _ in dbmod.MIGRATIONS]
    assert Database(path).schema_version() == LATEST_VERSION


def test_failed_migration_rolls_back_and_is_retried(tmp_path, monkeypatch):
    path = str(tmp_path / "f.db")
    Database(path)

    def broken(conn):
        conn.execute("CREATE TABLE half_done (id INTEGER)")
        raise RuntimeError("boom")

    monkeypatch.setattr(dbmod, "MIGRATIONS", dbmod.MIGRATIONS + [(LATEST_VERSION + 1, "broken", broken)])
    monkeypatch.setattr(dbmod, "LATEST_VERSION", LATEST_VERSION + 1)
    with pytest.raises(RuntimeError):
        Database(path)
    database = Database(path, migrate=False)
    assert database.schema_version() == LATEST_VERSION
    assert database.conn.execute("SELECT name FROM sqlite_master WHERE name='half_done'").fetchone() is None


def test_newer_database_is_refused(tmp_path):
    path = str(tmp_path / "n.db")
    database = Database(path)
    database.conn.execute("INSERT INTO schema_migrations VALUES (?, 'from the future', 't')", (LATEST_VERSION + 5,))
    with pytest.raises(SchemaTooNew):
        Database(path)


def test_sweep_releases_expired_leases_and_web_sessions(world, clock):
    task = _claimed_task(world)
    world.p.db.conn.execute(
        "INSERT INTO web_sessions VALUES ('h', ?, 'c', 't', ?)",
        (world.admin_actor.id, "2026-12-01T00:00:00+00:00"))
    assert world.p.sweep() == {"leases_released": 0, "web_sessions_deleted": 1,
                              "notifications_sent": 0, "notifications_failed": 0}
    clock.advance(minutes=16)
    assert world.p.sweep()["leases_released"] == 1
    row = world.p.db.conn.execute("SELECT status, claimed_by FROM tasks WHERE id=?", (task["id"],)).fetchone()
    assert (row["status"], row["claimed_by"]) == ("open", None)


def test_background_sweeper_runs_while_the_app_is_up(world, clock):
    task = _claimed_task(world)
    clock.advance(minutes=16)
    with TestClient(create_app(world.p, sweep_seconds=0.02)):
        deadline = time.time() + 3
        while time.time() < deadline:
            status = world.p.db.conn.execute("SELECT status FROM tasks WHERE id=?", (task["id"],)).fetchone()[0]
            if status == "open":
                break
            time.sleep(0.02)
    assert status == "open"


def test_cli_db_status_migrate_and_sweep(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MINGA_DB", str(tmp_path / "cli.db"))
    monkeypatch.setenv("MINGA_PUBLISH_DIR", str(tmp_path / "pub"))
    Database(str(tmp_path / "cli.db"), migrate=False)
    assert main(["db", "status"]) == 1
    assert "pending" in capsys.readouterr().out
    assert main(["db", "migrate"]) == 0
    out = capsys.readouterr().out
    assert f"schema version {LATEST_VERSION} of {LATEST_VERSION}; pending: none" in out
    assert main(["sweep"]) == 0
    assert json.loads(capsys.readouterr().out.strip()) == {"leases_released": 0, "web_sessions_deleted": 0,
                                                         "notifications_sent": 0, "notifications_failed": 0}


def test_expiry_skips_a_task_renewed_after_the_read(world, clock):
    """The sweeper reads expired leases, then updates: a heartbeat in between
    must win, with no reputation penalty."""
    task = _claimed_task(world)
    clock.advance(minutes=16)
    p = world.p
    real_all = p._all

    def all_then_renew(sql, params=()):
        rows = real_all(sql, params)
        if "lease_expires_at <" in sql:
            p.db.conn.execute("UPDATE tasks SET lease_expires_at='2999-01-01T00:00:00+00:00' WHERE id=?",
                              (task["id"],))
        return rows

    p._all = all_then_renew
    assert p.expire_leases() == 0
    assert p.db.conn.execute("SELECT status FROM tasks WHERE id=?", (task["id"],)).fetchone()[0] == "claimed"
    assert p.db.conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='task.lease_expired'").fetchone()[0] == 0
