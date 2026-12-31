"""Offline tests for personal astronomical literature library manual import & deduplication."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, UploadFile
from fastapi.testclient import TestClient
from pydantic import ValidationError

from astroagent.api import literature as literature_api
from astroagent.errors import ServiceError
from astroagent.literature_schemas import (
    MAX_ADS_LITERATURE_AUTHORS,
    MAX_MANUAL_LITERATURE_AUTHORS,
    LiteratureImportCandidate,
    LiteratureImportConfirmRequest,
    LiteratureImportPreviewRequest,
    LiteratureSourceRef,
    detect_identifier,
    normalize_bibcode,
    validate_doi,
)
from astroagent.literature_service import LiteratureService
from astroagent.schemas import ErrorInfo, LiteratureQuery, LiteratureSearchResult, PaperData, Source


class _FakeSqliteDb:
    dialect = "postgresql"

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def execute(self, sql: str, params=()):
        cleaned = sql.replace(" FOR UPDATE", "")
        return self._conn.execute(cleaned, params)


class _FakeRepo:
    namespace = "aa_00000000000000000000000000000001"

    def __init__(self):
        # FastAPI runs sync routes in a worker thread; all test calls are sequential.
        self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        self._conn.create_function("to_regclass", 1, self._to_regclass)
        self._conn.create_function(
            "octet_length", 1, lambda val: len(val.encode("utf-8")) if isinstance(val, str) else 0
        )

    def _to_regclass(self, name: str):
        row = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        return row[0] if row else None

    @contextmanager
    def connection(self):
        yield _FakeSqliteDb(self._conn)

    @contextmanager
    def transaction(self, _db):
        with self._conn:
            yield


class _StubAdsService:
    def __init__(
        self, papers_by_key: dict[str, PaperData] | None = None, *, fail_code: str | None = None
    ):
        self.papers_by_key = papers_by_key or {}
        self.fail_code = fail_code
        self.queries: list[str] = []

    def lookup_identifier(self, kind: str, value: str) -> LiteratureSearchResult:
        self.queries.append(f'{kind}:"{value}"')
        query = LiteratureQuery(query=f'{kind}:"{value}"', rows=5)
        now = datetime.now(UTC)
        src = Source(name="ADS", url="https://ui.adsabs.harvard.edu/search/", retrieved_at=now)
        if self.fail_code:
            return LiteratureSearchResult(
                **query.model_dump(),
                source=src,
                status="error",
                error=ErrorInfo(code=self.fail_code, message="ADS 查询失败", retryable=False),
            )
        paper = self.papers_by_key.get(value.casefold())
        if paper is None:
            return LiteratureSearchResult(
                **query.model_dump(), source=src, status="not_found", papers=[]
            )
        return LiteratureSearchResult(
            **query.model_dump(),
            source=src,
            status="success",
            total_found=1,
            returned_count=1,
            papers=[paper],
        )

    def search(self, arguments: LiteratureQuery) -> LiteratureSearchResult:
        return self.lookup_identifier("bibcode", arguments.query)


def _sample_paper(
    *,
    bibcode: str = "2018A&A...616A...1G",
    title: str = "Gaia Data Release 2. Summary of the contents and survey properties",
    authors: list[str] | None = None,
    year: int = 2018,
    publication: str = "Astronomy and Astrophysics",
    doi: list[str] | None = None,
) -> PaperData:
    return PaperData(
        bibcode=bibcode,
        title=title,
        authors=authors or ["Gaia Collaboration", "Brown, A. G. A."],
        year=year,
        publication=publication,
        doi=doi if doi is not None else ["10.1051/0004-6361/201833051"],
        abstract="Gaia DR2 survey summary.",
        citation_count=4200,
        source=Source(
            name="ADS",
            url=f"https://ui.adsabs.harvard.edu/abs/{bibcode}/abstract",
            retrieved_at=datetime.now(UTC),
        ),
    )


def _build_service() -> LiteratureService:
    repo = _FakeRepo()
    conv_svc = SimpleNamespace(repository=repo, projects=SimpleNamespace())
    svc = LiteratureService(conv_svc)
    svc.store.initialize()
    return svc


def test_identifier_normalization_and_detection():
    assert (
        normalize_bibcode("https://ui.adsabs.harvard.edu/abs/2007A%26A...474..653V/abstract")
        == "2007A&A...474..653V"
    )
    assert normalize_bibcode("bibcode:2018A&A...616A...1G") == "2018A&A...616A...1G"
    assert (
        validate_doi("https://dx.doi.org/10.1051/0004-6361/201833051.")
        == "10.1051/0004-6361/201833051"
    )
    assert validate_doi("doi:10.3847/1538-4357/ac1234") == "10.3847/1538-4357/ac1234"
    assert detect_identifier("https://doi.org/10.1051/0004-6361/201833051") == (
        "doi",
        "10.1051/0004-6361/201833051",
    )
    assert detect_identifier("2018A&A...616A...1G") == ("bibcode", "2018A&A...616A...1G")


def test_manual_import_valid_identifier_not_found_and_manual_entry():
    svc = _build_service()
    paper = _sample_paper()
    ads = _StubAdsService(
        {
            paper.bibcode.casefold(): paper,
            "10.1051/0004-6361/201833051": paper,
        }
    )

    # 1. Valid DOI preview + confirm save
    preview_doi = svc.preview_manual_import(
        LiteratureImportPreviewRequest(
            mode="identifier", identifier="https://doi.org/10.1051/0004-6361/201833051"
        ),
        ads_service=ads,
    )
    assert preview_doi.status == "ready"
    assert preview_doi.detected_kind == "doi"
    assert preview_doi.candidate is not None
    assert preview_doi.duplicate is None

    receipt = svc.confirm_manual_import(
        LiteratureImportConfirmRequest(
            client_request_id=str(uuid4()),
            mode="identifier",
            import_source="manual_doi",
            import_identifier="10.1051/0004-6361/201833051",
            candidate=preview_doi.candidate,
            tags=["Gaia", "DR2"],
            note="核心基准文献",
        ),
        ads_service=ads,
    )
    assert receipt.status == "success"
    assert receipt.added_count == 1
    saved_item = svc.get_item(receipt.items[0].item_id)
    assert saved_item.origin.import_source == "manual_doi"
    assert saved_item.origin.import_identifier == "10.1051/0004-6361/201833051"
    assert saved_item.tags == ["Gaia", "DR2"]
    assert saved_item.note == "核心基准文献"

    # Searchable via list_items
    listed = svc.list_items(q="10.1051/0004-6361/201833051")
    assert listed.total == 1 and listed.items[0].id == saved_item.id

    # 2. Unmatched identifier offers manual fallback
    not_found = svc.preview_manual_import(
        LiteratureImportPreviewRequest(mode="identifier", identifier="10.9999/missing-paper"),
        ads_service=ads,
    )
    assert not_found.status == "not_found"
    assert not_found.allow_manual_fallback is True
    assert not_found.normalized_identifier == "10.9999/missing-paper"

    # 3. Manual bibliographic entry
    manual_preview = svc.preview_manual_import(
        LiteratureImportPreviewRequest(
            mode="manual",
            title="Custom Internal Cluster Survey Notes",
            authors=["Zhang, W.", "Li, M."],
            year=2025,
            publication="Dali Observatory Report",
            doi="10.9999/missing-paper",
        )
    )
    assert manual_preview.status == "ready"
    assert manual_preview.candidate is not None
    manual_receipt = svc.confirm_manual_import(
        LiteratureImportConfirmRequest(
            client_request_id=str(uuid4()),
            mode="manual",
            import_source="manual_form",
            import_identifier="10.9999/missing-paper",
            candidate=manual_preview.candidate,
            tags=["内部资料"],
            note="手工录入笔记",
        )
    )
    assert manual_receipt.added_count == 1
    manual_item = svc.get_item(manual_receipt.items[0].item_id)
    assert manual_item.provider == "manual"
    assert manual_item.bibcode.startswith("MANUAL-")
    assert manual_item.origin.import_source == "manual_form"
    assert svc.list_items(q="Cluster Survey").total == 1


def test_duplicate_detection_conflict_resolution_and_tag_note_preservation():
    svc = _build_service()
    # Seed a manual entry with DOI + tags + personal note
    manual_preview = svc.preview_manual_import(
        LiteratureImportPreviewRequest(
            mode="manual",
            title="Gaia Data Release 2 Summary (Draft)",
            authors=["Gaia Collaboration"],
            year=2018,
            publication="Preprint",
            doi="10.1051/0004-6361/201833051",
        )
    )
    seed_receipt = svc.confirm_manual_import(
        LiteratureImportConfirmRequest(
            client_request_id=str(uuid4()),
            mode="manual",
            import_source="manual_form",
            candidate=manual_preview.candidate,
            tags=["精读", "视差零点"],
            note="保留的个人笔记，绝对不能被覆盖",
        )
    )
    existing_id = seed_receipt.items[0].item_id

    # Now import matching ADS paper by bibcode -> matches by DOI and detects field conflicts
    ads_paper = _sample_paper()
    ads = _StubAdsService({ads_paper.bibcode.casefold(): ads_paper})
    dup_preview = svc.preview_manual_import(
        LiteratureImportPreviewRequest(mode="identifier", identifier="2018A&A...616A...1G"),
        ads_service=ads,
    )
    assert dup_preview.duplicate is not None
    assert dup_preview.duplicate.match_kind == "exact_doi"
    assert dup_preview.duplicate.existing_item.id == existing_id
    assert {c.field for c in dup_preview.duplicate.conflicts} >= {"title", "publication"}

    # Exact duplicate cannot be saved as new
    with pytest.raises(ServiceError) as exc_info:
        svc.confirm_manual_import(
            LiteratureImportConfirmRequest(
                client_request_id=str(uuid4()),
                mode="identifier",
                import_source="manual_bibcode",
                candidate=dup_preview.candidate,
                duplicate_resolution="save_as_new",
            ),
            ads_service=ads,
        )
    assert exc_info.value.status_code == 409

    # Skip keeps existing tags/notes untouched
    skip_receipt = svc.confirm_manual_import(
        LiteratureImportConfirmRequest(
            client_request_id=str(uuid4()),
            mode="identifier",
            import_source="manual_bibcode",
            candidate=dup_preview.candidate,
            duplicate_resolution="skip",
        ),
        ads_service=ads,
    )
    assert skip_receipt.already_saved_count == 1
    assert skip_receipt.items[0].status == "already_saved"

    # Update metadata upgrades bibliographic fields while preserving original tags & note
    update_receipt = svc.confirm_manual_import(
        LiteratureImportConfirmRequest(
            client_request_id=str(uuid4()),
            mode="identifier",
            import_source="manual_bibcode",
            candidate=dup_preview.candidate,
            tags=["ADS补充"],
            note="尝试覆盖的笔记（不应生效）",
            duplicate_resolution="update_metadata",
            existing_item_id=existing_id,
            expected_revision=1,
        ),
        ads_service=ads,
    )
    assert update_receipt.items[0].status == "updated"
    updated = svc.get_item(existing_id)
    assert updated.provider == "ADS"
    assert updated.bibcode == "2018A&A...616A...1G"
    assert updated.title == ads_paper.title
    assert updated.tags == ["精读", "视差零点", "ADS补充"]
    assert updated.note == "保留的个人笔记，绝对不能被覆盖"
    assert updated.revision == 2

    # Existing chat save_candidates flow also deduplicates against this item
    chat_receipt = svc.store.save_candidates(
        client_request_id=str(uuid4()),
        scope="manual:test",
        candidates=[(ads_paper, LiteratureSourceRef(added_via="manual"))],
        rejected=[],
        added_via="manual",
        conversation_id=None,
        turn_id=None,
    )
    assert chat_receipt.already_saved_count == 1
    assert chat_receipt.items[0].item_id == existing_id


@pytest.mark.parametrize(
    ("kind", "identifier", "bibcode", "doi", "author_count"),
    [
        (
            "doi",
            "10.1051/0004-6361/202243940",
            "2023A&A...674A...1G",
            "10.1051/0004-6361/202243940",
            456,
        ),
        (
            "bibcode",
            "2018A&A...616A...1G",
            "2018A&A...616A...1G",
            "10.1051/0004-6361/201833051",
            454,
        ),
    ],
)
def test_ads_import_route_preserves_long_collaboration_author_list(
    monkeypatch, kind, identifier, bibcode, doi, author_count
):
    authors = ["Gaia Collaboration"] + [
        f"Contributor, Person {i:03d}" for i in range(1, author_count)
    ]
    paper = _sample_paper(bibcode=bibcode, doi=[doi], authors=authors)
    ads = _StubAdsService({bibcode.casefold(): paper, doi.casefold(): paper})
    service = _build_service()
    monkeypatch.setattr(literature_api, "_ads_verifier", lambda: ads)
    app = FastAPI()
    app.include_router(literature_api.router)
    app.dependency_overrides[literature_api.get_literature] = lambda: service

    with TestClient(app) as client:
        preview = client.post(
            "/api/v1/literature/import/preview",
            json={"mode": "identifier", "identifier": identifier},
        )
        assert preview.status_code == 200
        payload = preview.json()
        assert payload["status"] == "ready"
        assert payload["detected_kind"] == kind
        assert payload["candidate"]["authors"] == authors
        assert payload["candidate"]["doi"] == [doi]
        assert payload["candidate"]["source"]["url"] == paper.source.url
        assert service.list_items().total == 0

        confirmed = client.post(
            "/api/v1/literature/import/confirm",
            json={
                "client_request_id": str(uuid4()),
                "mode": "identifier",
                "import_source": f"manual_{kind}",
                "import_identifier": identifier,
                "candidate": payload["candidate"],
            },
        )
        assert confirmed.status_code == 200
        assert confirmed.json()["added_count"] == 1
        assert service.list_items().items[0].authors == authors


def test_import_author_caps_keep_manual_limit_and_report_oversized_ads_metadata():
    with pytest.raises(ValidationError):
        LiteratureImportCandidate(
            provider="manual", authors=["A, Person"] * (MAX_MANUAL_LITERATURE_AUTHORS + 1)
        )

    paper = _sample_paper(authors=["A, Person"] * (MAX_ADS_LITERATURE_AUTHORS + 1))
    with pytest.raises(ServiceError) as error:
        _build_service().preview_manual_import(
            LiteratureImportPreviewRequest(mode="identifier", identifier=paper.bibcode),
            ads_service=_StubAdsService({paper.bibcode.casefold(): paper}),
        )
    assert error.value.error.code == "literature_ads_author_limit"


def test_zotero_disconnect_bodyless_request(monkeypatch):
    """Exercise the browser's exact bodyless DELETE through LocalAccess and the real route."""
    from astroagent.local_access import LocalAccess

    service = _build_service()
    service.store.upsert_zotero_connection(
        zotero_user_id="12345",
        encrypted_api_key="synthetic-encrypted-key",
        key_hint="****test",
        read_only_verified=True,
    )
    app = FastAPI()
    app.include_router(literature_api.router)
    app.dependency_overrides[literature_api.get_literature] = lambda: service
    monkeypatch.setattr(
        LocalAccess,
        "_settings",
        lambda self: SimpleNamespace(
            allowed_hosts=["testserver"],
            allowed_origins=["https://testserver"],
            deployment_mode="local",
        ),
    )
    app.add_middleware(LocalAccess)

    path = "/api/v1/literature/zotero/connection"
    status_path = "/api/v1/literature/zotero/status"
    with TestClient(app) as client:
        assert client.get(status_path).json()["connected"] is True
        for headers, content in [
            ({"Content-Encoding": "gzip"}, b""),
            ({}, b"unexpected body"),
            ({"Content-Type": "text/plain"}, b""),
        ]:
            response = client.request("DELETE", path, headers=headers, content=content)
            assert response.status_code == 415
            assert client.get(status_path).json()["connected"] is True
        assert client.delete(path).status_code == 204
        assert client.get(status_path).json()["connected"] is False
        assert service.store.get_zotero_connection() is None
        assert client.delete(path).status_code == 204


