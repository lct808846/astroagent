import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from astroagent.deployment_gate import (
    DeploymentAdmission,
    Gate,
    guarded_tick,
    tracked_activity,
)


@pytest.fixture
def gate(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTROAGENT_DEPLOYMENT_MODE", "container")
    monkeypatch.setenv("ASTROAGENT_DATA_DIR", str(tmp_path))
    return Gate(tmp_path)


def test_legacy_runtime_cannot_authorize_replacement(gate):
    with pytest.raises(RuntimeError, match="gate-capable"):
        gate.begin("old", lambda: 0)
    assert not gate.marker.exists()


def test_existing_request_prevents_replacement_without_cancel(gate):
    admitted, finish = Event(), Event()

    def active_request():
        with gate.admission() as accepted:
            assert accepted
            admitted.set()
            assert finish.wait(5)

    with gate.runtime(), ThreadPoolExecutor(1) as pool:
        task = pool.submit(active_request)
        try:
            assert admitted.wait(5)
            assert not gate.begin("deploy", lambda: 0)
            assert not task.done()
            assert not gate.marker.exists()
            with gate.admission() as accepted:
                assert accepted
        finally:
            finish.set()
        task.result(timeout=5)


def test_marker_blocks_new_admission_after_activity_check(gate):
    checking, release = Event(), Event()

    def check():
        checking.set()
        assert release.wait(5)
        return 0

    with gate.runtime(), ThreadPoolExecutor(1) as pool:
        result = pool.submit(gate.begin, "deploy", check)
        try:
            assert checking.wait(5)
            with gate.admission() as accepted:
                assert not accepted
        finally:
            release.set()
        assert result.result(timeout=5)
        # A replacement process reading the same durable volume is also fenced.
        replacement = Gate(gate.root.parent)
        with replacement.admission() as accepted:
            assert not accepted
        with pytest.raises(RuntimeError, match="owner mismatch"):
            replacement.end("different")
        replacement.end("deploy")
        with replacement.admission() as accepted:
            assert accepted


@pytest.mark.parametrize("busy", [1, 2, 10000])
def test_queued_or_waiting_tasks_defer_without_mutating_data(gate, busy):
    with gate.runtime():
        assert not gate.begin("deploy", lambda: busy)
        assert not gate.marker.exists()
    with gate.admission() as accepted:
        assert accepted


def test_failed_activity_check_recovers_admission(gate):
    def failed_check():
        raise RuntimeError("database unavailable")

    with gate.runtime(), pytest.raises(RuntimeError, match="database unavailable"):
        gate.begin("deploy", failed_check)
    assert not gate.marker.exists()


def test_scheduler_and_http_fence_preserving_read_only_run_sse(gate):
    seen = []

    @guarded_tick
    def schedule():
        seen.append("scheduler")
        return 1

    async def app(scope, receive, send):
        seen.append(scope["path"])

    async def hit(path, method="POST"):
        events = []

        async def receive():
            return {"type": "http.disconnect"}

        async def send(event):
            events.append(event)

        await DeploymentAdmission(app)(
            {"type": "http", "path": path, "method": method}, receive, send
        )
        return events

    with gate.runtime():
        assert gate.begin("deployment", lambda: 0)
        assert schedule() == 0
        events = asyncio.run(hit("/api/v1/conversations/id/runs"))
        assert events[0]["status"] == 503
        assert b"deployment_draining" in events[1]["body"]
        for path in ("/health", "/api/v1/auth/csrf", "/api/v1/runs/1234-abcd/events"):
            asyncio.run(hit(path, "GET"))
        assert seen == ["/health", "/api/v1/auth/csrf", "/api/v1/runs/1234-abcd/events"]
        gate.end("deployment")
        assert schedule() == 1
        asyncio.run(hit("/api/v1/conversations/id/runs"))
        assert seen[-1] == "/api/v1/conversations/id/runs"


def test_live_agent_waiter_remains_a_blocker_even_if_database_wait_is_durable(gate):
    started, finish = Event(), Event()

    @tracked_activity
    def agent_waiter():
        started.set()
        assert finish.wait(5)

    with gate.runtime(), ThreadPoolExecutor(1) as pool:
        task = pool.submit(agent_waiter)
        try:
            assert started.wait(5)
            assert not gate.begin("deploy", lambda: 0)
            assert not gate.marker.exists()
            assert not task.done()
        finally:
            finish.set()
        task.result(timeout=5)


def test_status_is_advisory_and_orphan_diagnosis_does_not_expose_ids(
    monkeypatch, capsys
):
    import sys

    from astroagent import deployment_gate

    def forbidden_gate():
        raise AssertionError("status must not create or modify a maintenance marker")

    monkeypatch.setattr(deployment_gate, "configured_gate", forbidden_gate)
    monkeypatch.setattr(
        deployment_gate,
        "activity_summary",
        lambda: {
            "active_count": 1,
            "blocking_records": {"agent_runs": 1},
            "possible_historical_orphan_runs": 1,
            "schedules_due_within_5_minutes": 0,
        },
    )
    monkeypatch.setattr(sys, "argv", ["deployment_gate", "status"])
    deployment_gate.main()
    output = capsys.readouterr().out
    assert "Advisory snapshot only; admission is not fenced." in output
    assert '"possible_historical_orphan_runs": 1' in output
    assert "reviewed Agent recovery path" in output
