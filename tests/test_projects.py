"""V0.6 行为验收：迁移、不可变副本、重跑并发、离线归档和归档导出。"""

import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from astroagent.api import conversations, projects
from astroagent.config import LocalSettings
from astroagent.conversation_schemas import Turn
from astroagent.conversations import ConversationRepository
from astroagent.errors import ServiceError
from astroagent.main import app
from astroagent.project_service import compare_snapshots
from astroagent.schemas import ChatResponse
from scripts.export_samples import synthetic_request
from scripts.synthetic_services import SyntheticAds, SyntheticGaia, SyntheticSimbad


class Agent:
    def converse(self, *args):
        return ChatResponse.model_validate(synthetic_request()["snapshot"])


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(conversations, "get_agent", lambda: Agent())
    calls = []

    def factory():
        def execute(family, parameters):
            calls.append((family, parameters))
            from astroagent.schemas import GaiaQuery, LiteratureQuery

            if family == "gaia":
                return SyntheticGaia().query(GaiaQuery(**parameters))
            if family == "ads":
                return SyntheticAds().search(LiteratureQuery(**parameters))
            return SyntheticSimbad().query(parameters["object_name"])

        return execute

    monkeypatch.setattr(projects, "get_executor", factory)
    with TestClient(app) as value:
        value.calls = calls
        yield value


