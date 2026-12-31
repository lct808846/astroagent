"""Real PostgreSQL regression for tenant initialization after an interrupted run."""

from uuid import uuid4

import pytest
from test_identity_postgres import account, post
from test_identity_postgres import identity_client as _identity_client

identity_client = _identity_client

pytestmark = [pytest.mark.identity, pytest.mark.postgres]


@pytest.fixture
def manual_worker_client(monkeypatch, request):
    # These tests seed intermediate queue states and explicitly control workers.
    # Start the real identity/PG fixture without its independent dispatch thread;
    # otherwise CI's enabled background worker can legitimately reconcile the
    # synthetic rows before the assertions, or claim a deliberately stale lease.
    monkeypatch.setenv("ASTROAGENT_AGENT_WORKER_ENABLED", "0")
    client = request.getfixturevalue("identity_client")
    assert client.app.state.agent_worker is None
    return client


def test_existing_conversations_and_projects_remain_readable(manual_worker_client):
    client = manual_worker_client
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
    # A bounded timeline must retain the newest completed output and return
    # snapshots in chronological order for the workbench.
    assert [r.id for r in store.list_conversation_runs(conversation_id, 1)] == [finished.id]
    assert [r.id for r in store.list_conversation_runs(conversation_id, 2)] == [
        active.id,
        finished.id,
    ]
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
    manual_worker_client, monkeypatch
):
    from unittest.mock import Mock

    from astroagent.agent_schema import install_v27_control_plane
    from astroagent.agent_worker import AgentWorker
    from astroagent.conversation_schemas import TurnRequest

    client = manual_worker_client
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


