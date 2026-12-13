"""SQLite storage. Single file, WAL mode, schema created on connect.

The MVP uses SQLite on purpose: zero setup, runnable locally, and the access
pattern (one writer, short transactions) fits. Postgres is tracked as a
roadmap item (see docs/roadmap.md).
"""
from __future__ import annotations

import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS principals (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('admin','ngo_member','donor')),
    name TEXT NOT NULL,
    email TEXT,
    org_id TEXT,
    token_hash TEXT UNIQUE NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS organizations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT NOT NULL,
    legal_id TEXT,
    website TEXT,
    mission TEXT,
    causes TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','verified','rejected','suspended')),
    verification_notes TEXT,
    verified_by TEXT,
    verified_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pledges (
    id TEXT PRIMARY KEY,
    donor_id TEXT NOT NULL REFERENCES principals(id),
    provider TEXT NOT NULL,
    monthly_cap_usd REAL NOT NULL,
    per_task_cap_usd REAL NOT NULL,
    causes TEXT NOT NULL DEFAULT '[]',
    org_allowlist TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused','revoked')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    operator_id TEXT NOT NULL REFERENCES principals(id),
    pledge_id TEXT NOT NULL REFERENCES pledges(id),
    name TEXT NOT NULL,
    capabilities TEXT NOT NULL DEFAULT '[]',
    model TEXT,
    max_concurrent INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
    accepted_code_of_conduct INTEGER NOT NULL DEFAULT 0,
    dpa_accepted INTEGER NOT NULL DEFAULT 0,
    reputation REAL NOT NULL DEFAULT 50,
    supervision TEXT NOT NULL DEFAULT 'supervised' CHECK (supervision IN ('supervised','autonomous')),
    token_hash TEXT UNIQUE NOT NULL,
    last_seen_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    title TEXT NOT NULL,
    brief TEXT NOT NULL,
    deliverable_type TEXT NOT NULL,
    cause TEXT,
    sensitivity TEXT NOT NULL DEFAULT 'public'
        CHECK (sensitivity IN ('public','internal','personal_data')),
    publish_target TEXT NOT NULL DEFAULT '{"kind":"filesystem"}',
    output_license TEXT NOT NULL DEFAULT 'CC-BY-4.0',
    budget_cap_usd REAL NOT NULL DEFAULT 50,
    require_human_verified INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN (
        'draft','planning','plan_review','in_progress','awaiting_approval',
        'approved','published','cancelled')),
    plan TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    kind TEXT NOT NULL CHECK (kind IN ('plan','execute','review','integrate')),
    title TEXT NOT NULL,
    instructions TEXT NOT NULL,
    required_skills TEXT NOT NULL DEFAULT '[]',
    depends_on TEXT NOT NULL DEFAULT '[]',
    reviews_task_id TEXT,
    reviews_submission_id TEXT,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN (
        'blocked','open','claimed','submitted','in_review','accepted',
        'escalated','cancelled')),
    estimate_usd REAL NOT NULL DEFAULT 1,
    claimed_by TEXT,
    lease_expires_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    excluded_operators TEXT NOT NULL DEFAULT '[]',
    version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id);
CREATE TABLE IF NOT EXISTS submissions (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    agent_id TEXT NOT NULL REFERENCES agents(id),
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    notes TEXT,
    verdict TEXT,
    verified_by TEXT,
    human_edited INTEGER NOT NULL DEFAULT 0,
    approval_channel TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS drafts (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    agent_id TEXT NOT NULL REFERENCES agents(id),
    author_kind TEXT NOT NULL CHECK (author_kind IN ('agent','volunteer')),
    author_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    content TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (task_id, agent_id, version)
);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    task_id TEXT,
    author_kind TEXT NOT NULL,
    author_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('note','question','answer','handoff','blocker','decision')),
    body TEXT NOT NULL,
    reply_to TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    pledge_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    principal_id TEXT NOT NULL,
    stage TEXT NOT NULL CHECK (stage IN ('plan','delivery')),
    decision TEXT NOT NULL CHECK (decision IN ('approve','request_changes','reject')),
    comments TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS publications (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    target TEXT NOT NULL,
    location TEXT NOT NULL,
    manifest_hash TEXT NOT NULL,
    published_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    data TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);
-- Volunteer web approval (issue #25): a login separate from the API token,
-- so an agent that can read the volunteer's files still cannot approve.
CREATE TABLE IF NOT EXISTS web_credentials (
    principal_id TEXT PRIMARY KEY REFERENCES principals(id),
    password_hash TEXT NOT NULL,
    enrolled_at TEXT NOT NULL,
    failed_logins INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT
);
CREATE TABLE IF NOT EXISTS web_sessions (
    token_hash TEXT PRIMARY KEY,
    principal_id TEXT NOT NULL REFERENCES principals(id),
    csrf TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approval_requests (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    agent_id TEXT NOT NULL REFERENCES agents(id),
    volunteer_id TEXT NOT NULL REFERENCES principals(id),
    draft_version INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','approved','changes_requested','superseded')),
    feedback TEXT,
    decided_via TEXT,
    created_at TEXT NOT NULL,
    decided_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_approval_task ON approval_requests(task_id);
"""

# Columns added after a table first shipped. CREATE TABLE IF NOT EXISTS does
# not touch an existing table, so add them to older database files here.
LATE_COLUMNS = [
    ("submissions", "approval_channel", "TEXT"),
]


class Database:
    """Thin wrapper: one connection guarded by a lock (FastAPI runs sync
    endpoints in a threadpool)."""

    def __init__(self, path: str = ":memory:"):
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        for table, column, decl in LATE_COLUMNS:
            cols = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
        self.lock = threading.RLock()

    def tx(self):
        return _Tx(self)


class _Tx:
    """Serialised write transaction (BEGIN IMMEDIATE)."""

    def __init__(self, db: Database):
        self.db = db

    def __enter__(self):
        self.db.lock.acquire()
        self.db.conn.execute("BEGIN IMMEDIATE")
        return self.db.conn

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.db.conn.execute("COMMIT")
            else:
                self.db.conn.execute("ROLLBACK")
        finally:
            self.db.lock.release()
        return False
