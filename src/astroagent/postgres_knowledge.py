"""PostgreSQL lexical candidates, with explicit short-CJK substring semantics."""

import time
from uuid import uuid4

from astroagent.conversations import utc_now
from astroagent.errors import ServiceError
from astroagent.knowledge_schemas import EvidenceRecord, TextUnit
from astroagent.knowledge_service import KnowledgeService
from astroagent.knowledge_text import HAN, MAX_TEXT_BYTES, checksum, matches, normalize, query_terms

INDEX_VERSION = "nfkc-pg-simple-cjk-substring-v1"


def candidates(db, project_id, query, document_ids=(), version_ids=(), limit=20):
    try:
        terms = query_terms(query)
    except ValueError as exc:
        raise ServiceError(422, "knowledge_query_invalid", str(exc)) from exc
    where = [
        "u.project_id=?",
        "(d.record::jsonb->>'state') IN ('ready','partial')",
        "(v.record::jsonb->>'indexed')='true'",
    ]
    values = [project_id]
    if version_ids:
        where.append("u.version_id IN (" + ",".join("?" for _ in version_ids) + ")")
        values.extend(version_ids)
    else:
        where.append("(d.record::jsonb->>'current_version_id')=u.version_id")
    if document_ids:
        where.append("u.document_id IN (" + ",".join("?" for _ in document_ids) + ")")
        values.extend(document_ids)
    for term in terms:
        if HAN.search(term):
            where.append("strpos(u.normalized,?)>0")
        else:
            where.append("to_tsvector('simple',u.normalized) @@ plainto_tsquery('simple',?)")
        values.append(term)
    base = (
        " FROM knowledge_units u JOIN knowledge_documents d ON d.id=u.document_id "
        "JOIN knowledge_versions v ON v.id=u.version_id WHERE " + " AND ".join(where)
    )
    size = db.execute(
        "SELECT coalesce(sum(octet_length(u.normalized)),0)" + base, values
    ).fetchone()[0]
    if size > MAX_TEXT_BYTES:
        raise ServiceError(
            422, "knowledge_query_too_broad", "候选文本超过20 MiB，请限定文档或增加关键词。"
        )
    rows = db.execute(
        "SELECT u.record,u.normalized" + base + " ORDER BY u.id LIMIT 50001", values
    ).fetchall()
    if len(rows) > 50000:
        raise ServiceError(422, "knowledge_query_too_broad", "候选段过多，请缩小范围。")
    deadline, found = time.monotonic() + 3, []
    for row in rows:
        if time.monotonic() > deadline:
            raise ServiceError(
                422, "knowledge_query_too_broad", "词法检索达到时间上限，请缩小范围。"
            )
        unit = TextUnit.model_validate_json(row[0])
        if (
            unit.text is not None
            and row[1] == normalize(unit.text)
            and checksum(unit.text) == unit.sha256
            and matches(row[1], terms)
        ):
            score = (100 if normalize(query) in row[1] else 0) + sum(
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
    return found[:limit], len(found), terms


def retrieve_candidates(
    db,
    project_id: str,
    query: str,
    *,
    document_ids: tuple[str, ...] = (),
    version_ids: tuple[str, ...] = (),
    timeout_seconds: float = 1.5,
    max_hits: int = 6,
    embedder=None,
    settings=None,
) -> dict:
    """Shared bounded candidate retrieval (lexical + optional valid pgvector RRF) for P14/P15."""
    from astroagent.knowledge_service import _chat_query_tokens, _score_chat_unit

    started = time.monotonic()
    deadline = started + max(0.2, float(timeout_seconds))
    normalized_query = normalize(query or "").strip()
    latin_terms, cjk_terms = _chat_query_tokens(normalized_query)
    is_pg = getattr(db, "dialect", None) == "postgresql"
    timed_out = False
    scanned_units = 0
    scanned_bytes = 0
    lexical_hits: list[tuple[float, TextUnit]] = []
    semantic_hits: list[tuple[float, TextUnit]] = []
    semantic_state = "not_indexed"

    # Build strict project -> document -> version scope FIRST in SQL.
    where = [
        "u.project_id=?",
        "(d.record::jsonb->>'state') IN ('ready','partial')" if is_pg else "1=1",
        "(v.record::jsonb->>'indexed')='true'" if is_pg else "1=1",
    ]
    params: list[object] = [project_id]
    if version_ids:
        where.append("u.version_id IN (" + ",".join("?" for _ in version_ids) + ")")
        params.extend(version_ids)
    elif is_pg:
        where.append("(d.record::jsonb->>'current_version_id')=u.version_id")
    if document_ids:
        where.append("u.document_id IN (" + ",".join("?" for _ in document_ids) + ")")
        params.extend(document_ids)

    # Construct SQL-side lexical predicate so passages late in long papers are recalled.
    term_preds = []
    term_params: list[object] = []
    for term in latin_terms[:10]:
        if is_pg:
            term_preds.append("to_tsvector('simple', u.normalized) @@ plainto_tsquery('simple', ?)")
        else:
            term_preds.append("instr(u.normalized, ?) > 0")
        term_params.append(term)
    for term in cjk_terms[:12]:
        if is_pg:
            term_preds.append("strpos(u.normalized, ?) > 0")
        else:
            term_preds.append("instr(u.normalized, ?) > 0")
        term_params.append(term)

    if term_preds:
        scoped_where = [*where, "(" + " OR ".join(term_preds) + ")"]
        scoped_params = [*params, *term_params]
        if is_pg:
            remaining_ms = max(200, int((deadline - time.monotonic()) * 1000))
            try:
                db.execute(f"SET LOCAL statement_timeout = '{remaining_ms}ms'")
            except Exception:
                pass
        sql_text = (
            "SELECT u.record, u.normalized FROM knowledge_units u "
            "JOIN knowledge_documents d ON d.id=u.document_id "
            "JOIN knowledge_versions v ON v.id=u.version_id "
            "WHERE " + " AND ".join(scoped_where) + " ORDER BY u.id LIMIT 600"
        )
        try:
            rows = db.execute(sql_text, scoped_params).fetchall()
        except Exception:
            timed_out = True
            rows = []
        for row in rows:
            if time.monotonic() > deadline:
                timed_out = True
                break
            scanned_units += 1
            haystack = row[1] or ""
            scanned_bytes += len(haystack.encode("utf-8"))
            unit = TextUnit.model_validate_json(row[0])
            if unit.text is None or checksum(unit.text) != unit.sha256:
                continue
            score = _score_chat_unit(
                haystack or normalize(unit.text), normalized_query, latin_terms, cjk_terms
            )
            if score > 0:
                lexical_hits.append((float(score), unit))
        lexical_hits.sort(
            key=lambda item: (
                -item[0],
                item[1].document_id,
                item[1].source_position,
                item[1].ordinal,
                item[1].id,
            )
        )

    # Optional pgvector hybrid fusion ONLY when an active, ready, non-stale index exists.
    if (
        is_pg
        and not timed_out
        and time.monotonic() < deadline
        and settings is not None
        and getattr(settings, "rag_semantic_enabled", False)
        and embedder is not None
        and normalized_query
    ):
        try:
            if db.execute("SELECT to_regclass('rag_active')").fetchone()[0]:
                active_row = db.execute(
                    "SELECT i.record FROM rag_active a JOIN rag_indexes i ON i.id=a.index_id "
                    "WHERE a.project_id=? AND i.state='ready'",
                    (project_id,),
                ).fetchone()
                if active_row:
                    import json as _json

                    active = _json.loads(active_row[0])
                    if active.get("model_sha256") == getattr(
                        settings, "rag_model_sha256", None
                    ) and active.get("dimension") == getattr(settings, "rag_dimension", None):
                        vector = embedder(query)
                        vec_lit = "[" + ",".join(f"{float(x):.8f}" for x in vector) + "]"
                        vclauses = [
                            "e.project_id=?",
                            "e.index_id=?",
                            "e.text_sha256=(u.record::jsonb->>'sha256')",
                            "vector_dims(e.embedding)=?",
                        ]
                        vparams: list[object] = [project_id, active["id"], settings.rag_dimension]
                        if document_ids:
                            vclauses.append(
                                "e.document_id IN (" + ",".join("?" for _ in document_ids) + ")"
                            )
                            vparams.extend(document_ids)
                        if version_ids:
                            vclauses.append(
                                "e.version_id IN (" + ",".join("?" for _ in version_ids) + ")"
                            )
                            vparams.extend(version_ids)
                        vrows = db.execute(
                            "SELECT u.record, (e.embedding <=> ?::vector) AS distance "
                            "FROM rag_vectors e JOIN knowledge_units u ON u.id=e.unit_id "
                            "JOIN rag_indexes i ON i.id=e.index_id WHERE i.state='ready' AND "
                            + " AND ".join(vclauses)
                            + " ORDER BY distance, u.id LIMIT 20",
                            (vec_lit, *vparams),
                        ).fetchall()
                        max_dist = getattr(settings, "rag_max_cosine_distance", 0.65)
                        for vrow in vrows:
                            if float(vrow[1]) <= max_dist:
                                semantic_hits.append(
                                    (1.0 - float(vrow[1]), TextUnit.model_validate_json(vrow[0]))
                                )
                        semantic_state = "ready"
                    else:
                        semantic_state = "stale"
        except Exception:
            semantic_state = "vector_unavailable"

    mode = "hybrid" if semantic_hits else "lexical"
    if semantic_hits:
        merged: dict[str, dict] = {}
        for _channel, items in (("lexical", lexical_hits[:24]), ("semantic", semantic_hits[:20])):
            for rank, (_, unit) in enumerate(items, 1):
                slot = merged.setdefault(unit.id, {"unit": unit, "score": 0.0})
                slot["score"] += 1.0 / (60.0 + rank)
        ranked_units = [
            (item["score"], item["unit"])
            for item in sorted(merged.values(), key=lambda x: (-x["score"], x["unit"].id))
        ]
    else:
        ranked_units = lexical_hits

    # Diversify across documents first, then fill up to max_hits.
    chosen: list[tuple[float, TextUnit]] = []
    chosen_ids: set[str] = set()
    seen_docs: set[str] = set()
    for score, unit in ranked_units:
        if len(chosen) >= max_hits:
            break
        if unit.document_id not in seen_docs:
            seen_docs.add(unit.document_id)
            chosen.append((score, unit))
            chosen_ids.add(unit.id)
    for score, unit in ranked_units:
        if len(chosen) >= max_hits:
            break
        if unit.id not in chosen_ids:
            chosen.append((score, unit))
            chosen_ids.add(unit.id)

    elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
    return {
        "mode": mode,
        "hits": chosen,
        "lexical_hits": lexical_hits,
        "semantic_hits": semantic_hits,
        "candidate_count": len(ranked_units),
        "scanned_units": scanned_units,
        "scanned_bytes": scanned_bytes,
        "elapsed_ms": elapsed_ms,
        "timed_out": timed_out,
        "semantic_state": semantic_state,
    }


def evidence_view(service, db, project_id, unit, query, cache, *, reuse=False):
    if reuse:
        rows = db.execute(
            "SELECT record FROM knowledge_evidence WHERE project_id=? AND document_id=?",
            (project_id, unit.document_id),
        )
        for row in rows:
            old = EvidenceRecord.model_validate_json(row[0])
            if old.unit_id == unit.id and old.text_sha256 == unit.sha256:
                view = service.view(db, old, cache)
                if view["evidence"].validity == "available":
                    return view
    count = db.execute(
        "SELECT count(*) FROM knowledge_evidence WHERE project_id=?", (project_id,)
    ).fetchone()[0]
    if count >= 1000:
        raise ServiceError(409, "knowledge_evidence_limit", "项目最多保存1000条证据引用。")
    document = service.repository._document(db, project_id, unit.document_id)
    version, _ = service.repository._version(db, project_id, unit.document_id, unit.version_id)
    record = EvidenceRecord(
        id=str(uuid4()),
        project_id=project_id,
        document_id=document.id,
        version_id=version.id,
        unit_id=unit.id,
        document_sha256=version.sha256,
        text_sha256=unit.sha256,
        query=query,
        created_at=utc_now(),
        validity="available",
        filename=version.filename,
        title=document.metadata.title,
        page=unit.page,
        line_start=unit.line_start,
        line_end=unit.line_end,
        char_start=unit.char_start,
        char_end=unit.char_end,
        index_version=INDEX_VERSION,
    )
    view = service.view(db, record, cache)
    if view["evidence"].validity != "available":
        raise ServiceError(
            422, "knowledge_evidence_invalid", "固定原文或位置不符，未使用替代内容。"
        )
    db.execute(
        "INSERT INTO knowledge_evidence VALUES (?,?,?,?)",
        (record.id, project_id, document.id, record.model_dump_json()),
    )
    return view


class PostgresKnowledgeService(KnowledgeService):
    def search(self, project_id, request):
        repo = self.repository.repo
        with self.conversations.gate, repo.connection() as db, repo.transaction(db):
            self.repository.projects._project(db, project_id)
            for identifier in request.document_ids:
                self.repository._document(db, project_id, identifier)
            found, total, terms = candidates(
                db, project_id, request.query, request.document_ids, limit=request.limit
            )
            cache = {}
            hits = [
                evidence_view(self, db, project_id, unit, request.query, cache) for _, unit in found
            ]
            if hits:
                self.repository.projects._touch(db, project_id)
                self.repository.projects._budget(db)
            return {
                "status": "evidence_found" if hits else "insufficient_evidence",
                "answer": "找到以下相关原文。摘录与词法命中不证明科学结论。"
                if hits
                else "未找到满足全部关键词的可用原文；不凭模型记忆补答。",
                "project_id": project_id,
                "query": request.query,
                "terms": terms,
                "mode": "postgresql_simple_and_cjk_substring",
                "index_version": INDEX_VERSION,
                ("ranking"): (
                    "all_terms_required; exact_query:+100; oc"
                    "currences_capped_at_10; stable_location_"
                    "ties"
                ),
                "returned_count": len(hits),
                "matched_units": total,
                "truncated": total > len(hits),
                "searched_at": utc_now(),
                "hits": hits,
                "warnings": [
                    "仅检索当前版本；CJK按有界子串匹配，其他词用PostgreSQL simple后再核对词边界。",
                    "这不是旧SQLite FTS5算法的等价性或质量验证。",
                ],
            }