def test_done_orphans_close_without_replay_and_fence_only_matching_tenant(
    manual_worker_client, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import closing
    from unittest.mock import Mock

    from astroagent.agent_schema import install_v27_control_plane
    from astroagent.agent_worker import AgentWorker
    from astroagent.conversation_schemas import TurnRequest

    client = manual_worker_client
    account(client, email="done-orphan@example.org")
    with client.store.connect() as db:
        install_v27_control_plane(db)
        user = dict(
            db.execute(
                "SELECT * FROM public.auth_users WHERE email_key=%s", ("done-orphan@example.org",)
            ).fetchone()
        )
    tenant = client.identity.tenants.for_user(user)
    store = tenant.runs.store
    worker = AgentWorker(client.identity)
    execute = Mock()
    monkeypatch.setattr(tenant.runs, "_execute_run_sync", execute)
    with closing(client.fresh()) as other:
        other.store = client.store
        account(other, email="done-orphan-stranger@example.org")
        with client.store.connect() as db:
            stranger = dict(
                db.execute(
                    "SELECT * FROM public.auth_users WHERE email_key=%s",
                    ("done-orphan-stranger@example.org",),
                ).fetchone()
            )
        stranger_store = client.identity.tenants.for_user(stranger).runs.store

        def seed(
            *,
            state="running",
            queue_state="done",
            live_lease=False,
            wrong_namespace=False,
            wrong_conversation=False,
        ):
            conv = post(client, "conversations", {"title": "Synthetic interrupted conversation"})
            assert conv.status_code == 201, conv.text
            cid = conv.json()["id"]
            request_id = str(uuid4())
            run, _ = store.create_or_get_run(
                conversation_id=cid,
                project_id=None,
                client_request_id=request_id,
                mode="agent",
                goal="Synthetic orphan",
            )
            req = TurnRequest(
                message="Synthetic orphan", client_request_id=request_id, expected_revision=0
            )
            store.start_step(run.id, step_id="done-step", kind="tool", action="save", title="Saved")
            store.finish_step(run.id, step_id="done-step", result_summary="Committed once")
            store.record_artifact(
                run.id,
                kind="file",
                title="Retained result",
                path="synthetic.txt",
                content_bytes=b"Synthetic retained bytes",
            )
            store.save_checkpoint(
                run.id,
                data={"turn_request": req.model_dump(mode="json"), "stable": "preserve exact"},
            )
            store.start_step(
                run.id, step_id="running-step", kind="tool", action="save", title="Interrupted"
            )
            if state != "running":
                store.append_event(run.id, event_type="run.state", state=state)
            assert store.record_lease_generation(run.id, 4)
            with client.store.connect() as db:
                db.execute(
                    "INSERT INTO public.agent_run_queue "
                    "(run_id,user_id,user_namespace,conversation_id,state,"
                    "lease_generation,lease_until) "
                    "VALUES (%s,%s,%s,%s,%s,4,CASE WHEN %s THEN "
                    "clock_timestamp()+interval '1 minute' "
                    "ELSE clock_timestamp()-interval '5 seconds' END)",
                    (
                        run.id,
                        user["id"],
                        stranger["namespace"] if wrong_namespace else user["namespace"],
                        str(uuid4()) if wrong_conversation else cid,
                        queue_state,
                        live_lease,
                    ),
                )
            return run.id

        try:
            eligible = [
                seed(state=state) for state in ("running", "planning", "verifying", "cancelling")
            ]
            untouched = [
                seed(state="waiting_approval"),
                seed(state="succeeded"),
                seed(live_lease=True),
                seed(queue_state="running"),
                seed(wrong_namespace=True),
                seed(wrong_conversation=True),
            ]
            before = {run_id: store.get_run(run_id).model_dump(mode="json") for run_id in untouched}
            retained = {
                run_id: (store.get_latest_checkpoint(run_id), store.get_run(run_id).artifacts[0])
                for run_id in eligible
            }
            assert stranger_store.close_orphaned_done_run(eligible[0], str(user["id"])) is False
            assert store.close_orphaned_done_run(eligible[0], str(stranger["id"])) is False
            # Two reconciliation passes may discover the same orphan. Row locks,
            # recheck and terminal state ensure each run is finished once.
            with ThreadPoolExecutor(max_workers=2) as pool:
                counts = list(pool.map(lambda _: worker.reconcile_done_orphans(), range(2)))
            assert sum(counts) == len(eligible)
            assert worker.reconcile_done_orphans() == 0
            execute.assert_not_called()
            for run_id in eligible:
                snap = store.get_run(run_id)
                assert snap.state == ("cancelled" if run_id == eligible[-1] else "failed")
                assert snap.error_code == "run_interrupted"
                assert snap.steps[0].status == "completed"
                assert snap.steps[0].result_summary == "Committed once"
                assert snap.steps[1].status == snap.steps[1].attempts[0].status == snap.state
                assert store.get_latest_checkpoint(run_id) == retained[run_id][0]
                assert snap.artifacts[0] == retained[run_id][1]
                assert sum(ev.type == "run.finished" for ev in snap.events) == 1
                assert store.is_lease_current(run_id, 4) is False
                with client.store.connect() as db:
                    row = db.execute(
                        "SELECT state, lease_generation, lease_until FROM public.agent_run_queue "
                        "WHERE run_id=%s",
                        (run_id,),
                    ).fetchone()
                    assert row["state"] == "done"
                    assert row["lease_generation"] == 5
                    assert row["lease_until"] is None
            for run_id in untouched:
                assert store.get_run(run_id).model_dump(mode="json") == before[run_id]
            # A done pointer became active after discovery. The locked store
            # recheck must refuse intervention and preserve the running task.
            raced = seed()
            prior = store.get_run(raced).model_dump(mode="json")
            with client.store.connect() as db:
                db.execute(
                    "UPDATE public.agent_run_queue SET state='running', "
                    "lease_until=clock_timestamp()+interval '1 minute' WHERE run_id=%s",
                    (raced,),
                )
            assert store.close_orphaned_done_run(raced, str(user["id"])) is False
            assert store.get_run(raced).model_dump(mode="json") == prior
        finally:
            worker.close()


def test_supplement_control_is_idempotent_durable_and_rejects_terminal_task(
    manual_worker_client, monkeypatch
):
    from astroagent.errors import ServiceError

    client = manual_worker_client
    account(client, email="synthetic-supplement@example.org")
    conversation = post(client, "conversations", {"title": "Synthetic steering"})
    assert conversation.status_code == 201, conversation.text
    with client.store.connect() as db:
        user = dict(
            db.execute(
                "SELECT * FROM public.auth_users WHERE email_key=%s",
                ("synthetic-supplement@example.org",),
            ).fetchone()
        )
    store = client.identity.tenants.for_user(user).runs.store
    run, _ = store.create_or_get_run(
        conversation_id=conversation.json()["id"],
        project_id=None,
        client_request_id=str(uuid4()),
        mode="agent",
        goal="Synthetic report",
    )
    request_id = str(uuid4())
    text = "补充说明：" + "原始数据应保留。" * 60 + "最后改成简洁版。"
    control = store.record_control(
        run.id,
        control_request_id=request_id,
        action="supplement",
        message=text,
        expected_version=run.constraint_version,
    )
    assert store.claim_supplement_reply(run.id, control.id)
    duplicate = store.record_control(
        run.id,
        control_request_id=request_id,
        action="supplement",
        message=text,
        expected_version=run.constraint_version,
    )
    assert control.id == duplicate.id
    assert not store.claim_supplement_reply(run.id, duplicate.id)
    assert store.latest_run_constraints(run.id).count(text) == 1
    after = store.get_run(run.id)
    assert after.constraint_version == run.constraint_version + 1
    (receipt,) = [event for event in after.events if event.type == "message.note"]
    assert receipt.payload["message"] == text
    assert receipt.summary == text[:120]
    store.append_event(
        run.id,
        event_type="message.note",
        payload={"kind": "supplement_reply", "text": "好的。"},
    )
    monkeypatch.setattr("astroagent.agent_run_store.MAX_SNAPSHOT_EVENTS", 1)
    notes = [event for event in store.get_run(run.id).events if event.type == "message.note"]
    assert [event.seq for event in notes] == [receipt.seq, receipt.seq + 1]
    store.append_event(run.id, event_type="run.finished", state="succeeded", answer_text="Done")
    with pytest.raises(ServiceError) as exc:
        store.record_control(
            run.id, control_request_id=str(uuid4()), action="supplement", message="Too late"
        )
    assert exc.value.error.code == "run_not_active"


@pytest.mark.parametrize(
    "pending_name, dispatch_record, unacknowledged, expected_error",
    [
        ("create_document", None, True, "run_resume_uncertain_artifact"),
        ("create_document", None, False, None),
        ("system_project_create", False, False, None),
        ("system_project_create", True, False, "run_resume_uncertain_write"),
        ("system_project_create", None, False, "run_resume_uncertain_write"),
        ("workspace_create_file", True, False, None),
        ("workspace_create_file", True, True, "run_resume_uncertain_write"),
    ],
)
def test_explicit_continue_after_clean_stop_distinguished_from_crash(
    manual_worker_client, monkeypatch, pending_name, dispatch_record, unacknowledged, expected_error
):
    """Actual HTTP resume, durable checkpoint and the PostgreSQL worker claim."""
    import json
    from unittest.mock import Mock

    from astroagent.agent_runs import _update_public_pointer
    from astroagent.agent_schema import install_v27_control_plane
    from astroagent.agent_worker import AgentWorker
    from astroagent.conversation_schemas import TurnRequest

    client = manual_worker_client
    email = "explicit-resume@example.org"
    account(client, email=email)
    with client.store.connect() as db:
        install_v27_control_plane(db)
        user = dict(
            db.execute("SELECT * FROM public.auth_users WHERE email_key=%s", (email,)).fetchone()
        )
    tenant = client.identity.tenants.for_user(user)
    store = tenant.runs.store
    worker = AgentWorker(client.identity)
    # Exercise the real HTTP entry point while retaining deterministic dispatch.
    monkeypatch.setattr(client.app.state, "agent_worker", worker)
    execute = Mock()
    monkeypatch.setattr(tenant.runs, "_execute_run_sync", execute)
    conv = post(client, "conversations", {"title": "Synthetic resume"})
    assert conv.status_code == 201
    cid = conv.json()["id"]
    run, _ = store.create_or_get_run(
        conversation_id=cid,
        project_id=None,
        client_request_id=str(uuid4()),
        mode="agent",
        goal="Synthetic two files",
    )
    req = TurnRequest(
        message=run.goal, client_request_id=run.client_request_id, expected_revision=0
    )
    store.start_step(run.id, step_id="step-1", kind="tool", action="create_document", title="A")
    art, _ = store.record_artifact(
        run.id,
        kind="file",
        title="A.docx",
        path="A.docx",
        step_id="step-1",
        content_bytes=b"synthetic A receipt",
        binary=True,
    )
    store.finish_step(run.id, step_id="step-1", result_summary="Persisted A")
    store.start_step(run.id, step_id="step-2", kind="tool", action=pending_name, title="B")
    if unacknowledged and pending_name == "workspace_create_file":
        # A real workspace mutation commits a version before best-effort diff
        # artifact registration. Simulate logging failure, not DB rollback.
        with monkeypatch.context() as mp:
            mp.setattr(
                store, "record_artifact", Mock(side_effect=RuntimeError("lost artifact log"))
            )
            tenant.runs.service.workspace.write_file(
                "conversation",
                cid,
                path="B.txt",
                content="committed",
                run_id=run.id,
                step_id="step-2",
                author_kind="agent",
            )
    elif unacknowledged:
        store.record_artifact(
            run.id,
            kind="file",
            title="B.docx",
            path="B.docx",
            step_id="step-2",
            content_bytes=b"unacknowledged B",
            binary=True,
        )
    cp = {
        "reason": "cancelled",
        "resumable": True,
        "clean_user_stop": True,
        "turn_request": req.model_dump(mode="json"),
        "resume_state": {
            "messages": [
                {
                    "type": "ai",
                    "content": "",
                    "tool_calls": [
                        {"id": "a", "name": "create_document", "args": {"filename": "A.docx"}},
                        {"id": "b", "name": pending_name, "args": {"filename": "B.docx"}},
                    ],
                },
                {
                    "type": "tool",
                    "name": "create_document",
                    "tool_call_id": "a",
                    "content": json.dumps(
                        {"status": "success", "outputs": [{"artifact_id": art.id}]}
                    ),
                },
                {
                    "type": "tool",
                    "name": pending_name,
                    "tool_call_id": "b",
                    "content": '{"status":"interrupted"}',
                },
            ],
            "next_round_index": 0,
            "step_counter": 1,  # Stop between persisted step event and in-memory checkpoint.
        },
    }
    if dispatch_record is not None:
        cp["resume_state"]["write_dispatches"] = (
            {"b": {"name": pending_name, "step_id": "step-2"}} if dispatch_record else {}
        )
    store.save_checkpoint(run.id, data=cp)
    store.append_event(
        run.id,
        event_type="run.finished",
        state="cancelled",
        error_code="generation_stopped",
    )
    assert store.record_lease_generation(run.id, 1)
    with client.store.connect() as db:
        db.execute(
            "INSERT INTO public.agent_run_queue "
            "(run_id,user_id,user_namespace,conversation_id,state,lease_generation,lease_until) "
            "VALUES (%s,%s,%s,%s,'done',1,NULL)",
            (run.id, user["id"], user["namespace"], cid),
        )
    try:
        # A user may leave the conversation and reopen it before continuing.
        assert client.get("/api/v1/conversations").status_code == 200
        assert client.get(f"/api/v1/conversations/{cid}").status_code == 200
        resp = post(
            client,
            f"runs/{run.id}/controls",
            {
                "control_request_id": str(uuid4()),
                "action": "resume",
            },
        )
        assert resp.status_code == 200, resp.text
        assert store.get_run(run.id).state == "queued"
        resumed = store.get_latest_checkpoint(run.id)["data"]
        assert resumed["clean_user_stop"] is True
        assert resumed["resume_state"]["step_counter"] == 2
        # Simulate late release from the old worker. This cannot overwrite queued state.
        _update_public_pointer(
            client.store, run.id, "cancelled", lease_generation=1, release_lease=True
        )
        claimed = worker._claim_next()
        assert claimed is not None and claimed["run_id"] == run.id
        worker._execute_claimed(claimed)
        snapshot = store.get_run(run.id)
        assert snapshot.steps[0].status == "completed"
        assert store.get_artifact_content(run.id, art.id)[0] == b"synthetic A receipt"
        if expected_error:
            execute.assert_not_called()
            assert snapshot.state == "failed"
            assert snapshot.error_code == expected_error
            assert len(snapshot.artifacts) == (2 if expected_error.endswith("artifact") else 1)
            public = client.get(f"/api/v1/runs/{run.id}")
            assert public.status_code == 200
            assert (
                "补做缺失部分" if expected_error.endswith("artifact") else "避免重复操作"
            ) in public.json()["error_message"]
        else:
            execute.assert_called_once()
            assert snapshot.state == "queued"
            assert snapshot.steps[1].status == "cancelled"
            assert snapshot.steps[1].attempts[0].status == "cancelled"
            assert len(snapshot.artifacts) == 1
    finally:
        worker.close()
