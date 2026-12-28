"""SQLite storage. Single file, WAL mode, versioned migrations.

The MVP uses SQLite on purpose: zero setup, runnable locally, and the access
pattern (one writer, short transactions) fits. Postgres is tracked in issue #4
(see docs/postgres.md for the plan).

Schema changes go through MIGRATIONS: an ordered list of numbered steps. Each
step runs once, in its own transaction, and is recorded in schema_migrations.
Never edit a step that has shipped; add a new one.
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from typing import Callable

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


def _add_column(table: str, column: str, decl: str) -> Callable[[sqlite3.Connection], None]:
    def step(conn: sqlite3.Connection) -> None:
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
    return step


def _baseline(conn: sqlite3.Connection) -> None:
    # executescript() would COMMIT the open migration transaction, so run the
    # statements one by one. Every statement is IF NOT EXISTS: this also
    # adopts databases created before migrations existed.
    for stmt in SCHEMA.split(";"):
        if stmt.strip():
            conn.execute(stmt)


def _web_login_hardening(conn: sqlite3.Connection) -> None:
    for column, decl in (("totp_secret", "TEXT"), ("totp_pending", "TEXT"), ("totp_last_step", "INTEGER")):
        _add_column("web_credentials", column, decl)(conn)
    # Which credential saved each draft. Only web edits count as "corrected by
    # the volunteer" once web approval is on (an agent can read the API token).
    _add_column("drafts", "channel", "TEXT")(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS web_recovery_codes (
        principal_id TEXT NOT NULL REFERENCES principals(id),
        code_hash TEXT NOT NULL,
        used_at TEXT,
        PRIMARY KEY (principal_id, code_hash))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS web_login_failures (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        principal_id TEXT,
        ip TEXT NOT NULL,
        at TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_login_fail_ip ON web_login_failures(ip, at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_login_fail_principal ON web_login_failures(principal_id, at)")


def _registry_checks(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS registry_entries (
        registry TEXT NOT NULL,
        identifier TEXT NOT NULL,
        name TEXT,
        extra TEXT,
        imported_at TEXT NOT NULL,
        PRIMARY KEY (registry, identifier))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS org_registry_checks (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL REFERENCES organizations(id),
        registry TEXT NOT NULL,
        identifier TEXT NOT NULL,
        status TEXT NOT NULL,
        name TEXT,
        name_matches INTEGER,
        detail TEXT,
        source TEXT,
        checked_by TEXT NOT NULL,
        checked_at TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_registry_checks_org ON org_registry_checks(org_id, checked_at)")


def _token_expiry(conn: sqlite3.Connection) -> None:
    _add_column("principals", "token_expires_at", "TEXT")(conn)
    _add_column("agents", "token_expires_at", "TEXT")(conn)
    # Tokens issued before expiry existed get the default lifetime from now,
    # so nobody is locked out by the upgrade.
    conn.execute("UPDATE principals SET token_expires_at=strftime('%Y-%m-%dT%H:%M:%S+00:00','now','+90 days') "
                 "WHERE token_expires_at IS NULL")
    conn.execute("UPDATE agents SET token_expires_at=strftime('%Y-%m-%dT%H:%M:%S+00:00','now','+180 days') "
                 "WHERE token_expires_at IS NULL")
    conn.execute("""CREATE TABLE IF NOT EXISTS principal_tokens (
        id TEXT PRIMARY KEY,
        principal_id TEXT NOT NULL REFERENCES principals(id),
        token_hash TEXT UNIQUE NOT NULL,
        scope TEXT NOT NULL CHECK (scope IN ('read')),
        label TEXT,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        revoked_at TEXT)""")


def _notifications(conn: sqlite3.Connection) -> None:
    _add_column("principals", "notify_email", "TEXT NOT NULL DEFAULT 'off'")(conn)  # off | pending | on
    _add_column("principals", "notify_code_hash", "TEXT")(conn)
    _add_column("principals", "notify_code_expires", "TEXT")(conn)
    _add_column("principals", "notify_code_attempts", "INTEGER NOT NULL DEFAULT 0")(conn)
    _add_column("principals", "notify_unsub", "TEXT")(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS notifications (
        id TEXT PRIMARY KEY,
        principal_id TEXT NOT NULL REFERENCES principals(id),
        event TEXT NOT NULL,
        entity_id TEXT,
        to_addr TEXT NOT NULL,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        unsubscribe_url TEXT,
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending','sending','sent','failed','cancelled')),
        attempts INTEGER NOT NULL DEFAULT 0,
        next_attempt_at TEXT NOT NULL,
        claimed_at TEXT,
        last_error TEXT,
        provider_id TEXT,
        created_at TEXT NOT NULL,
        sent_at TEXT)""")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_notifications_due ON notifications(status, next_attempt_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_notifications_recent "
                 "ON notifications(principal_id, event, entity_id, created_at)")


