"""Synthetic authenticated API acceptance for private paper originals."""

from io import BytesIO
from uuid import uuid4

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from test_identity_postgres import ORIGIN, account, post
from test_identity_postgres import identity_client as identity_client


def synthetic_pdf():
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=400)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 30 300 Td (Synthetic cluster study) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.identity
@pytest.mark.postgres
def test_pdf_import_link_read_and_doi_fetch(identity_client, monkeypatch):
    client = identity_client
    account(client, "literatureqa@example.org")
    project = post(client, "projects", {"name": "Synthetic library project"})
    assert project.status_code == 201, project.text
    pid = project.json()["id"]
    preview = post(
        client,
        "literature/import/preview",
        {
            "mode": "manual",
            "title": "Synthetic Cluster Study",
            "authors": ["Test, A."],
            "year": 2026,
            "doi": "10.1234/synthetic",
        },
    )
    assert preview.status_code == 200, preview.text
    confirmed = post(
        client,
        "literature/import/confirm",
        {
            "client_request_id": str(uuid4()),
            "mode": "manual",
            "import_source": "manual_form",
            "candidate": preview.json()["candidate"],
        },
    )
    assert confirmed.status_code == 200, confirmed.text
    iid = confirmed.json()["items"][0]["item_id"]
    prefix = f"/api/v1/literature/items/{iid}"
    pdf = synthetic_pdf()
    attached = client.post(
        prefix + "/attach-pdf",
        files={"file": ("paper.pdf", pdf, "application/pdf")},
        data={"project_id": pid, "client_request_id": str(uuid4())},
        headers={
            "Origin": ORIGIN,
            "X-CSRF-Token": client.get("/api/v1/auth/csrf").json()["csrf_token"],
        },
    )
    assert attached.status_code == 200, attached.text
    link = attached.json()["link"]
    path = (
        f"/api/v1/projects/{pid}/documents/{link['document_id']}"
        f"/versions/{link['version_id']}/content"
    )
    retrieved = client.get(path)
    assert retrieved.status_code == 200 and retrieved.content == pdf, retrieved.text[:100]
    assert (
        client.get(prefix + "/knowledge-links").json()["links"][0]["version_id"]
        == link["version_id"]
    )
    assert client.get("/api/v1/literature/items?fmt=pdf").json()["total"] == 1
    monkeypatch.setattr("astroagent.literature_fulltext._doi_pdf", lambda doi: pdf)
    fetched = post(
        client,
        f"literature/items/{iid}/fetch-fulltext",
        {"confirmed": True, "project_id": pid, "client_request_id": str(uuid4())},
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["duplicate"] is True
