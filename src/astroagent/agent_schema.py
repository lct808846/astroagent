"""V2.7 autonomous agent persistence schema: tenant data + minimal public scheduling indexes."""

from __future__ import annotations

import re

from psycopg import sql

V27_SCHEMA_VERSION = "1"
TENANT_NS_RE = re.compile(r"^aa_[0-9a-f]{32}$")

PUBLIC_AGENT_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS public.agent_run_queue (
        run_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        user_namespace TEXT NOT NULL,
        conversation_id TEXT NOT NULL,
        project_id TEXT,
        state TEXT NOT NULL CHECK (
            state IN (
                'queued', 'running', 'waiting_input', 'waiting_approval',
                'waiting_job', 'pausing', 'paused', 'cancelling', 'done'
            )
        ),
        priority INTEGER NOT NULL DEFAULT 0,
        lease_generation INTEGER NOT NULL DEFAULT 0,
        lease_until TIMESTAMPTZ,
        heartbeat_at TIMESTAMPTZ,
        next_wakeup_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_run_queue_dispatch
        ON public.agent_run_queue (state, priority DESC, next_wakeup_at ASC)
        WHERE state IN ('queued', 'running', 'waiting_job', 'pausing', 'cancelling')
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_run_queue_user
        ON public.agent_run_queue (user_id, state)
    """,
    """
    CREATE TABLE IF NOT EXISTS public.agent_schedule_index (
        schedule_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        user_namespace TEXT NOT NULL,
        project_id TEXT NOT NULL,
        enabled BOOLEAN NOT NULL DEFAULT TRUE,
        next_run_at TIMESTAMPTZ NOT NULL,
        lease_until TIMESTAMPTZ,
        consecutive_failures INTEGER NOT NULL DEFAULT 0,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_schedule_index_due
        ON public.agent_schedule_index (enabled, next_run_at)
        WHERE enabled = TRUE
    """,
)

TENANT_AGENT_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS agent_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_runs (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        project_id TEXT,
        turn_id TEXT,
        parent_run_id TEXT,
        client_request_id TEXT NOT NULL,
        mode TEXT NOT NULL,
        autonomy_level TEXT NOT NULL,
        state TEXT NOT NULL,
        goal TEXT NOT NULL,
        constraint_version INTEGER NOT NULL DEFAULT 1,
        plan_version INTEGER NOT NULL DEFAULT 0,
        lease_generation INTEGER NOT NULL DEFAULT 0,
        last_seq BIGINT NOT NULL DEFAULT 0,
        unread BOOLEAN NOT NULL DEFAULT FALSE,
        record TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        UNIQUE (conversation_id, client_request_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_runs_conversation
        ON agent_runs (conversation_id, created_at DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_runs_project
        ON agent_runs (project_id, created_at DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_runs_state
        ON agent_runs (state, updated_at DESC)
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_steps (
        run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
        id TEXT NOT NULL,
        ordinal INTEGER NOT NULL,
        plan_version INTEGER NOT NULL DEFAULT 1,
        kind TEXT NOT NULL,
        action TEXT NOT NULL,
        title TEXT NOT NULL,
        target TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL,
        current_attempt INTEGER NOT NULL DEFAULT 0,
        record TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (run_id, id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_steps_order
        ON agent_steps (run_id, ordinal ASC)
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_attempts (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
        step_id TEXT NOT NULL,
        attempt INTEGER NOT NULL,
        idempotency_key TEXT NOT NULL,
        status TEXT NOT NULL,
        tool_name TEXT NOT NULL DEFAULT '',
        tool_version TEXT NOT NULL DEFAULT '',
        external_job_id TEXT,
        duration_ms INTEGER,
        record TEXT NOT NULL,
        started_at TEXT NOT NULL,
        ended_at TEXT,
        UNIQUE (run_id, step_id, attempt),
        UNIQUE (run_id, idempotency_key)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_attempts_step
        ON agent_attempts (run_id, step_id, attempt ASC)
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_events (
        run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
        seq BIGINT NOT NULL,
        event_type TEXT NOT NULL,
        step_id TEXT,
        attempt INTEGER,
        summary TEXT NOT NULL DEFAULT '',
        payload TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (run_id, seq)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_checkpoints (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
        seq BIGINT NOT NULL,
        constraint_version INTEGER NOT NULL DEFAULT 1,
        plan_version INTEGER NOT NULL DEFAULT 0,
        record TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_checkpoints_run
        ON agent_checkpoints (run_id, seq DESC)
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_controls (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
        control_request_id TEXT NOT NULL,
        action TEXT NOT NULL,
        expected_version INTEGER,
        status TEXT NOT NULL DEFAULT 'pending',
        record TEXT NOT NULL,
        created_at TEXT NOT NULL,
        applied_at TEXT,
        UNIQUE (run_id, control_request_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_controls_run
        ON agent_controls (run_id, created_at ASC)
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_approvals (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
        step_id TEXT NOT NULL,
        tool_name TEXT NOT NULL,
        tool_version TEXT NOT NULL DEFAULT '',
        arguments_sha256 TEXT NOT NULL,
        target_version TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        decision_by TEXT,
        record TEXT NOT NULL,
        created_at TEXT NOT NULL,
        decided_at TEXT,
        expires_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_approvals_run
        ON agent_approvals (run_id, status, created_at ASC)
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_run_artifacts (
        id TEXT PRIMARY KEY,
        run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
        step_id TEXT,
        attempt INTEGER,
        kind TEXT NOT NULL,
        path TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1,
        sha256 TEXT NOT NULL DEFAULT '',
        size_bytes BIGINT NOT NULL DEFAULT 0,
        mime_type TEXT NOT NULL DEFAULT 'text/plain',
        record TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_run_artifacts_run
        ON agent_run_artifacts (run_id, created_at ASC)
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_run_logs (
        run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
        log_seq BIGINT NOT NULL,
        step_id TEXT,
        attempt INTEGER,
        stream TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (run_id, log_seq)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_run_logs_step
        ON agent_run_logs (run_id, step_id, log_seq ASC)
    """,
    """
    CREATE TABLE IF NOT EXISTS workspace_files (
        id TEXT PRIMARY KEY,
        scope_kind TEXT NOT NULL,
        scope_id TEXT NOT NULL,
        path TEXT NOT NULL,
        current_version INTEGER NOT NULL DEFAULT 1,
        deleted BOOLEAN NOT NULL DEFAULT FALSE,
        record TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (scope_kind, scope_id, path)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_workspace_files_scope
        ON workspace_files (scope_kind, scope_id, deleted, path)
    """,
    """
    CREATE TABLE IF NOT EXISTS workspace_file_versions (
        id TEXT PRIMARY KEY,
        file_id TEXT NOT NULL REFERENCES workspace_files(id) ON DELETE CASCADE,
        version INTEGER NOT NULL,
        base_version INTEGER NOT NULL DEFAULT 0,
        sha256 TEXT NOT NULL,
        size_bytes BIGINT NOT NULL DEFAULT 0,
        mime_type TEXT NOT NULL DEFAULT 'text/plain',
        run_id TEXT,
        step_id TEXT,
        author_kind TEXT NOT NULL DEFAULT 'user',
        author_id TEXT,
        record TEXT NOT NULL,
        content_text TEXT,
        blob_key TEXT,
        created_at TEXT NOT NULL,
        UNIQUE (file_id, version)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_schedules (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        conversation_id TEXT,
        name TEXT NOT NULL,
        enabled BOOLEAN NOT NULL DEFAULT FALSE,
        timezone TEXT NOT NULL DEFAULT 'UTC',
        cadence TEXT NOT NULL,
        next_run_at TEXT,
        last_run_id TEXT,
        record TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_schedules_project
        ON agent_schedules (project_id, updated_at DESC)
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_deliveries (
        id TEXT PRIMARY KEY,
        schedule_id TEXT NOT NULL REFERENCES agent_schedules(id) ON DELETE CASCADE,
        scheduled_for_utc TEXT NOT NULL,
        run_id TEXT,
        report_version INTEGER NOT NULL DEFAULT 1,
        notification_key TEXT NOT NULL,
        status TEXT NOT NULL,
        record TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE (schedule_id, scheduled_for_utc)
    )
    """,
)


def control_plane_ready(db) -> bool:
    row = db.execute(
        "SELECT to_regclass('public.agent_run_queue') AS q, "
        "to_regclass('public.agent_schedule_index') AS s"
    ).fetchone()
    return bool(row and row["q"] and row["s"])


def install_v27_control_plane(db) -> bool:
    """Idempotently install V2.7 public scheduling tables. Returns True if newly installed."""
    existed = control_plane_ready(db)
    for stmt in PUBLIC_AGENT_DDL:
        db.execute(stmt)
    db.execute(
        "INSERT INTO public.auth_meta(key, value) VALUES ('v27_agent_schema', %s) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (V27_SCHEMA_VERSION,),
    )
    return not existed


def install_v27_tenant(db) -> None:
    """Idempotently install V2.7 tenant tables inside the connection's search_path schema."""
    for stmt in TENANT_AGENT_DDL:
        db.execute(stmt)
    if getattr(db, "dialect", None) == "postgresql":
        db.execute(
            "INSERT INTO agent_meta(key, value) VALUES ('schema_version', ?) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (V27_SCHEMA_VERSION,),
        )
    else:
        db.execute(
            "INSERT INTO agent_meta(key, value) VALUES ('schema_version', %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            (V27_SCHEMA_VERSION,),
        )


def install_v27_all_existing_tenants(db) -> int:
    """Install V2.7 tenant tables into every existing aa_<hex> schema on a raw psycopg db."""
    rows = db.execute(
        "SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'aa_%'"
    ).fetchall()
    updated = 0
    for row in rows:
        ns = row["schema_name"] if isinstance(row, dict) else row[0]
        if not TENANT_NS_RE.fullmatch(str(ns)):
            continue
        db.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(ns)))
        install_v27_tenant(db)
        updated += 1
    db.execute("SET LOCAL search_path TO pg_catalog")
    return updated


