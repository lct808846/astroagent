"""Deployment-only admission fence for a single production application volume.

No public administration API. A trusted host runs this module inside the existing
backend container. The marker survives replacement; no busy task is cancelled.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows native development does not use this production fence.
    fcntl = None

from starlette.responses import JSONResponse

_OWNER = re.compile(r"^[a-zA-Z0-9-]{1,80}$")
_EVENTS = re.compile(r"^/api/v1/runs/[0-9a-f-]+/events$")


class Gate:
    def __init__(self, data: Path):
        if fcntl is None:
            raise RuntimeError("Deployment gate requires POSIX file locking")
        self.root = data / ".deployment-gate"
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.marker = self.root / "maintenance"

    @contextmanager
    def lock(self, name, mode, *, blocking=False):
        # Never unlink a lock file: another process may still hold its inode.
        with (self.root / name).open("a+b") as file:
            try:
                fcntl.flock(file, mode if blocking else mode | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
            else:
                try:
                    yield True
                finally:
                    fcntl.flock(file, fcntl.LOCK_UN)

    @contextmanager
    def admission(self):
        with self.lock("requests.lock", fcntl.LOCK_SH) as admitted:
            yield admitted and not self.marker.exists()

    @contextmanager
    def runtime(self):
        # The installed CLI cannot mistake an old backend lacking middleware for
        # a compatible runtime just because an old marker exists on the volume.
        with self.lock("runtime.lock", fcntl.LOCK_SH) as locked:
            if not locked:
                raise RuntimeError("Cannot register deployment gate runtime")
            yield

    def begin(self, owner, check_jobs):
        if not _OWNER.fullmatch(owner):
            raise ValueError("Invalid maintenance owner")
        with self.lock("runtime.lock", fcntl.LOCK_EX) as no_runtime:
            if no_runtime:
                raise RuntimeError("A gate-capable running backend is required")
        # The persistent marker is set BEFORE acquiring the exclusive requests
        # lock; a request admitted just before marker creation must release its
        # shared lock. Future callers fail admission even after we release ours.
        with self.marker.open("x", encoding="ascii") as file:
            file.write(owner)
        ready = False
        try:
            with self.lock("requests.lock", fcntl.LOCK_EX) as idle:
                ready = bool(idle and not check_jobs())
            return ready
        finally:
            if not ready:
                self.end(owner)

    def end(self, owner):
        if not _OWNER.fullmatch(owner):
            raise ValueError("Invalid maintenance owner")
        try:
            if self.marker.read_text(encoding="ascii") != owner:
                raise RuntimeError("Maintenance owner mismatch")
        except FileNotFoundError:
            return
        self.marker.unlink()


def configured_gate():
    if os.getenv("ASTROAGENT_DEPLOYMENT_MODE") != "container":
        return None
    data = os.getenv("ASTROAGENT_DATA_DIR")
    if not data:
        raise RuntimeError("Container deployment gate requires ASTROAGENT_DATA_DIR")
    return Gate(Path(data))


def guarded_tick(function):
    """Stop scheduler admission, not an already accepted scheduled operation."""

    @functools.wraps(function)
    def wrapped(*args, **kwargs):
        gate = configured_gate()
        if gate is None:
            return function(*args, **kwargs)
        with gate.admission() as admitted:
            return function(*args, **kwargs) if admitted else 0

    return wrapped


def tracked_activity(function):
    """A dispatched Agent may be waiting for a user while still owning a live thread."""

    @functools.wraps(function)
    def wrapped(*args, **kwargs):
        gate = configured_gate()
        if gate is None:
            return function(*args, **kwargs)
        # This is ALREADY accepted work, never refuse it. If a maintenance
        # check is in progress, wait for the short exclusive snapshot lock.
        # Its committed running/queued pointer is visible to that check.
        with gate.lock("requests.lock", fcntl.LOCK_SH, blocking=True):
            return function(*args, **kwargs)

    return wrapped


class DeploymentAdmission:
    """Inside identity middleware: no authentication/authorization is weakened."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        gate = configured_gate()
        path = scope.get("path", "")
        # Health/CSRF probes and existing read-only event subscriptions must not
        # stop a drain or prevent the replacement's health verification.
        exempt = scope.get("method") in ("GET", "HEAD") and (
            path in ("/health", "/api/v1/auth/csrf") or _EVENTS.fullmatch(path)
        )
        if gate is None or exempt:
            await self.app(scope, receive, send)
            return
        with gate.admission() as admitted:
            if admitted:
                await self.app(scope, receive, send)
            elif scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1013})
            else:
                response = JSONResponse(
                    status_code=503,
                    content={
                        "error": {
                            "code": "deployment_draining",
                            "message": "系统正在准备更新，请稍后重试。",
                            "retryable": True,
                        }
                    },
                    headers={"Retry-After": "10"},
                )
                await response(scope, receive, send)


