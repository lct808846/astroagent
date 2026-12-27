"""Profile APIs through real authentication and disposable tenant databases."""

import io
import json
from uuid import uuid4

import pytest
from PIL import Image
from test_identity_postgres import ORIGIN, account, post
from test_identity_postgres import identity_client as identity_client

pytestmark = [pytest.mark.identity, pytest.mark.postgres]


def png(color="green"):
    output = io.BytesIO()
    Image.new("RGB", (25, 40), color).save(output, format="PNG")
    return output.getvalue()


def headers(client):
    return {"Origin": ORIGIN, "X-CSRF-Token": client.get("/api/v1/auth/csrf").json()["csrf_token"]}


def upload(client, raw, **extra):
    return client.post(
        "/api/v1/profile/avatar",
        files={"file": ("synthetic.png", raw, "image/png")},
        headers=headers(client),
        **extra,
    )


def test_avatar_upload_sanitization_replacement_and_account_isolation(identity_client):
    client = identity_client
    account(client)
    assert client.get("/api/v1/auth/avatar").status_code == 404
    assert (
        client.post("/api/v1/profile/avatar", files={"file": ("a.png", png())}).status_code == 403
    )
    response = upload(client, png() + b"synthetic-private-tail")
    assert response.status_code == 200, response.text
    url = response.json()["avatar_url"]
    result = client.get(url)
    assert result.status_code == 200 and result.headers["content-type"] == "image/png"
    assert b"synthetic-private-tail" not in result.content
    assert "no-store" in result.headers["cache-control"]
    with Image.open(io.BytesIO(result.content)) as image:
        assert image.size == (256, 256)
    first_image = result.content
    assert upload(client, b"<svg><script>synthetic</script></svg>").status_code == 422
    assert client.get(url).content == first_image
    changed = upload(client, png("blue"))
    assert changed.status_code == 200
    assert changed.json()["avatar_url"] != url
    assert client.get(changed.json()["avatar_url"]).content != first_image
    first_cookie = client.cookies.get("astroagent_session")
    other = client.fresh()
    other.store = client.store
    account(other, "second@example.org")
    assert other.get(url).status_code == 404
    assert (
        other.request("DELETE", "/api/v1/profile/avatar", headers=headers(other)).status_code == 200
    )
    assert client.get(url).status_code == 200
    assert (
        client.request("DELETE", "/api/v1/profile/avatar", headers=headers(client)).status_code
        == 200
    )
    assert client.get(url).status_code == 404
    assert client.get("/api/v1/auth/session").json()["user"]["avatar_url"] == ""
    assert client.store.authenticate(first_cookie)


def test_avatar_stream_size_and_anonymous_boundary(identity_client):
    client = identity_client
    assert client.get("/api/v1/profile/summary").status_code == 401
    assert upload(client, png()).status_code == 401
    account(client)
    assert upload(client, b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    assert client.get("/api/v1/auth/avatar").status_code == 404


def test_existing_identity_schema_adds_avatar_storage_without_losing_accounts(identity_client):
    client = identity_client
    account(client)
    before = client.get("/api/v1/auth/session").json()["user"]
    with client.store.connect() as db:
        db.execute("DROP TABLE public.auth_avatars")
        db.execute("ALTER TABLE public.auth_users DROP COLUMN avatar_updated_at")
    client.store.check()
    after = client.get("/api/v1/auth/session").json()["user"]
    assert after["id"] == before["id"] and after["email"] == before["email"]
    assert upload(client, png()).status_code == 200


def test_profile_summary_counts_private_assets_and_known_model_usage(identity_client):
    client = identity_client
    account(client)
    conversation = post(client, "conversations", {"title": "Synthetic profile counts"}).json()
    project = post(client, "projects", {"name": "Synthetic private assets"}).json()
    user = client.store.authenticate(client.cookies.get("astroagent_session"))
    service = client.identity.tenants.for_user(user)
    with service.repository.connection() as db, service.repository.transaction(db):
        for index, state in enumerate(["completed", "failed", "running"]):
            record = {
                "model": "synthetic-chat",
                "execution_status": state,
                "received_at": "2026-11-16T00:00:00Z",
                "response": {
                    "results": [{}] if state == "completed" else [],
                    "literature_results": [],
                    "gaia_results": [],
                },
            }
            db.execute(
                "INSERT INTO turns(id,conversation_id,ordinal,request_id,request_hash,"
                "state,record,size_bytes,reserved_bytes) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    str(uuid4()),
                    conversation["id"],
                    index + 1,
                    str(uuid4()),
                    "synthetic",
                    state,
                    json.dumps(record),
                    0,
                    0,
                ),
            )
        for state in ["completed", "queued"]:
            record = {
                "state": state,
                "created_at": "2026-11-16T01:00:00Z",
                "request": {"model_id": "synthetic-plot"},
                "model_usage": {"input_tokens": 10, "output_tokens": 5},
            }
            db.execute(
                "INSERT INTO plot_operations(id,project_id,kind,state,record) VALUES (?,?,?,?,?)",
                (str(uuid4()), project["id"], "plan", state, json.dumps(record)),
            )
        for state in ["completed", "skipped", "queued"]:
            record = {
                "state": state,
                "model": "synthetic-local",
                "created_at": "2026-11-16T02:00:00Z",
                "usage": {"prompt_eval_count": 3, "eval_count": 2} if state == "completed" else {},
            }
            db.execute(
                "INSERT INTO local_assistant_tasks(id,kind,state,record) VALUES (?,?,?,?)",
                (str(uuid4()), "automatic_title", state, json.dumps(record)),
            )
    response = client.get("/api/v1/profile/summary")
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["workspace"]["conversations_count"] == 1
    assert value["workspace"]["projects_count"] == 1
    assert value["workspace"]["turns_count"] == 3
    assert value["workspace"]["completed_turns"] == 1
    assert value["workspace"]["failed_turns"] == 1
    assert value["workspace"]["simbad_queries"] == 1
    assert value["total_model_calls"] == 3
    assert value["known_total_tokens"] == 15
    models = {m["model"]: m for m in value["models"]}
    assert models["synthetic-chat"]["calls"] == 2
    assert models["synthetic-plot"]["plot_calls"] == 1
    assert "synthetic-local" not in models
    assert models["synthetic-chat"]["total_tokens"] is None
    other = client.fresh()
    other.store = client.store
    account(other, "second@example.org")
    isolated = other.get("/api/v1/profile/summary")
    assert isolated.status_code == 200, isolated.text
    assert isolated.json()["total_model_calls"] == 0
    assert isolated.json()["workspace"]["conversations_count"] == 0
    assert "synthetic-chat" not in isolated.text


