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
def test_pdf_import_link_read_and_doi_fetch(identity_client, monkeypatch):  # noqa: F811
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


@pytest.mark.identity
@pytest.mark.postgres
def test_private_pdf_direct_upload_existing_item(identity_client, monkeypatch):  # noqa: F811
    """Both authenticated browser attachment entries post multipart to files/pdf."""
    from contextlib import closing
    from pathlib import Path

    client = identity_client
    with client.store.connect() as db:
        db.execute(
            (Path(__file__).resolve().parents[1] / "migrations/0002_library.sql").read_text(
                encoding="utf-8"
            )
        )
    account(client, "pdf-direct@example.org")
    preview = post(
        client,
        "literature/import/preview",
        {"mode": "manual", "title": "Synthetic Direct Upload", "authors": ["Test, A."]},
    )
    assert preview.is_success, preview.text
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
    assert confirmed.is_success, confirmed.text
    iid = confirmed.json()["items"][0]["item_id"]
    route = f"/api/v1/literature/items/{iid}/files"
    pdf = synthetic_pdf()
    headers = {
        "Origin": ORIGIN,
        "X-CSRF-Token": client.get("/api/v1/auth/csrf").json()["csrf_token"],
    }

    def upload(member, *, request_headers=headers, data=pdf):
        return member.post(
            route + "/pdf",
            files={"file": ("synthetic.pdf", data, "application/pdf")},
            headers=request_headers,
        )

    # The transport exception is limited to the exact upload route.
    assert post(client, f"literature/items/{iid}/files/pdf", {}).status_code == 415
    assert (
        client.post(
            route + "/fetch",
            headers=headers,
            files={"file": ("synthetic.pdf", pdf, "application/pdf")},
        ).status_code
        == 415
    )
    assert (
        upload(client, request_headers={**headers, "Content-Encoding": "gzip"}).status_code == 415
    )
    assert (
        upload(
            client, request_headers={**headers, "Origin": "https://untrusted.example"}
        ).status_code
        == 403
    )
    assert upload(client, request_headers={"Origin": ORIGIN}).status_code == 403
    with monkeypatch.context() as bounded:
        bounded.setattr("astroagent.local_access.LITERATURE_PDF_UPLOAD_LIMIT", 1024)
        oversize = upload(client, data=b"x" * (66 * 1024))
        assert oversize.status_code == 413, oversize.text

    response = upload(client)
    assert response.is_success, response.text
    receipt = response.json()
    assert receipt["item_id"] == iid
    assert not receipt["duplicate"]
    assert (
        client.get(f"/api/v1/library/files/{receipt['file_id']}/download?scope=private").content
        == pdf
    )
    repeat = upload(client)
    assert repeat.is_success and repeat.json()["duplicate"], repeat.text
    assert repeat.json()["file_id"] == receipt["file_id"]
    assert [item["id"] for item in client.get(route).json()["files"]] == [receipt["file_id"]]

    # Another signed-in tenant cannot attach to or download this item.
    with closing(client.fresh()) as stranger:
        stranger.store = client.store
        account(stranger, "pdf-stranger@example.org")
        stranger_headers = {
            "Origin": ORIGIN,
            "X-CSRF-Token": stranger.get("/api/v1/auth/csrf").json()["csrf_token"],
        }
        denied = upload(stranger, request_headers=stranger_headers)
        assert denied.status_code == 404, denied.text
        assert (
            stranger.get(
                f"/api/v1/library/files/{receipt['file_id']}/download?scope=private"
            ).status_code
            == 404
        )


