"""PDF import compatibility, strict safety bounds and redacted diagnostics."""

import io
import re
import shutil
import subprocess
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from test_v3_literature_identity import synthetic_pdf

from astroagent import library, library_parser, literature_fulltext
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


def test_existing_attachment_structure_does_not_extract_text(monkeypatch):
    raw = synthetic_pdf()
    page = PdfReader(io.BytesIO(raw)).pages[0]
    monkeypatch.setattr(type(page), "extract_text", Mock(side_effect=MemoryError))
    assert library_parser._pdf(raw, structure_only=True)["format"] == "pdf"
    with pytest.raises(MemoryError):
        library_parser._pdf(raw)

    actual = library._read_document_once
    seen = []

    def structure_only(data, mode, **kwargs):
        seen.append(mode)
        assert mode == "pdf-inspect"
        return actual(data, mode, **kwargs)

    monkeypatch.setattr(library, "_read_document_once", structure_only)
    info, content, analysis = library.parse_document_bytes(
        raw, "translation.pdf", pdf_structure_only=True
    )
    assert seen == ["pdf-inspect"]
    assert content == raw and info.size == len(raw)
    assert analysis["text_sample_status"] == "deferred"


@pytest.mark.parametrize("code,status", [("library_resource_limit", 422), ("library_timeout", 504)])
def test_metadata_sampling_failure_does_not_reject_structurally_valid_pdf(
    monkeypatch, code, status
):
    raw = synthetic_pdf()
    actual = library._read_document_once

    def broken_font(data, mode, **kwargs):
        if mode == "pdf":
            raise ServiceError(status, code, "synthetic resource failure")
        return actual(data, mode, **kwargs)

    monkeypatch.setattr(library, "_read_document_once", broken_font)
    info, content, analysis = library.parse_document_bytes(raw, "translation.pdf")
    assert info.format == "pdf" and content == raw
    assert analysis["text_sample_status"] == "deferred"
    with pytest.raises(ServiceError) as exc:
        library.parse_document_bytes(raw[:-12], "translation.pdf")
    assert exc.value.error.code == "library_invalid"


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="Poppler is absent")
def test_bounded_alternate_page_text_parser(monkeypatch):
    raw = synthetic_pdf()
    actual = library._read_document_once
    seen = []

    def broken_font(data, mode, **kwargs):
        seen.append(mode)
        if mode == "pdf-layout":
            raise ServiceError(422, "library_resource_limit", "synthetic memory failure")
        return actual(data, mode, **kwargs)

    monkeypatch.setattr(library, "_read_document_once", broken_font)
    parsed = library.read_document_text(raw, "translation.pdf", pdf_page=1, pdf_layout=True)
    assert seen == ["pdf-layout", "pdf-text-fallback"]
    assert "Synthetic cluster study" in parsed["text"]
    assert parsed["pages"] == 1 and parsed["lines"] == []


def test_structural_only_import_never_accepts_truncated_or_encrypted():
    bad = synthetic_pdf()[:-12]
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=400)
    writer.encrypt("synthetic-password")
    data = io.BytesIO()
    writer.write(data)
    for raw, code in [(bad, "library_invalid"), (data.getvalue(), "library_pdf_encrypted")]:
        with pytest.raises(ServiceError) as exc:
            library.parse_document_bytes(raw, "translation.pdf", pdf_structure_only=True)
        assert exc.value.error.code == code


def test_pdf_structure_only_does_not_misclassify_epub_named_pdf():
    from test_v28_library import publication

    raw = publication()
    info, content, analysis = library.parse_document_bytes(
        raw, "mislabeled.pdf", pdf_structure_only=True
    )
    assert info.format == "epub"
    assert content == raw
    assert analysis["chapters"]
    assert "text_sample_status" not in analysis