def activity_summary():
    """Read-only aggregate diagnosis. Never print tenant names, run IDs or content."""
    import psycopg
    from psycopg import sql

    url = os.environ["ASTROAGENT_DATABASE_URL"]
    queries = {
        "agent_run_queue": (
            "state",
            "IN",
            ("queued", "running", "waiting_job", "pausing", "cancelling"),
        ),
        "agent_runs": (
            "state",
            "NOT IN",
            (
                "succeeded",
                "partial",
                "failed",
                "cancelled",
                "waiting_input",
                "waiting_approval",
                "paused",
            ),
        ),
        "compute_tasks": ("state", "IN", ("queued", "running", "cancelling")),
        "compile_jobs": ("status", "IN", ("queued", "running")),
        "turns": ("state", "IN", ("running",)),
        "workflows": ("state", "IN", ("running",)),
        "workflow_operations": ("state", "IN", ("running",)),
        "reruns": ("state", "IN", ("running",)),
        "knowledge_operations": ("state", "IN", ("parsing",)),
        "rag_indexes": ("state", "IN", ("pending", "running")),
        "rag_answers": ("state", "IN", ("pending", "running")),
        "plot_operations": ("state", "IN", ("pending", "running")),
        "local_assistant_tasks": ("state", "IN", ("pending", "queued", "running")),
        "tasks": ("state", "IN", ("queued", "running")),
    }
    counts: dict[str, int] = {}
    orphaned_runs = 0
    scheduled_due = 0
    with psycopg.connect(url, connect_timeout=5) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        db.execute("SET LOCAL statement_timeout = '10s'")
        tables = db.execute(
            """SELECT n.nspname, c.relname FROM pg_class c
               JOIN pg_namespace n ON n.oid=c.relnamespace
               WHERE c.relkind IN ('r','p') AND c.relname=ANY(%s)
                 AND (n.nspname IN ('public','paper_collab','astronomy_catalog')
                      OR n.nspname ~ '^aa_[0-9a-f]{32}$')""",
            (list(queries) + ["agent_schedule_index", "digest_schedule_index"],),
        ).fetchall()
        expected = {("public", "agent_run_queue")}
        if os.getenv("ASTROAGENT_COMPUTE_ENABLED", "0") == "1":
            expected.add(("public", "compute_tasks"))
        if not expected.issubset(set(tables)):
            raise RuntimeError("Required deployment activity tables are missing")
        for schema, table in tables:
            if schema == "public" and table in (
                "agent_schedule_index",
                "digest_schedule_index",
            ):
                schedule = sql.Identifier(schema, table)
                row = db.execute(
                    sql.SQL(
                        "SELECT count(*) FILTER (WHERE lease_until >= clock_timestamp()), "
                        "count(*) FILTER (WHERE enabled AND next_run_at <= "
                        "clock_timestamp() + interval '5 minutes') FROM {}"
                    ).format(schedule)
                ).fetchone()
                counts["schedule_claims"] = counts.get("schedule_claims", 0) + row[0]
                scheduled_due += row[1]
                continue
            if table not in queries:
                continue
            if table == "tasks" and schema != "astronomy_catalog":
                continue
            column, match, states = queries[table]
            statement = sql.SQL("SELECT count(*) FROM {}.{} WHERE {} {} ({})").format(
                sql.Identifier(schema),
                sql.Identifier(table),
                sql.Identifier(column),
                sql.SQL(match),
                sql.SQL(",").join(sql.Placeholder() for _ in states),
            )
            if table == "agent_run_queue":
                # A persisted waiting state without live lease/worker is not
                # itself executing. Heartbeating waiters remain blockers.
                statement += sql.SQL(
                    " OR (state IN ('waiting_approval','waiting_input','paused')"
                    " AND lease_until >= clock_timestamp())"
                )
            count = db.execute(statement, states).fetchone()[0]
            if count:
                counts[table] = counts.get(table, 0) + count
            if table == "agent_runs" and schema.startswith("aa_") and count:
                # A worker failure in a historical release could mark the queue
                # done without finalizing the tenant run. Do not silently treat
                # these as safe: recovery must preserve checkpoint/artifact data.
                orphaned_runs += db.execute(
                    sql.SQL(
                        "SELECT count(*) FROM {}.{} r "
                        "WHERE r.state IN ('queued','planning','running','verifying',"
                        "'pausing','cancelling') "
                        "AND NOT EXISTS (SELECT 1 FROM public.agent_run_queue q "
                        "WHERE q.run_id=r.id AND q.user_namespace=%s AND "
                        "(q.state <> 'done' OR q.lease_until >= clock_timestamp()))"
                    ).format(sql.Identifier(schema), sql.Identifier(table)),
                    (schema,),
                ).fetchone()[0]
    return {
        "active_count": sum(counts.values()),
        "blocking_records": {
            table: count for table, count in sorted(counts.items()) if count
        },
        "possible_historical_orphan_runs": orphaned_runs,
        "schedules_due_within_5_minutes": scheduled_due,
    }


def active_jobs():
    return activity_summary()["active_count"]


def print_activity(report):
    print(json.dumps(report, sort_keys=True), flush=True)
    if report["possible_historical_orphan_runs"]:
        print(
            "Historical Agent records may be inconsistent with the public queue. "
            "Do not delete, force-complete or replay them; use the reviewed Agent "
            "recovery path and recheck before replacing services.",
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("begin", "end", "status"))
    parser.add_argument("owner", nargs="?")
    args = parser.parse_args()
    if args.action == "status":
        # Advisory only: this can be run with stdin source inside an old running
        # backend before the gate exists. It never creates a maintenance marker.
        print("Advisory snapshot only; admission is not fenced.", flush=True)
        print_activity(activity_summary())
        return
    if not args.owner:
        parser.error("begin/end require an owner")
    gate = configured_gate()
    if gate is None:
        raise SystemExit("Deployment gate only supports a production container")
    if args.action == "end":
        gate.end(args.owner)
    else:
        report = None

        def check():
            nonlocal report
            report = activity_summary()
            return report["active_count"]

        if not gate.begin(args.owner, check):
            if report is not None:
                print_activity(report)
            else:
                print(
                    "In-flight request, scheduler or Agent thread holds an admission lock."
                )
            print("Production tasks or requests are active; update deferred.")
            raise SystemExit(75)
        print(
            f"Deployment admission fenced; no active tasks or requests (owner={args.owner})."
        )


if __name__ == "__main__":
    main()
