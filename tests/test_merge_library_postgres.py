"""Acceptance of the merged library and account lookup using synthetic tenants."""

from contextlib import closing
from pathlib import Path

import pytest
from test_identity_postgres import account, post, synthetic_admin
from test_identity_postgres import identity_client as identity_client
from test_v3_literature_identity import synthetic_pdf
from test_v28_library import upload


@pytest.mark.identity
@pytest.mark.postgres
def test_merge_move_and_account_directory(identity_client):  # noqa: F811
    admin = identity_client
    with admin.store.connect() as db:
        db.execute(
            (Path(__file__).resolve().parents[1] / "migrations/0002_library.sql").read_text(
                encoding="utf-8"
            )
        )
    synthetic_admin(admin)
    with closing(admin.fresh()) as author, closing(admin.fresh()) as reader:
        author.store = reader.store = admin.store
        account(author, "merge-author@example.org")
        account(reader, "merge-reader@example.org")
        raw = synthetic_pdf()
        info = upload(author, "library/inspect", raw)
        private = upload(author, "literature/files", raw, info["book"])
        private_files = author.get(f"/api/v1/literature/items/{private['item_id']}/files").json()[
            "files"
        ]
        file_id = private_files[0]["id"]
        submission = post(
            author,
            f"library/submissions/from-private/{file_id}",
            {
                "book": info["book"],
                "rights": "Synthetic test",
                "confirmed": True,
                "sha256": info["sha256"],
            },
        )
        assert submission.is_success, submission.text
        published = post(
            admin,
            f"admin/library/submissions/{submission.json()['id']}/decision",
            {"action": "publish", "revision": 1, "sha256": info["sha256"]},
        )
        assert published.is_success, published.text
        edition = published.json()["edition_id"]
        project = post(reader, "projects", {"name": "Merged synthetic project"})
        assert project.is_success, project.text
        payload = {"edition_id": edition, "project_id": project.json()["id"]}
        linked = post(reader, "literature/library-links/move-to-project", payload)
        assert linked.is_success, linked.text
        assert linked.json()["project_id"] == payload["project_id"]
        second = post(reader, "literature/library-links/move-to-project", payload)
        assert second.is_success and second.json()["duplicate"], second.text
        assert post(author, "literature/library-links/move-to-project", payload).status_code == 404
        prefix = "/api/v1/papers/directory/users"
        for query in ("", "?q=merge", "?q=%25"):
            response = reader.get(prefix + query)
            assert response.is_success and response.json()["items"] == [], response.text
        known = reader.get(prefix + "?q=merge-author%40example.org")
        assert known.is_success, known.text
        assert [x["email"] for x in known.json()["items"]] == ["merge-author@example.org"]
