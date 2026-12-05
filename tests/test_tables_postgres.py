"""Verify the authenticated table upload and download paths with disposable data."""

from urllib.parse import unquote

import pytest
from test_identity_postgres import ORIGIN, account, post
from test_identity_postgres import identity_client as identity_client

from astroagent.table_schemas import MAX_TABLE_UPLOAD_BYTES

pytestmark = [pytest.mark.identity, pytest.mark.postgres]


def test_table_multipart_upload_unicode_export_and_delete(identity_client):
    client = identity_client
    account(client, "table-fixture@example.org")
    project = post(client, "projects", {"name": "合成星表项目"})
    assert project.status_code == 201
    base = f"/api/v1/projects/{project.json()['id']}/tables"
    headers = {
        "Origin": ORIGIN,
        "X-CSRF-Token": client.get("/api/v1/auth/csrf").json()["csrf_token"],
    }
    data = b"source_id,ra,dec\n5853498710037763559,56.6,24.1\n"
    files = {"file": ("observations.csv", data, "text/csv")}
    assert client.post(base + "/inspect", json={}, headers=headers).status_code == 415
    oversized = {"file": ("large.csv", b"x" * (MAX_TABLE_UPLOAD_BYTES + 1), "text/csv")}
    assert client.post(base + "/inspect", files=oversized, headers=headers).status_code == 413

    inspected = client.post(base + "/inspect", files=files, headers=headers)
    assert inspected.status_code == 200, inspected.text
    assert inspected.json()["format"] == "csv"
    uploaded = client.post(
        base + "/upload", files=files, data={"name": "昴星团观测表"}, headers=headers
    )
    assert uploaded.status_code == 200, uploaded.text
    assert uploaded.json()["row_count"] == 1
    target = f"{base}/{uploaded.json()['id']}"

    exported = client.get(target + "/export?format=csv")
    assert exported.status_code == 200, exported.text
    disposition = exported.headers["content-disposition"]
    assert 'filename="table.csv"' in disposition
    assert unquote(disposition.split("filename*=UTF-8''", 1)[1]) == "昴星团观测表.csv"
    assert b"5853498710037763559" in exported.content
    assert client.delete(target, headers=headers).status_code == 204
    assert client.get(target).status_code == 404


def test_conversation_deletion_only_removes_its_tables_and_operator_runs(identity_client):
    client = identity_client
    account(client, "table-chat-synthetic@example.org")
    project = post(client, "projects", {"name": "Synthetic scoped tables"}).json()["id"]
    other_project = post(client, "projects", {"name": "Different project"}).json()["id"]
    first = post(client, "conversations", {"title": "First", "project_id": project}).json()["id"]
    second = post(client, "conversations", {"title": "Second", "project_id": project}).json()["id"]
    headers = {
        "Origin": ORIGIN,
        "X-CSRF-Token": client.get("/api/v1/auth/csrf").json()["csrf_token"],
    }
    base = f"/api/v1/projects/{project}/tables"

    def upload(conversation_id=None, to=base):
        return client.post(
            to + "/upload",
            headers=headers,
            files={"file": ("scoped.csv", b"ra,dec\n56.6,24.1\n", "text/csv")},
            data={"conversation_id": conversation_id} if conversation_id else {},
        )

    independent = upload()
    doomed = upload(first)
    surviving = upload(second)
    assert [r.status_code for r in (independent, doomed, surviving)] == [200, 200, 200]
    assert len({r.json()["id"] for r in (independent, doomed, surviving)}) == 3
    assert doomed.json()["lineage"]["origin"]["conversation_id"] == first
    assert "conversation_id" not in independent.json()["lineage"]["origin"]
    assert upload(first, f"/api/v1/projects/{other_project}/tables").status_code == 409
    assert upload("not-a-uuid").status_code == 422
    body = {
        "dataset_id": doomed.json()["id"],
        "conditions": [{"column": "ra", "op": "gt", "value": 0}],
        "save_derived": True,
    }
    operated = client.post(
        base + f"/runs/filter_derive?conversation_id={first}", headers=headers, json=body
    )
    assert operated.status_code == 200, operated.text
    assert operated.json()["run"]["conversation_id"] == first
    output = operated.json()["output_dataset"]
    assert output["lineage"]["origin"]["conversation_id"] == first

    chat_path = f"/api/v1/conversations/{first}"
    assert client.post(chat_path + "/archive", headers=headers).status_code == 200
    assert client.get(base + f"/{doomed.json()['id']}").status_code == 200
    assert client.delete(chat_path, headers=headers).status_code == 204
    page = client.get(base).json()
    assert {d["id"] for d in page["datasets"]} == {
        independent.json()["id"],
        surviving.json()["id"],
    }
    assert page["runs"] == []
    assert upload(first).status_code == 404
    assert client.get(f"/api/v1/conversations/{second}").status_code == 200
