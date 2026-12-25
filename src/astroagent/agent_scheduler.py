"""V2.7 M5 In-process AgentScheduler polling public.agent_schedule_index with DST & catch-up."""

from __future__ import annotations

import logging
import os
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

from astroagent.agent_schema import control_plane_ready
from astroagent.deployment_gate import guarded_tick
from astroagent.usage import account_usage

LOGGER = logging.getLogger(__name__)
DEFAULT_POLL_INTERVAL = 30.0


def agent_scheduler_enabled() -> bool:
    return os.getenv("ASTROAGENT_AGENT_SCHEDULER_ENABLED", "1").strip() != "0"


class AgentScheduler:
    """Polls public.agent_schedule_index and executes due research schedules safely."""

    def __init__(self, identity_runtime, *, poll_interval: float = DEFAULT_POLL_INTERVAL) -> None:
        self.identity = identity_runtime
        self.poll_interval = max(10.0, float(poll_interval))
        self.stop = threading.Event()
        self.thread = threading.Thread(
            target=self._run_loop, name="agent-research-scheduler", daemon=True
        )
        self._started = False
        self.last_tick_at: str | None = None
        self.last_processed_count: int = 0

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        if self._started:
            self.thread.join(timeout=10)

    def status(self) -> dict[str, Any]:
        return {
            "enabled": agent_scheduler_enabled(),
            "running": self._started and self.thread.is_alive(),
            "poll_interval_seconds": self.poll_interval,
            "last_tick_at": self.last_tick_at,
            "last_processed_count": self.last_processed_count,
        }

    def _load_active_user(self, user_id: str) -> dict[str, Any] | None:
        with self.identity.store.connect() as db:
            row = db.execute(
                "SELECT * FROM public.auth_users WHERE id=%s AND active "
                "AND NOT disabled AND approval_status='approved'",
                (user_id,),
            ).fetchone()
            return dict(row) if row else None

    def _claim_due(self, limit: int = 10) -> list[dict[str, Any]]:
        with self.identity.store.connect() as db:
            if not control_plane_ready(db):
                return []
            rows = db.execute(
                """
                WITH due AS (
                    SELECT schedule_id
                    FROM public.agent_schedule_index
                    WHERE enabled = TRUE
                      AND next_run_at <= clock_timestamp()
                      AND (lease_until IS NULL OR lease_until < clock_timestamp())
                    ORDER BY next_run_at ASC
                    LIMIT %s
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE public.agent_schedule_index s
                SET lease_until = clock_timestamp() + interval '10 minutes',
                    updated_at = clock_timestamp()
                FROM due
                WHERE s.schedule_id = due.schedule_id
                RETURNING s.schedule_id, s.user_id, s.user_namespace, s.project_id,
                          s.next_run_at, s.consecutive_failures
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    @guarded_tick
    def run_once(self) -> int:
        self.last_tick_at = datetime.now(UTC).isoformat()
        claimed = self._claim_due(limit=10)
        if not claimed:
            self.last_processed_count = 0
            return 0
        processed = 0
        for row in claimed:
            schedule_id = str(row["schedule_id"])
            project_id = str(row["project_id"])
            user_id = str(row["user_id"])
            slot_utc = (
                row["next_run_at"].astimezone(UTC).isoformat()
                if hasattr(row["next_run_at"], "astimezone")
                else str(row["next_run_at"])
            )
            try:
                user = self._load_active_user(user_id)
                if user is None:
                    with self.identity.store.connect() as db:
                        db.execute(
                            "UPDATE public.agent_schedule_"
                            "index SET enabled=FALSE, leas"
                            "e_until=NULL, "
                            "updated_at=clock_timestamp() WHERE schedule_id=%s",
                            (schedule_id,),
                        )
                    continue
                tenant = self.identity.tenants.for_user(user)
                with account_usage(self.identity.store, user):
                    try:
                        # Single catch-up window if overdue, automatically deduplicated by slot_utc.
                        tenant.schedules.execute_delivery(
                            project_id,
                            schedule_id,
                            scheduled_for_utc=slot_utc,
                            user=user,
                            auth_store=self.identity.store,
                        )
                        processed += 1
                    except Exception as exc:
                        code = getattr(getattr(exc, "error", None), "code", "")
                        if code in ("project_not_found", "project_archived", "schedule_not_found"):
                            with self.identity.store.connect() as db:
                                db.execute(
                                    "UPDATE public.agent_schedule_index SET enabled=FALSE, "
                                    "lease_until=NULL, updated"
                                    "_at=clock_timestamp() WHE"
                                    "RE schedule_id=%s",
                                    (schedule_id,),
                                )
                        else:
                            retry_at = datetime.now(UTC) + timedelta(minutes=15)
                            with self.identity.store.connect() as db:
                                db.execute(
                                    "UPDATE public.agent_schedule_index "
                                    "SET consecutive_failures = consecutive_failures + 1, "
                                    "    next_run_at = %s, lease_until = NULL, "
                                    "    enabled = (consecutive_failures + 1 < 5), "
                                    "    updated_at = clock_timestamp() "
                                    "WHERE schedule_id = %s",
                                    (retry_at, schedule_id),
                                )
            except Exception:
                LOGGER.warning("AgentScheduler error for schedule %s", schedule_id, exc_info=True)
        self.last_processed_count = processed
        return processed

    def _run_loop(self) -> None:
        if self.stop.wait(12.0):
            return
        while not self.stop.is_set():
            try:
                self.run_once()
            except Exception:
                LOGGER.debug("AgentScheduler tick error", exc_info=True)
            if self.stop.wait(self.poll_interval):
                break
