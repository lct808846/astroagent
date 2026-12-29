"""PDF import compatibility, strict safety bounds and redacted diagnostics."""

import io
import re
import subprocess
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from test_v3_literature_identity import synthetic_pdf

from astroagent import library, literature_fulltext
from astroagent.errors import ServiceError


def shifted_xref(raw):
    """A complete file with a publisher-like off-by-one xref offset."""
    return re.sub(
        rb"(startxref\s+)(\d+)(\s+%%EOF)",
        lambda match: match[1] + str(int(match[2]) + 1).encode() + match[3],
        raw,
    )


def test_pdf_compatibility_uses_real_parser_and_preserves_bytes():
    raw = shifted_xref(synthetic_pdf())
    with pytest.raises(PdfReadError):
        PdfReader(io.BytesIO(raw), strict=True)
    info, content, _ = library.parse_document_bytes(raw, "paper.pdf")
    assert info.format == "pdf"
    assert content == raw
    assert (
        "Synthetic cluster study"
        in library.read_document_text(raw, "paper.pdf", pdf_page=1)["text"]
    )


def test_pdf_whitespace_and_rejected_truncated_or_polyglot():
    raw = synthetic_pdf()
    assert library.parse_document_bytes(raw + b"\x00\r\n \t", "paper.pdf")[0].format == "pdf"
    for bad in (
        raw[:-10],
        raw + b"PK\x03\x04archive",
        b"%PDF-1.7\nstartxref\n1\n%%EOF",
        re.sub(rb"(startxref\s+)\d+", rb"\g<1>999999999", raw),
    ):
        with pytest.raises(ServiceError) as exc:
            library.parse_document_bytes(bad, "paper.pdf")
        assert exc.value.error.code == "library_invalid"


def test_password_protected_pdf_not_accepted():
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=400)
    writer.encrypt("synthetic-password")
    output = io.BytesIO()
    writer.write(output)
    with pytest.raises(ServiceError) as exc:
        library.read_document_text(output.getvalue(), "paper.pdf")
    assert exc.value.error.code == "library_pdf_encrypted"


@pytest.mark.parametrize(
    "exception, code, status, retryable",
    [
        (subprocess.TimeoutExpired(["sensitive-argument"], 30), "library_timeout", 504, True),
        (
            subprocess.CalledProcessError(22, ["sensitive-argument"]),
            "library_resource_limit",
            422,
            False,
        ),
        (OSError("sensitive-argument"), "library_parser_unavailable", 503, True),
    ],
)
def test_redacted_parser_errors(monkeypatch, caplog, exception, code, status, retryable):
    monkeypatch.setattr(library.subprocess, "run", Mock(side_effect=exception))
    with pytest.raises(ServiceError) as raised:
        library.read_document_text(b"synthetic-document", "private-filename.pdf")
    assert raised.value.error.code == code
    assert raised.value.status_code == status
    assert raised.value.error.retryable == retryable
    assert code in caplog.text
    assert "sensitive-argument" not in caplog.text
    assert "private-filename" not in caplog.text
    assert "synthetic-document" not in caplog.text


def test_parser_busy_retryable(monkeypatch):
    slots = Mock()
    slots.acquire.return_value = False
    monkeypatch.setattr(library, "_PARSERS", slots)
    with pytest.raises(ServiceError) as exc:
        library.read_document_text(synthetic_pdf(), "paper.pdf")
    assert exc.value.error.code == "library_busy"
    assert exc.value.error.retryable
    slots.release.assert_not_called()


def zotero_fixture(monkeypatch):
    client = Mock()
    client._get.return_value = (
        [
            {"key": key, "data": {"contentType": "application/pdf", "linkMode": "imported_file"}}
            for key in ("BAD123", "GOOD123")
        ],
        {},
    )
    monkeypatch.setattr(literature_fulltext, "ZoteroReadOnlyClient", lambda: client)
    service = Mock()
    service._require_zotero_credentials.return_value = ("12345", "synthetic-token")
    return service


def test_real_pdf_validation_tries_second_attachment(monkeypatch):
    service = zotero_fixture(monkeypatch)
    raw = synthetic_pdf()
    download = Mock(side_effect=[b"%PDF-1.7\ntruncated", raw])
    monkeypatch.setattr(literature_fulltext, "_download", download)
    assert (
        literature_fulltext._zotero(service, None, "ITEM123", validate=library.parse_document_bytes)
        == raw
    )
    assert download.call_count == 2


