"""本地文件处理、词法检索和摘录式回答；从不构造模型或外部工具。"""

import hashlib
import json
import re
import sqlite3
import threading
import time
from uuid import uuid4

from astroagent.conversations import encode, utc_now
from astroagent.document_limits import MAX_DOCUMENT_BYTES
from astroagent.errors import ServiceError
from astroagent.knowledge import KnowledgeRepository, indexes_available
from astroagent.knowledge_parser import parse_document
from astroagent.knowledge_schemas import (
    DocumentVersion,
    EvidenceRecord,
    KnowledgeDocument,
    TextSource,
    TextUnit,
)
from astroagent.knowledge_text import (
    HAN,
    INDEX_VERSION,
    MAX_TEXT_BYTES,
    checksum,
    matches,
    normalize,
    query_terms,
)
from astroagent.schemas import ErrorInfo
from astroagent.usage import require_storage

PARSER_SLOT = threading.BoundedSemaphore(1)


def file_type(filename, data):
    if not data or len(data) > MAX_DOCUMENT_BYTES:
        raise ServiceError(413, "knowledge_file_size", "文件必须非空且不超过100 MiB。")
    if (
        not filename
        or len(filename) > 200
        or any(c in filename for c in "\\/\x00\r\n")
        or any(ord(c) < 32 for c in filename)
    ):
        raise ServiceError(
            422, "knowledge_filename_invalid", "文件名无效；不能包含路径或控制字符。"
        )
    if filename.lower().endswith(".pdf") and data.startswith(b"%PDF-"):
        return "application/pdf"
    if filename.lower().endswith((".md", ".markdown")) and not data.startswith(b"%PDF-"):
        try:
            text = data.decode("utf-8-sig")
            if "\x00" in text:
                raise ValueError("Binary Markdown")
        except (UnicodeError, ValueError) as exc:
            raise ServiceError(
                422, "knowledge_markdown_invalid", "Markdown必须是UTF-8文本，允许UTF-8 BOM。"
            ) from exc
        return "text/markdown"
    raise ServiceError(
        415,
        "knowledge_media_unsupported",
        "仅支持具有PDF头的.pdf或UTF-8 .md/.markdown，不信任上传的媒体类型。",
    )