@pytest.mark.identity
@pytest.mark.postgres
def test_zotero_multiple_pdfs_partial_success_retry_and_isolation(identity_client, monkeypatch):  # noqa: F811
    from contextlib import closing
    from pathlib import Path
    from unittest.mock import Mock

    from astroagent import library
    from astroagent import literature_fulltext as fulltext
    from astroagent.literature_service import LiteratureService

    parse_modes = []
    actual_parser = library._read_document_once

    def structure_only(data, mode, **kwargs):
        parse_modes.append(mode)
        assert mode == "pdf-inspect", "attachment sync must not extract PDF page text"
        return actual_parser(data, mode, **kwargs)

    monkeypatch.setattr(library, "_read_document_once", structure_only)

    author = identity_client
    with author.store.connect() as db:
        db.execute(
            (Path(__file__).resolve().parents[1] / "migrations/0002_library.sql").read_text(
                encoding="utf-8"
            )
        )
    account(author, "zotero-author@example.org")
    confirmed = post(
        author,
        "literature/zotero/sync/confirm",
        {
            "client_request_id": str(uuid4()),
            "entries": [
                {
                    "zotero_item_key": "PARENT1",
                    "change_status": "new",
                    "candidate": {
                        "provider": "manual",
                        "title": "Synthetic Zotero bibliography",
                        "authors": ["Test, A."],
                        "year": 2026,
                        "import_source": "zotero_sync",
                    },
                }
            ],
        },
    )
    assert confirmed.is_success, confirmed.text
    item_id = confirmed.json()["items"][0]["item_id"]
    assert item_id
    prefix = f"literature/items/{item_id}"
    before = author.get("/api/v1/" + prefix).json()
    first_pdf = synthetic_pdf()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=300)
    stream = BytesIO()
    writer.write(stream)
    translated_pdf = stream.getvalue()
    assert first_pdf != translated_pdf
    children = [
        {
            "key": key,
            "data": {
                "contentType": mime,
                "linkMode": mode,
                "parentItem": parent,
                "filename": filename,
            },
        }
        for key, mime, mode, parent, filename in [
            ("ENPDF1", "application/pdf", "imported_file", "PARENT1", "Original.pdf"),
            ("BADPDF1", "application/pdf", "imported_file", "PARENT1", "Broken.pdf"),
            ("ZHPDF1", "application/pdf", "imported_url", "PARENT1", "中文译文.pdf"),
            ("LINKED", "application/pdf", "linked_url", "PARENT1", "Unrelated link.pdf"),
            ("WRONG", "application/pdf", "imported_file", "OTHER1", "Unrelated paper.pdf"),
            ("TXTFILE", "text/plain", "imported_file", "PARENT1", "Not a PDF.txt"),
        ]
    ]
    client = Mock()
    client._get.return_value = (children, {})
    monkeypatch.setattr(fulltext, "ZoteroReadOnlyClient", lambda: client)
    monkeypatch.setattr(
        LiteratureService, "_require_zotero_credentials", lambda *args: ("123", "synthetic-token")
    )
    source = {"ENPDF1": first_pdf, "BADPDF1": b"%PDF-1.7", "ZHPDF1": translated_pdf}
    seen = []

    def download(url, **_):
        key = url.split("/")[-2]
        seen.append(key)
        return source[key]

    monkeypatch.setattr(fulltext, "_download", download)
    request = {"source": "auto", "confirmed": True}
    fetched = post(author, prefix + "/files/fetch", request)
    assert fetched.is_success, fetched.text
    result = fetched.json()
    assert [file["filename"] for file in result["files"]] == ["Original.pdf", "中文译文.pdf"]
    assert all(not file["duplicate"] for file in result["files"])
    assert len(result["failures"]) == 1
    assert result["failures"][0]["attachment_key"] == "BADPDF1"
    assert result["failures"][0]["code"] == "library_invalid"
    assert seen == ["ENPDF1", "BADPDF1", "ZHPDF1"]
    assert parse_modes == ["pdf-inspect"] * 3
    attachments = author.get("/api/v1/" + prefix + "/files").json()["files"]
    assert len(attachments) == 2
    assert {file["book"]["title"] for file in attachments} == {"Original", "中文译文"}
    ids = {file["filename"]: file["file_id"] for file in result["files"]}
    assert (
        author.get(
            "/api/v1/library/files/" + ids["Original.pdf"] + "/download?scope=private"
        ).content
        == first_pdf
    )
    assert (
        author.get(
            "/api/v1/library/files/" + ids["中文译文.pdf"] + "/download?scope=private"
        ).content
        == translated_pdf
    )
    assert author.get("/api/v1/" + prefix).json() == before

    # Retry after remote repair: two original files remain; the repaired remote
    # file matches the original hash, so no additional physical duplicate.
    source["BADPDF1"] = first_pdf
    again = post(author, prefix + "/files/fetch", request)
    assert again.is_success and again.json()["duplicate"], again.text
    assert again.json()["failures"] == []
    assert len(again.json()["files"]) == 3
    assert again.json()["files"][1]["file_id"] == ids["Original.pdf"]
    assert len(author.get("/api/v1/" + prefix + "/files").json()["files"]) == 2
    assert author.get("/api/v1/literature/items").json()["total"] == 1
    with closing(author.fresh()) as reader:
        reader.store = author.store
        account(reader, "zotero-reader@example.org")
        assert post(reader, prefix + "/files/fetch", request).status_code == 404
        assert (
            reader.get(
                "/api/v1/library/files/" + ids["Original.pdf"] + "/download?scope=private"
            ).status_code
            == 404
        )