def project(client, name="候选源项目"):
    response = client.post("/api/v1/projects", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def detail(client, p):
    return client.get(f"/api/v1/projects/{p['id']}").json()


def prepared(client):
    p = project(client)
    created = client.post(
        "/api/v1/conversations", json={"title": "完整100行", "project_id": p["id"]}
    )
    assert created.status_code == 201, created.text
    c = created.json()
    assert c["id"] in detail(client, p)["conversation_ids"]
    response = client.post(
        f"/api/v1/conversations/{c['id']}/turns",
        json={
            "message": "合成验收，不是实际观测",
            "client_request_id": str(uuid4()),
            "expected_revision": 0,
        },
    )
    assert response.status_code == 200, response.text
    t = response.json()
    response = client.post(
        f"/api/v1/projects/{p['id']}/snapshots",
        json={
            "expected_revision": detail(client, p)["revision"],
            "name": "原始样本",
            "conversation_id": c["id"],
            "turn_id": t["turn_id"],
        },
    )
    assert response.status_code == 201, response.text
    return p, c, t, response.json()


def rerun(client, p, s, family="gaia", key=None, revision=None):
    body = {
        "expected_revision": detail(client, p)["revision"] if revision is None else revision,
        "family": family,
        "result_index": 0,
        "client_request_id": key or str(uuid4()),
        "confirmed": True,
    }
    return client.post(f"/api/v1/projects/{p['id']}/snapshots/{s['id']}/reruns", json=body), body


def archive(client, p):
    response = client.post(
        f"/api/v1/projects/{p['id']}/archive",
        json={"expected_revision": detail(client, p)["revision"], "format_version": 1},
    )
    assert response.status_code == 200, response.text
    return response.content


def test_full_snapshot_survives_conversation_delete_and_project_delete_retains_other_history(
    client,
):
    p, c, t, s = prepared(client)
    assert s["response"] == t["response"]
    assert len(s["response"]["gaia_results"][0]["data"]) == 100
    assert type(s["response"]["gaia_results"][0]["data"][0]["source_id"]) is str
    assert client.delete(f"/api/v1/conversations/{c['id']}").status_code == 204
    stored = client.get(f"/api/v1/projects/{p['id']}/snapshots/{s['id']}").json()
    assert stored["response"] == s["response"] and stored["sha256"] == s["sha256"]
    assert stored["conversation_id"] is None and stored["origin"]["conversation_id"] == c["id"]
    assert archive(client, p).startswith(b"PK")
    another = client.post("/api/v1/conversations", json={"title": "保留"}).json()
    assert (
        client.request(
            "DELETE",
            f"/api/v1/projects/{p['id']}",
            json={"expected_revision": detail(client, p)["revision"], "confirm": True},
        ).status_code
        == 204
    )
    assert client.get(f"/api/v1/conversations/{another['id']}").status_code == 200


def test_existing_conversation_membership_is_immutable(client):
    p, c, _, _ = prepared(client)
    other = project(client, "另一项目")
    standalone = client.post("/api/v1/conversations", json={"title": "独立对话"}).json()
    before, other_before = detail(client, p), detail(client, other)

    def request_for(project, chat, source):
        current = client.get(f"/api/v1/conversations/{chat['id']}").json()
        return f"/api/v1/projects/{project['id']}/conversations/{chat['id']}", {
            "expected_revision": detail(client, project)["revision"],
            "expected_source_project_id": source["id"] if source else None,
            "expected_source_revision": detail(client, source)["revision"] if source else None,
            "expected_conversation_revision": current["revision"],
            "expected_metadata_revision": current["metadata_revision"],
        }

    operations = [
        ("PUT", request_for(other, c, p)),
        ("PUT", request_for(other, standalone, None)),
        ("DELETE", request_for(p, c, p)),
    ]
    for method, (path, body) in operations:
        response = client.request(method, path, json=body)
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "project_revision_conflict"
    assert detail(client, p)["conversation_ids"] == before["conversation_ids"]
    assert detail(client, other)["conversation_ids"] == other_before["conversation_ids"]
    assert detail(client, p)["revision"] == before["revision"]
    assert detail(client, other)["revision"] == other_before["revision"]

    heading = client.get(f"/api/v1/conversations/{c['id']}").json()
    result = client.patch(
        f"/api/v1/conversations/{c['id']}",
        json={"title": "新名称", "expected_metadata_revision": heading["metadata_revision"] + 1},
    )
    assert result.status_code == 409
    result = client.patch(
        f"/api/v1/projects/{p['id']}",
        json={"name": "过期修改", "description": "", "expected_revision": before["revision"] - 1},
    )
    assert result.status_code == 409


@pytest.mark.parametrize("family", ["simbad", "ads", "gaia"])
def test_direct_rerun_parameters_idempotency_and_old_snapshot_immutable(
    client, family, monkeypatch
):
    p, _, _, s = prepared(client)

    def forbidden_model():
        raise AssertionError("Direct rerun must not construct a language model agent")

    monkeypatch.setattr(conversations, "get_agent", forbidden_model)
    response, body = rerun(client, p, s, family)
    assert response.status_code == 200, response.text
    r = response.json()
    assert r["state"] == "completed" and r["snapshot_id"] != s["id"]
    repeated = client.post(f"/api/v1/projects/{p['id']}/snapshots/{s['id']}/reruns", json=body)
    assert repeated.json() == r and len(client.calls) == 1
    assert client.get(f"/api/v1/projects/{p['id']}/snapshots/{s['id']}").json() == s
    new = client.get(f"/api/v1/projects/{p['id']}/snapshots/{r['snapshot_id']}").json()
    assert new["rerun_of"] == s["id"] and new["sha256"] != s["sha256"]
    field = {"simbad": "results", "ads": "literature_results", "gaia": "gaia_results"}[family]
    assert len(new["response"][field]) == 1
    assert all(
        not new["response"][f] for f in {"results", "literature_results", "gaia_results"} - {field}
    )
    if family == "gaia":
        assert r["parameters"] == s["response"]["gaia_results"][0]["query"]
    body["result_index"] = 1
    assert (
        client.post(f"/api/v1/projects/{p['id']}/snapshots/{s['id']}/reruns", json=body).status_code
        == 409
    )
    removed = client.request(
        "DELETE",
        f"/api/v1/projects/{p['id']}/snapshots/{s['id']}",
        json={"expected_revision": detail(client, p)["revision"]},
    )
    assert removed.status_code == 204
    retained = client.get(f"/api/v1/projects/{p['id']}/snapshots/{new['id']}").json()
    assert retained["rerun_of"] is None and retained["rerun_origin_id"] == s["id"]
    assert retained["response"] == new["response"] and retained["sha256"] == new["sha256"]
    assert archive(client, p).startswith(b"PK")


def test_failed_direct_rerun_is_deliverable_and_exportable(client, monkeypatch):
    p, _, _, s = prepared(client)
    from astroagent.simbad import SimbadService

    monkeypatch.setattr(
        projects, "get_executor", lambda: lambda *a: SimbadService(1).query("offline blocked")
    )
    response, _ = rerun(client, p, s, "simbad")
    assert response.status_code == 200
    r = response.json()
    new = client.get(f"/api/v1/projects/{p['id']}/snapshots/{r['snapshot_id']}").json()
    assert new["response"]["status"] == "error" and new["response"]["results"][0]["error"]
    assert archive(client, p).startswith(b"PK")


def test_confirmation_invalid_index_and_no_automatic_retry(client):
    p, _, _, s = prepared(client)
    path = f"/api/v1/projects/{p['id']}/snapshots/{s['id']}/reruns"
    body = {
        "expected_revision": detail(client, p)["revision"],
        "family": "gaia",
        "result_index": 0,
        "confirmed": False,
        "client_request_id": str(uuid4()),
    }
    assert client.post(path, json=body).status_code == 422
    body.update(confirmed=True, result_index=11)
    assert client.post(path, json=body).status_code == 422
    assert not client.calls and not detail(client, p)["reruns"]


def test_running_rerun_replay_busy_guards_and_global_slots(client, monkeypatch):
    p, c, _, s = prepared(client)
    entered, release = threading.Event(), threading.Event()

    def execute(*args):
        entered.set()
        assert release.wait(10)
        raise ServiceError(502, "synthetic_failure", "合成失败")

    monkeypatch.setattr(projects, "get_executor", lambda: execute)
    path = f"/api/v1/projects/{p['id']}/snapshots/{s['id']}/reruns"
    body = {
        "expected_revision": detail(client, p)["revision"],
        "family": "gaia",
        "result_index": 0,
        "confirmed": True,
        "client_request_id": str(uuid4()),
    }
    with ThreadPoolExecutor() as pool:
        future = pool.submit(client.post, path, json=body)
        try:
            assert entered.wait(5)
            running = client.post(path, json=body)
            assert running.status_code == 202 and running.json()["state"] == "running"
            assert (
                client.request(
                    "DELETE",
                    f"/api/v1/projects/{p['id']}",
                    json={"expected_revision": detail(client, p)["revision"], "confirm": True},
                ).status_code
                == 409
            )
            assert (
                client.request(
                    "DELETE",
                    f"/api/v1/projects/{p['id']}/conversations/{c['id']}",
                    json={
                        "expected_revision": detail(client, p)["revision"],
                        "expected_source_project_id": p["id"],
                        "expected_conversation_revision": 1,
                        "expected_metadata_revision": 1,
                    },
                ).status_code
                == 409
            )
            slots = app.state.conversation_service.slots
            assert slots.acquire(blocking=False)
            try:
                response = client.post("/api/v1/chat", json={"message": "不应执行"})
                assert response.status_code == 503
            finally:
                slots.release()
        finally:
            release.set()
        result = future.result().json()
    assert result["state"] == "failed" and result["snapshot_id"] is None


def test_archive_export_keeps_full_snapshot_without_external_calls(client):
    p, _, _, s = prepared(client)
    raw = archive(client, p)
    with ZipFile(BytesIO(raw)) as z:
        assert set(z.namelist()) == {
            "manifest.json",
            "project.json",
            "snapshots.json",
            "conversations.json",
        }
        assert s["id"].encode() in z.read("snapshots.json")
    assert not client.calls


def test_project_local_request_boundaries(client):
    p, _, _, _ = prepared(client)
    assert (
        client.post(
            "/api/v1/projects",
            content=b'{"name":"x","name":"y"}',
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/projects", json={"name": "x"}, headers={"Origin": "https://outside.invalid"}
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/v1/projects/{p['id']}/conversations/{uuid4()}",
            json={
                "expected_revision": 0,
                "expected_conversation_revision": 0,
                "expected_metadata_revision": 0,
            },
            headers={"Content-Type": "text/plain"},
        ).status_code
        == 415
    )
    assert (
        client.options(
            "/api/v1/projects",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": "content-type",
            },
        ).status_code
        == 200
    )