def test_local_access_private_pdf_media_boundary(monkeypatch):
    """The exact private PDF endpoint must accept multipart; fetch remains JSON-only."""
    from astroagent.local_access import LocalAccess

    monkeypatch.setattr(
        LocalAccess,
        "_settings",
        lambda self: SimpleNamespace(
            allowed_hosts=["testserver"],
            allowed_origins=["https://testserver"],
            deployment_mode="local",
        ),
    )
    monkeypatch.setattr("astroagent.local_access.LITERATURE_PDF_UPLOAD_LIMIT", 1024)
    app = FastAPI()
    uid = str(uuid4())
    path = f"/api/v1/literature/items/{uid}/files"

    @app.post(path + "/pdf")
    async def upload(file: UploadFile):
        return {"content": (await file.read()).decode("ascii")}

    @app.post(path + "/fetch")
    def fetch(payload: dict):
        return payload

    app.add_middleware(LocalAccess)
    with TestClient(app) as client:
        files = {"file": ("test.pdf", b"synthetic pdf bytes", "application/pdf")}
        response = client.post(path + "/pdf", files=files)
        assert response.is_success and response.json()["content"] == "synthetic pdf bytes"
        assert client.post(path + "/pdf", json={}).status_code == 415
        assert client.post(path + "/fetch", files=files).status_code == 415
        assert client.post(path + "/fetch", json={"test": True}).json() == {"test": True}
        assert (
            client.post(
                path + "/pdf", files=files, headers={"Content-Encoding": "gzip"}
            ).status_code
            == 415
        )
        assert (
            client.post(
                path + "/pdf", files=files, headers={"Origin": "https://other.example"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                path + "/pdf", files={"file": ("large.pdf", b"x" * (66 * 1024))}
            ).status_code
            == 413
        )
