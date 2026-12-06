"""Control-plane scheduling pointer table (public.digest_schedule_index).

Stores only minimal scheduling pointers and lease timestamps (never research text,
keywords, queries, or paper abstracts).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

DIGEST_SCHEDULE_DDL = (
    """
    CREATE TABLE IF NOT EXISTS public.digest_schedule_index (
        subscription_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
        user_namespace TEXT NOT NULL,
        enabled BOOLEAN NOT NULL DEFAULT TRUE,
        next_run_at TIMESTAMPTZ NOT NULL,
        lease_until TIMESTAMPTZ,
        consecutive_failures INTEGER NOT NULL DEFAULT 0,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_digest_schedule_due
        ON public.digest_schedule_index (enabled, next_run_at)
        WHERE enabled = TRUE
    """,
)


def digest_schedule_table_ready(db) -> bool:
    row = db.execute("SELECT to_regclass('public.digest_schedule_index') AS relation").fetchone()
    return bool(row and row["relation"])


def install_digest_schedule_schema(db) -> bool:
    """Idempotently install public.digest_schedule_index. Returns True if newly created."""
    existed = digest_schedule_table_ready(db)
    for stmt in DIGEST_SCHEDULE_DDL:
        db.execute(stmt)
    return not existed


def compute_next_run_at(
    cadence: str,
    schedule_hour_utc: int,
    schedule_weekday_utc: int | None = None,
    *,
    after: datetime | None = None,
) -> datetime:
    """Compute the next UTC scheduled run datetime strictly after `after`."""
    now = (after or datetime.now(UTC)).astimezone(UTC)
    hour = max(0, min(23, int(schedule_hour_utc)))
    candidate = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if cadence == "weekly":
        target_weekday = (
            0 if schedule_weekday_utc is None else max(0, min(6, int(schedule_weekday_utc)))
        )
        days_ahead = (target_weekday - candidate.weekday()) % 7
        candidate = candidate + timedelta(days=days_ahead)
        if candidate <= now:
            candidate = candidate + timedelta(days=7)
        return candidate
    if candidate <= now:
        candidate = candidate + timedelta(days=1)
    return candidate


def upsert_schedule_pointer(
    auth_store,
    *,
    subscription_id: str,
    user_id: str,
    user_namespace: str,
    enabled: bool,
    next_run_at: datetime,
    reset_failures: bool = False,
) -> None:
    if auth_store is None:
        return
    with auth_store.connect() as db:
        if not digest_schedule_table_ready(db):
            return
        if reset_failures:
            db.execute(
                """
                INSERT INTO public.digest_schedule_index (
                    subscription_id, user_id, user_namespace, enabled,
                    next_run_at, lease_until, consecutive_failures, updated_at
                ) VALUES (%s, %s, %s, %s, %s, NULL, 0, clock_timestamp())
                ON CONFLICT (subscription_id) DO UPDATE SET
                    enabled = EXCLUDED.enabled,
                    next_run_at = EXCLUDED.next_run_at,
                    lease_until = NULL,
                    consecutive_failures = 0,
                    updated_at = clock_timestamp()
                """,
                (subscription_id, user_id, user_namespace, bool(enabled), next_run_at),
            )
        else:
            db.execute(
                """
                INSERT INTO public.digest_schedule_index (
                    subscription_id, user_id, user_namespace, enabled,
                    next_run_at, lease_until, consecutive_failures, updated_at
                ) VALUES (%s, %s, %s, %s, %s, NULL, 0, clock_timestamp())
                ON CONFLICT (subscription_id) DO UPDATE SET
                    enabled = EXCLUDED.enabled,
                    next_run_at = EXCLUDED.next_run_at,
                    updated_at = clock_timestamp()
                """,
                (subscription_id, user_id, user_namespace, bool(enabled), next_run_at),
            )


def delete_schedule_pointer(auth_store, subscription_id: str) -> None:
    if auth_store is None:
        return
    with auth_store.connect() as db:
        if not digest_schedule_table_ready(db):
            return
        db.execute(
            "DELETE FROM public.digest_schedule_index WHERE subscription_id = %s",
            (subscription_id,),
        )


def claim_due_subscriptions(
    auth_store, *, limit: int = 10, lease_minutes: int = 10
) -> list[dict[str, Any]]:
    """Atomically lease due subscriptions using SELECT ... FOR UPDATE SKIP LOCKED."""
    with auth_store.connect() as db:
        if not digest_schedule_table_ready(db):
            return []
        rows = db.execute(
            """
            SELECT subscription_id, user_id, user_namespace, consecutive_failures
            FROM public.digest_schedule_index
            WHERE enabled = TRUE
              AND next_run_at <= clock_timestamp()
              AND (lease_until IS NULL OR lease_until < clock_timestamp())
            ORDER BY next_run_at ASC
            FOR UPDATE SKIP LOCKED
            LIMIT %s
            """,
            (max(1, min(50, limit)),),
        ).fetchall()
        if not rows:
            return []
        sub_ids = [row["subscription_id"] for row in rows]
        lease_until = datetime.now(UTC) + timedelta(minutes=lease_minutes)
        db.execute(
            """
            UPDATE public.digest_schedule_index
            SET lease_until = %s, updated_at = clock_timestamp()
            WHERE subscription_id = ANY(%s)
            """,
            (lease_until, sub_ids),
        )
        return [dict(row) for row in rows]


def finish_schedule_success(
    auth_store,
    *,
    subscription_id: str,
    next_run_at: datetime,
) -> None:
    with auth_store.connect() as db:
        if not digest_schedule_table_ready(db):
            return
        db.execute(
            """
            UPDATE public.digest_schedule_index
            SET next_run_at = %s,
                lease_until = NULL,
                consecutive_failures = 0,
                updated_at = clock_timestamp()
            WHERE subscription_id = %s
            """,
            (next_run_at, subscription_id),
        )


def finish_schedule_failure(
    auth_store,
    *,
    subscription_id: str,
    max_failures: int = 5,
) -> tuple[int, bool, datetime]:
    """Record a failure with exponential backoff (15m -> 1h -> 6h); auto-pause after 5."""
    backoff_minutes = (15, 60, 360, 360, 360)
    with auth_store.connect() as db:
        if not digest_schedule_table_ready(db):
            return 1, False, datetime.now(UTC) + timedelta(minutes=15)
        row = db.execute(
            "SELECT consecutive_failures FROM public.digest_schedule_index "
            "WHERE subscription_id = %s FOR UPDATE",
            (subscription_id,),
        ).fetchone()
        failures = (int(row["consecutive_failures"]) if row else 0) + 1
        auto_paused = failures >= max_failures
        delay = backoff_minutes[min(failures - 1, len(backoff_minutes) - 1)]
        next_at = datetime.now(UTC) + timedelta(minutes=delay)
        db.execute(
            """
            UPDATE public.digest_schedule_index
            SET consecutive_failures = %s,
                enabled = CASE WHEN %s THEN FALSE ELSE enabled END,
                next_run_at = %s,
                lease_until = NULL,
                updated_at = clock_timestamp()
            WHERE subscription_id = %s
            """,
            (failures, auto_paused, next_at, subscription_id),
        )
        return failures, auto_paused, next_at