def test_comparison_determinism_exact_ids_and_missing_not_zero(client):
    p, _, _, s = prepared(client)
    response, _ = rerun(client, p, s)
    new = client.get(
        f"/api/v1/projects/{p['id']}/snapshots/{response.json()['snapshot_id']}"
    ).json()
    first = compare_snapshots(s, new, True)
    assert first == compare_snapshots(s, new, True)
    assert all(type(i) is str for m in first["identifiers"] for i in m["intersection"])
    assert "5853498713190525696" in first["identifiers"][0]["intersection"]
    assert any(d["left"]["value"] is None for d in first["differences"])
    path = f"/api/v1/projects/{p['id']}/comparisons"
    assert (
        client.post(
            path, json={"left_id": s["id"], "right_id": new["id"], "match_identifiers": True}
        ).json()
        == first
    )


def test_v05_migration_backup_and_v2_failure_rollback(tmp_path, monkeypatch):
    settings = LocalSettings(data_dir=tmp_path / "legacy")
    settings.data_dir.mkdir()
    path = settings.data_dir / "astroagent.sqlite3"
    cid, tid = str(uuid4()), str(uuid4())
    legacy_turn = Turn(
        conversation_id=cid,
        turn_id=tid,
        revision=1,
        client_request_id=str(uuid4()),
        message="V0.5格式合成迁移样本",
        execution_status="completed",
        received_at="2026-10-29T00:00:00+00:00",
        completed_at="2026-10-29T00:00:01+00:00",
        response=ChatResponse.model_validate(synthetic_request()["snapshot"]),
    ).model_dump_json()
    with sqlite3.connect(path) as db:
        ConversationRepository._migrate_v1(db)
        db.execute(
            "INSERT INTO conversations VALUES (?,?,?,?,?)",
            (cid, "旧会话", "2026-10-29T00:00:00+00:00", "2026-10-29T00:00:00+00:00", 1),
        )
        db.execute(
            "INSERT INTO turns VALUES (?,?,?,?,?,?,?,?,?)",
            (
                tid,
                cid,
                1,
                json.loads(legacy_turn)["client_request_id"],
                "legacy-hash",
                "completed",
                legacy_turn,
                len(legacy_turn.encode()),
                0,
            ),
        )
    repo = ConversationRepository(settings)
    migrate = repo._migrate_v2

    def fail(db):
        db.execute("CREATE TABLE partial_migration (value TEXT)")
        raise sqlite3.OperationalError("synthetic")

    monkeypatch.setattr(repo, "_migrate_v2", fail)
    with pytest.raises(ServiceError):
        repo.initialize()
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert not db.execute(
            "SELECT name FROM sqlite_master WHERE name='partial_migration'"
        ).fetchall()
    monkeypatch.setattr(repo, "_migrate_v2", migrate)
    repo.initialize()
    try:
        assert repo.list()[0]["metadata_revision"] == 0
        with repo.connection() as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 5
            assert (
                db.execute("SELECT record FROM turns WHERE id=?", (tid,)).fetchone()[0]
                == legacy_turn
            )
        assert len(repo.turn(cid, tid).response.gaia_results[0].data) == 100
        assert list(settings.data_dir.glob("migration-v2-*.sqlite3"))
    finally:
        repo.close()