def _usage_turn(db, cid, ordinal, *, state="completed", total=10, turn_id=None):
    tid = turn_id or str(uuid4())
    record = {
        "turn_id": tid,
        "model": "synthetic-usage",
        "execution_status": state,
        "received_at": "2026-12-27T00:00:00Z",
        "model_usage": {"input_tokens": total - 1, "output_tokens": 1, "total_tokens": total},
        "response": {"results": [{}], "literature_results": [{}], "gaia_results": [{}]},
    }
    db.execute(
        "INSERT INTO turns(id,conversation_id,ordinal,request_id,request_hash,"
        "state,record,size_bytes,reserved_bytes) VALUES (?,?,?,?,?,?,?,?,?)",
        (tid, cid, ordinal, str(uuid4()), "synthetic", state, json.dumps(record), 0, 0),
    )
    return tid


def test_cumulative_usage_survives_chat_project_and_trace_deletion(identity_client):
    client = identity_client
    account(client)
    cid = post(client, "conversations", {"title": "Synthetic deletion"}).json()["id"]
    pid = post(client, "projects", {"name": "Synthetic project"}).json()["id"]
    user = client.store.authenticate(client.cookies.get("astroagent_session"))
    service = client.identity.tenants.for_user(user)
    with service.repository.connection() as db, service.repository.transaction(db):
        tid = _usage_turn(db, cid, 1, total=40)
        # Plot/RAG are independent numeric receipts even when their project is deleted.
        plan = {
            "state": "completed",
            "request": {"model_id": "synthetic-plot"},
            "model_usage": {"input_tokens": 7, "output_tokens": 3},
        }
        db.execute(
            "INSERT INTO plot_operations(id,project_id,kind,state,record) VALUES(?,?,?,?,?)",
            (str(uuid4()), pid, "plan", "completed", json.dumps(plan)),
        )
        rag = {"state": "completed", "model": "synthetic-rag", "model_usage": {"total_tokens": 9}}
        db.execute(
            "INSERT INTO rag_answers(id,project_id,request_id,request"
            "_hash,state,record,reserved_bytes) VALUES(?,?,?,?,?,?,?)",
            (str(uuid4()), pid, str(uuid4()), "synthetic", "completed", json.dumps(rag), 0),
        )
        assert db.execute("SELECT count(*) FROM usage_ledger").fetchone()[0] == 3
        # Re-saving an unchanged terminal record is idempotent.
        db.execute("UPDATE turns SET record=record WHERE id=?", (tid,))
    before = client.get("/api/v1/profile/summary").json()
    assert before["total_model_calls"] == 3
    assert before["known_total_tokens"] == 59
    assert before["workspace"]["gaia_queries"] == 1
    assert client.delete(f"/api/v1/conversations/{cid}", headers=headers(client)).status_code == 204
    with service.repository.connection() as db, service.repository.transaction(db):
        db.execute("DELETE FROM projects WHERE id=?", (pid,))
        assert db.execute("SELECT count(*) FROM turns").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM plot_operations").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM rag_answers").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM usage_ledger").fetchone()[0] == 3
    after = client.get("/api/v1/profile/summary").json()
    assert after["total_model_calls"] == before["total_model_calls"]
    assert after["known_total_tokens"] == before["known_total_tokens"]
    assert after["models"] == before["models"]
    for field in ("simbad_queries", "ads_queries", "gaia_queries"):
        assert after["workspace"][field] == before["workspace"][field] == 1
    assert after["workspace"]["conversations_count"] == 0
    assert after["workspace"]["projects_count"] == 0
    assert after["workspace"]["used_bytes"] < before["workspace"]["used_bytes"]
    # Refresh doesn't add counters; a second account can't read the first account's usage.
    assert client.get("/api/v1/profile/summary").json()["known_total_tokens"] == 59
    other = client.fresh()
    other.store = client.store
    account(other, "usage-other@example.org")
    assert other.get("/api/v1/profile/summary").json()["total_model_calls"] == 0


