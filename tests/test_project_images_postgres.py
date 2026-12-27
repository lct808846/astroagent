"""Image-reference lifecycle using production identity and a disposable PostgreSQL."""

from contextlib import closing
from uuid import uuid4

import pytest
from test_identity_postgres import account, post
from test_identity_postgres import identity_client as identity_client

from astroagent.catalog_store import install_catalog_schema
from astroagent.image_db import ensure_schema

pytestmark = [pytest.mark.identity, pytest.mark.postgres]


def test_filter_save_image_refs_retains_source_and_enforces_scope(identity_client):
    client = identity_client
    first, second = str(uuid4()), str(uuid4())
    with client.store.connect() as db:
        install_catalog_schema(db)
        ensure_schema(db)
        db.execute(
            "INSERT INTO astronomy_catalog.images "
            "(id,locator,filename,target_name,em_band,sha256,downloadable) "
            "VALUES (%s,%s,'qa-first.fits','QA M45','optical',%s,true), "
            "(%s,%s,'qa-second.fits','QA M42','infrared',%s,false)",
            (first, first + ".fits", "a" * 64, second, second + ".fits", "b" * 64),
        )
    account(client)
    search = client.get("/api/v1/images/search?q=QA&band=optical")
    assert search.status_code == 200, search.text
    assert [item["id"] for item in search.json()["items"]] == [first]
    p = post(client, "projects", {"name": "Synthetic image collections"})
    assert p.status_code == 201, p.text
    project_id = p.json()["id"]
    path = f"projects/{project_id}/images"
    saved = post(client, path, {"ids": [first, second, first]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["total"] == 2
    assert client.get(f"/api/v1/projects/{project_id}/summary").json()["counts"]["images"] == 2
    details = client.get("/api/v1/" + path).json()
    items = {item["id"]: item for item in details["items"]}
    assert set(items) == {first, second} and not details["unavailable"]
    assert items[first]["can_download"] is True
    assert items[second]["can_download"] is False
    assert "sha256" not in items[first] and "locator" not in items[first]
    assert not items[first]["changed"]
    # A project reference must not make an unreleased image available to the model.
    from astroagent.image_service import project_images

    with client.store.connect() as db:
        db.execute(
            "UPDATE astronomy_catalog.images SET data_rights='proprietary', release_date=NULL "
            "WHERE id=%s",
            (second,),
        )
        assert {row["id"] for row in project_images(db, [first, second])} == {first, second}
        assert {row["id"] for row in project_images(db, [first, second], for_model=True)} == {first}
        db.execute(
            "UPDATE astronomy_catalog.images SET data_rights='public' WHERE id=%s",
            (second,),
        )
    assert post(client, path, {"ids": [first], "note": "QA private note"}).status_code == 200
    # Note changes must not silently re-baseline the original image hash.
    with client.store.connect() as db:
        db.execute(
            "UPDATE astronomy_catalog.images SET sha256=%s WHERE id=%s",
            ("c" * 64, first),
        )
    assert post(client, path, {"ids": [first], "note": "QA revised note"}).status_code == 200
    updated = client.get("/api/v1/" + path).json()
    item = next(row for row in updated["items"] if row["id"] == first)
    assert item["note"] == "QA revised note" and item["changed"]
    with closing(client.fresh()) as other:
        other.store = client.store
        account(other, "imagery-other@example.org")
        assert other.get("/api/v1/" + path).status_code == 404
        assert post(other, path, {"ids": [first]}).status_code == 404
        assert post(other, path, {"ids": [first], "remove": True}).status_code == 404
    invalid = post(client, path, {"ids": [first, str(uuid4())], "note": "not persisted"})
    assert invalid.status_code == 404
    assert post(client, path, {"ids": [first], "remove": True}).json()["total"] == 1
    assert client.get(f"/api/v1/images/{first}").status_code == 200
    assert client.get(f"/api/v1/projects/{project_id}/summary").json()["counts"]["images"] == 1
    with client.store.connect() as db:
        db.execute("UPDATE astronomy_catalog.images SET archived=true WHERE id=%s", (second,))
    assert client.get("/api/v1/" + path).json() == {"items": [], "unavailable": [second]}
    assert post(client, path, {"ids": [second], "remove": True}).json()["total"] == 0
