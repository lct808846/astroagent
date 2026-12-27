"""Synthetic API acceptance for project image references, without external services."""

from uuid import uuid4

from fastapi.testclient import TestClient

from astroagent.api import catalogs, projects
from astroagent.main import app


def test_image_reference_roundtrip_and_summary(monkeypatch):
    one, two = str(uuid4()), str(uuid4())
    fixtures = {
        one: {"id": one, "filename": "one.fits", "sha256": "a" * 64, "can_download": True},
        two: {"id": two, "filename": "two.fits", "sha256": "b" * 64, "can_download": False},
    }
    monkeypatch.setitem(app.dependency_overrides, catalogs._context, lambda: (None, {}))
    monkeypatch.setattr(
        projects,
        "_image_rows",
        lambda ctx, ids, *, for_model=False: [dict(fixtures[k]) for k in ids if k in fixtures],
    )
    with TestClient(app) as client:
        created = client.post("/api/v1/projects", json={"name": "Image refs QA"})
        assert created.status_code == 201, created.text
        identifier = created.json()["id"]
        url = f"/api/v1/projects/{identifier}/images"
        assert client.get(url).json() == {"items": [], "unavailable": []}
        saved = client.post(url, json={"ids": [one, two, one]})
        assert saved.status_code == 200, saved.text
        assert saved.json() == {"total": 2}
        summary = client.get(f"/api/v1/projects/{identifier}/summary")
        assert summary.status_code == 200, summary.text
        assert summary.json()["counts"]["images"] == 2
        listed = client.get(url).json()
        assert len(listed["items"]) == 2 and not listed["unavailable"]
        assert all("sha256" not in row and not row["changed"] for row in listed["items"])
        assert client.post(url, json={"ids": [one], "note": "QA note"}).status_code == 200
        fixtures[one]["sha256"] = "c" * 64
        assert client.post(url, json={"ids": [one], "note": "QA changed"}).status_code == 200
        row = next(row for row in client.get(url).json()["items"] if row["id"] == one)
        assert row["note"] == "QA changed" and row["changed"]
        assert client.post(url, json={"ids": [two, str(uuid4())]}).status_code == 404
        assert len(client.get(url).json()["items"]) == 2
        assert client.post(url, json={"ids": [one], "remove": True}).json() == {"total": 1}
        assert one in fixtures  # Only the reference is removed.
        del fixtures[two]
        assert client.get(url).json() == {"items": [], "unavailable": [two]}
        assert client.post(url, json={"ids": [two], "remove": True}).json() == {"total": 0}