def test_usage_backfill_and_same_logical_run_resume(identity_client):
    from astroagent.usage_ledger import initialize

    client = identity_client
    account(client)
    cid = post(client, "conversations", {"title": "Synthetic resume"}).json()["id"]
    user = client.store.authenticate(client.cookies.get("astroagent_session"))
    service = client.identity.tenants.for_user(user)
    with service.repository.connection() as db, service.repository.transaction(db):
        # Emulate a pre-upgrade tenant with one existing terminal record.
        for table in ("turns", "plot_operations", "rag_answers"):
            db.execute(f"DROP TRIGGER capture_usage_write ON {table}")
            db.execute(f"DROP TRIGGER capture_usage_delete ON {table}")
        db.execute("DROP TABLE usage_ledger_meta")
        db.execute("DROP TABLE usage_ledger")
        old_tid = _usage_turn(db, cid, 1, total=10)
        # Older completed turns may have usage only in their retained trace.
        row = db.execute("SELECT record FROM turns WHERE id=?", (old_tid,)).fetchone()
        legacy = json.loads(row[0])
        legacy.pop("model_usage")
        db.execute("UPDATE turns SET record=? WHERE id=?", (json.dumps(legacy), old_tid))
        trace = {
            "usage": {
                "usage_source": "reported",
                "input_tokens": 9,
                "output_tokens": 1,
                "total_tokens": 10,
            }
        }
        db.execute(
            "INSERT INTO run_traces(turn_id,conversation_id,trace_id,created_at,record) "
            "VALUES(?,?,?,?,?)",
            (old_tid, cid, str(uuid4()), "2026-12-27T00:00:00Z", json.dumps(trace)),
        )
    initialize(service.repository)
    initialize(service.repository)
    assert client.get("/api/v1/profile/summary").json()["known_total_tokens"] == 10
    with service.repository.connection() as db, service.repository.transaction(db):
        db.execute("DELETE FROM run_traces WHERE turn_id=?", (old_tid,))
    assert client.get("/api/v1/profile/summary").json()["known_total_tokens"] == 10
    rid = str(uuid4())
    with service.repository.connection() as db, service.repository.transaction(db):
        now = "2026-12-27T01:00:00Z"
        db.execute(
            "INSERT INTO agent_runs(id,conversation_id,client_request_id,mode,autonomy_"
            "level,state,goal,record,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (rid, cid, str(uuid4()), "agent", "standard", "paused", "synthetic", "{}", now, now),
        )
        db.execute("SELECT set_config('astroagent.usage_run_id',?,true)", (rid,))
        stopped = _usage_turn(db, cid, 2, state="failed", total=20)
        db.execute("UPDATE agent_runs SET turn_id=? WHERE id=?", (stopped, rid))
    before = client.get("/api/v1/profile/summary").json()
    assert before["known_total_tokens"] == 30 and before["total_model_calls"] == 2
    with service.repository.connection() as db, service.repository.transaction(db):
        db.execute("DELETE FROM turns WHERE id=?", (stopped,))
        db.execute("SELECT set_config('astroagent.usage_run_id',?,true)", (rid,))
        resumed = _usage_turn(db, cid, 2, total=27)
        db.execute("UPDATE agent_runs SET turn_id=? WHERE id=?", (resumed, rid))
    after = client.get("/api/v1/profile/summary").json()
    assert after["known_total_tokens"] == 37  # 10 legacy + 27 cumulative resumed, not 20+27
    assert after["total_model_calls"] == 2