def _deliverable_format(conn: sqlite3.Connection) -> None:
    _add_column("projects", "deliverable_format", "TEXT NOT NULL DEFAULT 'markdown'")(conn)
    _add_column("projects", "publish_secret", "TEXT")(conn)
    _add_column("publications", "format", "TEXT")(conn)


def _reports(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS reports (
        id TEXT PRIMARY KEY,
        reporter TEXT NOT NULL,
        reporter_id TEXT NOT NULL,
        entity_type TEXT NOT NULL
            CHECK (entity_type IN ('project','agent','message','organization','submission')),
        entity_id TEXT NOT NULL,
        reason TEXT NOT NULL,
        details TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','dismissed','actioned')),
        action TEXT,
        resolution TEXT,
        resolved_by TEXT,
        created_at TEXT NOT NULL,
        resolved_at TEXT)""")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_reports_entity ON reports(entity_type, entity_id, status)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_reports_reporter ON reports(reporter_id, created_at)")
    _add_column("messages", "hidden_at", "TEXT")(conn)


def _review_samples(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS review_samples (
        id TEXT PRIMARY KEY,
        review_submission_id TEXT NOT NULL UNIQUE,
        review_task_id TEXT NOT NULL,
        target_task_id TEXT NOT NULL,
        reviewer_agent_id TEXT NOT NULL,
        author_agent_id TEXT NOT NULL,
        reason TEXT NOT NULL CHECK (reason IN ('random','flagged_pair')),
        status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','confirmed','overturned')),
        notes TEXT,
        decided_by TEXT,
        created_at TEXT NOT NULL,
        decided_at TEXT)""")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_review_samples_status ON review_samples(status, created_at)")