class KnowledgeService:
    def __init__(self, conversations):
        self.conversations = conversations
        self.repository = KnowledgeRepository(conversations.repository)

    def submit(
        self, project_id, options, *, filename=None, content=None, document_id=None, action=False
    ):
        media = None if action else file_type(filename, content)
        request_hash = checksum(
            encode(
                {
                    "kind": "reindex" if action else "upload",
                    "document_id": document_id,
                    "filename": filename,
                    "sha256": hashlib.sha256(content).hexdigest() if content is not None else None,
                    "options": options.model_dump(mode="json"),
                }
            )
        )
        repo, gate = self.repository, self.conversations.gate
        with gate:
            with repo.repo.connection() as db:
                existing = repo.existing(db, project_id, options.client_request_id, request_hash)
            if existing:
                return self.result(
                    existing
                ), 202 if existing.state == "parsing" else existing.http_status
            require_storage(len(content) if content is not None else 0)
            if not PARSER_SLOT.acquire(blocking=False):
                raise ServiceError(
                    503,
                    "knowledge_parser_busy",
                    "已有文档正在解析，请稍后使用原请求编号重试。",
                    retryable=True,
                )
            try:
                operation, needed, duplicate = repo.admit(
                    project_id, options, filename, media, content, request_hash, document_id, action
                )
            except Exception:
                PARSER_SLOT.release()
                raise
        if not needed:
            PARSER_SLOT.release()
            return self.result(operation, duplicate), 200
        product, error, status_code = None, None, 422
        try:
            version, data, saved = repo.extraction(
                project_id, operation.document_id, operation.version_id
            )
            product = saved if saved is not None else parse_document(data, version.media_type)
        except ServiceError as exc:
            error = exc.error
            status_code = exc.status_code
        except Exception:
            error = ErrorInfo(
                code="knowledge_extraction_failed",
                message="本地提取未完成，原文件保留；未执行自动重试。",
                retryable=True,
            )
        try:
            with gate:
                try:
                    operation = repo.finish(operation, product, error, status_code)
                except ServiceError as exc:
                    operation = repo.finish(operation, error=exc.error, status_code=exc.status_code)
        finally:
            PARSER_SLOT.release()
        return self.result(operation), operation.http_status

    def result(self, operation, duplicate=False):
        return {
            "operation": operation,
            "document": self.repository.detail(operation.project_id, operation.document_id),
            "duplicate": duplicate
            or bool(operation.message and operation.message.startswith("相同文件")),
        }

    def evidence_list(self, project_id):
        with self.repository.repo.connection() as db:
            self.repository.projects._project(db, project_id)
            return [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT record FROM knowledge_evidence WHERE "
                    "project_id=? ORDER BY rowid DESC LIMIT 50",
                    (project_id,),
                )
            ]

    def evidence(self, project_id, evidence_id):
        with self.repository.repo.connection() as db:
            db.execute("BEGIN")
            self.repository.projects._project(db, project_id)
            row = db.execute(
                "SELECT record FROM knowledge_evidence WHERE id=? AND project_id=?",
                (evidence_id, project_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "knowledge_evidence_not_found", "该项目没有此引用。")
            return self.view(db, EvidenceRecord.model_validate_json(row[0]), {})

    @staticmethod
    def source_digest(source, cache):
        key = ("source_digest", source.version_id, source.position)
        if key not in cache:
            cache[key] = checksum(source.text)
        return cache[key]

    def view(self, db, evidence, cache):
        doc = db.execute(
            "SELECT record FROM knowledge_documents WHERE id=? AND project_id=?",
            (evidence.document_id, evidence.project_id),
        ).fetchone()
        version_key = (
            "evidence_version",
            evidence.project_id,
            evidence.document_id,
            evidence.version_id,
        )
        if version_key not in cache:
            cache[version_key] = db.execute(
                "SELECT record,content FROM knowledge_versions WHERE id=? AND document_id=?",
                (evidence.version_id, evidence.document_id),
            ).fetchone()
        version = cache[version_key]
        row = db.execute(
            "SELECT record FROM knowledge_units WHERE id=? AND version_id=? AND project_id=?",
            (evidence.unit_id, evidence.version_id, evidence.project_id),
        ).fetchone()
        text, path, url, historical = None, [], None, False
        validity = "deleted" if not doc else "original_unavailable"
        if doc and version:
            document = KnowledgeDocument.model_validate_json(doc[0])
            info = DocumentVersion.model_validate_json(version[0])
            historical = document.current_version_id != info.id
            if info.id not in cache:
                cache[info.id] = (
                    version[1] is not None
                    and len(version[1]) == info.bytes
                    and hashlib.sha256(version[1]).hexdigest() == info.sha256
                )
            if version[1] is not None and not cache[info.id]:
                validity = "corrupt"
            elif cache[info.id] and info.sha256 == evidence.document_sha256:
                url = (
                    f"/api/v1/projects/{evidence.project_id}/documents/"
                    f"{document.id}/versions/{info.id}/content"
                )
                if row:
                    unit = TextUnit.model_validate_json(row[0])
                    source = db.execute(
                        "SELECT record FROM knowledge_sources WHERE version_id=? AND position=?",
                        (info.id, unit.source_position),
                    ).fetchone()
                    original = TextSource.model_validate_json(source[0]) if source else None
                    if unit.text is not None and original is not None and original.text is not None:
                        if (
                            unit.sha256 == evidence.text_sha256 == checksum(unit.text)
                            and self.source_digest(original, cache) == original.sha256
                            and original.text[unit.char_start : unit.char_end] == unit.text
                            and unit.char_start == evidence.char_start
                            and unit.char_end == evidence.char_end
                            and unit.page == evidence.page
                            and unit.line_start == evidence.line_start
                            and unit.line_end == evidence.line_end
                        ):
                            validity, text, path = "available", unit.text, unit.heading_path
                        else:
                            validity = "corrupt"
        evidence = evidence.model_copy(update={"validity": validity})
        warning = {
            "available": (
                "用户文档提取原文；关键词命中不代表支持问题中的命题，PDF复杂排版可能缺漏。"
            ),
            "deleted": "原文已删除；仅保留最小定位元数据与哈希，不能恢复原文。",
            "original_unavailable": (
                "缺少原文或可核对的提取内容；需重新提供同哈希文件，不展示新版本冒充旧证据。"
            ),
            "corrupt": "原文、位置或摘要不一致，引用失效。",
        }[validity]
        links_cache_key = ("lit_links", evidence.project_id)
        if links_cache_key not in cache:
            from astroagent.literature_store import LiteratureStore

            cache[links_cache_key] = LiteratureStore.links_map_for_project_with_db(
                db, evidence.project_id
            )
        linked_lit = cache[links_cache_key].get(evidence.document_id)
        return {
            "evidence": evidence,
            "text": text,
            "heading_path": path,
            "historical_version": historical,
            "content_url": url,
            "warning": warning,
            "linked_literature": linked_lit,
        }

    def search(self, project_id, request):
        try:
            terms = query_terms(request.query)
        except ValueError as exc:
            raise ServiceError(422, "knowledge_query_invalid", str(exc)) from exc
        short = any(HAN.search(term) and len(term) < 3 for term in terms)
        with (
            self.conversations.gate,
            self.repository.repo.connection() as db,
            self.repository.repo.transaction(db),
        ):
            self.repository.projects._project(db, project_id)
            if not indexes_available(db):
                raise ServiceError(
                    503,
                    "knowledge_index_unavailable",
                    "当前SQLite缺少可用FTS5/trigram索引；旧项目和聊天不受影响。",
                )
            where = [
                "u.project_id=?",
                "json_extract(d.record,'$.current_version_id')=u.version_id",
                "json_extract(d.record,'$.state') IN ('ready','partial')",
                "json_extract(v.record,'$.indexed')=1",
            ]
            # Documents use their authoritative current version from JSON, never old versions.
            params = [project_id]
            if request.document_ids:
                where.append(
                    "u.document_id IN (" + ",".join("?" for _ in request.document_ids) + ")"
                )
                params.extend(request.document_ids)
                for doc_id in request.document_ids:
                    self.repository._document(db, project_id, doc_id)
            for term in terms:
                if HAN.search(term) and len(term) < 3:
                    continue
                table = "knowledge_trigrams" if HAN.search(term) else "knowledge_words"
                where.append(
                    f"u.id IN (SELECT unit_id FROM {table} WHERE {table} MATCH ? AND project_id=?)"
                )
                params.extend(['"' + term.replace('"', '""') + '"', project_id])
            base = (
                " FROM knowledge_units u JOIN knowledge_documents d ON d.id=u.document_id JOIN "
                "knowledge_versions v ON v.id=u.version_id WHERE " + " AND ".join(where)
            )
            deadline = time.monotonic() + 3
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            try:
                scan_bytes = db.execute(
                    "SELECT coalesce(sum(length(cast(u.normalized AS BLOB))),0)" + base, params
                ).fetchone()[0]
                if scan_bytes > MAX_TEXT_BYTES:
                    raise ServiceError(
                        422,
                        "knowledge_query_too_broad",
                        "候选文本超过20 MiB，请增加关键词或限定文档。",
                    )
                rows = db.execute(
                    "SELECT u.record,u.normalized" + base + " ORDER BY u.id LIMIT ?",
                    (*params, 50001 if short else 2001),
                ).fetchall()
            except sqlite3.Error as exc:
                raise ServiceError(
                    422, "knowledge_query_too_broad", "检索达到资源边界，请缩小关键词或文档范围。"
                ) from exc
            finally:
                db.set_progress_handler(None, 0)
            if len(rows) > (50000 if short else 2000):
                raise ServiceError(
                    422, "knowledge_query_too_broad", "候选段过多，请增加关键词或限定文档。"
                )
            found = []
            for row in rows:
                if time.monotonic() > deadline:
                    raise ServiceError(
                        422, "knowledge_query_too_broad", "检索达到时间边界，请缩小范围。"
                    )
                unit = TextUnit.model_validate_json(row[0])
                if (
                    unit.text is not None
                    and row[1] == normalize(unit.text)
                    and unit.sha256 == checksum(unit.text)
                    and matches(row[1], terms)
                ):
                    score = (100 if normalize(request.query) in row[1] else 0) + sum(
                        min(row[1].count(term), 10) for term in terms
                    )
                    found.append((score, unit))
            found.sort(
                key=lambda item: (
                    -item[0],
                    item[1].document_id,
                    item[1].version_id,
                    item[1].source_position,
                    item[1].char_start,
                    item[1].id,
                )
            )
            selected = found[: request.limit]
            count = db.execute(
                "SELECT count(*) FROM knowledge_evidence WHERE project_id=?", (project_id,)
            ).fetchone()[0]
            if count + len(selected) > 1000:
                raise ServiceError(
                    409,
                    "knowledge_evidence_limit",
                    "项目最多保存1000条证据引用，请新建项目继续整理。",
                )
            hits, cache = [], {}
            for _, unit in selected:
                document = self.repository._document(db, project_id, unit.document_id)
                version, _ = self.repository._version(
                    db, project_id, unit.document_id, unit.version_id
                )
                record = EvidenceRecord(
                    id=str(uuid4()),
                    project_id=project_id,
                    document_id=document.id,
                    version_id=version.id,
                    unit_id=unit.id,
                    document_sha256=version.sha256,
                    text_sha256=unit.sha256,
                    query=request.query,
                    created_at=utc_now(),
                    validity="available",
                    filename=version.filename,
                    title=document.metadata.title,
                    page=unit.page,
                    line_start=unit.line_start,
                    line_end=unit.line_end,
                    char_start=unit.char_start,
                    char_end=unit.char_end,
                )
                view = self.view(db, record, cache)
                if view["evidence"].validity != "available":
                    raise ServiceError(
                        422, "knowledge_evidence_invalid", "命中原文已失效；没有以其他文本代替。"
                    )
                db.execute(
                    "INSERT INTO knowledge_evidence VALUES (?,?,?,?)",
                    (record.id, project_id, document.id, record.model_dump_json()),
                )
                hits.append(view)
            if hits:
                self.repository.projects._touch(db, project_id)
                self.repository.projects._budget(db)
            unavailable = db.execute(
                "SELECT count(*) FROM knowledge_documents WHERE project_id=? AND "
                "json_extract(record,'$.state') NOT IN ('ready')",
                (project_id,),
            ).fetchone()[0]
            return {
                "status": "evidence_found" if hits else "insufficient_evidence",
                "answer": "找到以下相关原文。这里只提供摘录和位置，不据关键词命中推断科学结论。"
                if hits
                else "未找到满足这些关键词的可用原文证据。请"
                "修改关键词或补充文档；不凭模型记忆补答。",
                "project_id": project_id,
                "query": request.query,
                "terms": terms,
                "mode": "fts5_and_bounded_short_cjk_scan" if short else "fts5_lexical",
                "index_version": INDEX_VERSION,
                "ranking": (
                    "all_terms_required; exact_normalized_query:+100; "
                    "term_occurrences_capped_at_10; ties:document/version/position"
                ),
                "returned_count": len(hits),
                "matched_units": len(found),
                "truncated": len(found) > len(hits),
                "searched_at": utc_now(),
                "hits": hits,
                "warnings": [
                    "仅检索当前版本的实际提取文本；不支持同义词、跨语言语义或图片。",
                    f"{unavailable}份文档存在解析/索引缺口或尚未就绪；旧版本不参与新检索。",
                ],
            }

    def chat_context(
        self,
        conversation_id,
        query,
        *,
        max_bytes=20480,
        max_hits=6,
        knowledge_scope: str = "auto",
        document_ids: tuple[str, ...] = (),
        version_ids: tuple[str, ...] = (),
        embedder=None,
        settings=None,
    ):
        """Read-only bounded project instructions and scoped verifiable excerpts (P13/P14/P15)."""
        from astroagent.postgres_knowledge import retrieve_candidates
        from astroagent.projects import normalize_project_record

        repo = self.repository.repo
        with repo.connection() as db:
            db.execute("BEGIN")
            row = db.execute(
                "SELECT m.project_id, p.record FROM project_conversations m "
                "JOIN projects p ON p.id=m.project_id WHERE m.conversation_id=?",
                (conversation_id,),
            ).fetchone()
            if not row:
                return None
            project_id = row[0]
            raw_project = normalize_project_record(json.loads(row[1]))
            project_name = (raw_project.get("name") or "").strip()
            # P13: Use long-term instructions ONLY (never research description).
            project_instructions = (raw_project.get("instructions") or "").strip()[:2000]
            memory_scope = raw_project.get("memory_scope") or "project_and_global"

            doc_rows = db.execute(
                "SELECT record FROM knowledge_documents WHERE project_id=?",
                (project_id,),
            ).fetchall()
            ready_docs = {}
            all_docs = {}
            for doc_row in doc_rows:
                doc = KnowledgeDocument.model_validate_json(doc_row[0])
                all_docs[doc.id] = doc
                if doc.state in ("ready", "partial") and doc.current_version_id:
                    ready_docs[doc.id] = doc
            ordered_docs = sorted(
                ready_docs.values(),
                key=lambda item: (item.updated_at, item.id),
                reverse=True,
            )

            scoped_doc_ids = tuple(d for d in document_ids if d in ready_docs)
            stale_doc_ids = [d for d in document_ids if d not in ready_docs]
            scoped_version_ids = tuple(v for v in version_ids if v)
            if knowledge_scope == "selected":
                target_docs = [ready_docs[d] for d in scoped_doc_ids]
            else:
                target_docs = ordered_docs

            doc_summaries = [
                {
                    "document_id": doc.id,
                    "version_id": doc.current_version_id,
                    "title": doc.metadata.title,
                    "filename": doc.filename,
                    "state": doc.state,
                }
                for doc in target_docs[:20]
            ]

            base_payload = {
                "project_id": project_id,
                "project_name": project_name,
                "project_instructions": project_instructions,
                "memory_scope": memory_scope,
                "knowledge_scope": knowledge_scope,
                "selected_document_ids": list(scoped_doc_ids),
                "stale_document_ids": stale_doc_ids,
                "document_count": len(target_docs),
                "documents": doc_summaries,
                "retrieval_mode": "none" if knowledge_scope == "none" else "lexical",
                "evidence_status": "not_requested"
                if knowledge_scope == "none"
                else "insufficient_evidence",
                "candidates_count": 0,
                "scanned_units": 0,
                "scanned_bytes": 0,
                "elapsed_ms": 0.0,
                "timed_out": False,
                "excerpts": [],
                "citations": [],
                "truncated": False,
            }

            if knowledge_scope == "none":
                return (
                    base_payload
                    if (project_instructions or memory_scope == "project_only")
                    else None
                )

            if knowledge_scope == "selected" and not scoped_doc_ids and not scoped_version_ids:
                base_payload["evidence_status"] = "insufficient_evidence"
                base_payload["retrieval_mode"] = "selected_empty"
                return base_payload

            if not target_docs:
                return (
                    base_payload
                    if (project_instructions or knowledge_scope == "selected")
                    else None
                )

            effective_doc_ids = scoped_doc_ids if knowledge_scope == "selected" else ()
            effective_ver_ids = scoped_version_ids if knowledge_scope == "selected" else ()
            retrieval = retrieve_candidates(
                db,
                project_id,
                query or "",
                document_ids=effective_doc_ids,
                version_ids=effective_ver_ids,
                timeout_seconds=1.5,
                max_hits=max_hits,
                embedder=embedder,
                settings=settings,
            )

        base_payload["retrieval_mode"] = retrieval["mode"]
        base_payload["candidates_count"] = retrieval["candidate_count"]
        base_payload["scanned_units"] = retrieval["scanned_units"]
        base_payload["scanned_bytes"] = retrieval["scanned_bytes"]
        base_payload["elapsed_ms"] = retrieval["elapsed_ms"]
        base_payload["timed_out"] = retrieval["timed_out"]

        chosen = [unit for _, unit in retrieval["hits"] if unit.document_id in ready_docs]
        if chosen:
            base_payload["evidence_status"] = "evidence_found"
        else:
            # P15: Never let overview material masquerade as verified evidence!
            base_payload["evidence_status"] = "insufficient_evidence"

        for unit in chosen:
            doc = ready_docs[unit.document_id]
            locator = (
                f"p.{unit.page}"
                if unit.page is not None
                else (
                    f"L{unit.line_start}-{unit.line_end}"
                    if unit.line_start is not None
                    else f"#{unit.ordinal}"
                )
            )
            entry = {
                "document_id": doc.id,
                "version_id": unit.version_id,
                "unit_id": unit.id,
                "text_sha256": unit.sha256,
                "title": doc.metadata.title,
                "filename": doc.filename,
                "page": unit.page,
                "line_start": unit.line_start,
                "line_end": unit.line_end,
                "locator": locator,
                "heading_path": unit.heading_path[:4],
                "text": unit.text,
            }
            citation = {
                "project_id": project_id,
                "document_id": doc.id,
                "version_id": unit.version_id,
                "unit_id": unit.id,
                "title": doc.metadata.title or doc.filename,
                "filename": doc.filename,
                "page": unit.page,
                "line_start": unit.line_start,
                "line_end": unit.line_end,
                "locator": locator,
                "text_sha256": unit.sha256,
                "excerpt": (unit.text or "")[:240],
                "stale": doc.current_version_id != unit.version_id,
            }
            base_payload["excerpts"].append(entry)
            base_payload["citations"].append(citation)
            encoded = json.dumps(
                base_payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
            if len(encoded) > max_bytes:
                base_payload["excerpts"].pop()
                base_payload["citations"].pop()
                if not base_payload["excerpts"]:
                    entry["text"] = (unit.text or "")[:1200]
                    base_payload["excerpts"].append(entry)
                    base_payload["citations"].append(citation)
                base_payload["truncated"] = True
                break

        if retrieval["candidate_count"] > len(base_payload["excerpts"]):
            base_payload["truncated"] = True
        return base_payload


_LATIN_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "this",
        "that",
        "what",
        "how",
        "are",
        "was",
        "were",
        "about",
        "please",
        "can",
        "you",
        "your",
        "project",
        "source",
        "sources",
        "document",
        "documents",
        "paper",
        "papers",
        "file",
        "files",
    }
)
_CJK_STOPWORDS = frozenset(
    {
        "请问",
        "一下",
        "根据",
        "项目",
        "来源",
        "文档",
        "资料",
        "论文",
        "知识",
        "可以",
        "什么",
        "怎么",
        "如何",
        "总结",
        "介绍",
        "分析",
        "帮我",
        "告诉",
        "解释",
        "这个",
        "这些",
        "里面",
        "内容",
        "问题",
        "回答",
        "参考",
        "相关",
        "主要",
        "具体",
        "说明",
        "给我",
        "有没有",
        "是否",
    }
)


