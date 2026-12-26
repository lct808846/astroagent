"""Public library overview and submission lifecycle regression with synthetic records only."""

from contextlib import closing
from pathlib import Path

import pytest
from test_identity_postgres import account, post, synthetic_admin
from test_identity_postgres import identity_client as identity_client
from test_v28_library import publication, upload


@pytest.mark.identity
@pytest.mark.postgres
def test_public_review_overview_optional_rights_submitter_and_withdrawal(identity_client):
    admin = identity_client
    migration = Path(__file__).resolve().parents[1] / "migrations/0002_library.sql"
    with admin.store.connect() as db:
        db.execute(migration.read_text(encoding="utf-8"))
    synthetic_admin(admin)
    with closing(admin.fresh()) as author, closing(admin.fresh()) as reader:
        author.store = reader.store = admin.store
        account(author, "qa-v3-contributor@example.org")
        account(reader, "qa-v3-member@example.org")
        # Blank legacy display name falls back exactly as other authenticated profile views do.
        with admin.store.connect() as db:
            db.execute(
                "UPDATE public.auth_users SET username='' WHERE email_key=%s",
                ("qa-v3-contributor@example.org",),
            )
        raw = publication()
        info = upload(author, "library/inspect", raw)
        # Distribution note is optional, explicit confirmation of rights is not.
        metadata = {"book": info["book"], "confirmed": True, "sha256": info["sha256"]}
        result = upload(author, "library/submissions", raw, metadata)
        key = result["id"]
        mine = "/api/v1/library/submissions/mine"
        review = "/api/v1/admin/library/submissions"
        own = author.get(mine).json()
        assert own["total"] == 1
        assert own["items"][0]["rights"] == ""
        assert own["items"][0]["submitter"] == "qa-v3-contributor"
        assert reader.get(mine).json()["total"] == 0
        assert reader.get(review).status_code == 403
        queue = admin.get(review + "?status=pending").json()
        assert queue["total"] == 1
        assert queue["items"][0]["submitter"] == "qa-v3-contributor"
        assert queue["items"][0]["id"] == key
        decision = f"admin/library/submissions/{key}/decision"
        assert post(
            admin,
            decision,
            {"action": "return", "revision": 1, "sha256": info["sha256"], "reason": "QA"},
        ).is_success
        assert admin.get(review + "?status=pending").json()["total"] == 0
        returned = author.get(mine + "?status=returned").json()
        assert returned["total"] == 1 and returned["items"][0]["reason"] == "QA"
        assert post(reader, f"library/submissions/{key}/withdraw?revision=1", {}).status_code == 409
        assert post(author, f"library/submissions/{key}/withdraw?revision=1", {}).is_success
        assert author.get(mine + "?status=returned").json()["total"] == 0
        withdrawn = admin.get(review + "?status=withdrawn").json()
        assert withdrawn["total"] == 1
        assert withdrawn["items"][0]["submitter"] == "qa-v3-contributor"
        assert withdrawn["items"][0]["revision"] == 2
        assert author.get(mine + "?status=withdrawn").json()["total"] == 1
        assert post(author, f"library/submissions/{key}/withdraw?revision=1", {}).status_code == 409
        assert post(
            author, f"library/submissions/{key}", {**metadata, "revision": 2}, "PATCH"
        ).is_success
        assert post(
            admin, decision, {"action": "publish", "revision": 3, "sha256": info["sha256"]}
        ).is_success
        edition_list = reader.get("/api/v1/library/editions").json()
        assert edition_list["total"] == 1 and len(edition_list["items"]) == 1
        assert "submitter" not in edition_list["items"][0]
        assert "rights" not in edition_list["items"][0]
        assert admin.get(review + "?status=published").json()["total"] == 1
        # Historical records may still have an empty subject array: they belong to Other.
        edition_id = edition_list["items"][0]["id"]
        with admin.store.connect() as db:
            db.execute(
                "UPDATE research_library.editions SET "
                "book=jsonb_set(book,'{subjects}','[]'::jsonb) WHERE id=%s",
                (edition_id,),
            )
        other = reader.get("/api/v1/library/editions?subject=other").json()
        assert other["total"] == 1 and other["items"][0]["id"] == edition_id