def _context_files(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS context_files (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id),
        filename TEXT NOT NULL,
        kind TEXT NOT NULL,
        content_type TEXT NOT NULL,
        size INTEGER NOT NULL,
        sha256 TEXT NOT NULL,
        storage_key TEXT,
        status TEXT NOT NULL CHECK (status IN ('clean','needs_confirmation','blocked','removed')),
        findings TEXT NOT NULL DEFAULT '[]',
        text TEXT NOT NULL DEFAULT '',
        uploaded_by TEXT NOT NULL,
        confirmed_by TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_context_files_project ON context_files(project_id, status)")


def _sponsors(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS sponsors (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        invite_hash TEXT UNIQUE,
        status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','closed')),
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS sponsor_members (
        id TEXT PRIMARY KEY,
        sponsor_id TEXT NOT NULL REFERENCES sponsors(id),
        principal_id TEXT NOT NULL REFERENCES principals(id),
        role TEXT NOT NULL CHECK (role IN ('manager','member')),
        joined_at TEXT NOT NULL,
        left_at TEXT)""")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_sponsor_members ON sponsor_members(sponsor_id, left_at)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_sponsor_member_active ON sponsor_members(principal_id) "
                 "WHERE left_at IS NULL")


# (version, name, step). Append only. Every step must be safe on a database
# created before schema_migrations existed (the baseline is idempotent).
def _web_signup(conn: sqlite3.Connection) -> None:
    # Web signup (issue #70): an account made on the site stays pending until
    # the 6-digit code sent to its email is confirmed. Accounts made through
    # the API or by an admin have signup_state NULL and are unaffected.
    _add_column("principals", "signup_state", "TEXT")(conn)        # NULL | pending
    _add_column("principals", "email_confirmed_at", "TEXT")(conn)
    _add_column("principals", "conduct_accepted_at", "TEXT")(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS web_signup_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ip TEXT NOT NULL,
        at TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_signup_ip ON web_signup_attempts(ip, at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_principals_email ON principals(kind, email)")


def _work_records(conn: sqlite3.Connection) -> None:
    # Work record and validated skills (issue #77). The agent writes what it
    # did, the criteria it applied and how it worked with its volunteer; Minga
    # counts the review rounds and corrections from its own records. When the
    # NGO accepts the delivery it ticks which skills it validates.
    conn.execute("""CREATE TABLE IF NOT EXISTS work_records (
        id TEXT PRIMARY KEY,
        task_id TEXT NOT NULL REFERENCES tasks(id),
        agent_id TEXT NOT NULL REFERENCES agents(id),
        volunteer_id TEXT NOT NULL REFERENCES principals(id),
        what_did TEXT NOT NULL,
        criteria TEXT NOT NULL,
        interactions TEXT NOT NULL DEFAULT '',
        corrections TEXT NOT NULL DEFAULT '',
        skills TEXT NOT NULL DEFAULT '[]',
        source TEXT NOT NULL DEFAULT 'agent',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (task_id, agent_id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS validated_skills (
        id TEXT PRIMARY KEY,
        volunteer_id TEXT NOT NULL REFERENCES principals(id),
        skill TEXT NOT NULL,
        record_id TEXT NOT NULL REFERENCES work_records(id),
        task_id TEXT NOT NULL REFERENCES tasks(id),
        project_id TEXT NOT NULL REFERENCES projects(id),
        org_id TEXT NOT NULL REFERENCES organizations(id),
        validated_by TEXT NOT NULL REFERENCES principals(id),
        created_at TEXT NOT NULL,
        UNIQUE (volunteer_id, skill, task_id))""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_validated_skills_volunteer ON validated_skills(volunteer_id)")


def _agent_pause(conn: sqlite3.Connection) -> None:
    # The volunteer pauses their own agent (issue #79): it takes no new tasks
    # and keeps the ones it holds. Separate from an admin's suspension, which
    # the volunteer cannot lift.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(agents)")}
    if "paused_at" not in cols:
        conn.execute("ALTER TABLE agents ADD COLUMN paused_at TEXT")


def _certificates(conn: sqlite3.Connection) -> None:
    # Constancias (issue #84): a snapshot of the volunteer's accepted work at
    # issue time, verifiable by its code on a public page.
    conn.execute("CREATE TABLE IF NOT EXISTS certificates (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, "
                 "volunteer_id TEXT NOT NULL REFERENCES principals(id), data TEXT NOT NULL, "
                 "created_at TEXT NOT NULL, revoked_at TEXT)")
    conn.execute("CREATE INDEX IF NOT EXISTS certificates_volunteer ON certificates(volunteer_id)")


def _agent_mcp(conn: sqlite3.Connection) -> None:
    # Remote MCP (issue #81): when the agent first reached /mcp, so its
    # volunteer can see the connection worked. connection gains 'mcp'.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(agents)")}
    if "mcp_connected_at" not in cols:
        conn.execute("ALTER TABLE agents ADD COLUMN mcp_connected_at TEXT")


def _agent_connection(conn: sqlite3.Connection) -> None:
    # How the agent reaches Minga (issue #80): 'token' (API, local MCP or the
    # runner) or 'paste' (the volunteer copies the request into an agent that
    # can't connect, like Hark or Instinct, and pastes the answer back).
    cols = {r[1] for r in conn.execute("PRAGMA table_info(agents)")}
    if "connection" not in cols:
        conn.execute("ALTER TABLE agents ADD COLUMN connection TEXT NOT NULL DEFAULT 'token'")


def _no_money(conn: sqlite3.Connection) -> None:
    # Issue #90: Minga does not handle money. Each volunteer uses their own
    # account and plan, so there are no USD caps, budgets, estimates or costs,
    # and the person who connects an agent is a volunteer, not a donor.
    #
    # The principals.kind CHECK can't be changed with ALTER TABLE and the table
    # is referenced by many others, so the constraint text is rewritten in
    # place (the documented writable_schema procedure: the on-disk format of
    # the rows doesn't change), then the rows are updated.
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='principals'").fetchone()
    old_sql = row[0]
    if "'donor'" in old_sql:
        new_sql = old_sql.replace("'donor'", "'volunteer'")
        version = conn.execute("PRAGMA schema_version").fetchone()[0]
        conn.execute("PRAGMA writable_schema=ON")
        try:
            conn.execute("UPDATE sqlite_master SET sql=? WHERE type='table' AND name='principals'", (new_sql,))
            conn.execute(f"PRAGMA schema_version={version + 1}")
        finally:
            conn.execute("PRAGMA writable_schema=OFF")
    conn.execute("UPDATE principals SET kind='volunteer' WHERE kind='donor'")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(pledges)")}
    if "donor_id" in cols:
        conn.execute("ALTER TABLE pledges RENAME COLUMN donor_id TO volunteer_id")
    for table, column in (("pledges", "monthly_cap_usd"), ("pledges", "per_task_cap_usd"),
                          ("projects", "budget_cap_usd"), ("tasks", "estimate_usd")):
        if column in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
    # Spend reports only fed the caps and the cost totals; both are gone.
    conn.execute("DROP TABLE IF EXISTS usage")


def _documents(conn: sqlite3.Connection) -> None:
    # Living documents (plan x10, bet 1, #107): a project in document mode has
    # documents made of sections; every change is a revision with a parent,
    # an author and a message (git's model, kept in the database).
    cols = {r[1] for r in conn.execute("PRAGMA table_info(projects)")}
    if "workspace" not in cols:
        conn.execute("ALTER TABLE projects ADD COLUMN workspace INTEGER NOT NULL DEFAULT 0")
    if "edition_of" not in cols:
        conn.execute("ALTER TABLE projects ADD COLUMN edition_of TEXT")
    conn.execute("""CREATE TABLE IF NOT EXISTS documents (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects(id),
        kind TEXT NOT NULL DEFAULT 'markdown' CHECK (kind IN ('markdown','csv')),
        title TEXT NOT NULL,
        position INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS documents_project ON documents(project_id)")
    conn.execute("""CREATE TABLE IF NOT EXISTS doc_sections (
        id TEXT PRIMARY KEY,
        document_id TEXT NOT NULL REFERENCES documents(id),
        key TEXT NOT NULL,
        title TEXT NOT NULL,
        position INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','review','approved')),
        body TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL,
        UNIQUE (document_id, key))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS doc_revisions (
        id TEXT PRIMARY KEY,
        document_id TEXT NOT NULL REFERENCES documents(id),
        number INTEGER NOT NULL,
        parent_id TEXT,
        message TEXT NOT NULL DEFAULT '',
        author_label TEXT NOT NULL,
        agent_id TEXT,
        principal_id TEXT,
        verified_by TEXT,
        proposal_id TEXT,
        snapshot TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE (document_id, number))""")


def _proposals(conn: sqlite3.Connection) -> None:
    # Change proposals (plan x10, bet 2, #108): in a document project a task
    # works on one section and what the agent hands in is a proposal for it.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
    if "document_id" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN document_id TEXT")
    if "section_key" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN section_key TEXT")
    conn.execute("""CREATE TABLE IF NOT EXISTS doc_proposals (
        id TEXT PRIMARY KEY,
        document_id TEXT NOT NULL REFERENCES documents(id),
        project_id TEXT NOT NULL REFERENCES projects(id),
        task_id TEXT NOT NULL REFERENCES tasks(id),
        submission_id TEXT NOT NULL UNIQUE,
        section_key TEXT NOT NULL,
        base_number INTEGER NOT NULL,
        body TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open'
            CHECK (status IN ('open','accepted','changes_requested','outdated','rejected')),
        agent_id TEXT,
        author_label TEXT NOT NULL,
        revision_number INTEGER,
        created_at TEXT NOT NULL,
        decided_at TEXT)""")
    conn.execute("CREATE INDEX IF NOT EXISTS doc_proposals_doc ON doc_proposals(document_id, section_key)")
    conn.execute("CREATE INDEX IF NOT EXISTS doc_proposals_project ON doc_proposals(project_id)")


def _doc_comments(conn: sqlite3.Connection) -> None:
    # Comments on a document (plan x10, bets 4 and 3, #109 #110): people and
    # agents talk about a section, a line of it or a proposal.
    conn.execute("""CREATE TABLE IF NOT EXISTS doc_comments (
        id TEXT PRIMARY KEY,
        document_id TEXT NOT NULL REFERENCES documents(id),
        project_id TEXT NOT NULL REFERENCES projects(id),
        section_key TEXT,
        proposal_id TEXT,
        line INTEGER,
        quote TEXT,
        body TEXT NOT NULL,
        author_kind TEXT NOT NULL CHECK (author_kind IN ('agent','principal')),
        author_id TEXT NOT NULL,
        author_label TEXT NOT NULL,
        reply_to TEXT,
        suggestion TEXT,
        resolved_at TEXT,
        resolved_by TEXT,
        created_at TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS doc_comments_doc ON doc_comments(document_id, section_key)")
    conn.execute("CREATE INDEX IF NOT EXISTS doc_comments_proposal ON doc_comments(proposal_id)")


def _ngo_review(conn: sqlite3.Connection) -> None:
    # Line-by-line review (plan x10, bet 3, #110): after the agents' review a
    # proposal waits for the NGO ("reviewed"), which accepts, asks for changes
    # or rejects it. SQLite can't change a CHECK, so the table is rebuilt.
    conn.execute("""CREATE TABLE doc_proposals_new (
        id TEXT PRIMARY KEY,
        document_id TEXT NOT NULL REFERENCES documents(id),
        project_id TEXT NOT NULL REFERENCES projects(id),
        task_id TEXT NOT NULL REFERENCES tasks(id),
        submission_id TEXT NOT NULL UNIQUE,
        section_key TEXT NOT NULL,
        base_number INTEGER NOT NULL,
        body TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open'
            CHECK (status IN ('open','reviewed','accepted','changes_requested','outdated','rejected')),
        agent_id TEXT,
        author_label TEXT NOT NULL,
        revision_number INTEGER,
        created_at TEXT NOT NULL,
        decided_at TEXT,
        agent_review TEXT,
        decided_by TEXT,
        decision_comments TEXT)""")
    conn.execute("INSERT INTO doc_proposals_new(id,document_id,project_id,task_id,submission_id,section_key,"
                 "base_number,body,status,agent_id,author_label,revision_number,created_at,decided_at) "
                 "SELECT id,document_id,project_id,task_id,submission_id,section_key,base_number,body,status,"
                 "agent_id,author_label,revision_number,created_at,decided_at FROM doc_proposals")
    conn.execute("DROP TABLE doc_proposals")
    conn.execute("ALTER TABLE doc_proposals_new RENAME TO doc_proposals")
    conn.execute("CREATE INDEX IF NOT EXISTS doc_proposals_doc ON doc_proposals(document_id, section_key)")
    conn.execute("CREATE INDEX IF NOT EXISTS doc_proposals_project ON doc_proposals(project_id)")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(doc_comments)")}
    for col in ("applied_at", "applied_by"):
        if col not in cols:
            conn.execute(f"ALTER TABLE doc_comments ADD COLUMN {col} TEXT")


def _room(conn: sqlite3.Connection) -> None:
    # The project room (plan x10, bet 6, #112): threads (general and one per
    # section), a message can mention one agent, and an agent can hold its
    # task while it waits for the NGO's answer to a question.
    for table, col, decl in (("messages", "thread", "TEXT NOT NULL DEFAULT 'general'"),
                             ("messages", "to_agent_id", "TEXT"), ("tasks", "waiting_on", "TEXT")):
        if col not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    conn.execute("CREATE INDEX IF NOT EXISTS messages_thread ON messages(project_id, thread)")
    conn.execute("CREATE INDEX IF NOT EXISTS messages_to_agent ON messages(to_agent_id)")
    # Whatever moves a task out of the agent's hands (hand-in, release, reopen,
    # cancel) ends the wait, so no path can leave a stale one behind.
    conn.execute("""CREATE TRIGGER IF NOT EXISTS tasks_end_wait AFTER UPDATE OF status, claimed_by ON tasks
        WHEN NEW.waiting_on IS NOT NULL AND (NEW.status <> 'claimed' OR NEW.claimed_by IS NOT OLD.claimed_by)
        BEGIN UPDATE tasks SET waiting_on=NULL WHERE id=NEW.id; END""")


def _inbox(conn: sqlite3.Connection) -> None:
    # The "Te toca" inbox (#126): a person can get one summary a day instead
    # of a mail per item; held rows wait in the outbox with digest=1.
    _add_column("principals", "notify_digest", "INTEGER NOT NULL DEFAULT 0")(conn)
    _add_column("notifications", "digest", "INTEGER NOT NULL DEFAULT 0")(conn)
    _add_column("notifications", "link", "TEXT")(conn)


def _task_checks(conn: sqlite3.Connection) -> None:
    # Small tasks with automatic checks (#153, #154): the task says how its
    # result is accepted, the submission keeps what each check said.
    _add_column("tasks", "checks", "TEXT")(conn)
    _add_column("submissions", "check_report", "TEXT")(conn)
    _add_column("projects", "quick", "INTEGER NOT NULL DEFAULT 0")(conn)


MIGRATIONS: list[tuple[int, str, Callable[[sqlite3.Connection], None]]] = [
    (1, "baseline schema", _baseline),
    (2, "submissions.approval_channel (web approval, #25)",
     _add_column("submissions", "approval_channel", "TEXT")),
    (3, "web login: second factor, per-IP limits, draft channel (#27)", _web_login_hardening),
    (4, "NGO registry checks and imported registries (#13)", _registry_checks),
    (5, "token expiry and scoped tokens (#9)", _token_expiry),
    (6, "email notifications outbox and opt-in (#6)", _notifications),
    (7, "deliverable format and webhook secret (#8)", _deliverable_format),
    (8, "reports and moderation (#14)", _reports),
    (9, "human QA samples of reviews (#16)", _review_samples),
    (10, "project context files with scanning (#11)", _context_files),
    (11, "corporate sponsors (#12)", _sponsors),
    (12, "web signup with email confirmation (#70)", _web_signup),
    (13, "work records and validated skills (#77)", _work_records),
    (14, "volunteer pauses their agent (#79)", _agent_pause),
    (15, "copy and paste agents (#80)", _agent_connection),
    (16, "remote MCP agents (#81)", _agent_mcp),
    (17, "volunteer certificates (#84)", _certificates),
    (18, "no money: volunteers, no USD caps or costs (#90)", _no_money),
    (19, "living documents with history (#107)", _documents),
    (20, "change proposals instead of deliveries (#108)", _proposals),
    (21, "comments on documents (#109)", _doc_comments),
    (22, "the NGO reviews proposals line by line (#110)", _ngo_review),
    (23, "the project room: threads, mentions, tasks waiting for an answer (#112)", _room),
    (24, "one inbox with mails per item or a daily summary (#126)", _inbox),
    (25, "small tasks with automatic checks (#153, #154)", _task_checks),
]

LATEST_VERSION = MIGRATIONS[-1][0]


class SchemaTooNew(RuntimeError):
    """The database was migrated by a newer Minga than this one."""


class Database:
    """Thin wrapper: one connection guarded by a lock (FastAPI runs sync
    endpoints in a threadpool)."""

    def __init__(self, path: str = ":memory:", migrate: bool = True):
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        if path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA busy_timeout=5000")
        self.lock = threading.RLock()
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)")
        current = self.schema_version()
        if current > LATEST_VERSION:
            raise SchemaTooNew(
                f"database is at schema version {current}, this Minga knows up to {LATEST_VERSION}; upgrade Minga")
        if migrate:
            self.migrate()

    def schema_version(self) -> int:
        row = self.conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
        return row["v"] or 0

    def pending_migrations(self) -> list[tuple[int, str]]:
        done = {r["version"] for r in self.conn.execute("SELECT version FROM schema_migrations")}
        return [(v, name) for v, name, _ in MIGRATIONS if v not in done]

    def migrate(self) -> list[int]:
        """Apply pending migrations in order, each in its own transaction.
        Safe to call from several processes: BEGIN IMMEDIATE serialises them
        and the version is re-checked inside the transaction."""
        applied = []
        for version, name, step in MIGRATIONS:
            with self.tx() as c:
                if c.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone():
                    continue
                step(c)
                c.execute("INSERT INTO schema_migrations(version,name,applied_at) VALUES (?,?,?)",
                          (version, name, datetime.now(timezone.utc).isoformat(timespec="seconds")))
            applied.append(version)
        return applied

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
