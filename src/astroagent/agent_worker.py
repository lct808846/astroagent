"V2.7 M4 Persistent in-process AgentWorker with PostgreSQL lease fencing, heartbeats & recovery."

from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from psycopg import sql

from astroagent.agent_schema import TENANT_NS_RE, control_plane_ready
from astroagent.usage import account_usage

LOGGER = logging.getLogger(__name__)
DEFAULT_POLL_INTERVAL = 1.5
DEFAULT_LEASE_SECONDS = 30
HEARTBEAT_INTERVAL = 10.0


def agent_worker_enabled() -> bool:
    return os.getenv("ASTROAGENT_AGENT_WORKER_ENABLED", "1").strip() != "0"


class AgentWorker:
    """In-process background worker executing durable V2.7 agent runs across restarts."""

    def __init__(
        self,
        identity_runtime,
        *,
        app=None,
        max_workers: int = 4,
        max_per_account: int = 2,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        lease_seconds: int = DEFAULT_LEASE_SECONDS,
    ) -> None:
        self.identity = identity_runtime
        self.app = app
        self.worker_id = f"worker-{os.getpid()}-{uuid4().hex[:8]}"
        self.max_workers = max(1, int(max_workers))
        self.max_per_account = max(1, int(max_per_account))
        self.poll_interval = max(0.5, float(poll_interval))
        self.lease_seconds = max(15, int(lease_seconds))
        self.stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._active_leases: dict[str, tuple[int, str]] = {}  # run_id -> (lease_gen, user_id)
        self._pool = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="agent-w")
        self._dispatch_thread = threading.Thread(
            target=self._dispatch_loop, name="agent-worker-dispatcher", daemon=True
        )
        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop, name="agent-worker-heartbeat", daemon=True
        )
        self._started = False
        self.last_tick_at: str | None = None

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        try:
            self.reconcile_stale_leases()
        except Exception:
            LOGGER.debug("Initial agent worker lease reconciliation skipped", exc_info=True)
        self._dispatch_thread.start()
        self._heartbeat_thread.start()

    def wake(self) -> None:
        self._wake.set()

    def close(self) -> None:
        self.stop.set()
        self._wake.set()
        if self._started:
            self._dispatch_thread.join(timeout=10)
            self._heartbeat_thread.join(timeout=5)
        self._pool.shutdown(wait=False, cancel_futures=True)

    def status(self) -> dict[str, Any]:
        with self._lock:
            active_count = len(self._active_leases)
        return {
            "enabled": agent_worker_enabled(),
            "worker_id": self.worker_id,
            "running": self._started and self._dispatch_thread.is_alive(),
            "active_runs": active_count,
            "max_workers": self.max_workers,
            "last_tick_at": self.last_tick_at,
        }

    def reconcile_stale_leases(self) -> int:
        """Re-queue runs whose worker crashed or lease expired so they resume from checkpoints."""
        with self.identity.store.connect() as db:
            if not control_plane_ready(db):
                return 0
            cur = db.execute(
                """
                UPDATE public.agent_run_queue
                SET state = 'queued',
                    lease_until = NULL,
                    updated_at = clock_timestamp()
                WHERE state IN ('running', 'pausing', 'cancelling')
                  AND (lease_until IS NULL OR lease_until < clock_timestamp())
                """
            )
            return int(cur.rowcount or 0)

    def reconcile_done_orphans(self) -> int:
        """Find terminal pointers with stuck tenant states, without loading unrelated tenants."""
        with self.identity.store.connect() as db:
            if not control_plane_ready(db):
                return 0
            owners = db.execute(
                "SELECT DISTINCT q.user_id, q.user_namespace FROM public.agent_run_queue q "
                "JOIN public.auth_users u ON u.id=q.user_id AND u.namespace=q.user_namespace "
                "WHERE q.state='done' AND "
                "(q.lease_until IS NULL OR q.lease_until<clock_timestamp()) "
                "AND u.active AND NOT u.disabled AND u.approval_status='approved'"
            ).fetchall()
        closed = 0
        for owner in owners:
            user_id = str(owner["user_id"])
            namespace = str(owner["user_namespace"])
            if not TENANT_NS_RE.fullmatch(namespace):
                continue
            try:
                # Discovery is read-only and bounded per tenant. Identifier is
                # separately validated, quoted and never interpolated as raw SQL.
                with self.identity.store.connect() as db:
                    if not db.execute(
                        "SELECT to_regclass(%s) AS t", (namespace + ".agent_runs",)
                    ).fetchone()["t"]:
                        continue
                    rows = db.execute(
                        sql.SQL(
                            "SELECT q.run_id FROM public.agent_run_queue q JOIN {}.agent_runs r "
                            "ON r.id=q.run_id AND r.conversation_id=q.conversation_id "
                            "AND r.project_id IS NOT DISTINCT FROM q.project_id "
                            "WHERE q.user_id=%s AND q.user_namespace=%s AND q.state='done' "
                            "AND (q.lease_until IS NULL OR q.lease_until<clock_timestamp()) "
                            "AND r.state IN ('queued','planning','running','verifying','pausing',"
                            "'cancelling') ORDER BY q.updated_at ASC LIMIT 20"
                        ).format(sql.Identifier(namespace)),
                        (user_id, namespace),
                    ).fetchall()
                if not rows:
                    continue
                user = self._load_active_user(user_id)
                if not user or user["namespace"] != namespace:
                    continue
                tenant = self.identity.tenants.for_user(user)
                for row in rows:
                    run_id = str(row["run_id"])
                    with self._lock:
                        if run_id in self._active_leases:
                            continue
                    closed += int(tenant.runs.store.close_orphaned_done_run(run_id, user_id))
            except Exception:
                # One tenant's unavailable schema or transaction cannot block others.
                LOGGER.warning("Agent orphan reconciliation skipped one tenant", exc_info=True)
        return closed

    def reconcile_waiting_jobs(self) -> int:
        "Poll waiting_job runs against public.compute_tasks and resume once external jobs finish."
        resumed = 0
        with self.identity.store.connect() as db:
            if not control_plane_ready(db):
                return 0
            if not db.execute("SELECT to_regclass('public.compute_tasks') AS t").fetchone()["t"]:
                return 0
            waiting = db.execute(
                """
                SELECT run_id, user_id, user_namespace
                FROM public.agent_run_queue
                WHERE state = 'waiting_job'
                ORDER BY updated_at ASC
                LIMIT 20
                """
            ).fetchall()
        for row in waiting:
            try:
                user = self._load_active_user(str(row["user_id"]))
                if not user:
                    continue
                tenant = self.identity.tenants.for_user(user)
                cp = tenant.runs.store.get_latest_checkpoint(str(row["run_id"]))
                ext_id = str((cp or {}).get("data", {}).get("external_job_id") or "")
                if not ext_id:
                    continue
                with self.identity.store.connect() as db:
                    task = db.execute(
                        (
                            "SELECT id, state, error_code, error_message FROM "
                            "public.compute_tasks WHERE id=%s"
                        ),
                        (ext_id,),
                    ).fetchone()
                if not task or task["state"] in ("queued", "running", "cancelling"):
                    continue
                tenant.runs.store.save_checkpoint(
                    str(row["run_id"]),
                    data={
                        **(cp or {}).get("data", {}),
                        "external_job_id": ext_id,
                        "external_job_state": str(task["state"]),
                        "external_job_reconciled": True,
                    },
                )
                tenant.runs.store.append_event(
                    str(row["run_id"]),
                    event_type="step.progress",
                    summary=f"外部计算任务已结束（{task['state']}），正在恢复后续分析…",
                    payload={"external_job_id": ext_id, "external_job_state": str(task["state"])},
                )
                with self.identity.store.connect() as db:
                    db.execute(
                        """
                        UPDATE public.agent_run_queue
                        SET state='queued', lease_until=NULL, updated_at=clock_timestamp()
                        WHERE run_id=%s AND state='waiting_job'
                        """,
                        (str(row["run_id"]),),
                    )
                resumed += 1
            except Exception:
                LOGGER.debug("Failed reconciling waiting_job %s", row.get("run_id"), exc_info=True)
        return resumed

    def _claim_next(self) -> dict[str, Any] | None:
        with self._lock:
            if len(self._active_leases) >= self.max_workers:
                return None
        with self.identity.store.connect() as db:
            if not control_plane_ready(db):
                return None
            row = db.execute(
                "\n                WITH active_per"
                "_user AS (\n                    S"
                "ELECT user_id, count(*) AS cnt\n "
                "                   FROM public.a"
                "gent_run_queue\n                 "
                "   WHERE state IN ('running', 'p"
                "ausing')\n                      A"
                "ND lease_until IS NOT NULL AND l"
                "ease_until >= clock_timestamp()\n"
                "                    GROUP BY use"
                "r_id\n                ),\n        "
                "        candidate AS (\n         "
                "           SELECT q.run_id\n     "
                "               FROM public.agent"
                "_run_queue q\n                   "
                " LEFT JOIN active_per_user a ON "
                "a.user_id = q.user_id\n          "
                "          WHERE q.state = 'queue"
                "d'\n                      AND (q."
                "lease_until IS NULL OR q.lease_u"
                "ntil < clock_timestamp())\n      "
                "                AND COALESCE(a.c"
                "nt, 0) < %s\n                    "
                "  AND NOT EXISTS (\n             "
                "             SELECT 1 FROM publi"
                "c.agent_run_queue other\n        "
                "                  WHERE other.co"
                "nversation_id = q.conversation_i"
                "d\n                            AN"
                "D other.run_id <> q.run_id\n     "
                "                       AND other"
                ".state IN ('running', 'waiting_j"
                "ob', 'pausing')\n                "
                "            AND (other.lease_unt"
                "il IS NULL OR other.lease_until "
                ">= clock_timestamp())\n          "
                "            )\n                  "
                "  ORDER BY q.priority DESC, q.cr"
                "eated_at ASC\n                   "
                " LIMIT 1\n                    FOR"
                " UPDATE OF q SKIP LOCKED\n       "
                "         )\n                UPDAT"
                "E public.agent_run_queue q\n     "
                "           SET state = 'running'"
                ",\n                    lease_gene"
                "ration = q.lease_generation + 1,"
                "\n                    lease_until"
                " = clock_timestamp() + (%s * int"
                "erval '1 second'),\n             "
                "       heartbeat_at = clock_time"
                "stamp(),\n                    upd"
                "ated_at = clock_timestamp()\n    "
                "            FROM candidate\n     "
                "           WHERE q.run_id = cand"
                "idate.run_id\n                RET"
                "URNING q.run_id, q.user_id, q.us"
                "er_namespace, q.conversation_id,"
                "\n                          q.pro"
                "ject_id, q.lease_generation\n    "
                "            ",
                (self.max_per_account, self.lease_seconds),
            ).fetchone()
            return dict(row) if row else None

    def _load_active_user(self, user_id: str) -> dict[str, Any] | None:
        with self.identity.store.connect() as db:
            row = db.execute(
                "SELECT * FROM public.auth_users WHERE id=%s AND active "
                "AND NOT disabled AND approval_status='approved'",
                (user_id,),
            ).fetchone()
            return dict(row) if row else None

    def _execute_claimed(self, claimed: dict[str, Any]) -> None:
        run_id = str(claimed["run_id"])
        user_id = str(claimed["user_id"])
        lease_gen = int(claimed["lease_generation"])
        try:
            user = self._load_active_user(user_id)
            if user is None or user["namespace"] != claimed["user_namespace"]:
                with self.identity.store.connect() as db:
                    db.execute(
                        "UPDATE public.agent_run_queue SET state='done', "
                        "lease_until=NULL, updated_at=clock_timestamp() "
                        "WHERE run_id=%s AND lease_generation=%s",
                        (run_id, lease_gen),
                    )
                return
            tenant = self.identity.tenants.for_user(user)
            with account_usage(self.identity.store, user):
                tenant.runs.execute_claimed_run(
                    run_id,
                    lease_generation=lease_gen,
                    principal=user,
                    auth_store=self.identity.store,
                    app=self.app,
                )
        except Exception:
            LOGGER.warning("AgentWorker failed executing run %s", run_id, exc_info=True)
            try:
                with self.identity.store.connect() as db:
                    db.execute(
                        "UPDATE public.agent_run_queue SET state='done', "
                        "lease_until=NULL, updated_at=clock_timestamp() "
                        "WHERE run_id=%s AND lease_generation=%s",
                        (run_id, lease_gen),
                    )
            except Exception:
                pass
        finally:
            with self._lock:
                if self._active_leases.get(run_id) == (lease_gen, user_id):
                    self._active_leases.pop(run_id, None)
            self._wake.set()

    def _heartbeat_loop(self) -> None:
        while not self.stop.wait(HEARTBEAT_INTERVAL):
            with self._lock:
                snapshot = list(self._active_leases.items())
            if not snapshot:
                continue
            for run_id, (lease_gen, user_id) in snapshot:
                try:
                    with self.identity.store.connect() as db:
                        if not control_plane_ready(db):
                            continue
                        row = db.execute(
                            """
                            UPDATE public.agent_run_queue
                            SET lease_until = clock_timestamp() + (%s * interval '1 second'),
                                heartbeat_at = clock_timestamp(),
                                updated_at = clock_timestamp()
                            WHERE run_id = %s
                              AND lease_generation = %s
                              AND state IN ('running', 'waiting_approval', 'pausing', 'cancelling')
                            RETURNING run_id
                            """,
                            (self.lease_seconds, run_id, lease_gen),
                        ).fetchone()
                    if row is None:
                        user = self._load_active_user(user_id)
                        if user is not None:
                            tenant = self.identity.tenants.for_user(user)
                            tenant.runs.fence_lost_lease(run_id, lease_generation=lease_gen)
                except Exception:
                    LOGGER.debug("Lease heartbeat failed for %s", run_id, exc_info=True)

    def _dispatch_loop(self) -> None:
        if self.stop.wait(1.0):
            return
        last_reconcile = 0.0
        while not self.stop.is_set():
            try:
                self.last_tick_at = datetime.now(UTC).isoformat()
                now_mono = time.monotonic()
                if now_mono - last_reconcile >= 15.0:
                    self.reconcile_stale_leases()
                    self.reconcile_done_orphans()
                    self.reconcile_waiting_jobs()
                    last_reconcile = now_mono
                while not self.stop.is_set():
                    claimed = self._claim_next()
                    if not claimed:
                        break
                    run_id = str(claimed["run_id"])
                    lease_gen = int(claimed["lease_generation"])
                    user_id = str(claimed["user_id"])
                    with self._lock:
                        self._active_leases[run_id] = (lease_gen, user_id)
                    self._pool.submit(self._execute_claimed, claimed)
            except Exception:
                LOGGER.debug("AgentWorker dispatch tick error", exc_info=True)
            self._wake.wait(timeout=self.poll_interval)
            self._wake.clear()