def test_real_pdf_validation_tries_public_source(monkeypatch):
    service = zotero_fixture(monkeypatch)
    monkeypatch.setattr(literature_fulltext, "_download", Mock(return_value=b"%PDF-1.7"))
    raw = synthetic_pdf()
    fetch = Mock(return_value=(raw, "paper.pdf"))
    monkeypatch.setattr(literature_fulltext, "fetch_arxiv_oa_pdf", fetch)
    item = SimpleNamespace(
        id="test", external_refs={"zotero_item_key": "ITEM123"}, arxiv_id="2404.12255", doi=[]
    )
    assert literature_fulltext.download_available(
        service, None, item, validate=library.parse_document_bytes
    ) == (raw, "paper.pdf", "arxiv_oa")
    fetch.assert_called_once_with("2404.12255")


def test_private_fetch_parse_fallback_then_store_only_valid_bytes(monkeypatch):
    from astroagent.api import library as api

    service = Mock()
    zotero = zotero_fixture(monkeypatch)
    service.literature = zotero
    book = library.Book(
        title="Synthetic title",
        authors="",
        identifier="",
        edition="",
        subjects=["astronomy"],
        kind="article",
    )
    item = SimpleNamespace(
        id="test",
        title="Synthetic title",
        external_refs={"zotero_item_key": "ITEM123"},
        doi=[],
        arxiv_id=None,
    )
    service.literature.store.get_item.return_value = item
    monkeypatch.setattr(api, "access", lambda *args, **kwargs: nullcontext())
    monkeypatch.setattr(api, "runtime", lambda _: SimpleNamespace(settings=None))
    monkeypatch.setattr(api, "classify_item", lambda _: book)
    save = Mock(return_value={"item_id": "test", "file_id": "file", "duplicate": False})
    monkeypatch.setattr(api, "store_private_file", save)
    raw = synthetic_pdf()
    download = Mock(side_effect=[b"%PDF-1.7", raw])
    monkeypatch.setattr(literature_fulltext, "_download", download)
    api.fetch_private_pdf("test", SimpleNamespace(source="auto"), Mock(), service)
    assert save.call_count == 1
    assert save.call_args.args[2][1] == raw
    assert service.literature.store.get_item.call_count == 1
    assert download.call_count == 2
    save.reset_mock()
    monkeypatch.setattr(literature_fulltext, "_download", Mock(return_value=b"%PDF-1.7"))
    with pytest.raises(ServiceError) as exc:
        api.fetch_private_pdf("test", SimpleNamespace(source="auto"), Mock(), service)
    assert exc.value.error.code == "library_invalid"
    save.assert_not_called()


def test_zotero_all_pages_and_exact_parent_attachments(monkeypatch):
    service = Mock()
    service._require_zotero_credentials.return_value = ("12345", "synthetic-token")
    client = Mock()

    def child(key, parent="ITEM123", mode="imported_file"):
        return {
            "key": key,
            "data": {
                "contentType": "application/pdf",
                "parentItem": parent,
                "linkMode": mode,
                "filename": key + ".pdf",
            },
        }

    client._get.side_effect = [
        ([child("PDF1"), child("WRONG", parent="OTHER1")], {"total-results": "4"}),
        ([child("PDF2"), child("LINK", mode="linked_url")], {"total-results": "4"}),
    ]
    monkeypatch.setattr(literature_fulltext, "ZoteroReadOnlyClient", lambda: client)
    _, _, entries = literature_fulltext._zotero_candidates(service, None, "ITEM123")
    assert entries == [("PDF1", "PDF1.pdf"), ("PDF2", "PDF2.pdf")]
    assert client._get.call_args_list[1].kwargs["params"]["start"] == 2


def test_zotero_shared_limit_stops_remaining_downloads(monkeypatch):
    service = zotero_fixture(monkeypatch)
    download = Mock(side_effect=ServiceError(429, "library_busy", "busy", retryable=True))
    monkeypatch.setattr(literature_fulltext, "_download", download)
    files, failures, error = literature_fulltext.fetch_zotero_attachments(
        service, None, "ITEM123", save=Mock()
    )
    assert files == []
    assert len(failures) == 2
    assert error.error.code == "library_busy"
    assert failures[1]["retryable"]
    assert download.call_count == 1
