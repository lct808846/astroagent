"""Synthetic publications only. The identity fixture uses an isolated disposable database."""

import io
import json
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

import pytest
from test_identity_postgres import ORIGIN, account, post, synthetic_admin
from test_identity_postgres import identity_client as identity_client

from astroagent.library import classify
from astroagent.library_parser import _epub


def publication():
    output = io.BytesIO()
    with ZipFile(output, "w") as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr(
            "META-INF/container.xml",
            '<container><rootfiles><rootfile full-path="OPS/package.opf"/></rootfiles></container>',
        )
        book.writestr(
            "OPS/package.opf",
            "<package><metadata><title>医学影像学教材</title><creator>Example</creator></metadata>"
            '<manifest><item id="one" href="one.xhtml"/></manifest>'
            '<spine><itemref idref="one"/></spine></package>',
        )
        book.writestr(
            "OPS/one.xhtml",
            "<html><body><h1>医学影像学</h1><script>unsafe()</script><p>示例</p></body></html>",
        )
    return output.getvalue()


def test_subjects_and_chapters():
    parsed = _epub(publication())
    assert "unsafe" not in parsed["chapters"][0]["text"]
    assert classify(parsed["sample"], "epub")[:2] == (["medicine.imaging"], "book")
    labels, kind, _ = classify("基于大规模影像数据的医学图像分析 期刊论文", "pdf")
    assert set(labels) == {"medicine.imaging", "data"} and kind == "article"
    assert classify("银河系疏散星团自行研究 期刊论文", "pdf")[:2] == (
        ["astronomy.stellar"],
        "article",
    )
    assert classify("", "pdf")[:2] == (["other"], "")
    bad = io.BytesIO(publication())
    with ZipFile(bad, "a") as book:
        book.writestr("../unsafe", "forbidden")
    with pytest.raises(ValueError):
        _epub(bad.getvalue())


