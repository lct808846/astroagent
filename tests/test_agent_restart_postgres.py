"""Real PostgreSQL regression for tenant initialization after an interrupted run."""

from uuid import uuid4

import pytest
from test_identity_postgres import account, post
from test_identity_postgres import identity_client as identity_client

pytestmark = [pytest.mark.identity, pytest.mark.postgres]


def test_existing_conversations_and_projects_remain_readable(identity_client):
    client = identity_client
    account(client, email="owner-recovery@example.org")
    project = post(client, "projects", {"name": "Existing synthetic project"})
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]
    conversation = post(
        client,
        "conversations",
        {"title": "Existing synthetic conversation", "project_id": project_id},
    )
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["id"]
    with client.store.connect() as db:
        user = dict(
            db.execute(
                "SELECT * FROM public.auth_users WHERE email_key=%s",
                ("owner-recovery@example.org",),
            ).fetchone()
        )
    tenant = client.identity.tenants.for_user(user)
    store = tenant.runs.store
    active, _ = store.create_or_get_run(
        conversation_id=conversation_id,
        project_id=project_id,
        client_request_id=str(uuid4()),
        mode="agent",
        goal="Synthetic active task",
    )
    store.save_checkpoint(active.id, data={"turn_request": {"message": "Synthetic task"}})
    store.start_step(
        active.id, step_id="synthetic-tool", kind="tool", action="save", title="Synthetic step"
    )
    finished, _ = store.create_or_get_run(
        conversation_id=conversation_id,
        project_id=project_id,
        client_request_id=str(uuid4()),
        mode="agent",
        goal="Synthetic finished task",
    )
    store.append_event(
        finished.id, event_type="run.finished", state="succeeded", answer_text="Completed"
    )
    before = store.get_run(active.id)
    assert before.state == "running"
    client.identity.tenants.evict(str(user["id"]))
    # Previously this read caused PostgreSQL UndefinedColumn in recover_interrupted.
    conversations = client.get("/api/v1/conversations")
    assert conversations.status_code == 200, conversations.text
    detail = client.get("/api/v1/conversations/" + conversation_id)
    assert detail.status_code == 200, detail.text
    projects = client.get("/api/v1/projects")
    assert projects.status_code == 200, projects.text
    project_detail = client.get("/api/v1/projects/" + project_id)
    assert project_detail.status_code == 200, project_detail.text
    tenant = client.identity.tenants.for_user(user)
    after = tenant.runs.store.get_run(active.id)
    assert after.state == "running"
    assert after.steps[0].status == "running"
    assert before.model_dump(mode="json") == after.model_dump(mode="json")
    assert tenant.runs.store.get_run(finished.id).state == "succeeded"


def test_worker_recovers_only_complete_checkpoint_and_preserves_other_steps(
    identity_client, monkeypatch
):
    from unittest.mock import Mock

    from astroagent.agent_schema import install_v27_control_plane
    from astroagent.agent_worker import AgentWorker
    from astroagent.conversation_schemas import TurnRequest

    client = identity_client
    account(client, email="worker-recovery@example.org")
    with client.store.connect() as db:
        install_v27_control_plane(db)
        user = dict(
            db.execute(
                "SELECT * FROM public.auth_users WHERE email_key=%s",
                ("worker-recovery@example.org",),
            ).fetchone()
        )
    tenant = client.identity.tenants.for_user(user)
    store = tenant.runs.store
    worker = AgentWorker(client.identity)
    execute = Mock()
    monkeypatch.setattr(tenant.runs, "_execute_run_sync", execute)

    def seed(*, unsafe=False, state="running", invalid_request=False):
        conv = post(client, "conversations", {"title": "Synthetic worker conversation"})
        assert conv.status_code == 201
        cid = conv.json()["id"]
        request_id = str(uuid4())
        run, _ = store.create_or_get_run(
            conversation_id=cid,
            project_id=None,
            client_request_id=request_id,
            mode="agent",
            goal="Synthetic task",
        )
        req = TurnRequest(
            message="Synthetic task", client_request_id=request_id, expected_revision=0
        )
        store.start_step(
            run.id, step_id="completed-tool", kind="tool", action="save", title="Persisted result"
        )
        store.finish_step(run.id, step_id="completed-tool", result_summary="Already executed")
        data = {
            "turn_request": req.model_dump(mode="json") if not invalid_request else {},
            "resume_state": {
                "messages": [
                    {
                        "type": "ai",
                        "content": "",
                        "tool_calls": [{"id": "already", "name": "save", "args": {}}],
                    },
                    {
                        "type": "tool",
                        "tool_call_id": "already",
                        "name": "save",
                        "content": '{"status":"success"}',
                    },
                ],
                "step_counter": 1,
                "next_round_index": 1,
            },
        }
        store.save_checkpoint(run.id, data=data)
        if unsafe:
            store.start_step(
                run.id,
                step_id="unsafe-tool",
                kind="tool",
                action="save",
                title="Uncheckpointed mutation",
            )
        if state != "running":
            store.append_event(run.id, event_type="run.state", state=state)
        assert store.record_lease_generation(run.id, 1)
        with client.store.connect() as db:
            db.execute(
                "INSERT INTO public.agent_run_queue "
                "(run_id,user_id,user_namespace,conversation_id,state,"
                "lease_generation,lease_until) "
                "VALUES (%s,%s,%s,%s,%s,1,clock_timestamp()-interval '5 seconds')",
                (run.id, user["id"], user["namespace"], cid, state),
            )
        return run.id

    try:
        safe = seed()
        assert worker.reconcile_stale_leases() == 1
        claimed = worker._claim_next()
        assert claimed["run_id"] == safe
        worker._execute_claimed(claimed)
        execute.assert_called_once()
        assert execute.call_args.kwargs["run_id"] == safe
        snapshot = store.get_run(safe)
        assert snapshot.state == "queued"
        assert snapshot.steps[0].status == "completed"
        assert snapshot.steps[0].result_summary == "Already executed"
        assert (
            store.get_latest_checkpoint(safe)["data"]["resume_state"]["messages"][1]["tool_call_id"]
            == "already"
        )
        execute.reset_mock()
        unsafe = seed(unsafe=True)
        assert worker.reconcile_stale_leases() == 1
        claimed = worker._claim_next()
        assert claimed["run_id"] == unsafe
        worker._execute_claimed(claimed)
        execute.assert_not_called()
        snapshot = store.get_run(unsafe)
        assert snapshot.state == "failed"
        assert snapshot.error_code == "run_interrupted"
        assert snapshot.steps[0].status == "completed"
        assert snapshot.steps[1].status == snapshot.steps[1].attempts[0].status == "failed"
        assert snapshot.steps[1].attempts[0].ended_at
        assert sum(event.type == "run.finished" for event in snapshot.events) == 1
        with client.store.connect() as db:
            assert (
                db.execute(
                    "SELECT state FROM public.agent_run_queue WHERE run_id=%s", (unsafe,)
                ).fetchone()["state"]
                == "done"
            )
        bad = seed(invalid_request=True)
        assert worker.reconcile_stale_leases() == 1
        worker._execute_claimed(worker._claim_next())
        assert store.get_run(bad).state == "failed"
        execute.assert_not_called()
        cancelling = seed(state="cancelling")
        assert worker.reconcile_stale_leases() == 1
        worker._execute_claimed(worker._claim_next())
        assert store.get_run(cancelling).state == "cancelled"
        execute.assert_not_called()
    finally:
        worker.close()
