"""Synthetic full-text and citation regressions for the v3 library."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from astroagent import literature_fulltext as fulltext
from astroagent.arxiv import ARXIV_MAX_PDF_BYTES
from astroagent.document_limits import MAX_DOCUMENT_BYTES
from astroagent.errors import ServiceError


class Response:
    def __init__(self, status=200, body=b"%PDF-1.7", headers=None):
        self.status_code = status
        self.body = body
        self.headers = headers or {}
        self.is_redirect = status in (301, 302, 303, 307, 308)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def iter_content(self, chunk_size):
        yield self.body


def test_fulltext_uses_100mib_limit_and_never_forwards_zotero_token(monkeypatch):
    seen = []
    monkeypatch.setattr(fulltext, "validate_trusted_scientific_host", lambda *args: None)
    monkeypatch.setattr(fulltext, "reserve_request", lambda *args: None)
    replies = iter(
        [
            Response(
                302, headers={"Location": "https://zoterofilestorage.s3.amazonaws.com/sample"}
            ),
            Response(),
        ]
    )

    def request(url, **kwargs):
        seen.append((url, kwargs["headers"]))
        return next(replies)

    monkeypatch.setattr(fulltext.requests, "get", request)
    assert MAX_DOCUMENT_BYTES == ARXIV_MAX_PDF_BYTES == 100 * 1024**2
    assert (
        fulltext._download("https://api.zotero.org/users/1/items/TEST/file", zotero_key="fake")
        == b"%PDF-1.7"
    )
    assert seen[0][1]["Zotero-API-Key"] == "fake"
    assert "Zotero-API-Key" not in seen[1][1]


def test_fulltext_untrusted_redirect_never_requests_second_host(monkeypatch):
    monkeypatch.setattr(fulltext, "validate_trusted_scientific_host", lambda *args: None)
    monkeypatch.setattr(fulltext, "reserve_request", lambda *args: None)
    request = Mock(return_value=Response(302, headers={"Location": "https://example.invalid/file"}))
    monkeypatch.setattr(fulltext.requests, "get", request)
    with pytest.raises(ServiceError) as exc:
        fulltext._download("https://api.zotero.org/users/1/items/TEST/file", zotero_key="fake")
    assert exc.value.status_code == 403
    assert request.call_count == 1


@pytest.mark.parametrize(
    "status,headers,code",
    [
        (302, {}, "fulltext_redirect"),
        (429, {}, "fulltext_rate_limited"),
        (503, {}, "fulltext_network"),
    ],
)
def test_fulltext_reports_upstream_errors(monkeypatch, status, headers, code):
    monkeypatch.setattr(fulltext, "validate_trusted_scientific_host", lambda *args: None)
    monkeypatch.setattr(fulltext, "reserve_request", lambda *args: None)
    monkeypatch.setattr(
        fulltext.requests, "get", lambda *args, **kwargs: Response(status, headers=headers)
    )
    with pytest.raises(ServiceError) as exc:
        fulltext._download("https://europepmc.org/articles/PMC123?pdf=render")
    assert exc.value.error.code == code


def test_doi_only_downloads_exact_open_access_identifier(monkeypatch):
    monkeypatch.setattr(fulltext, "validate_trusted_scientific_host", lambda *args: None)
    monkeypatch.setattr(fulltext, "reserve_request", lambda *args: None)
    data = {
        "resultList": {
            "result": [
                {"doi": "10.1234/wrong", "isOpenAccess": "Y", "pmcid": "PMC123"},
                {"doi": "10.1234/correct", "isOpenAccess": "N", "pmcid": "PMC456"},
                {"doi": "10.1234/correct", "isOpenAccess": "Y", "pmcid": "PMC789"},
            ]
        }
    }
    monkeypatch.setattr(
        fulltext.requests, "get", lambda *args, **kwargs: Response(body=json.dumps(data).encode())
    )
    fetch = Mock(return_value=b"%PDF-1.7")
    monkeypatch.setattr(fulltext, "_download", fetch)
    assert fulltext._doi_pdf("10.1234/correct") == b"%PDF-1.7"
    fetch.assert_called_once_with("https://europepmc.org/articles/PMC789?pdf=render")


@pytest.mark.parametrize("doi", ["10.21105/joss.00388", "10.21105/JOSS.00388"])
def test_joss_public_pdf_uses_exact_publisher_doi_without_credentials(monkeypatch, doi):
    dns = Mock()
    quota = Mock()
    request = Mock(return_value=Response())
    monkeypatch.setattr(fulltext, "validate_trusted_scientific_host", dns)
    monkeypatch.setattr(fulltext, "reserve_request", quota)
    monkeypatch.setattr(fulltext.requests, "get", request)
    assert fulltext._joss_pdf(doi) == b"%PDF-1.7"
    dns.assert_called_once_with("joss.theoj.org", 443)
    quota.assert_called_once_with("astronomy_queries")
    request.assert_called_once_with(
        "https://joss.theoj.org/papers/10.21105/joss.00388.pdf",
        headers={"Accept": "application/pdf"},
        timeout=(8, 45),
        stream=True,
        allow_redirects=False,
    )


@pytest.mark.parametrize(
    "doi",
    [
        "10.1234/joss.00388",
        "10.21105/joss.00388/extra",
        "10.21105/joss.00388?anything",
        "10.21105/joss.00388.pdf",
        "https://doi.org/10.21105/joss.00388",
    ],
)
def test_joss_rejects_noncanonical_identifiers_without_request(monkeypatch, doi):
    request = Mock()
    monkeypatch.setattr(fulltext.requests, "get", request)
    assert fulltext._joss_pdf(doi) is None
    request.assert_not_called()


@pytest.mark.parametrize(
    "target",
    [
        "https://example.invalid/paper.pdf",
        "https://joss.theoj.org/papers/10.21105/joss.08448.pdf",
        "https://europepmc.org/articles/PMC123?pdf=render",
        "https://joss.theoj.org:444/papers/10.21105/joss.00388.pdf",
        "http://joss.theoj.org/file.pdf",
        "https://joss.theoj.org@127.0.0.1/file.pdf",
    ],
)
def test_joss_does_not_follow_untrusted_redirect(monkeypatch, target):
    monkeypatch.setattr(fulltext, "validate_trusted_scientific_host", Mock())
    monkeypatch.setattr(fulltext, "reserve_request", Mock())
    request = Mock(return_value=Response(302, headers={"Location": target}))
    monkeypatch.setattr(fulltext.requests, "get", request)
    with pytest.raises(ServiceError) as exc:
        fulltext._joss_pdf("10.21105/joss.00388")
    assert exc.value.status_code == 403
    request.assert_called_once()


def test_joss_is_not_trusted_for_unrelated_downloads(monkeypatch):
    monkeypatch.setattr(fulltext, "validate_trusted_scientific_host", Mock())
    monkeypatch.setattr(fulltext, "reserve_request", Mock())
    request = Mock(
        return_value=Response(
            302, headers={"Location": "https://joss.theoj.org/papers/10.21105/joss.00388.pdf"}
        )
    )
    monkeypatch.setattr(fulltext.requests, "get", request)
    with pytest.raises(ServiceError) as exc:
        fulltext._download("https://europepmc.org/articles/PMC123?pdf=render")
    assert exc.value.status_code == 403
    request.assert_called_once()


def test_joss_download_uses_existing_validation_and_fallback_order(monkeypatch):
    item = SimpleNamespace(
        id="book-1", external_refs={}, arxiv_id=None, doi=["10.21105/joss.00388"]
    )
    joss = Mock(return_value=b"%PDF-1.7")
    pmc = Mock(return_value=b"%PDF-1.7-pmc")
    validate = Mock()
    monkeypatch.setattr(fulltext, "_joss_pdf", joss)
    monkeypatch.setattr(fulltext, "_doi_pdf", pmc)
    assert fulltext.download_available(None, None, item, validate=validate) == (
        b"%PDF-1.7",
        "JOSS-00388.pdf",
        "manual_link",
    )
    validate.assert_called_once_with(b"%PDF-1.7", "JOSS-00388.pdf")
    pmc.assert_not_called()
    joss.return_value = None
    assert fulltext.download_available(None, None, item, validate=validate) == (
        b"%PDF-1.7-pmc",
        "EuropePMC-book-1.pdf",
        "manual_link",
    )
    pmc.assert_called_once_with("10.21105/joss.00388")


def test_joss_html_is_not_accepted_as_pdf(monkeypatch):
    monkeypatch.setattr(fulltext, "validate_trusted_scientific_host", Mock())
    monkeypatch.setattr(fulltext, "reserve_request", Mock())
    monkeypatch.setattr(
        fulltext.requests, "get", Mock(return_value=Response(body=b"<html>login</html>"))
    )
    with pytest.raises(ServiceError) as exc:
        fulltext._joss_pdf("10.21105/joss.00388")
    assert exc.value.error.code == "fulltext_not_pdf"


def test_fulltext_fallback_keeps_book_and_project_link(monkeypatch):
    item = SimpleNamespace(
        id="book-1", external_refs={}, arxiv_id=None, doi=["10.1234/a", "10.1234/b"]
    )
    service = Mock()
    service.store.get_item.return_value = item
    from test_v3_literature_identity import synthetic_pdf

    raw = synthetic_pdf()
    fetch = Mock(side_effect=[None, raw])
    monkeypatch.setattr(fulltext, "_doi_pdf", fetch)
    payload = SimpleNamespace(confirmed=True, project_id="project-1", client_request_id="request-1")
    fulltext.attach_available(service, None, item.id, payload)
    service._submit_pdf_and_link.assert_called_once_with(
        item,
        project_id="project-1",
        filename="EuropePMC-book-1.pdf",
        content=raw,
        client_request_id="request-1",
        source_kind="manual_link",
    )
    service._submit_pdf_and_link.reset_mock()
    fetch.side_effect = None
    fetch.return_value = None
    with pytest.raises(ServiceError) as exc:
        fulltext.attach_available(service, None, item.id, payload)
    assert exc.value.status_code == 404
    service._submit_pdf_and_link.assert_not_called()


def test_workbench_reference_import_updates_bib_and_main():
    from astroagent.chat_paper_execution import execute_paper_command, paper_request_runner
    from astroagent.literature_schemas import LiteratureItem

    item = LiteratureItem(
        id="lit-1",
        provider="manual",
        bibcode="MANUAL-TEST1",
        title="Synthetic Cluster Study",
        authors=["Test, A."],
        publication="Synthetic Journal",
        year=2026,
        doi=["10.1234/synthetic"],
        created_at="2026-12-26T00:00:00Z",
        updated_at="2026-12-26T00:00:00Z",
    )
    store = Mock()
    store.list_papers.return_value = SimpleNamespace(
        papers=[SimpleNamespace(id="paper-1", title="Synthetic Manuscript", role="owner")]
    )
    store.list_all_text_files.return_value = [
        {"path": "references.bib", "text_content": "", "is_main": False},
        {
            "path": "main.tex",
            "text_content": "\\begin{document}\nText\n\\bibliography{references}\n\\end{document}",
            "is_main": True,
        },
    ]
    literature = Mock()
    literature.store.list_items.return_value = SimpleNamespace(items=[item], has_more=False)
    runner = Mock(return_value={"status": "applied", "skipped_keys": []})
    token = paper_request_runner.set(runner)
    try:
        receipt = execute_paper_command(
            SimpleNamespace(store=store, user={"id": "isolated"}),
            "我想将我个人文献库中的《Synthetic Cluster Study》文献加入至我的论文"
            "《Synthetic Manuscript》的参考文献，请你撰写latex代码并加入",
            None,
            literature=literature,
        )
    finally:
        paper_request_runner.reset(token)
    assert receipt["status"] == "applied"
    first, second = [call.args[1] for call in runner.call_args_list]
    assert first.action == "sync_bibtex"
    assert "10.1234/synthetic" in first.bibtex_entries
    assert second.action == "insert_latex_draft"
    assert "\\nocite{" + receipt["citekey"] + "}" in second.latex_snippet


def test_zotero_fulltext_uses_synced_pdf_attachment_not_arbitrary_link(monkeypatch):
    service = Mock()
    service._require_zotero_credentials.return_value = ("12345", "synthetic-token")
    zotero = Mock()
    zotero._get.return_value = (
        [
            {"key": "LINK1", "data": {"contentType": "application/pdf", "linkMode": "linked_url"}},
            {"key": "TEXT1", "data": {"contentType": "text/plain", "linkMode": "imported_file"}},
            {
                "key": "PDF123",
                "data": {"contentType": "application/pdf", "linkMode": "imported_file"},
            },
        ],
        {},
    )
    monkeypatch.setattr(fulltext, "ZoteroReadOnlyClient", lambda: zotero)
    download = Mock(return_value=b"%PDF-1.7")
    monkeypatch.setattr(fulltext, "_download", download)
    assert fulltext._zotero(service, None, "ITEM123") == b"%PDF-1.7"
    zotero._get.assert_called_once_with(
        "/users/12345/items/ITEM123/children",
        api_key="synthetic-token",
        params={"itemType": "attachment", "limit": 100},
    )
    download.assert_called_once_with(
        "https://api.zotero.org/users/12345/items/PDF123/file",
        zotero_key="synthetic-token",
    )