def upload(client, path, raw, data=None):
    response = client.post(
        "/api/v1/" + path,
        files={"file": ("sample.pdf", raw, "application/octet-stream")},
        data={"data": json.dumps(data)} if data else {},
        headers={
            "Origin": ORIGIN,
            "X-CSRF-Token": client.get("/api/v1/auth/csrf").json()["csrf_token"],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.identity
@pytest.mark.postgres
def test_shared_and_private_lifecycle(identity_client):
    admin = identity_client
    catalog = "/api/v1/library/editions"
    assert admin.get(catalog).status_code == 401
    migration = Path(__file__).resolve().parents[1] / "migrations/0002_library.sql"
    with admin.store.connect() as db:
        db.execute(migration.read_text(encoding="utf-8"))
    synthetic_admin(admin)
    with closing(admin.fresh()) as author, closing(admin.fresh()) as reader:
        author.store = reader.store = admin.store
        account(author, "author@example.org")
        account(reader, "reader@example.org")
        raw = publication()
        info = upload(author, "library/inspect", raw)
        assert info["format"] == "epub"
        private = upload(author, "literature/files", raw, info["book"])
        item = private["item_id"]
        path = f"/api/v1/literature/items/{item}/files"
        file_id = author.get(path).json()["files"][0]["id"]
        original = f"/api/v1/library/files/{file_id}/download?scope=private"
        assert author.get(original).content == raw
        assert reader.get(original).status_code == admin.get(original).status_code == 404
        payload = {
            "book": info["book"],
            "rights": "Synthetic",
            "confirmed": True,
            "sha256": info["sha256"],
        }
        submission = post(author, f"library/submissions/from-private/{file_id}", payload).json()
        key = submission["id"]
        queue = author.get("/api/v1/library/submissions/mine?status=pending").json()
        assert [entry["id"] for entry in queue["items"]] == [key]
        decision = f"admin/library/submissions/{key}/decision"
        approve = {"action": "publish", "revision": 1, "sha256": info["sha256"]}
        public = f"/api/v1/library/files/{key}"
        assert reader.get(catalog).json()["items"] == []
        assert reader.get(public + "/preview?scope=submission").status_code == 404
        assert post(reader, decision, approve).status_code == 403
        assert post(
            admin, decision, {**approve, "action": "return", "reason": "Edition"}
        ).is_success
        assert post(
            author, f"library/submissions/{key}", {**payload, "revision": 1}, "PATCH"
        ).is_success
        assert post(admin, decision, approve).status_code == 409
        published = post(admin, decision, {**approve, "revision": 2})
        assert published.is_success, published.text
        assert post(admin, decision, {**approve, "revision": 2}).status_code == 409
        edition = published.json()["edition_id"]
        for member in (reader, author):
            result = member.get(catalog + "?subject=medicine&kind=book&fmt=epub").json()
            assert result["items"][0]["id"] == edition
            assert "rights" not in result["items"][0]
            assert member.get(public + "/download").content == raw
            assert member.get(public + "/preview").json()["chapters"] == ["医学影像学"]
        link = {"edition_id": edition}
        first = post(reader, "literature/library-links", link).json()
        assert first["item_id"] == post(reader, "literature/library-links", link).json()["item_id"]
        assert reader.get("/api/v1/literature/items?subject=medicine&fmt=epub").json()["total"] == 1
        assert post(
            admin,
            f"admin/library/editions/{edition}",
            {
                "revision": 1,
                "action": "remove",
                "reason": "Synthetic",
            },
            "PATCH",
        ).is_success
        assert reader.get(catalog).json()["items"] == []
        assert reader.get(public + "/download", headers={"Range": "bytes=0-9"}).status_code == 404
        assert author.get(original).content == raw
        assert reader.get("/api/v1/literature/items").json()["total"] == 1
        for value in ("completed", "skipped"):
            saved = post(
                reader, "workspace-preferences", {"values": {"guideCatalogs": value}}, "PATCH"
            )
            assert saved.json()["values"]["guideCatalogs"] == "completed"
        assert "guideCatalogs" not in author.get("/api/v1/workspace-preferences").json()["values"]


@pytest.mark.identity
@pytest.mark.postgres
def test_old_library_file_format_upgrade_preserves_existing_record(identity_client):
    from uuid import uuid4

    from scripts.release_assets import library_format_definition

    client = identity_client
    account(client)
    migrations = Path(__file__).resolve().parents[1] / "migrations"
    key = str(uuid4())
    content = b"synthetic old PDF bytes"
    with client.store.connect() as db:
        db.execute((migrations / "0002_library.sql").read_text(encoding="utf-8"))
        db.execute(
            "INSERT INTO research_library.submissions(id,book,rights,status) "
            "VALUES (%s,'{}','synthetic','pending')",
            (key,),
        )
        db.execute(
            "INSERT INTO research_library.files(id,format,identifier,sha256,content,analysis) "
            "VALUES (%s,'pdf','synthetic','hash',%s,'{}')",
            (key, content),
        )
        definition = db.execute(
            "SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint "
            "WHERE conrelid='research_library.files'::regclass AND conname='files_format_check'"
        ).fetchone()["definition"]
        assert definition == library_format_definition(("pdf", "epub"))
    with client.store.connect() as db:
        db.execute((migrations / "0003_library_formats.sql").read_text(encoding="utf-8"))
        row = db.execute(
            "SELECT format,content FROM research_library.files WHERE id=%s", (key,)
        ).fetchone()
        assert row["format"] == "pdf" and bytes(row["content"]) == content
        definition = db.execute(
            "SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint "
            "WHERE conrelid='research_library.files'::regclass AND conname='files_format_check'"
        ).fetchone()["definition"]
        assert definition == library_format_definition(
            ("pdf", "epub", "docx", "txt", "md", "tex", "html")
        )
        for fmt in ("docx", "txt", "md", "tex", "html"):
            new_key = str(uuid4())
            db.execute(
                "INSERT INTO research_library.submissions(id,book,rights,status) "
                "VALUES (%s,'{}','synthetic','pending')",
                (new_key,),
            )
            db.execute(
                "INSERT INTO research_library.files(id,format,identifier,sha256,content,analysis) "
                "VALUES (%s,%s,'synthetic','hash',%s,'{}')",
                (new_key, fmt, b"synthetic"),
            )
        assert db.execute("SELECT count(*) AS n FROM research_library.files").fetchone()["n"] == 6