def used_bytes(db) -> int:
    """Return approximate stored bytes for V2.7 tenant tables."""
    if getattr(db, "dialect", None) != "postgresql":
        return 0
    if db.execute("SELECT to_regclass('agent_runs')").fetchone()[0] is None:
        return 0
    row = db.execute(
        """
        SELECT
            COALESCE((SELECT SUM(octet_length(record) + octet_length(goal)) FROM agent_runs), 0)
          + COALESCE((SELECT SUM(octet_length(record)) FROM agent_steps), 0)
          + COALESCE((SELECT SUM(octet_length(record)) FROM agent_attempts), 0)
          + COALESCE((SELECT SUM(octet_length(payload) + octet_length(summary))
              FROM agent_events), 0)
          + COALESCE((SELECT SUM(octet_length(record)) FROM agent_checkpoints), 0)
          + COALESCE((SELECT SUM(octet_length(record)) FROM agent_controls), 0)
          + COALESCE((SELECT SUM(octet_length(record)) FROM agent_approvals), 0)
          + COALESCE((SELECT SUM(octet_length(record) + size_bytes)
              FROM agent_run_artifacts), 0)
          + COALESCE((SELECT SUM(octet_length(content)) FROM agent_run_logs), 0)
          + COALESCE((SELECT SUM(octet_length(record) + COALESCE(octet_length(content_text), 0))
              FROM workspace_file_versions), 0)
          + COALESCE((SELECT SUM(octet_length(record)) FROM agent_schedules), 0)
          + COALESCE((SELECT SUM(octet_length(record)) FROM agent_deliveries), 0)
        """
    ).fetchone()
    return int(row[0] or 0) if row else 0


ACTIVE_RUN_STATES = (
    "queued",
    "planning",
    "running",
    "verifying",
    "waiting_input",
    "waiting_approval",
    "waiting_job",
    "pausing",
    "cancelling",
)
TERMINAL_RUN_STATES = ("succeeded", "partial", "failed", "cancelled")


def assert_project_agent_idle(db, project_id: str) -> None:
    """Block destructive project actions if any V2.7 agent run is still active."""
    from astroagent.errors import ServiceError

    if getattr(db, "dialect", None) != "postgresql":
        return
    if db.execute("SELECT to_regclass('agent_runs')").fetchone()[0] is None:
        return
    placeholders = ",".join("?" for _ in ACTIVE_RUN_STATES)
    if db.execute(
        f"SELECT 1 FROM agent_runs WHERE project_id=? AND state IN ({placeholders}) LIMIT 1",
        (project_id, *ACTIVE_RUN_STATES),
    ).fetchone():
        raise ServiceError(
            409,
            "project_busy",
            "项目中有正在运行或等待处理的科研任务，请先暂停、取消或等待完成后再操作。",
        )