def _chat_query_tokens(normalized_query):
    latin = [
        token
        for token in dict.fromkeys(re.findall(r"[a-z0-9][a-z0-9_.-]{1,}", normalized_query))
        if token not in _LATIN_STOPWORDS
    ][:24]
    cjk = []
    seen = set()
    for run in re.findall(r"[\u3400-\u9fff\uf900-\ufaff]+", normalized_query):
        if 2 <= len(run) <= 8 and run not in _CJK_STOPWORDS and run not in seen:
            seen.add(run)
            cjk.append(run)
        if len(run) >= 2:
            for idx in range(len(run) - 1):
                gram = run[idx : idx + 2]
                if gram not in _CJK_STOPWORDS and gram not in seen:
                    seen.add(gram)
                    cjk.append(gram)
                    if len(cjk) >= 32:
                        break
        if len(cjk) >= 32:
            break
    return latin, cjk


def _score_chat_unit(haystack, normalized_query, latin_terms, cjk_terms):
    score = 0
    if len(normalized_query) >= 4 and normalized_query in haystack:
        score += 100
    words = set(re.findall(r"[a-z0-9][a-z0-9_.-]{1,}", haystack)) if latin_terms else set()
    for term in latin_terms:
        if term in words:
            score += 14 + min(haystack.count(term), 5)
        elif term in haystack:
            score += 8
    for term in cjk_terms:
        count = haystack.count(term)
        if count:
            score += (10 if len(term) >= 3 else 4) + min(count, 5)
    return score
