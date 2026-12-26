"""Save two research results of the same name through the authenticated API."""

from uuid import uuid4

import pytest
from test_conversations import RecordingAgent
from test_identity_postgres import account, post
from test_identity_postgres import identity_client as identity_client

pytestmark = [pytest.mark.identity, pytest.mark.postgres]


def test_two_gaia_result_saves_with_same_name_are_visible(identity_client, monkeypatch):
    client = identity_client
    account(client, "workbench-saved-result@example.org")
    monkeypatch.setattr("astroagent.api.conversations.get_agent", lambda: RecordingAgent())
    project = post(client, "projects", {"name": "Synthetic research result"}).json()["id"]
    conversation = post(
        client, "conversations", {"title": "Synthetic Gaia result", "project_id": project}
    ).json()["id"]
    base = f"projects/{project}/tables"
    saved = []
    for revision in range(2):
        turn = post(
            client,
            f"conversations/{conversation}/turns",
            {
                "client_request_id": str(uuid4()),
                "message": "Synthetic Gaia result",
                "expected_revision": revision,
            },
        )
        assert turn.status_code == 200, turn.text[:400]
        data = post(
            client,
            base + "/from-gaia",
            {
                "source_kind": "turn",
                "conversation_id": conversation,
                "turn_id": turn.json()["turn_id"],
                "query_index": 0,
                "name": "Sample",
                "save_as_durable": True,
                "idempotency_key": str(uuid4()),
            },
        )
        assert data.status_code == 200, data.text[:400]
        saved.append(data.json())
    assert [row["version_label"] for row in saved] == ["v1", "v2"]
    assert [row["name"] for row in saved] == ["Sample v1", "Sample v2"]
    assert all(row["row_count"] == 100 for row in saved)
    listed = client.get("/api/v1/" + base)
    assert listed.status_code == 200, listed.text
    assert {row["id"] for row in listed.json()["datasets"]} >= {row["id"] for row in saved}
