"""租户隔离的 PostgreSQL 个人天文文献库与幂等入库回执存储。"""

from __future__ import annotations

import hashlib
import json
from uuid import uuid4

from astroagent.conversations import utc_now
from astroagent.errors import ServiceError
from astroagent.library import private_filter, private_ready
from astroagent.literature_schemas import (
    MAX_LITERATURE_ITEMS_PER_ACCOUNT,
    MAX_SUBSCRIPTIONS_PER_ACCOUNT,
    LinkedLiteratureSummary,
    LiteratureBatchConfirmItem,
    LiteratureDigestEntryItem,
    LiteratureDigestRunDetail,
    LiteratureDigestRunSummary,
    LiteratureDuplicateMatch,
    LiteratureFieldConflict,
    LiteratureImportCandidate,
    LiteratureItem,
    LiteratureKnowledgeLinkItem,
    LiteratureListResponse,
    LiteratureSaveReceipt,
    LiteratureSaveReceiptItem,
    LiteratureSourceRef,
    LiteratureSubscriptionItem,
    normalize_arxiv_id,
    normalize_tags,
    normalize_title_key,
    validate_doi,
    verified_doi_urls,
)
from astroagent.schemas import PaperData

DDL = (
    "CREATE TABLE IF NOT EXISTS literature_meta (version INTEGER PRIMARY KEY CHECK (version=1))",
    (
        "CREATE TABLE IF NOT EXISTS literature_items ("
        "id TEXT PRIMARY KEY, "
        "provider TEXT NOT NULL DEFAULT 'ADS', "
        "bibcode TEXT NOT NULL, "
        "title TEXT, "
        "year INTEGER, "
        "revision INTEGER NOT NULL DEFAULT 1, "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL, "
        "record TEXT NOT NULL, "
        "UNIQUE (provider, bibcode))"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_literature_items_created "
        "ON literature_items (created_at DESC, id DESC)"
    ),
    "CREATE INDEX IF NOT EXISTS idx_literature_items_year ON literature_items (year)",
    (
        "CREATE TABLE IF NOT EXISTS literature_save_receipts ("
        "id TEXT PRIMARY KEY, "
        "request_key TEXT NOT NULL UNIQUE, "
        "conversation_id TEXT, "
        "turn_id TEXT, "
        "created_at TEXT NOT NULL, "
        "record TEXT NOT NULL)"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_literature_receipts_turn "
        "ON literature_save_receipts (conversation_id, turn_id)"
    ),
    "INSERT INTO literature_meta(version) VALUES(1) ON CONFLICT (version) DO NOTHING",
)

DDL_V2 = (
    (
        "CREATE TABLE IF NOT EXISTS literature_knowledge_links ("
        "id TEXT PRIMARY KEY, "
        "literature_item_id TEXT NOT NULL REFERENCES literature_items(id) ON DELETE CASCADE, "
        "project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, "
        "document_id TEXT NOT NULL, "
        "source_kind TEXT NOT NULL "
        "CHECK (source_kind IN ('local_upload', 'arxiv_oa', 'manual_link')), "
        "arxiv_id TEXT, "
        "created_at TEXT NOT NULL, "
        "UNIQUE (literature_item_id, project_id, document_id))"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_lit_kb_links_item "
        "ON literature_knowledge_links (literature_item_id)"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_lit_kb_links_proj_doc "
        "ON literature_knowledge_links (project_id, document_id)"
    ),
    (
        "CREATE TABLE IF NOT EXISTS literature_zotero_connections ("
        "id TEXT PRIMARY KEY CHECK (id = 'default'), "
        "zotero_user_id TEXT NOT NULL, "
        "encrypted_api_key TEXT NOT NULL, "
        "key_hint TEXT NOT NULL, "
        "read_only_verified BOOLEAN NOT NULL DEFAULT FALSE, "
        "last_synced_at TEXT, "
        "last_library_version INTEGER, "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL)"
    ),
    (
        "CREATE TABLE IF NOT EXISTS literature_subscriptions ("
        "id TEXT PRIMARY KEY, "
        "name TEXT NOT NULL, "
        "source_type TEXT NOT NULL CHECK (source_type IN ('arxiv', 'ads')), "
        "cadence TEXT NOT NULL CHECK (cadence IN ('daily', 'weekly')), "
        "schedule_hour_utc INTEGER NOT NULL CHECK (schedule_hour_utc BETWEEN 0 AND 23), "
        "schedule_weekday_utc INTEGER CHECK (schedule_weekday_utc BETWEEN 0 AND 6), "
        "email_enabled BOOLEAN NOT NULL DEFAULT FALSE, "
        "ai_summary_enabled BOOLEAN NOT NULL DEFAULT FALSE, "
        "enabled BOOLEAN NOT NULL DEFAULT TRUE, "
        "record TEXT NOT NULL, "
        "last_run_at TEXT, "
        "next_run_at TEXT, "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL)"
    ),
    (
        "CREATE TABLE IF NOT EXISTS literature_digest_runs ("
        "id TEXT PRIMARY KEY, "
        "subscription_id TEXT NOT NULL REFERENCES literature_subscriptions(id) ON DELETE CASCADE, "
        "trigger_mode TEXT NOT NULL CHECK (trigger_mode IN ('scheduled', 'manual')), "
        "status TEXT NOT NULL CHECK (status IN ('succeeded', 'empty', 'failed')), "
        "email_status TEXT NOT NULL DEFAULT 'not_requested', "
        "new_count INTEGER NOT NULL DEFAULT 0, "
        "total_fetched INTEGER NOT NULL DEFAULT 0, "
        "summary_markdown TEXT, "
        "summary_model_label TEXT, "
        "error_message TEXT, "
        "created_at TEXT NOT NULL)"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_lit_digest_runs_sub "
        "ON literature_digest_runs (subscription_id, created_at DESC)"
    ),
    (
        "CREATE TABLE IF NOT EXISTS literature_digest_entries ("
        "id TEXT PRIMARY KEY, "
        "subscription_id TEXT NOT NULL REFERENCES literature_subscriptions(id) ON DELETE CASCADE, "
        "run_id TEXT NOT NULL REFERENCES literature_digest_runs(id) ON DELETE CASCADE, "
        "dedupe_key TEXT NOT NULL, "
        "record TEXT NOT NULL, "
        "saved_item_id TEXT REFERENCES literature_items(id) ON DELETE SET NULL, "
        "dismissed BOOLEAN NOT NULL DEFAULT FALSE, "
        "created_at TEXT NOT NULL, "
        "UNIQUE (subscription_id, dedupe_key))"
    ),
    (
        "CREATE INDEX IF NOT EXISTS idx_lit_digest_entries_run "
        "ON literature_digest_entries (run_id, created_at DESC)"
    ),
)


def ready(db) -> bool:
    if getattr(db, "dialect", None) != "postgresql":
        return False
    if not db.execute("SELECT to_regclass('literature_meta')").fetchone()[0]:
        return False
    row = db.execute("SELECT version FROM literature_meta").fetchone()
    return bool(row and row[0] == 1)


def ready_v2(db) -> bool:
    if not ready(db):
        return False
    return bool(db.execute("SELECT to_regclass('literature_digest_entries')").fetchone()[0])


def used(db) -> int:
    if not ready(db):
        return 0
    total = int(
        db.execute(
            "SELECT COALESCE((SELECT SUM(octet_length(record)) FROM literature_items), 0) + "
            "COALESCE((SELECT SUM(octet_length(record)) FROM literature_save_receipts), 0)"
        ).fetchone()[0]
    )
    if ready_v2(db):
        total += int(
            db.execute(
                "SELECT "
                "COALESCE((SELECT SUM(octet_length(record)) FROM literature_subscriptions), 0) + "
                "COALESCE((SELECT SUM(octet_length(COALESCE(summary_markdown,''))) "
                "FROM literature_digest_runs), 0) + "
                "COALESCE((SELECT SUM(octet_length(record)) FROM literature_digest_entries), 0) + "
                "COALESCE((SELECT SUM(octet_length(encrypted_api_key)) "
                "FROM literature_zotero_connections), 0)"
            ).fetchone()[0]
        )
    if private_ready(db):
        total += db.execute(
            "SELECT coalesce(sum(octet_length(content)+pg_column_size(analysis)),0) "
            "FROM literature_files"
        ).fetchone()[0]
    return total


def _dump(model) -> str:
    return json.dumps(model.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))