def test_interrupted_rerun_recovered_without_replaying(client):
    p, _, _, s = prepared(client)
    service = app.state.conversation_service.projects
    from astroagent.project_schemas import RerunRequest
    from astroagent.project_service import selection

    request = RerunRequest(
        expected_revision=detail(client, p)["revision"],
        family="gaia",
        result_index=0,
        client_request_id=str(uuid4()),
        confirmed=True,
    )
    _, digest = service.repository.existing_rerun(p["id"], s["id"], request)
    record, turn = service.repository.reserve_rerun(
        p["id"], s["id"], request, selection(s, "gaia", 0), digest
    )
    repo = service.repository.repo
    repo.close()
    repo.initialize()
    fetched = service.repository.rerun(p["id"], record["id"])
    assert fetched["state"] == "interrupted"
    old = repo.turn(turn.conversation_id, turn.turn_id)
    assert old.execution_status == "interrupted"
    result, code = service.rerun(p["id"], s["id"], request)
    assert result == fetched and code == 200 and not client.calls


def test_project_revision_follows_linked_conversation_changes(client):
    p, c, _, _ = prepared(client)
    before = detail(client, p)
    response = client.post(
        f"/api/v1/conversations/{c['id']}/turns",
        json={
            "message": "第二轮合成问题",
            "expected_revision": 1,
            "client_request_id": str(uuid4()),
        },
    )
    assert response.status_code == 200
    assert detail(client, p)["revision"] == before["revision"] + 2
    stale = client.post(
        f"/api/v1/projects/{p['id']}/archive", json={"expected_revision": before["revision"]}
    )
    assert stale.status_code == 409


def test_archive_operation_busy_returns_without_writing_or_queueing(client):
    p = project(client)
    service = app.state.conversation_service.projects
    service.archive_export_slot.acquire()
    try:
        assert (
            client.post(
                f"/api/v1/projects/{p['id']}/archive", json={"expected_revision": 0}
            ).status_code
            == 503
        )
        assert len(client.get("/api/v1/projects").json()) == 1
    finally:
        service.archive_export_slot.release()


def test_project_and_snapshot_quota_never_overwrite_previous_records(client):
    p, c, t, _ = prepared(client)
    for i in range(19):
        project(client, f"项目{i}")
    assert client.post("/api/v1/projects", json={"name": "超限"}).status_code == 409
    for i in range(99):
        result = client.post(
            f"/api/v1/projects/{p['id']}/snapshots",
            json={
                "expected_revision": detail(client, p)["revision"],
                "conversation_id": c["id"],
                "turn_id": t["turn_id"],
                "name": f"副本{i}",
            },
        )
        assert result.status_code == 201
    result = client.post(
        f"/api/v1/projects/{p['id']}/snapshots",
        json={
            "expected_revision": detail(client, p)["revision"],
            "conversation_id": c["id"],
            "turn_id": t["turn_id"],
            "name": "超限",
        },
    )
    assert result.status_code == 409 and len(detail(client, p)["snapshots"]) == 100


def test_project_zip_restore_is_not_exposed(client):
    assert "/api/v1/projects/import" not in app.openapi()["paths"]
    before = client.get("/api/v1/projects").json()
    response = client.post("/api/v1/projects/import", json={})
    assert response.status_code in (404, 405)
    assert client.get("/api/v1/projects").json() == before
