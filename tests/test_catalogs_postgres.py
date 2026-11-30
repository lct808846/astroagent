"""Exercise the shared catalog using production identity and a disposable database."""

import json
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pytest
from test_identity_postgres import ORIGIN, account, post, synthetic_admin
from test_identity_postgres import identity_client as identity_client

from astroagent.catalog_store import install_catalog_schema

pytestmark = [pytest.mark.identity, pytest.mark.postgres]


def test_catalog_publish_query_and_access_policy(identity_client):
    client = identity_client
    assert client.get("/api/v1/catalogs").status_code == 401
    with client.store.connect() as db:
        install_catalog_schema(db)

    synthetic_admin(client)
    sample = (
        Path(__file__).resolve().parents[1] / "docs/development/v2.4.0/samples/meridian_a.csv"
    ).read_bytes()
    metadata = {
        "key": "meridian_a",
        "name": "Meridian A",
        "description": "Synthetic positional dataset",
        "institution": "Test fixture",
        "source_table": "meridian_a",
        "citation": "Siderfolio v2.4 test sample",
        "collected_on": "2026-11-29",
        "coverage": "Synthetic coordinates near zero right ascension",
        "source_id_column": "source_id",
        "coordinates": {"longitude": "ra", "latitude": "dec", "frame": "icrs"},
        "expected_sha256": sha256(sample).hexdigest(),
        "policy": {"allow_model_summary": True},
    }
    csrf_token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    files = {"file": ("meridian_a.csv", sample, "text/csv")}
    response = client.post(
        "/api/v1/catalogs/publish",
        data={"metadata": json.dumps(metadata)},
        files=files,
        headers={"Origin": ORIGIN, "X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 200, response.text
    detail = response.json()
    catalog_id = detail["entry"]["id"]
    assert detail["data"]["row_count"] == 3
    assert detail["entry"]["policy"]["allow_model_rows"] is False

    with closing(client.fresh()) as reader:
        reader.store = client.store
        account(reader, "catalog-reader@example.org")
        response = post(
            reader,
            "catalogs/sql",
            {"statement": "SELECT source_id FROM cat.meridian_a ORDER BY ra DESC LIMIT 1"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["rows"] == [["65225095641479808"]]
        assert reader.get(f"/api/v1/catalogs/{catalog_id}/original?version=1").status_code == 403
        assert post(reader, "catalogs/groups", {"name": "Reader group"}).status_code == 403

        policy = post(client, f"catalogs/{catalog_id}/policy", {"allow_download": True}, "PUT")
        assert policy.status_code == 200, policy.text
        download = reader.get(f"/api/v1/catalogs/{catalog_id}/original?version=1")
        assert download.status_code == 200
        assert download.content == sample