def _request_key(
    client_request_id: str,
    scope: str,
    bibcodes: list[str],
) -> str:
    payload = json.dumps(
        {"client_request_id": client_request_id, "scope": scope, "bibcodes": bibcodes},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _is_synthetic_bibcode(bibcode: str | None) -> bool:
    return bool(bibcode and bibcode.startswith("MANUAL-"))


def _normalized_doi_set(dois: list[str]) -> set[str]:
    result: set[str] = set()
    for raw in dois:
        norm = validate_doi(raw)
        if norm:
            result.add(norm.casefold())
    return result


def _first_author_surname(authors: list[str]) -> str:
    if not authors:
        return ""
    first = authors[0].strip()
    if "," in first:
        return first.split(",", 1)[0].strip().casefold()
    parts = first.split()
    return parts[-1].strip().casefold() if parts else ""


def _build_conflicts(
    existing: LiteratureItem, incoming: LiteratureImportCandidate
) -> list[LiteratureFieldConflict]:
    conflicts: list[LiteratureFieldConflict] = []
    if (
        not _is_synthetic_bibcode(existing.bibcode)
        and incoming.bibcode
        and not _is_synthetic_bibcode(incoming.bibcode)
        and existing.bibcode.casefold() != incoming.bibcode.casefold()
    ):
        conflicts.append(
            LiteratureFieldConflict(
                field="bibcode",
                label="Bibcode",
                existing_value=existing.bibcode,
                incoming_value=incoming.bibcode,
            )
        )
    if (
        existing.title
        and incoming.title
        and " ".join(existing.title.split()).casefold()
        != " ".join(incoming.title.split()).casefold()
    ):
        conflicts.append(
            LiteratureFieldConflict(
                field="title",
                label="标题",
                existing_value=existing.title,
                incoming_value=incoming.title,
            )
        )
    existing_authors = ", ".join(existing.authors[:4]) + (
        " 等" if len(existing.authors) > 4 else ""
    )
    incoming_authors = ", ".join(incoming.authors[:4]) + (
        " 等" if len(incoming.authors) > 4 else ""
    )
    if (
        existing.authors
        and incoming.authors
        and [a.casefold() for a in existing.authors] != [a.casefold() for a in incoming.authors]
    ):
        conflicts.append(
            LiteratureFieldConflict(
                field="authors",
                label="作者",
                existing_value=existing_authors,
                incoming_value=incoming_authors,
            )
        )
    if existing.year is not None and incoming.year is not None and existing.year != incoming.year:
        conflicts.append(
            LiteratureFieldConflict(
                field="year",
                label="年份",
                existing_value=str(existing.year),
                incoming_value=str(incoming.year),
            )
        )
    if (
        existing.publication
        and incoming.publication
        and existing.publication.strip().casefold() != incoming.publication.strip().casefold()
    ):
        conflicts.append(
            LiteratureFieldConflict(
                field="publication",
                label="期刊 / 出处",
                existing_value=existing.publication,
                incoming_value=incoming.publication,
            )
        )
    existing_dois = _normalized_doi_set(existing.doi)
    incoming_dois = _normalized_doi_set(incoming.doi)
    if existing_dois and incoming_dois and existing_dois != incoming_dois:
        conflicts.append(
            LiteratureFieldConflict(
                field="doi",
                label="DOI",
                existing_value=", ".join(existing.doi),
                incoming_value=", ".join(incoming.doi),
            )
        )
    return conflicts


class LiteratureStore:
    def __init__(self, repo):
        self.repo = repo

    def initialize(self) -> None:
        with self.repo.connection() as db, self.repo.transaction(db):
            for statement in DDL:
                db.execute(statement)
            for statement in DDL_V2:
                db.execute(statement)

    def _ensure_ready(self, db) -> None:
        if not ready(db):
            for statement in DDL:
                db.execute(statement)
        if not ready_v2(db):
            for statement in DDL_V2:
                db.execute(statement)

    @staticmethod
    def _decorate_origin(db, item: LiteratureItem) -> LiteratureItem:
        origin = item.origin
        available = True
        if origin.conversation_id:
            row = db.execute(
                "SELECT 1 FROM conversations WHERE id=?",
                (origin.conversation_id,),
            ).fetchone()
            available = bool(row)
        elif origin.snapshot_id and origin.project_id:
            row = db.execute(
                "SELECT 1 FROM snapshots WHERE id=? AND project_id=?",
                (origin.snapshot_id, origin.project_id),
            ).fetchone()
            available = bool(row)
        if origin.source_available != available:
            return item.model_copy(
                update={"origin": origin.model_copy(update={"source_available": available})}
            )
        return item

    def lookup_bibcodes(self, bibcodes: list[str]) -> dict[str, str]:
        cleaned = [code.strip() for code in bibcodes if code and code.strip()][:50]
        if not cleaned:
            return {}
        with self.repo.connection() as db:
            if not ready(db):
                return {}
            placeholders = ",".join("?" for _ in cleaned)
            rows = db.execute(
                f"SELECT bibcode, id FROM literature_items WHERE provider='ADS' "
                f"AND bibcode IN ({placeholders})",
                tuple(cleaned),
            ).fetchall()
            return {row[0]: row[1] for row in rows}

    def list_items(
        self,
        *,
        query: str = "",
        year: int | None = None,
        subject: str = "",
        kind: str = "",
        fmt: str = "",
        tag: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> LiteratureListResponse:
        page = max(1, page)
        page_size = max(1, min(100, page_size))
        with self.repo.connection() as db:
            if not ready(db):
                return LiteratureListResponse(page=page, page_size=page_size)
            allowed_ids = private_filter(db, subject, kind, fmt) if subject or kind or fmt else None
            rows = db.execute(
                "SELECT record FROM literature_items ORDER BY created_at DESC, id DESC"
            ).fetchall()
            all_items = [LiteratureItem.model_validate_json(row[0]) for row in rows]
            available_tags_map: dict[str, str] = {}
            available_years_set: set[int] = set()
            for item in all_items:
                if item.year is not None:
                    available_years_set.add(item.year)
                for entry_tag in item.tags:
                    available_tags_map.setdefault(entry_tag.casefold(), entry_tag)

            q = query.strip().casefold()
            tag_filter = tag.strip().casefold()
            filtered: list[LiteratureItem] = []
            for item in all_items:
                if allowed_ids is not None and item.id not in allowed_ids:
                    continue
                if year is not None and item.year != year:
                    continue
                if tag_filter and not any(t.casefold() == tag_filter for t in item.tags):
                    continue
                if q:
                    haystack = " ".join(
                        [
                            item.bibcode,
                            item.title or "",
                            " ".join(item.authors),
                            item.publication or "",
                            " ".join(item.doi),
                            " ".join(item.tags),
                            item.note,
                            item.origin.import_identifier or "",
                        ]
                    ).casefold()
                    if q not in haystack:
                        continue
                filtered.append(item)

            total = len(filtered)
            start = (page - 1) * page_size
            window = [
                self._decorate_origin(db, item) for item in filtered[start : start + page_size]
            ]
            return LiteratureListResponse(
                items=window,
                total=total,
                page=page,
                page_size=page_size,
                has_more=start + len(window) < total,
                available_tags=sorted(available_tags_map.values(), key=str.casefold),
                available_years=sorted(available_years_set, reverse=True),
            )

    def get_item(self, item_id: str) -> LiteratureItem:
        with self.repo.connection() as db:
            if not ready(db):
                raise ServiceError(404, "literature_not_found", "文献库中不存在该条目。")
            row = db.execute(
                "SELECT record FROM literature_items WHERE id=?",
                (item_id,),
            ).fetchone()
            if row is None:
                raise ServiceError(404, "literature_not_found", "文献库中不存在该条目。")
            return self._decorate_origin(db, LiteratureItem.model_validate_json(row[0]))

    def update_item(
        self,
        item_id: str,
        *,
        expected_revision: int,
        tags: list[str] | None,
        note: str | None,
    ) -> LiteratureItem:
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            row = db.execute(
                "SELECT record, revision FROM literature_items WHERE id=? FOR UPDATE",
                (item_id,),
            ).fetchone()
            if row is None:
                raise ServiceError(404, "literature_not_found", "文献库中不存在该条目。")
            current = LiteratureItem.model_validate_json(row[0])
            if row[1] != expected_revision or current.revision != expected_revision:
                raise ServiceError(
                    409,
                    "literature_revision_conflict",
                    "文献条目已被其他操作更新，请刷新后重试。",
                )
            now = utc_now()
            updated = current.model_copy(
                update={
                    "tags": current.tags if tags is None else tags,
                    "note": current.note if note is None else note,
                    "revision": current.revision + 1,
                    "updated_at": now,
                }
            )
            db.execute(
                "UPDATE literature_items SET revision=?, updated_at=?, record=? WHERE id=?",
                (updated.revision, now, _dump(updated), item_id),
            )
            return self._decorate_origin(db, updated)

    def delete_item(self, item_id: str, *, expected_revision: int) -> None:
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            row = db.execute(
                "SELECT revision FROM literature_items WHERE id=? FOR UPDATE",
                (item_id,),
            ).fetchone()
            if row is None:
                raise ServiceError(404, "literature_not_found", "文献库中不存在该条目。")
            if row[0] != expected_revision:
                raise ServiceError(
                    409,
                    "literature_revision_conflict",
                    "文献条目已被其他操作更新，请刷新后再移除。",
                )
            db.execute("DELETE FROM literature_items WHERE id=?", (item_id,))

    def find_duplicate_with_db(
        self, db, candidate: LiteratureImportCandidate
    ) -> LiteratureDuplicateMatch | None:
        if not ready(db):
            return None
        rows = db.execute(
            "SELECT record FROM literature_items ORDER BY created_at DESC, id DESC"
        ).fetchall()
        if not rows:
            return None
        items = [LiteratureItem.model_validate_json(row[0]) for row in rows]
        cand_bib = (
            candidate.bibcode.strip().casefold()
            if candidate.bibcode and not _is_synthetic_bibcode(candidate.bibcode)
            else ""
        )
        cand_dois = _normalized_doi_set(candidate.doi)
        cand_title_key = normalize_title_key(candidate.title)
        cand_surname = _first_author_surname(candidate.authors)

        matched_item: LiteratureItem | None = None
        match_kind: str | None = None

        if cand_bib:
            for item in items:
                if not _is_synthetic_bibcode(item.bibcode) and item.bibcode.casefold() == cand_bib:
                    matched_item = item
                    match_kind = "exact_bibcode"
                    break

        if matched_item is None and cand_dois:
            for item in items:
                if _normalized_doi_set(item.doi) & cand_dois:
                    matched_item = item
                    match_kind = "exact_doi"
                    break

        if matched_item is None and len(cand_title_key) >= 10:
            for item in items:
                if normalize_title_key(item.title) != cand_title_key:
                    continue
                same_year = (
                    candidate.year is None or item.year is None or item.year == candidate.year
                )
                same_author = (
                    not cand_surname
                    or not item.authors
                    or _first_author_surname(item.authors) == cand_surname
                )
                if same_year and same_author:
                    matched_item = item
                    match_kind = "suspected_title_year"
                    break

        if matched_item is None or match_kind is None:
            return None

        decorated = self._decorate_origin(db, matched_item)
        conflicts = _build_conflicts(decorated, candidate)
        if match_kind == "exact_bibcode":
            summary = "文献库中已存在相同 Bibcode 的记录，保存时将完整保留原有标签与个人笔记。"
        elif match_kind == "exact_doi":
            summary = "文献库中已存在相同 DOI 的记录，保存时将完整保留原有标签与个人笔记。"
        else:
            summary = "文献库中存在标题与年份相近的疑似重复记录，请核对是否为同一篇文献。"
        if conflicts:
            summary += f" 检测到 {len(conflicts)} 项书目字段差异，请确认处理方式。"
        return LiteratureDuplicateMatch(
            match_kind=match_kind,  # type: ignore[arg-type]
            existing_item=decorated,
            conflicts=conflicts,
            summary=summary,
        )

    def find_duplicate(
        self, candidate: LiteratureImportCandidate
    ) -> LiteratureDuplicateMatch | None:
        with self.repo.connection() as db:
            return self.find_duplicate_with_db(db, candidate)

    def save_manual_import(
        self,
        *,
        client_request_id: str,
        candidate: LiteratureImportCandidate,
        origin: LiteratureSourceRef,
        tags: list[str] | None = None,
        note: str = "",
        duplicate_resolution: str = "skip",
        existing_item_id: str | None = None,
        expected_revision: int | None = None,
    ) -> LiteratureSaveReceipt:
        key_codes = [
            candidate.bibcode or candidate.import_identifier or (candidate.title or "manual"),
            duplicate_resolution,
        ]
        req_key = _request_key(
            client_request_id, f"manual_import:{origin.import_source}", key_codes
        )
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            existing_receipt = db.execute(
                "SELECT record FROM literature_save_receipts WHERE request_key=?",
                (req_key,),
            ).fetchone()
            if existing_receipt is not None:
                parsed = LiteratureSaveReceipt.model_validate_json(existing_receipt[0])
                return parsed.model_copy(update={"replayed": True})

            now = utc_now()
            duplicate = self.find_duplicate_with_db(db, candidate)
            receipt_items: list[LiteratureSaveReceiptItem] = []
            added_count = 0
            already_saved_count = 0
            rejected_count = 0
            warnings: list[str] = []

            if duplicate is not None:
                existing_item = duplicate.existing_item
                if duplicate_resolution == "skip":
                    already_saved_count = 1
                    receipt_items.append(
                        LiteratureSaveReceiptItem(
                            bibcode=existing_item.bibcode,
                            item_id=existing_item.id,
                            title=existing_item.title or candidate.title,
                            year=existing_item.year or candidate.year,
                            authors=existing_item.authors or list(candidate.authors),
                            source_url=existing_item.source.url if existing_item.source else None,
                            status="already_saved",
                            reason="已在文献库中，保留原有标签与备注。",
                        )
                    )
                elif duplicate_resolution == "update_metadata":
                    if existing_item_id and existing_item_id != existing_item.id:
                        raise ServiceError(
                            409,
                            "literature_duplicate_changed",
                            "重复匹配目标已变化，请重新预览核对后再保存。",
                        )
                    target_id = existing_item.id
                    row = db.execute(
                        "SELECT record, revision FROM literature_items WHERE id=? FOR UPDATE",
                        (target_id,),
                    ).fetchone()
                    if row is None:
                        raise ServiceError(
                            404, "literature_not_found", "待更新的原文献条目不存在。"
                        )
                    current = LiteratureItem.model_validate_json(row[0])
                    if expected_revision is not None and (
                        row[1] != expected_revision or current.revision != expected_revision
                    ):
                        raise ServiceError(
                            409,
                            "literature_revision_conflict",
                            "原文献条目已被其他操作更新，请重新预览核对后再保存。",
                        )
                    existing_folded = {t.casefold() for t in current.tags}
                    merged_tags = list(current.tags)
                    for extra_tag in normalize_tags(list(tags or ())):
                        if len(merged_tags) >= 20:
                            break
                        if extra_tag.casefold() not in existing_folded:
                            existing_folded.add(extra_tag.casefold())
                            merged_tags.append(extra_tag)
                    new_provider = "ADS" if candidate.provider == "ADS" else current.provider
                    new_bibcode = (
                        candidate.bibcode
                        if candidate.bibcode and not _is_synthetic_bibcode(candidate.bibcode)
                        else current.bibcode
                    )
                    merged_dois = list(
                        dict.fromkeys(
                            [
                                *(candidate.doi or ()),
                                *current.doi,
                            ]
                        )
                    )
                    merged_ext_refs = {**current.external_refs, **candidate.external_refs}
                    updated_item = current.model_copy(
                        update={
                            "provider": new_provider,
                            "bibcode": new_bibcode,
                            "title": candidate.title or current.title,
                            "authors": list(candidate.authors) or current.authors,
                            "year": candidate.year if candidate.year is not None else current.year,
                            "publication": candidate.publication or current.publication,
                            "doi": merged_dois,
                            "doi_urls": verified_doi_urls(merged_dois),
                            "arxiv_id": normalize_arxiv_id(candidate.arxiv_id) or current.arxiv_id,
                            "abstract": (
                                candidate.abstract
                                if candidate.abstract is not None
                                else current.abstract
                            ),
                            "citation_count": (
                                candidate.citation_count
                                if candidate.citation_count is not None
                                else current.citation_count
                            ),
                            "source": candidate.source
                            if candidate.source is not None
                            else current.source,
                            "external_refs": merged_ext_refs,
                            # Strictly preserve original user tags & personal note.
                            "tags": merged_tags,
                            "note": current.note,
                            "revision": current.revision + 1,
                            "updated_at": now,
                        }
                    )
                    db.execute(
                        "UPDATE literature_items "
                        "SET provider=?, bibcode=?, title=?, year=?, revision=?, "
                        "updated_at=?, record=? "
                        "WHERE id=?",
                        (
                            updated_item.provider,
                            updated_item.bibcode,
                            updated_item.title,
                            updated_item.year,
                            updated_item.revision,
                            now,
                            _dump(updated_item),
                            updated_item.id,
                        ),
                    )
                    already_saved_count = 1
                    receipt_items.append(
                        LiteratureSaveReceiptItem(
                            bibcode=updated_item.bibcode,
                            item_id=updated_item.id,
                            title=updated_item.title,
                            year=updated_item.year,
                            authors=updated_item.authors,
                            source_url=updated_item.source.url if updated_item.source else None,
                            status="updated",
                            reason="已更新书目信息，原有标签与笔记已完整保留。",
                        )
                    )
                else:
                    if duplicate.match_kind in {"exact_bibcode", "exact_doi"}:
                        raise ServiceError(
                            409,
                            "literature_duplicate_exists",
                            "文献库中已存在相同 Bibcode 或 DOI 的条目，无法重复新建；"
                            "请选择保留现有条目或更新书目信息。",
                        )
                    duplicate = None

            if duplicate is None:
                total_existing = int(
                    db.execute("SELECT COUNT(*) FROM literature_items").fetchone()[0]
                )
                if total_existing >= MAX_LITERATURE_ITEMS_PER_ACCOUNT:
                    raise ServiceError(
                        422,
                        "literature_capacity_reached",
                        f"个人文献库已达上限（{MAX_LITERATURE_ITEMS_PER_ACCOUNT} 篇），"
                        "无法继续导入。",
                    )
                item_id = str(uuid4())
                bibcode = (
                    candidate.bibcode.strip()
                    if candidate.bibcode and candidate.bibcode.strip()
                    else f"MANUAL-{item_id[:8].upper()}"
                )
                item = LiteratureItem(
                    id=item_id,
                    provider=candidate.provider,
                    bibcode=bibcode,
                    title=candidate.title,
                    authors=list(candidate.authors),
                    year=candidate.year,
                    publication=candidate.publication,
                    doi=list(candidate.doi),
                    doi_urls=verified_doi_urls(list(candidate.doi)),
                    arxiv_id=normalize_arxiv_id(candidate.arxiv_id),
                    abstract=candidate.abstract,
                    citation_count=candidate.citation_count,
                    source=candidate.source,
                    tags=list(tags or ()),
                    note=note,
                    model_explanation=None,
                    external_refs=dict(candidate.external_refs),
                    origin=origin,
                    revision=1,
                    created_at=now,
                    updated_at=now,
                )
                db.execute(
                    "INSERT INTO literature_items "
                    "(id,provider,bibcode,title,year,revision,created_at,updated_at,record) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        item.id,
                        item.provider,
                        item.bibcode,
                        item.title,
                        item.year,
                        item.revision,
                        item.created_at,
                        item.updated_at,
                        _dump(item),
                    ),
                )
                added_count = 1
                receipt_items.append(
                    LiteratureSaveReceiptItem(
                        bibcode=item.bibcode,
                        item_id=item.id,
                        title=item.title,
                        year=item.year,
                        authors=item.authors,
                        source_url=item.source.url if item.source else None,
                        status="added",
                    )
                )

            receipt = LiteratureSaveReceipt(
                receipt_id=str(uuid4()),
                client_request_id=client_request_id,
                conversation_id=None,
                turn_id=None,
                added_via="manual",
                status="success" if added_count + already_saved_count > 0 else "error",
                added_count=added_count,
                already_saved_count=already_saved_count,
                rejected_count=rejected_count,
                replayed=False,
                items=receipt_items,
                warnings=warnings,
                created_at=now,
            )
            db.execute(
                "INSERT INTO literature_save_receipts "
                "(id,request_key,conversation_id,turn_id,created_at,record) "
                "VALUES (?,?,?,?,?,?)",
                (
                    receipt.receipt_id,
                    req_key,
                    None,
                    None,
                    now,
                    _dump(receipt),
                ),
            )
            return receipt

    def save_candidates(
        self,
        *,
        client_request_id: str,
        scope: str,
        candidates: list[tuple[PaperData, LiteratureSourceRef]],
        rejected: list[LiteratureSaveReceiptItem],
        added_via: str,
        conversation_id: str | None,
        turn_id: str | None,
        tags: list[str] | None = None,
        note: str = "",
        model_explanation: str | None = None,
        warnings: list[str] | None = None,
    ) -> LiteratureSaveReceipt:
        key_codes = [paper.bibcode for paper, _ in candidates] + [
            f"rejected:{item.bibcode}" for item in rejected
        ]
        req_key = _request_key(client_request_id, scope, key_codes)
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            existing_receipt = db.execute(
                "SELECT record FROM literature_save_receipts WHERE request_key=?",
                (req_key,),
            ).fetchone()
            if existing_receipt is not None:
                parsed = LiteratureSaveReceipt.model_validate_json(existing_receipt[0])
                return parsed.model_copy(update={"replayed": True})

            total_existing = int(db.execute("SELECT COUNT(*) FROM literature_items").fetchone()[0])
            now = utc_now()
            receipt_items: list[LiteratureSaveReceiptItem] = []
            added_count = 0
            already_saved_count = 0
            rejected_count = 0
            extra_warnings = list(warnings or ())

            for paper, origin in candidates:
                existing = db.execute(
                    "SELECT id, record FROM literature_items WHERE provider='ADS' AND bibcode=?",
                    (paper.bibcode,),
                ).fetchone()
                existing_item: LiteratureItem | None = (
                    LiteratureItem.model_validate_json(existing[1])
                    if existing is not None
                    else None
                )
                if existing_item is None:
                    matched_dup = self.find_duplicate_with_db(
                        db,
                        LiteratureImportCandidate(
                            provider="ADS",
                            bibcode=paper.bibcode,
                            title=paper.title,
                            authors=list(paper.authors),
                            year=paper.year,
                            publication=paper.publication,
                            doi=list(paper.doi),
                            import_source="manual_bibcode",
                        ),
                    )
                    if matched_dup is not None and matched_dup.match_kind in {
                        "exact_bibcode",
                        "exact_doi",
                    }:
                        existing_item = matched_dup.existing_item
                if existing_item is not None:
                    already_saved_count += 1
                    receipt_items.append(
                        LiteratureSaveReceiptItem(
                            bibcode=paper.bibcode,
                            item_id=existing_item.id,
                            title=existing_item.title or paper.title,
                            year=existing_item.year or paper.year,
                            authors=existing_item.authors or list(paper.authors),
                            source_url=existing_item.source.url if existing_item.source else None,
                            status="already_saved",
                            reason="已在文献库中，保留原有标签与备注。",
                        )
                    )
                    continue

                if total_existing + added_count >= MAX_LITERATURE_ITEMS_PER_ACCOUNT:
                    rejected_count += 1
                    extra_warnings.append(
                        f"个人文献库已达上限（{MAX_LITERATURE_ITEMS_PER_ACCOUNT} 篇），"
                        "部分条目未写入。"
                    )
                    receipt_items.append(
                        LiteratureSaveReceiptItem(
                            bibcode=paper.bibcode,
                            title=paper.title,
                            year=paper.year,
                            authors=list(paper.authors),
                            source_url=paper.source.url,
                            status="rejected",
                            reason="个人文献库条目数量已达上限。",
                        )
                    )
                    continue

                item_id = str(uuid4())
                item = LiteratureItem(
                    id=item_id,
                    provider="ADS",
                    bibcode=paper.bibcode,
                    title=paper.title,
                    authors=list(paper.authors),
                    year=paper.year,
                    publication=paper.publication,
                    doi=list(paper.doi),
                    doi_urls=verified_doi_urls(list(paper.doi)),
                    arxiv_id=normalize_arxiv_id(getattr(paper, "arxiv_id", None)),
                    abstract=paper.abstract,
                    citation_count=paper.citation_count,
                    source=paper.source,
                    tags=list(tags or ()),
                    note=note,
                    model_explanation=model_explanation,
                    origin=origin,
                    revision=1,
                    created_at=now,
                    updated_at=now,
                )
                inserted = db.execute(
                    "INSERT INTO literature_items "
                    "(id,provider,bibcode,title,year,revision,created_at,updated_at,record) "
                    "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT (provider, bibcode) DO NOTHING "
                    "RETURNING id",
                    (
                        item.id,
                        item.provider,
                        item.bibcode,
                        item.title,
                        item.year,
                        item.revision,
                        item.created_at,
                        item.updated_at,
                        _dump(item),
                    ),
                ).fetchone()
                if inserted is None:
                    winner = db.execute(
                        "SELECT id, record FROM literature_items "
                        "WHERE provider='ADS' AND bibcode=?",
                        (paper.bibcode,),
                    ).fetchone()
                    winner_item = LiteratureItem.model_validate_json(winner[1]) if winner else item
                    already_saved_count += 1
                    receipt_items.append(
                        LiteratureSaveReceiptItem(
                            bibcode=paper.bibcode,
                            item_id=winner_item.id,
                            title=winner_item.title,
                            year=winner_item.year,
                            authors=winner_item.authors,
                            source_url=winner_item.source.url if winner_item.source else None,
                            status="already_saved",
                            reason="已在文献库中，保留原有标签与备注。",
                        )
                    )
                else:
                    added_count += 1
                    receipt_items.append(
                        LiteratureSaveReceiptItem(
                            bibcode=paper.bibcode,
                            item_id=item.id,
                            title=item.title,
                            year=item.year,
                            authors=item.authors,
                            source_url=item.source.url,
                            status="added",
                        )
                    )

            for item in rejected:
                rejected_count += 1
                receipt_items.append(item)

            if added_count + already_saved_count > 0 and rejected_count == 0:
                status = "success"
            elif added_count + already_saved_count > 0:
                status = "partial"
            else:
                status = "error"

            receipt = LiteratureSaveReceipt(
                receipt_id=str(uuid4()),
                client_request_id=client_request_id,
                conversation_id=conversation_id,
                turn_id=turn_id,
                added_via="agent" if added_via == "agent" else "manual",
                status=status,
                added_count=added_count,
                already_saved_count=already_saved_count,
                rejected_count=rejected_count,
                replayed=False,
                items=receipt_items,
                warnings=extra_warnings,
                created_at=now,
            )
            db.execute(
                "INSERT INTO literature_save_receipts "
                "(id,request_key,conversation_id,turn_id,created_at,record) "
                "VALUES (?,?,?,?,?,?)",
                (
                    receipt.receipt_id,
                    req_key,
                    conversation_id,
                    turn_id,
                    now,
                    _dump(receipt),
                ),
            )
            return receipt

    @staticmethod
    def receipts_for_turn_with_db(
        db, conversation_id: str, turn_id: str
    ) -> list[LiteratureSaveReceipt]:
        if not ready(db):
            return []
        rows = db.execute(
            "SELECT record FROM literature_save_receipts "
            "WHERE conversation_id=? AND turn_id=? ORDER BY created_at ASC, id ASC",
            (conversation_id, turn_id),
        ).fetchall()
        return [LiteratureSaveReceipt.model_validate_json(row[0]) for row in rows]

    @staticmethod
    def receipts_for_conversation_with_db(
        db, conversation_id: str
    ) -> dict[str, list[LiteratureSaveReceipt]]:
        if not ready(db):
            return {}
        rows = db.execute(
            "SELECT turn_id, record FROM literature_save_receipts "
            "WHERE conversation_id=? ORDER BY created_at ASC, id ASC",
            (conversation_id,),
        ).fetchall()
        grouped: dict[str, list[LiteratureSaveReceipt]] = {}
        for row in rows:
            tid = row[0]
            if not tid:
                continue
            grouped.setdefault(tid, []).append(LiteratureSaveReceipt.model_validate_json(row[1]))
        return grouped

    def receipts_for_turn(self, conversation_id: str, turn_id: str) -> list[LiteratureSaveReceipt]:
        with self.repo.connection() as db:
            return self.receipts_for_turn_with_db(db, conversation_id, turn_id)

    # ------------------------------------------------------------------
    # V2.6: Batch Queries, Export Selection, Batch Import & Zotero State
    # ------------------------------------------------------------------

    def get_items_by_ids(self, item_ids: list[str]) -> list[LiteratureItem]:
        if not item_ids:
            return []
        with self.repo.connection() as db:
            if not ready(db):
                return []
            placeholders = ",".join("?" for _ in item_ids)
            rows = db.execute(
                f"SELECT id, record FROM literature_items WHERE id IN ({placeholders})",
                tuple(item_ids),
            ).fetchall()
            by_id = {
                row[0]: self._decorate_origin(db, LiteratureItem.model_validate_json(row[1]))
                for row in rows
            }
            return [by_id[iid] for iid in item_ids if iid in by_id]

    def list_items_for_export(
        self,
        *,
        query: str = "",
        year: int | None = None,
        subject: str = "",
        kind: str = "",
        fmt: str = "",
        tag: str = "",
        project_id: str | None = None,
        limit: int = 1000,
    ) -> list[LiteratureItem]:
        with self.repo.connection() as db:
            if not ready(db):
                return []
            allowed_ids: set[str] | None = None
            if project_id:
                if not ready_v2(db):
                    return []
                link_rows = db.execute(
                    "SELECT DISTINCT literature_item_id FROM literature_knowledge_links "
                    "WHERE project_id=?",
                    (project_id,),
                ).fetchall()
                allowed_ids = {row[0] for row in link_rows}
                if not allowed_ids:
                    return []
            if subject or kind or fmt:
                matching = private_filter(db, subject, kind, fmt)
                allowed_ids = matching if allowed_ids is None else allowed_ids & matching
            rows = db.execute(
                "SELECT record FROM literature_items ORDER BY created_at DESC, id DESC"
            ).fetchall()
            q = query.strip().casefold()
            tag_filter = tag.strip().casefold()
            selected: list[LiteratureItem] = []
            for row in rows:
                item = LiteratureItem.model_validate_json(row[0])
                if allowed_ids is not None and item.id not in allowed_ids:
                    continue
                if year is not None and item.year != year:
                    continue
                if tag_filter and not any(t.casefold() == tag_filter for t in item.tags):
                    continue
                if q:
                    haystack = " ".join(
                        [
                            item.bibcode,
                            item.title or "",
                            " ".join(item.authors),
                            item.publication or "",
                            " ".join(item.doi),
                            item.arxiv_id or "",
                            " ".join(item.tags),
                            item.note,
                            item.origin.import_identifier or "",
                        ]
                    ).casefold()
                    if q not in haystack:
                        continue
                selected.append(item)
                if len(selected) >= limit:
                    break
            return selected

    def list_zotero_items_map(self) -> dict[str, LiteratureItem]:
        with self.repo.connection() as db:
            if not ready(db):
                return {}
            rows = db.execute("SELECT record FROM literature_items").fetchall()
            mapping: dict[str, LiteratureItem] = {}
            for row in rows:
                item = LiteratureItem.model_validate_json(row[0])
                zkey = (item.external_refs or {}).get("zotero_item_key")
                if zkey:
                    mapping[zkey] = item
            return mapping

    def save_batch_import(
        self,
        *,
        client_request_id: str,
        scope: str,
        items: list[LiteratureBatchConfirmItem],
        default_resolution: str = "skip",
        batch_tags: list[str] | None = None,
    ) -> LiteratureSaveReceipt:
        key_codes = [
            f"{entry.index}:{entry.candidate.bibcode or entry.candidate.title or 'item'}:"
            f"{entry.resolution or default_resolution}"
            for entry in items
        ]
        req_key = _request_key(client_request_id, scope, key_codes)
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            existing_receipt = db.execute(
                "SELECT record FROM literature_save_receipts WHERE request_key=?",
                (req_key,),
            ).fetchone()
            if existing_receipt is not None:
                parsed = LiteratureSaveReceipt.model_validate_json(existing_receipt[0])
                return parsed.model_copy(update={"replayed": True})

            now = utc_now()
            total_existing = int(db.execute("SELECT COUNT(*) FROM literature_items").fetchone()[0])
            receipt_items: list[LiteratureSaveReceiptItem] = []
            added_count = 0
            already_saved_count = 0
            rejected_count = 0
            warnings: list[str] = []
            extra_batch_tags = normalize_tags(list(batch_tags or ()))

            for entry in items:
                candidate = entry.candidate
                resolution = entry.resolution or default_resolution
                entry_tags = normalize_tags([*extra_batch_tags, *(entry.tags or ())])
                duplicate = self.find_duplicate_with_db(db, candidate)
                if duplicate is None and candidate.external_refs.get("zotero_item_key"):
                    zkey = candidate.external_refs["zotero_item_key"]
                    rows = db.execute("SELECT record FROM literature_items").fetchall()
                    for row in rows:
                        existing_obj = LiteratureItem.model_validate_json(row[0])
                        if (existing_obj.external_refs or {}).get("zotero_item_key") == zkey:
                            duplicate = LiteratureDuplicateMatch(
                                match_kind="exact_bibcode",
                                existing_item=existing_obj,
                                conflicts=_build_conflicts(existing_obj, candidate),
                                summary="文献库中已同步过该 Zotero 条目。",
                            )
                            break

                if duplicate is not None:
                    existing_item = duplicate.existing_item
                    if resolution == "skip":
                        already_saved_count += 1
                        receipt_items.append(
                            LiteratureSaveReceiptItem(
                                bibcode=existing_item.bibcode,
                                item_id=existing_item.id,
                                title=existing_item.title or candidate.title,
                                year=existing_item.year or candidate.year,
                                authors=existing_item.authors or list(candidate.authors),
                                source_url=(
                                    existing_item.source.url if existing_item.source else None
                                ),
                                status="already_saved",
                                reason="已在文献库中，保留原有标签与备注。",
                            )
                        )
                        continue
                    if resolution == "update_metadata":
                        row = db.execute(
                            "SELECT record, revision FROM literature_items WHERE id=? FOR UPDATE",
                            (existing_item.id,),
                        ).fetchone()
                        if row is None:
                            rejected_count += 1
                            receipt_items.append(
                                LiteratureSaveReceiptItem(
                                    bibcode=candidate.bibcode or "MANUAL",
                                    title=candidate.title,
                                    year=candidate.year,
                                    authors=list(candidate.authors),
                                    status="rejected",
                                    reason="待更新的原文献条目已不存在。",
                                )
                            )
                            continue
                        current = LiteratureItem.model_validate_json(row[0])
                        if entry.expected_revision is not None and (
                            row[1] != entry.expected_revision
                            or current.revision != entry.expected_revision
                        ):
                            rejected_count += 1
                            receipt_items.append(
                                LiteratureSaveReceiptItem(
                                    bibcode=current.bibcode,
                                    item_id=current.id,
                                    title=current.title,
                                    year=current.year,
                                    authors=current.authors,
                                    status="rejected",
                                    reason="原文献已被其他操作修改，跳过更新。",
                                )
                            )
                            continue
                        existing_folded = {t.casefold() for t in current.tags}
                        merged_tags = list(current.tags)
                        for extra_tag in entry_tags:
                            if len(merged_tags) >= 20:
                                break
                            if extra_tag.casefold() not in existing_folded:
                                existing_folded.add(extra_tag.casefold())
                                merged_tags.append(extra_tag)
                        new_provider = "ADS" if candidate.provider == "ADS" else current.provider
                        new_bibcode = (
                            candidate.bibcode
                            if candidate.bibcode and not _is_synthetic_bibcode(candidate.bibcode)
                            else current.bibcode
                        )
                        merged_dois = list(dict.fromkeys([*(candidate.doi or ()), *current.doi]))
                        merged_ext = {**current.external_refs, **candidate.external_refs}
                        updated_item = current.model_copy(
                            update={
                                "provider": new_provider,
                                "bibcode": new_bibcode,
                                "title": candidate.title or current.title,
                                "authors": list(candidate.authors) or current.authors,
                                "year": (
                                    candidate.year if candidate.year is not None else current.year
                                ),
                                "publication": candidate.publication or current.publication,
                                "doi": merged_dois,
                                "doi_urls": verified_doi_urls(merged_dois),
                                "arxiv_id": (
                                    normalize_arxiv_id(candidate.arxiv_id) or current.arxiv_id
                                ),
                                "abstract": (
                                    candidate.abstract
                                    if candidate.abstract is not None
                                    else current.abstract
                                ),
                                "citation_count": (
                                    candidate.citation_count
                                    if candidate.citation_count is not None
                                    else current.citation_count
                                ),
                                "source": (
                                    candidate.source
                                    if candidate.source is not None
                                    else current.source
                                ),
                                "external_refs": merged_ext,
                                "tags": merged_tags,
                                "note": current.note,
                                "revision": current.revision + 1,
                                "updated_at": now,
                            }
                        )
                        db.execute(
                            "UPDATE literature_items "
                            "SET provider=?, bibcode=?, title=?, year=?, revision=?, "
                            "updated_at=?, record=? WHERE id=?",
                            (
                                updated_item.provider,
                                updated_item.bibcode,
                                updated_item.title,
                                updated_item.year,
                                updated_item.revision,
                                now,
                                _dump(updated_item),
                                updated_item.id,
                            ),
                        )
                        already_saved_count += 1
                        receipt_items.append(
                            LiteratureSaveReceiptItem(
                                bibcode=updated_item.bibcode,
                                item_id=updated_item.id,
                                title=updated_item.title,
                                year=updated_item.year,
                                authors=updated_item.authors,
                                source_url=(
                                    updated_item.source.url if updated_item.source else None
                                ),
                                status="updated",
                                reason="已更新书目信息，原有标签与笔记已保留。",
                            )
                        )
                        continue
                    if duplicate.match_kind in {"exact_bibcode", "exact_doi"}:
                        already_saved_count += 1
                        receipt_items.append(
                            LiteratureSaveReceiptItem(
                                bibcode=existing_item.bibcode,
                                item_id=existing_item.id,
                                title=existing_item.title,
                                year=existing_item.year,
                                authors=existing_item.authors,
                                source_url=(
                                    existing_item.source.url if existing_item.source else None
                                ),
                                status="already_saved",
                                reason="存在相同 Bibcode 或 DOI，已跳过重复创建。",
                            )
                        )
                        continue

                if total_existing + added_count >= MAX_LITERATURE_ITEMS_PER_ACCOUNT:
                    rejected_count += 1
                    warnings.append(
                        f"个人文献库已达上限（{MAX_LITERATURE_ITEMS_PER_ACCOUNT} 篇），"
                        "部分条目未导入。"
                    )
                    receipt_items.append(
                        LiteratureSaveReceiptItem(
                            bibcode=candidate.bibcode or "MANUAL",
                            title=candidate.title,
                            year=candidate.year,
                            authors=list(candidate.authors),
                            status="rejected",
                            reason="个人文献库条目数量已达上限。",
                        )
                    )
                    continue

                item_id = str(uuid4())
                bibcode = (
                    candidate.bibcode.strip()
                    if candidate.bibcode and candidate.bibcode.strip()
                    else f"MANUAL-{item_id[:8].upper()}"
                )
                origin = LiteratureSourceRef(
                    added_via="manual",
                    import_source=candidate.import_source,
                    import_identifier=candidate.import_identifier or bibcode,
                    source_available=True,
                )
                new_item = LiteratureItem(
                    id=item_id,
                    provider=candidate.provider,
                    bibcode=bibcode,
                    title=candidate.title,
                    authors=list(candidate.authors),
                    year=candidate.year,
                    publication=candidate.publication,
                    doi=list(candidate.doi),
                    doi_urls=verified_doi_urls(list(candidate.doi)),
                    arxiv_id=normalize_arxiv_id(candidate.arxiv_id),
                    abstract=candidate.abstract,
                    citation_count=candidate.citation_count,
                    source=candidate.source,
                    tags=entry_tags,
                    note=entry.note,
                    model_explanation=None,
                    external_refs=dict(candidate.external_refs),
                    origin=origin,
                    revision=1,
                    created_at=now,
                    updated_at=now,
                )
                inserted = db.execute(
                    "INSERT INTO literature_items "
                    "(id,provider,bibcode,title,year,revision,created_at,updated_at,record) "
                    "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT (provider, bibcode) DO NOTHING "
                    "RETURNING id",
                    (
                        new_item.id,
                        new_item.provider,
                        new_item.bibcode,
                        new_item.title,
                        new_item.year,
                        new_item.revision,
                        new_item.created_at,
                        new_item.updated_at,
                        _dump(new_item),
                    ),
                ).fetchone()
                if inserted is None:
                    already_saved_count += 1
                    receipt_items.append(
                        LiteratureSaveReceiptItem(
                            bibcode=new_item.bibcode,
                            title=new_item.title,
                            year=new_item.year,
                            authors=new_item.authors,
                            source_url=new_item.source.url if new_item.source else None,
                            status="already_saved",
                            reason="批次中存在重复记录，已自动跳过。",
                        )
                    )
                else:
                    added_count += 1
                    receipt_items.append(
                        LiteratureSaveReceiptItem(
                            bibcode=new_item.bibcode,
                            item_id=new_item.id,
                            title=new_item.title,
                            year=new_item.year,
                            authors=new_item.authors,
                            source_url=new_item.source.url if new_item.source else None,
                            status="added",
                        )
                    )

            if added_count + already_saved_count > 0 and rejected_count == 0:
                status = "success"
            elif added_count + already_saved_count > 0:
                status = "partial"
            else:
                status = "error"

            receipt = LiteratureSaveReceipt(
                receipt_id=str(uuid4()),
                client_request_id=client_request_id,
                conversation_id=None,
                turn_id=None,
                added_via="manual",
                status=status,
                added_count=added_count,
                already_saved_count=already_saved_count,
                rejected_count=rejected_count,
                replayed=False,
                items=receipt_items,
                warnings=list(dict.fromkeys(warnings)),
                created_at=now,
            )
            db.execute(
                "INSERT INTO literature_save_receipts "
                "(id,request_key,conversation_id,turn_id,created_at,record) "
                "VALUES (?,?,?,?,?,?)",
                (receipt.receipt_id, req_key, None, None, now, _dump(receipt)),
            )
            return receipt

    # ------------------------------------------------------------------
    # V2.6: Zotero Connection Store
    # ------------------------------------------------------------------

    def get_zotero_connection(self) -> dict | None:
        with self.repo.connection() as db:
            if not ready_v2(db):
                return None
            row = db.execute(
                "SELECT zotero_user_id, encrypted_api_key, key_hint, read_only_verified, "
                "last_synced_at, last_library_version, created_at, updated_at "
                "FROM literature_zotero_connections WHERE id='default'"
            ).fetchone()
            if row is None:
                return None
            return {
                "zotero_user_id": row[0],
                "encrypted_api_key": row[1],
                "key_hint": row[2],
                "read_only_verified": bool(row[3]),
                "last_synced_at": row[4],
                "last_library_version": row[5],
                "created_at": row[6],
                "updated_at": row[7],
            }

    def upsert_zotero_connection(
        self,
        *,
        zotero_user_id: str,
        encrypted_api_key: str,
        key_hint: str,
        read_only_verified: bool,
    ) -> dict:
        now = utc_now()
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            db.execute(
                "INSERT INTO literature_zotero_connections "
                "(id, zotero_user_id, encrypted_api_key, key_hint, read_only_verified, "
                "last_synced_at, last_library_version, created_at, updated_at) "
                "VALUES ('default', ?, ?, ?, ?, NULL, NULL, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET "
                "zotero_user_id=EXCLUDED.zotero_user_id, "
                "encrypted_api_key=EXCLUDED.encrypted_api_key, "
                "key_hint=EXCLUDED.key_hint, "
                "read_only_verified=EXCLUDED.read_only_verified, "
                "updated_at=EXCLUDED.updated_at",
                (
                    zotero_user_id,
                    encrypted_api_key,
                    key_hint,
                    bool(read_only_verified),
                    now,
                    now,
                ),
            )
        return self.get_zotero_connection() or {}

    def mark_zotero_synced(self, library_version: int | None) -> None:
        now = utc_now()
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            db.execute(
                "UPDATE literature_zotero_connections "
                "SET last_synced_at=?, last_library_version=COALESCE(?, last_library_version), "
                "updated_at=? WHERE id='default'",
                (now, library_version, now),
            )

    def delete_zotero_connection(self) -> None:
        with self.repo.connection() as db, self.repo.transaction(db):
            if not ready_v2(db):
                return
            db.execute("DELETE FROM literature_zotero_connections WHERE id='default'")

    # ------------------------------------------------------------------
    # V2.6: Literature <-> Project Knowledge Links
    # ------------------------------------------------------------------

    @staticmethod
    def _derive_citekey(item: LiteratureItem) -> str:
        if item.bibcode and not _is_synthetic_bibcode(item.bibcode):
            return item.bibcode
        surname = _first_author_surname(item.authors) or "ref"
        surname = "".join(ch for ch in surname if ch.isalnum()) or "ref"
        year = str(item.year or "nd")
        title_word = ""
        for tok in normalize_title_key(item.title).split():
            if len(tok) >= 3 and tok not in {"the", "and", "for", "with", "from", "into"}:
                title_word = "".join(ch for ch in tok if ch.isalnum())[:16]
                break
        return f"{surname.capitalize()}{year}{title_word.capitalize() or item.id[:6]}"

    def upsert_knowledge_link(
        self,
        *,
        literature_item_id: str,
        project_id: str,
        document_id: str,
        source_kind: str,
        arxiv_id: str | None = None,
    ) -> LiteratureKnowledgeLinkItem:
        now = utc_now()
        link_id = str(uuid4())
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            existing = db.execute(
                "SELECT id FROM literature_knowledge_links "
                "WHERE literature_item_id=? AND project_id=? AND document_id=?",
                (literature_item_id, project_id, document_id),
            ).fetchone()
            if existing is not None:
                link_id = existing[0]
            else:
                db.execute(
                    "INSERT INTO literature_knowledge_links "
                    "(id, literature_item_id, project_id, document_id, "
                    "source_kind, arxiv_id, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (literature_item_id, project_id, document_id) DO NOTHING",
                    (
                        link_id,
                        literature_item_id,
                        project_id,
                        document_id,
                        source_kind,
                        normalize_arxiv_id(arxiv_id),
                        now,
                    ),
                )
            # Also fill arxiv_id onto literature_items if missing
            norm_arxiv = normalize_arxiv_id(arxiv_id)
            if norm_arxiv:
                row = db.execute(
                    "SELECT record FROM literature_items WHERE id=?",
                    (literature_item_id,),
                ).fetchone()
                if row is not None:
                    lit = LiteratureItem.model_validate_json(row[0])
                    if not lit.arxiv_id:
                        updated = lit.model_copy(update={"arxiv_id": norm_arxiv, "updated_at": now})
                        db.execute(
                            "UPDATE literature_items SET updated_at=?, record=? WHERE id=?",
                            (now, _dump(updated), literature_item_id),
                        )
        links = self.list_knowledge_links_for_item(literature_item_id)
        found = next(
            (
                lnk
                for lnk in links
                if lnk.document_id == document_id and lnk.project_id == project_id
            ),
            None,
        )
        if found is None:
            raise ServiceError(404, "knowledge_link_not_found", "未找到已建立的文献知识库关联。")
        return found

    def list_knowledge_links_for_item(
        self, literature_item_id: str
    ) -> list[LiteratureKnowledgeLinkItem]:
        with self.repo.connection() as db:
            if not ready_v2(db):
                return []
            rows = db.execute(
                "SELECT id, literature_item_id, project_id, document_id, source_kind, "
                "arxiv_id, created_at FROM literature_knowledge_links "
                "WHERE literature_item_id=? ORDER BY created_at DESC",
                (literature_item_id,),
            ).fetchall()
            result: list[LiteratureKnowledgeLinkItem] = []
            for row in rows:
                link_id, lit_id, proj_id, doc_id, source_kind, arxiv_id, created_at = (
                    row[i] for i in range(7)
                )
                proj_row = db.execute(
                    "SELECT record FROM projects WHERE id=?", (proj_id,)
                ).fetchone()
                doc_row = db.execute(
                    "SELECT record FROM knowledge_documents WHERE id=? AND project_id=?",
                    (doc_id, proj_id),
                ).fetchone()
                if proj_row is None or doc_row is None:
                    continue
                proj_data = json.loads(proj_row[0])
                doc_data = json.loads(doc_row[0])
                cur_ver_id = doc_data.get("current_version_id")
                page_count = None
                sha_prefix = None
                if cur_ver_id:
                    ver_row = db.execute(
                        "SELECT record FROM knowledge_versions WHERE id=? AND document_id=?",
                        (cur_ver_id, doc_id),
                    ).fetchone()
                    if ver_row is not None:
                        ver_data = json.loads(ver_row[0])
                        page_count = ver_data.get("page_count")
                        sha_val = ver_data.get("sha256")
                        sha_prefix = sha_val[:12] if isinstance(sha_val, str) else None
                rag_active = db.execute(
                    "SELECT 1 FROM rag_active WHERE project_id=?", (proj_id,)
                ).fetchone()
                result.append(
                    LiteratureKnowledgeLinkItem(
                        id=link_id,
                        literature_item_id=lit_id,
                        project_id=proj_id,
                        project_name=str(proj_data.get("name") or "未命名项目"),
                        document_id=doc_id,
                        version_id=str(cur_ver_id) if cur_ver_id else None,
                        filename=str(doc_data.get("filename") or "document.pdf"),
                        document_state=str(doc_data.get("state") or "ready"),
                        page_count=page_count,
                        document_sha256_prefix=sha_prefix,
                        rag_indexed=bool(rag_active),
                        source_kind=source_kind,
                        arxiv_id=arxiv_id,
                        created_at=created_at,
                    )
                )
            return result

    def delete_knowledge_link(self, literature_item_id: str, link_id: str) -> None:
        with self.repo.connection() as db, self.repo.transaction(db):
            if not ready_v2(db):
                raise ServiceError(404, "knowledge_link_not_found", "文献关联记录不存在。")
            deleted = db.execute(
                "DELETE FROM literature_knowledge_links WHERE id=? AND literature_item_id=? "
                "RETURNING id",
                (link_id, literature_item_id),
            ).fetchone()
            if deleted is None:
                raise ServiceError(404, "knowledge_link_not_found", "文献关联记录不存在。")

    @staticmethod
    def cleanup_links_for_document_with_db(db, project_id: str, document_id: str) -> None:
        if not ready_v2(db):
            return
        db.execute(
            "DELETE FROM literature_knowledge_links WHERE project_id=? AND document_id=?",
            (project_id, document_id),
        )

    def links_map_for_project(self, project_id: str) -> dict[str, LinkedLiteratureSummary]:
        with self.repo.connection() as db:
            return self.links_map_for_project_with_db(db, project_id)

    @classmethod
    def links_map_for_project_with_db(
        cls, db, project_id: str
    ) -> dict[str, LinkedLiteratureSummary]:
        if not ready_v2(db):
            return {}
        rows = db.execute(
            "SELECT l.document_id, i.record "
            "FROM literature_knowledge_links l "
            "JOIN literature_items i ON i.id = l.literature_item_id "
            "WHERE l.project_id=? ORDER BY l.created_at DESC",
            (project_id,),
        ).fetchall()
        mapping: dict[str, LinkedLiteratureSummary] = {}
        for row in rows:
            doc_id, raw_record = row[0], row[1]
            if doc_id in mapping:
                continue
            item = LiteratureItem.model_validate_json(raw_record)
            mapping[doc_id] = LinkedLiteratureSummary(
                literature_item_id=item.id,
                bibcode=item.bibcode,
                citekey=cls._derive_citekey(item),
                title=item.title,
                first_author=item.authors[0] if item.authors else None,
                year=item.year,
                doi=list(item.doi),
                arxiv_id=item.arxiv_id,
            )
        return mapping

    def linked_project_count_map(self, item_ids: list[str]) -> dict[str, int]:
        if not item_ids:
            return {}
        with self.repo.connection() as db:
            if not ready_v2(db):
                return {}
            placeholders = ",".join("?" for _ in item_ids)
            rows = db.execute(
                f"SELECT literature_item_id, COUNT(*) FROM literature_knowledge_links "
                f"WHERE literature_item_id IN ({placeholders}) GROUP BY literature_item_id",
                tuple(item_ids),
            ).fetchall()
            return {row[0]: int(row[1]) for row in rows}

    # ------------------------------------------------------------------
    # V2.6: Automated Subscriptions & Scheduled Digests
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_subscription(row) -> LiteratureSubscriptionItem:
        (
            sub_id,
            name,
            source_type,
            cadence,
            hour_utc,
            weekday_utc,
            email_enabled,
            ai_summary_enabled,
            enabled,
            record_raw,
            last_run_at,
            next_run_at,
            created_at,
            updated_at,
        ) = (row[i] for i in range(14))
        rec = json.loads(record_raw) if record_raw else {}
        return LiteratureSubscriptionItem(
            id=sub_id,
            name=name,
            source_type=source_type,
            arxiv_categories=list(rec.get("arxiv_categories") or []),
            keywords=str(rec.get("keywords") or ""),
            ads_query=str(rec.get("ads_query") or ""),
            cadence=cadence,
            schedule_hour_utc=int(hour_utc),
            schedule_weekday_utc=int(weekday_utc) if weekday_utc is not None else None,
            email_enabled=bool(email_enabled),
            ai_summary_enabled=bool(ai_summary_enabled),
            enabled=bool(enabled),
            consecutive_failures=int(rec.get("consecutive_failures") or 0),
            last_error=rec.get("last_error"),
            last_run_at=last_run_at,
            next_run_at=next_run_at,
            created_at=created_at,
            updated_at=updated_at,
        )

    def list_subscriptions(self) -> list[LiteratureSubscriptionItem]:
        with self.repo.connection() as db:
            if not ready_v2(db):
                return []
            rows = db.execute(
                "SELECT id, name, source_type, cadence, schedule_hour_utc, schedule_weekday_utc, "
                "email_enabled, ai_summary_enabled, enabled, record, last_run_at, next_run_at, "
                "created_at, updated_at FROM literature_subscriptions "
                "ORDER BY created_at DESC"
            ).fetchall()
            return [self._row_to_subscription(row) for row in rows]

    def get_subscription(self, subscription_id: str) -> LiteratureSubscriptionItem:
        with self.repo.connection() as db:
            if not ready_v2(db):
                raise ServiceError(404, "subscription_not_found", "订阅规则不存在。")
            row = db.execute(
                "SELECT id, name, source_type, cadence, schedule_hour_utc, schedule_weekday_utc, "
                "email_enabled, ai_summary_enabled, enabled, record, last_run_at, next_run_at, "
                "created_at, updated_at FROM literature_subscriptions WHERE id=?",
                (subscription_id,),
            ).fetchone()
            if row is None:
                raise ServiceError(404, "subscription_not_found", "订阅规则不存在。")
            return self._row_to_subscription(row)

    def create_subscription(
        self,
        *,
        name: str,
        source_type: str,
        arxiv_categories: list[str],
        keywords: str,
        ads_query: str,
        cadence: str,
        schedule_hour_utc: int,
        schedule_weekday_utc: int | None,
        email_enabled: bool,
        ai_summary_enabled: bool,
        enabled: bool,
        next_run_at: str,
    ) -> LiteratureSubscriptionItem:
        now = utc_now()
        sub_id = str(uuid4())
        rec = {
            "arxiv_categories": list(arxiv_categories),
            "keywords": keywords,
            "ads_query": ads_query,
            "consecutive_failures": 0,
            "last_error": None,
        }
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            active_count = int(
                db.execute(
                    "SELECT COUNT(*) FROM literature_subscriptions WHERE enabled = TRUE"
                ).fetchone()[0]
            )
            if enabled and active_count >= MAX_SUBSCRIPTIONS_PER_ACCOUNT:
                raise ServiceError(
                    422,
                    "subscription_limit_reached",
                    f"每个账号最多同时启用 {MAX_SUBSCRIPTIONS_PER_ACCOUNT} 条前沿追踪订阅。",
                )
            total_count = int(
                db.execute("SELECT COUNT(*) FROM literature_subscriptions").fetchone()[0]
            )
            if total_count >= MAX_SUBSCRIPTIONS_PER_ACCOUNT * 2:
                raise ServiceError(
                    422,
                    "subscription_limit_reached",
                    f"订阅总数已达上限（{MAX_SUBSCRIPTIONS_PER_ACCOUNT * 2} 条），请先清理旧订阅。",
                )
            db.execute(
                "INSERT INTO literature_subscriptions "
                "(id, name, source_type, cadence, schedule_hour_utc, schedule_weekday_utc, "
                "email_enabled, ai_summary_enabled, enabled, record, last_run_at, next_run_at, "
                "created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)",
                (
                    sub_id,
                    name,
                    source_type,
                    cadence,
                    schedule_hour_utc,
                    schedule_weekday_utc,
                    bool(email_enabled),
                    bool(ai_summary_enabled),
                    bool(enabled),
                    json.dumps(rec, ensure_ascii=False, separators=(",", ":")),
                    next_run_at,
                    now,
                    now,
                ),
            )
        return self.get_subscription(sub_id)

    def update_subscription(
        self,
        subscription_id: str,
        *,
        name: str | None = None,
        arxiv_categories: list[str] | None = None,
        keywords: str | None = None,
        ads_query: str | None = None,
        cadence: str | None = None,
        schedule_hour_utc: int | None = None,
        schedule_weekday_utc: int | None = None,
        clear_weekday: bool = False,
        email_enabled: bool | None = None,
        ai_summary_enabled: bool | None = None,
        enabled: bool | None = None,
        next_run_at: str | None = None,
        last_run_at: str | None = None,
        consecutive_failures: int | None = None,
        last_error: str | None = None,
        clear_error: bool = False,
    ) -> LiteratureSubscriptionItem:
        now = utc_now()
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            row = db.execute(
                "SELECT id, name, source_type, cadence, schedule_hour_utc, schedule_weekday_utc, "
                "email_enabled, ai_summary_enabled, enabled, record, last_run_at, next_run_at, "
                "created_at, updated_at FROM literature_subscriptions WHERE id=? FOR UPDATE",
                (subscription_id,),
            ).fetchone()
            if row is None:
                raise ServiceError(404, "subscription_not_found", "订阅规则不存在。")
            current = self._row_to_subscription(row)
            rec = json.loads(row[9]) if row[9] else {}
            new_enabled = current.enabled if enabled is None else bool(enabled)
            if new_enabled and not current.enabled:
                active_count = int(
                    db.execute(
                        "SELECT COUNT(*) FROM literature_subscriptions WHERE enabled = TRUE"
                    ).fetchone()[0]
                )
                if active_count >= MAX_SUBSCRIPTIONS_PER_ACCOUNT:
                    raise ServiceError(
                        422,
                        "subscription_limit_reached",
                        f"每个账号最多同时启用 {MAX_SUBSCRIPTIONS_PER_ACCOUNT} 条前沿追踪订阅。",
                    )
            if arxiv_categories is not None:
                rec["arxiv_categories"] = list(arxiv_categories)
            if keywords is not None:
                rec["keywords"] = keywords
            if ads_query is not None:
                rec["ads_query"] = ads_query
            if consecutive_failures is not None:
                rec["consecutive_failures"] = int(consecutive_failures)
            if clear_error:
                rec["last_error"] = None
            elif last_error is not None:
                rec["last_error"] = last_error

            new_cadence = cadence or current.cadence
            new_weekday = (
                None
                if clear_weekday or new_cadence == "daily"
                else (
                    schedule_weekday_utc
                    if schedule_weekday_utc is not None
                    else current.schedule_weekday_utc
                )
            )
            db.execute(
                "UPDATE literature_subscriptions SET "
                "name=?, cadence=?, schedule_hour_utc=?, schedule_weekday_utc=?, "
                "email_enabled=?, ai_summary_enabled=?, enabled=?, record=?, "
                "last_run_at=?, next_run_at=?, updated_at=? WHERE id=?",
                (
                    name if name is not None else current.name,
                    new_cadence,
                    schedule_hour_utc
                    if schedule_hour_utc is not None
                    else current.schedule_hour_utc,
                    new_weekday,
                    current.email_enabled if email_enabled is None else bool(email_enabled),
                    (
                        current.ai_summary_enabled
                        if ai_summary_enabled is None
                        else bool(ai_summary_enabled)
                    ),
                    new_enabled,
                    json.dumps(rec, ensure_ascii=False, separators=(",", ":")),
                    last_run_at if last_run_at is not None else current.last_run_at,
                    next_run_at if next_run_at is not None else current.next_run_at,
                    now,
                    subscription_id,
                ),
            )
        return self.get_subscription(subscription_id)

    def delete_subscription(self, subscription_id: str) -> None:
        with self.repo.connection() as db, self.repo.transaction(db):
            if not ready_v2(db):
                raise ServiceError(404, "subscription_not_found", "订阅规则不存在。")
            deleted = db.execute(
                "DELETE FROM literature_subscriptions WHERE id=? RETURNING id",
                (subscription_id,),
            ).fetchone()
            if deleted is None:
                raise ServiceError(404, "subscription_not_found", "订阅规则不存在。")

    def known_dedupe_keys(self, subscription_id: str) -> set[str]:
        with self.repo.connection() as db:
            if not ready_v2(db):
                return set()
            rows = db.execute(
                "SELECT dedupe_key FROM literature_digest_entries WHERE subscription_id=?",
                (subscription_id,),
            ).fetchall()
            return {row[0] for row in rows}

    def record_digest_run(
        self,
        *,
        subscription_id: str,
        trigger_mode: str,
        status: str,
        email_status: str,
        total_fetched: int,
        entries: list[dict],
        summary_markdown: str | None = None,
        summary_model_label: str | None = None,
        error_message: str | None = None,
    ) -> LiteratureDigestRunDetail:
        now = utc_now()
        run_id = str(uuid4())
        inserted_entries: list[LiteratureDigestEntryItem] = []
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            db.execute(
                "INSERT INTO literature_digest_runs "
                "(id, subscription_id, trigger_mode, status, email_status, new_count, "
                "total_fetched, summary_markdown, summary_model_label, error_message, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    subscription_id,
                    trigger_mode,
                    status,
                    email_status,
                    0,
                    int(total_fetched),
                    summary_markdown,
                    summary_model_label,
                    error_message,
                    now,
                ),
            )
            for payload in entries:
                entry_id = str(uuid4())
                dedupe_key = str(payload["dedupe_key"])
                inserted = db.execute(
                    "INSERT INTO literature_digest_entries "
                    "(id, subscription_id, run_id, dedupe_key, record, saved_item_id, "
                    "dismissed, created_at) "
                    "VALUES (?, ?, ?, ?, ?, NULL, FALSE, ?) "
                    "ON CONFLICT (subscription_id, dedupe_key) DO NOTHING RETURNING id",
                    (
                        entry_id,
                        subscription_id,
                        run_id,
                        dedupe_key,
                        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                        now,
                    ),
                ).fetchone()
                if inserted is not None:
                    inserted_entries.append(
                        self._payload_to_digest_entry(
                            entry_id, subscription_id, run_id, dedupe_key, payload, None, False, now
                        )
                    )
            final_status = status
            if status == "succeeded" and not inserted_entries:
                final_status = "empty"
            db.execute(
                "UPDATE literature_digest_runs SET new_count=?, status=? WHERE id=?",
                (len(inserted_entries), final_status, run_id),
            )
        return self.get_digest_run_detail(run_id)

    def update_digest_run_email_status(self, run_id: str, email_status: str) -> None:
        with self.repo.connection() as db, self.repo.transaction(db):
            if not ready_v2(db):
                return
            db.execute(
                "UPDATE literature_digest_runs SET email_status=? WHERE id=?",
                (email_status, run_id),
            )

    @staticmethod
    def _payload_to_digest_entry(
        entry_id: str,
        subscription_id: str,
        run_id: str,
        dedupe_key: str,
        payload: dict,
        saved_item_id: str | None,
        dismissed: bool,
        created_at: str,
    ) -> LiteratureDigestEntryItem:
        return LiteratureDigestEntryItem(
            id=entry_id,
            subscription_id=subscription_id,
            run_id=run_id,
            dedupe_key=dedupe_key,
            source_type=payload.get("source_type") or "arxiv",
            bibcode=payload.get("bibcode"),
            arxiv_id=payload.get("arxiv_id"),
            title=str(payload.get("title") or "Untitled"),
            authors=list(payload.get("authors") or []),
            year=payload.get("year"),
            publication=payload.get("publication"),
            doi=list(payload.get("doi") or []),
            categories=list(payload.get("categories") or []),
            abstract=payload.get("abstract"),
            published_at=payload.get("published_at"),
            url=str(payload.get("url") or ""),
            ai_guide_note=payload.get("ai_guide_note"),
            saved_item_id=saved_item_id,
            dismissed=bool(dismissed),
            created_at=created_at,
        )

    def list_digest_runs(
        self, *, subscription_id: str | None = None, limit: int = 30
    ) -> list[LiteratureDigestRunSummary]:
        with self.repo.connection() as db:
            if not ready_v2(db):
                return []
            if subscription_id:
                rows = db.execute(
                    "SELECT r.id, r.subscription_id, s.name, s.source_type, r.trigger_mode, "
                    "r.status, r.email_status, r.new_count, r.total_fetched, r.summary_markdown, "
                    "r.summary_model_label, r.error_message, r.created_at "
                    "FROM literature_digest_runs r "
                    "JOIN literature_subscriptions s ON s.id = r.subscription_id "
                    "WHERE r.subscription_id=? ORDER BY r.created_at DESC LIMIT ?",
                    (subscription_id, max(1, min(100, limit))),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT r.id, r.subscription_id, s.name, s.source_type, r.trigger_mode, "
                    "r.status, r.email_status, r.new_count, r.total_fetched, r.summary_markdown, "
                    "r.summary_model_label, r.error_message, r.created_at "
                    "FROM literature_digest_runs r "
                    "JOIN literature_subscriptions s ON s.id = r.subscription_id "
                    "ORDER BY r.created_at DESC LIMIT ?",
                    (max(1, min(100, limit)),),
                ).fetchall()
            return [
                LiteratureDigestRunSummary(
                    id=row[0],
                    subscription_id=row[1],
                    subscription_name=row[2],
                    source_type=row[3],
                    trigger_mode=row[4],
                    status=row[5],
                    email_status=row[6],
                    new_count=int(row[7]),
                    total_fetched=int(row[8]),
                    summary_markdown=row[9],
                    summary_model_label=row[10],
                    error_message=row[11],
                    created_at=row[12],
                )
                for row in rows
            ]

    def get_digest_run_detail(self, run_id: str) -> LiteratureDigestRunDetail:
        with self.repo.connection() as db:
            if not ready_v2(db):
                raise ServiceError(404, "digest_run_not_found", "简报记录不存在。")
            row = db.execute(
                "SELECT r.id, r.subscription_id, s.name, s.source_type, r.trigger_mode, "
                "r.status, r.email_status, r.new_count, r.total_fetched, r.summary_markdown, "
                "r.summary_model_label, r.error_message, r.created_at "
                "FROM literature_digest_runs r "
                "JOIN literature_subscriptions s ON s.id = r.subscription_id "
                "WHERE r.id=?",
                (run_id,),
            ).fetchone()
            if row is None:
                raise ServiceError(404, "digest_run_not_found", "简报记录不存在。")
            summary = LiteratureDigestRunSummary(
                id=row[0],
                subscription_id=row[1],
                subscription_name=row[2],
                source_type=row[3],
                trigger_mode=row[4],
                status=row[5],
                email_status=row[6],
                new_count=int(row[7]),
                total_fetched=int(row[8]),
                summary_markdown=row[9],
                summary_model_label=row[10],
                error_message=row[11],
                created_at=row[12],
            )
            entry_rows = db.execute(
                "SELECT id, subscription_id, run_id, dedupe_key, record, saved_item_id, "
                "dismissed, created_at FROM literature_digest_entries "
                "WHERE run_id=? ORDER BY created_at DESC",
                (run_id,),
            ).fetchall()
            entries = [
                self._payload_to_digest_entry(
                    er[0],
                    er[1],
                    er[2],
                    er[3],
                    json.loads(er[4]),
                    er[5],
                    bool(er[6]),
                    er[7],
                )
                for er in entry_rows
            ]
            return LiteratureDigestRunDetail(run=summary, entries=entries)

    def get_digest_entry(self, entry_id: str) -> LiteratureDigestEntryItem:
        with self.repo.connection() as db:
            if not ready_v2(db):
                raise ServiceError(404, "digest_entry_not_found", "简报条目不存在。")
            row = db.execute(
                "SELECT id, subscription_id, run_id, dedupe_key, record, saved_item_id, "
                "dismissed, created_at FROM literature_digest_entries WHERE id=?",
                (entry_id,),
            ).fetchone()
            if row is None:
                raise ServiceError(404, "digest_entry_not_found", "简报条目不存在。")
            return self._payload_to_digest_entry(
                row[0], row[1], row[2], row[3], json.loads(row[4]), row[5], bool(row[6]), row[7]
            )

    def mark_digest_entry_saved(
        self, entry_id: str, saved_item_id: str
    ) -> LiteratureDigestEntryItem:
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            updated = db.execute(
                "UPDATE literature_digest_entries SET saved_item_id=?, dismissed=FALSE "
                "WHERE id=? RETURNING id",
                (saved_item_id, entry_id),
            ).fetchone()
            if updated is None:
                raise ServiceError(404, "digest_entry_not_found", "简报条目不存在。")
        return self.get_digest_entry(entry_id)

    def dismiss_digest_entry(
        self, entry_id: str, *, dismissed: bool = True
    ) -> LiteratureDigestEntryItem:
        with self.repo.connection() as db, self.repo.transaction(db):
            self._ensure_ready(db)
            updated = db.execute(
                "UPDATE literature_digest_entries SET dismissed=? WHERE id=? RETURNING id",
                (bool(dismissed), entry_id),
            ).fetchone()
            if updated is None:
                raise ServiceError(404, "digest_entry_not_found", "简报条目不存在。")
        return self.get_digest_entry(entry_id)
