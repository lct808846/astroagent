"""同步会话协调：同会话一轮、全局两轮、终态持久化。"""

import inspect
import json
import logging
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from astroagent.context import PreparedContext, select_omitted_completed_turns
from astroagent.conversations import utc_now
from astroagent.errors import ServiceError
from astroagent.execution import MODEL_TASK_SLOTS
from astroagent.external_mcp_client import arguments_digest
from astroagent.literature_auth import analyze_save_permit
from astroagent.mcp_client import McpAdsAdapter
from astroagent.model_providers import configured_pricing_snapshot
from astroagent.skill_schemas import SkillPreferences
from astroagent.skill_store import merge_confirmations_into_turn
from astroagent.skills import builtin_skills, resolve_workbench_tool_selection
from astroagent.tool_catalog import build_turn_tool_catalog
from astroagent.tool_schemas import (
    ExternalMcpConfirmationRecord,
    ExternalMcpConfirmRequest,
    ExternalMcpProposal,
    ExternalMcpResult,
)
from astroagent.trace_runtime import TraceRecorder, classify_error_code, enrich_trace_cost
from astroagent.trace_schemas import RunSpan
from astroagent.usage import require_storage

LOGGER = logging.getLogger(__name__)


def _requests_derived_table(message: str) -> bool:
    if re.search(r"不要|不必|无需|别|不保存|只.{0,5}(?:预览|看看)|[?？]", message):
        return False
    return bool(
        re.search(
            r"(?:保存|另存)(?:结果)?(?:为|成|到)?\s*(?:一张)?(?:派生表|新表|新数据表)", message
        )
    )


def _requests_simulation(message: str) -> bool:
    # Separate restrictions on browsing/plots must not veto local computation.
    restriction = re.compile(
        r"(?:(?:不要|不必|无需|不需要|不用|别)\s*"
        r"(?:联网(?:搜索|查询|检索)?|上网|绘图|画图|生成图表)|"
        r"(?:do not|don't|no need to)\s+"
        r"(?:browse(?: the web)?|search the web|plot|draw a plot))",
        re.I,
    )
    text = "\n".join(
        clause.strip()
        for clause in re.split(r"[。；;、，,！!】\]\n]", message)
        if not restriction.fullmatch(clause.strip())
    )
    if re.search(
        r"不要|不必|无需|不需要|不运行|不执行|先别|禁止(?:运行|提交|执行|模拟)|"
        r"只.{0,5}(?:方案|参数)|先.{0,16}(?:供我|等我|由我)确认|怎么|如何|能否|能不能|[?？]|"
        r"\b(?:do not|don't|how|would|could|proposal only)\b",
        text,
        re.I,
    ):
        return False
    return bool(
        re.search(
            r"(?:运行|执行|开始|启动|提交|跑).{0,24}(?:模拟|仿真|n\s*体|n-body)|"
            r"(?:模拟|仿真|n\s*体|n-body).{0,12}(?:运行|执行|跑一下)|"
            r"^(?:请|帮我)?模拟一下|\b(?:run|start)\b.{0,40}\b(?:simulation|n-body)\b",
            text,
            re.I,
        )
    )


class ConversationService:
    def __init__(self, repository):
        self.repository = repository
        self.gate = threading.RLock()
        self.slots = MODEL_TASK_SLOTS
        self.artifacts = None
        self.local_titles = None
        self.literature = None
        self.traces = None
        self.skills = None
        self.memory = None
        self.external_mcp = None
        self.tables = None
        self.catalog_agent = None
        self.paper_agent = None
        self.submit_simulation = None

    def delete(self, identifier):
        with self.gate:
            self.repository.delete(identifier)
            if self.artifacts is not None:
                self.artifacts.remove_conversation(identifier)
            if self.traces is not None:
                try:
                    self.traces.delete_conversation(identifier)
                except Exception:
                    pass
            if self.skills is not None:
                try:
                    self.skills.delete_conversation(identifier)
                except Exception:
                    pass
            if self.memory is not None:
                try:
                    self.memory.store.on_conversation_deleted(identifier)
                except Exception:
                    pass

    @staticmethod
    def _merge_receipts(turn, persisted):
        seen: set[str] = set()
        merged = []
        sources = list(turn.literature_receipts or [])
        if turn.response is not None and turn.response.literature_receipts:
            sources.extend(turn.response.literature_receipts)
        sources.extend(persisted or [])
        for receipt in sources:
            if receipt.receipt_id not in seen:
                seen.add(receipt.receipt_id)
                merged.append(receipt)
        turn.literature_receipts = merged
        if turn.response is not None:
            turn.response.literature_receipts = list(merged)

    def _apply_turn_enrichment(
        self,
        turn,
        persisted_receipts,
        trace,
        *,
        pricing_snapshot=None,
        external_records=None,
    ):
        if persisted_receipts or turn.literature_receipts:
            self._merge_receipts(turn, persisted_receipts)
        if external_records:
            merge_confirmations_into_turn(turn, external_records)
        if turn.skill_resolution is None and turn.response is not None:
            turn.skill_resolution = turn.response.skill_resolution
        if turn.response is not None:
            if turn.memory_receipts and not turn.response.memory_receipts:
                turn.response.memory_receipts = list(turn.memory_receipts)
            elif turn.response.memory_receipts and not turn.memory_receipts:
                turn.memory_receipts = list(turn.response.memory_receipts)
        if trace is not None:
            if pricing_snapshot is not None:
                pricing, aliases = pricing_snapshot
                trace = enrich_trace_cost(trace, configured_pricing=pricing, model_aliases=aliases)
            turn.run_trace = trace
            turn.trace_status = "available"
        elif turn.trace_status == "available":
            turn.run_trace = None
            turn.trace_status = "unavailable"
        return turn

    def enrich_turn(self, conversation_id: str, turn):
        persisted = []
        trace = None
        external_records = []
        with self.repository.connection() as db:
            if self.literature is not None:
                try:
                    persisted = self.literature.store.receipts_for_turn_with_db(
                        db, conversation_id, turn.turn_id
                    )
                except Exception:
                    persisted = []
            if self.traces is not None:
                try:
                    trace = self.traces.get_with_db(db, conversation_id, turn.turn_id)
                except Exception:
                    trace = None
            if self.skills is not None:
                try:
                    external_records = self.skills.records_for_turn_with_db(
                        db, conversation_id, turn.turn_id
                    )
                except Exception:
                    external_records = []
        pricing_snapshot = configured_pricing_snapshot() if trace is not None else None
        return self._apply_turn_enrichment(
            turn,
            persisted,
            trace,
            pricing_snapshot=pricing_snapshot,
            external_records=external_records,
        )

    def turn_enriched(self, conversation_id: str, turn_id: str):
        from astroagent.conversation_schemas import Turn

        with self.repository.connection() as db:
            row = db.execute(
                "SELECT record FROM turns WHERE conversation_id=? AND id=?",
                (conversation_id, turn_id),
            ).fetchone()
            if row is None:
                raise ServiceError(404, "turn_not_found", "轮次不存在。")
            turn = Turn.model_validate_json(row[0])
            persisted = []
            trace = None
            external_records = []
            if self.literature is not None:
                try:
                    persisted = self.literature.store.receipts_for_turn_with_db(
                        db, conversation_id, turn.turn_id
                    )
                except Exception:
                    persisted = []
            if self.traces is not None:
                try:
                    trace = self.traces.get_with_db(db, conversation_id, turn.turn_id)
                except Exception:
                    trace = None
            if self.skills is not None:
                try:
                    external_records = self.skills.records_for_turn_with_db(
                        db, conversation_id, turn.turn_id
                    )
                except Exception:
                    external_records = []
        pricing_snapshot = configured_pricing_snapshot() if trace is not None else None
        return self._apply_turn_enrichment(
            turn,
            persisted,
            trace,
            pricing_snapshot=pricing_snapshot,
            external_records=external_records,
        )

    def bundle(
        self,
        identifier: str,
        *,
        limit: int | None = None,
        before_ordinal: int | None = None,
        around_turn_id: str | None = None,
        if_none_match: str | None = None,
    ) -> dict:
        import hashlib

        from astroagent.conversation_schemas import Turn

        with self.repository.connection() as db:
            value = self.repository._conversation(db, identifier)
            total_turns = int(
                db.execute(
                    "SELECT count(*) FROM turns WHERE conversation_id=?",
                    (identifier,),
                ).fetchone()[0]
            )
            latest_meta = db.execute(
                (
                    "SELECT max(ordinal), count(*) FROM turns WHERE conversation_id=?"
                    " AND state='running'"
                ),
                (identifier,),
            ).fetchone()
            receipts_map = {}
            traces_map = {}
            external_map = {}
            if total_turns > 0:
                if self.literature is not None:
                    try:
                        receipts_map = self.literature.store.receipts_for_conversation_with_db(
                            db, identifier
                        )
                    except Exception:
                        receipts_map = {}
                if self.traces is not None:
                    try:
                        traces_map = self.traces.get_for_conversation_with_db(db, identifier)
                    except Exception:
                        traces_map = {}
                if self.skills is not None:
                    try:
                        external_map = self.skills.records_for_conversation_with_db(db, identifier)
                    except Exception:
                        external_map = {}
            etag_seed = (
                f"{identifier}:{value['revision']}:{value['metadata_revision']}:"
                f"{value['updated_at']}:{total_turns}:{latest_meta[0]}:{latest_meta[1]}:"
                f"{sum(len(v) for v in receipts_map.values())}:{len(traces_map)}:"
                f"{sum(len(v) for v in external_map.values())}:"
                f"{limit}:{before_ordinal}:{around_turn_id}:public-query-error-v1"
            )
            etag = f'W/"{hashlib.sha256(etag_seed.encode("utf-8")).hexdigest()[:24]}"'
            if if_none_match and if_none_match.strip() == etag:
                return {"not_modified": True, "etag": etag}

            has_more_before = False
            oldest_ordinal: int | None = None
            if limit is not None:
                bounded_limit = max(1, min(int(limit), 200))
                if around_turn_id:
                    target_row = db.execute(
                        "SELECT ordinal FROM turns WHERE conversation_id=? AND id=?",
                        (identifier, around_turn_id),
                    ).fetchone()
                    if target_row is not None:
                        target_ord = int(target_row[0])
                        rows = db.execute(
                            "SELECT ordinal, record FROM turns "
                            "WHERE conversation_id=? AND ordinal >= ? ORDER BY ordinal ASC LIMIT ?",
                            (identifier, max(1, target_ord - bounded_limit // 2), bounded_limit),
                        ).fetchall()
                    else:
                        rows = list(
                            reversed(
                                db.execute(
                                    "SELECT ordinal, record FROM turns WHERE conversation_id=? "
                                    "ORDER BY ordinal DESC LIMIT ?",
                                    (identifier, bounded_limit),
                                ).fetchall()
                            )
                        )
                elif before_ordinal is not None:
                    rows = list(
                        reversed(
                            db.execute(
                                "SELECT ordinal, record FROM turns "
                                "WHERE conversation_id=? AND ordinal < ? "
                                "ORDER BY ordinal DESC LIMIT ?",
                                (identifier, int(before_ordinal), bounded_limit),
                            ).fetchall()
                        )
                    )
                else:
                    rows = list(
                        reversed(
                            db.execute(
                                "SELECT ordinal, record FROM turns WHERE conversation_id=? "
                                "ORDER BY ordinal DESC LIMIT ?",
                                (identifier, bounded_limit),
                            ).fetchall()
                        )
                    )
                if rows:
                    oldest_ordinal = int(rows[0][0])
                    has_more_before = (
                        db.execute(
                            "SELECT 1 FROM turns WHERE conversation_id=? AND ordinal < ? LIMIT 1",
                            (identifier, oldest_ordinal),
                        ).fetchone()
                        is not None
                    )
                turns = [Turn.model_validate_json(row[1]) for row in rows]
            else:
                rows = db.execute(
                    "SELECT ordinal, record FROM turns WHERE conversation_id=? ORDER BY ordinal",
                    (identifier,),
                ).fetchall()
                if rows:
                    oldest_ordinal = int(rows[0][0])
                turns = [Turn.model_validate_json(row[1]) for row in rows]

        pricing_snapshot = configured_pricing_snapshot() if traces_map else None
        enriched_turns = [
            self._apply_turn_enrichment(
                turn,
                receipts_map.get(turn.turn_id, []),
                traces_map.get(turn.turn_id),
                pricing_snapshot=pricing_snapshot,
                external_records=external_map.get(turn.turn_id, []),
            )
            for turn in turns
        ]
        value["turns"] = [
            {
                **t.model_dump(
                    include={
                        "turn_id",
                        "revision",
                        "message",
                        "model",
                        "execution_status",
                        "received_at",
                        "completed_at",
                    }
                ),
                "response_status": t.response.status if t.response else None,
            }
            for t in enriched_turns
        ]
        return {
            "conversation": value,
            "turns": enriched_turns,
            "has_more_before": has_more_before,
            "oldest_ordinal": oldest_ordinal,
            "total_turns": total_turns,
            "etag": etag,
        }

    def submit(self, identifier, request, agent_factory, on_event=None):
        t_submit = time.monotonic()
        # F17: Pre-load immutable cached history BEFORE acquiring self.gate to shorten lock hold.
        t_hist_start = time.monotonic()
        prefetched_history = None
        try:
            prefetched_history = self.repository.history(
                identifier, expected_revision=request.expected_revision
            )
        except Exception:
            prefetched_history = None
        hist_ms = round((time.monotonic() - t_hist_start) * 1000.0, 2)

        t_gate_req = time.monotonic()
        with self.gate:
            gate_wait_ms = round((time.monotonic() - t_gate_req) * 1000.0, 2)
            t_exist = time.monotonic()
            existing = self.repository.existing(identifier, request)
            exist_ms = round((time.monotonic() - t_exist) * 1000.0, 2)
            if existing is not None:
                existing = self.enrich_turn(identifier, existing)
                return existing, 202 if existing.execution_status == "running" else 200
            require_storage()
            if not self.slots.acquire(blocking=False):
                raise ServiceError(
                    503,
                    "conversation_service_busy",
                    "已有两个请求正在处理，请稍后重试。",
                    retryable=True,
                )
            try:
                t_res = time.monotonic()
                turn = self.repository.reserve(identifier, request)
                reserve_ms = round((time.monotonic() - t_res) * 1000.0, 2)
                if (
                    prefetched_history is not None
                    and len(prefetched_history) == request.expected_revision
                ):
                    history = prefetched_history
                else:
                    history = self.repository.history(identifier)
                    history = [item for item in history if item.turn_id != turn.turn_id]
            except Exception:
                self.slots.release()
                raise
        LOGGER.info(
            (
                "turn_accepted request_id=%s conv=%s rev=%s gate_wait_ms=%.2f "
                "existing_ms=%.2f history_ms=%.2f reserve_ms=%.2f total_ms=%.2f"
            ),
            request.client_request_id,
            identifier,
            turn.revision,
            gate_wait_ms,
            exist_ms,
            hist_ms,
            reserve_ms,
            round((time.monotonic() - t_submit) * 1000.0, 2),
        )
        title_completion = None
        if self.local_titles is not None:
            try:
                title_completion = self.local_titles.schedule_title(turn)
            except Exception:
                pass
        recorder = TraceRecorder(conversation_id=identifier, turn_id=turn.turn_id)
        failure = None
        try:
            project_sources = None
            knowledge = getattr(self, "knowledge", None)
            knowledge_scope = getattr(request, "knowledge_scope", "auto") or "auto"
            k_doc_ids = tuple(getattr(request, "knowledge_document_ids", None) or ())
            k_ver_ids = tuple(getattr(request, "knowledge_version_ids", None) or ())
            if knowledge is not None and hasattr(knowledge, "chat_context"):
                rag_span = recorder.start_span(kind="rag_context", name="项目知识库检索")
                try:
                    rag_embedder = None
                    rag_settings = None
                    rag_svc = getattr(self, "rag", None)
                    if rag_svc is not None and getattr(rag_svc, "embedder", None) is not None:
                        rag_settings = getattr(rag_svc, "settings", None)

                        def rag_embedder(q):
                            return rag_svc.embedder.encode([q])[0]

                    project_sources = knowledge.chat_context(
                        identifier,
                        request.message,
                        knowledge_scope=knowledge_scope,
                        document_ids=k_doc_ids,
                        version_ids=k_ver_ids,
                        embedder=rag_embedder,
                        settings=rag_settings,
                    )
                    # P15: Record real retrieval mode and ONLY actual delivered excerpts (never
                    # doc catalog!).
                    if isinstance(project_sources, dict) and knowledge_scope != "none":
                        excerpts = project_sources.get("excerpts") or []
                        excerpt_count = len(excerpts) if isinstance(excerpts, list) else 0
                        real_mode = str(project_sources.get("retrieval_mode") or "lexical")
                        recorder.record_span(
                            span_id=rag_span[0],
                            started_at=rag_span[1],
                            started_mono=rag_span[2],
                            kind="rag_context",
                            name="项目知识库检索",
                            status="partial" if project_sources.get("timed_out") else "ok",
                            transport="internal",
                            provider=real_mode,
                            result_count=excerpt_count,
                        )
                except Exception:
                    project_sources = None
                    recorder.record_span(
                        span_id=rag_span[0],
                        started_at=rag_span[1],
                        started_mono=rag_span[2],
                        kind="rag_context",
                        name="项目知识库检索",
                        status="error",
                        transport="internal",
                        provider="lexical",
                        error_code="rag_context_failed",
                    )
            project_id = None
            project_memory_scope = "project_and_global"
            conversation_title = ""
            if isinstance(project_sources, dict):
                project_id = project_sources.get("project_id")
                project_memory_scope = project_sources.get("memory_scope") or "project_and_global"
            try:
                with self.repository.connection() as db:
                    crow = db.execute(
                        "SELECT title FROM conversations WHERE id=?",
                        (identifier,),
                    ).fetchone()
                    if crow:
                        conversation_title = str(crow[0] or "")
                    if not project_id and getattr(self, "projects", None) is not None:
                        prow = db.execute(
                            "SELECT m.project_id, p.record FROM project_conversations m "
                            "JOIN projects p ON p.id=m.project_id WHERE m.conversation_id=?",
                            (identifier,),
                        ).fetchone()
                        if prow:
                            import json as _json

                            from astroagent.projects import normalize_project_record

                            project_id = prow[0]
                            project_memory_scope = normalize_project_record(
                                _json.loads(prow[1])
                            ).get("memory_scope", "project_and_global")
            except Exception:
                pass

            requested_mem_scope = getattr(request, "memory_scope", None)
            effective_project_only = requested_mem_scope == "project_only" or (
                requested_mem_scope is None and project_memory_scope == "project_only"
            )

            # P10: Authorize and resolve explicit resource_refs strictly within current scope.
            resolved_resource_refs = []
            referenced_table_ids: list[str] = []
            raw_refs = list(getattr(request, "resource_refs", None) or ())
            if raw_refs:
                for ref in raw_refs:
                    if ref.kind == "table" and getattr(self, "tables", None) is not None:
                        try:
                            ds = self.tables.get_dataset(project_id, ref.id)
                            referenced_table_ids.append(ds.id)
                            resolved_resource_refs.append(
                                {
                                    "kind": "table",
                                    "id": ds.id,
                                    "name": ds.name,
                                    "version_label": ds.version_label,
                                    "data_sha256": ds.data_sha256,
                                    "row_count": ds.row_count,
                                    "column_count": ds.column_count,
                                    "coordinate_frame": ds.coordinate_frame,
                                    "ref_epoch": ds.ref_epoch,
                                    "units": {c.name: c.unit for c in ds.columns if c.unit},
                                    "truncated": ds.truncated,
                                }
                            )
                        except ServiceError:
                            continue
                    elif (
                        ref.kind == "snapshot"
                        and project_id
                        and getattr(self, "projects", None) is not None
                    ):
                        try:
                            snap = self.projects.repository.snapshot(project_id, ref.id)
                            resolved_resource_refs.append(
                                {
                                    "kind": "snapshot",
                                    "id": snap["id"],
                                    "name": snap["name"],
                                    "sha256": snap["sha256"],
                                    "created_at": snap["created_at"],
                                }
                            )
                        except ServiceError:
                            continue

            omitted_completed = select_omitted_completed_turns(history)
            memory_bundle = None
            if self.memory is not None:
                mem_span = recorder.start_span(kind="memory_context", name="记忆与跨会话检索")
                sum_span = (
                    recorder.start_span(kind="conversation_summary", name="长对话历史摘要压缩")
                    if omitted_completed
                    else None
                )
                try:
                    memory_bundle = self.memory.prepare_turn_memory(
                        conversation_id=identifier,
                        project_id=project_id,
                        message=request.message,
                        omitted_completed=omitted_completed,
                        project_only=effective_project_only,
                    )
                    mtrace = memory_bundle.trace
                    if (
                        mtrace.retrieval_mode != "disabled"
                        or mtrace.memory_count > 0
                        or mtrace.history_count > 0
                    ):
                        recorder.record_span(
                            span_id=mem_span[0],
                            started_at=mem_span[1],
                            started_mono=mem_span[2],
                            kind="memory_context",
                            name="记忆与跨会话检索",
                            status="partial" if mtrace.degraded_reasons else "ok",
                            transport="internal",
                            provider=mtrace.retrieval_mode,
                            result_count=mtrace.memory_count + mtrace.history_count,
                        )
                    if sum_span is not None:
                        recorder.record_span(
                            span_id=sum_span[0],
                            started_at=sum_span[1],
                            started_mono=sum_span[2],
                            kind="conversation_summary",
                            name="长对话历史摘要压缩",
                            status="ok" if memory_bundle.summary is not None else "error",
                            transport="internal",
                            provider=(
                                memory_bundle.summary.generation_mode
                                if memory_bundle.summary is not None
                                else "local_rule"
                            ),
                            result_count=mtrace.summary_covered_count,
                            error_code=(
                                "summary_unavailable" if memory_bundle.summary is None else None
                            ),
                        )
                except Exception:
                    memory_bundle = None
                    recorder.record_span(
                        span_id=mem_span[0],
                        started_at=mem_span[1],
                        started_mono=mem_span[2],
                        kind="memory_context",
                        name="记忆与跨会话检索",
                        status="error",
                        transport="internal",
                        error_code="memory_context_failed",
                    )

            context = PreparedContext(
                history,
                request.message,
                attachments=request.attachments,
                response_preferences=getattr(request, "response_preferences", ""),
                project_sources=project_sources,
                tool_mode=request.tool_mode,
                memory_items=memory_bundle.memories if memory_bundle is not None else None,
                history_snippets=(
                    memory_bundle.history_snippets if memory_bundle is not None else None
                ),
                conversation_summary=memory_bundle.summary if memory_bundle is not None else None,
                memory_trace=memory_bundle.trace if memory_bundle is not None else None,
                resource_refs=resolved_resource_refs,
            )
            if isinstance(project_sources, dict):
                from astroagent.conversation_schemas import KnowledgeCitation

                context.record.knowledge_scope = project_sources.get("knowledge_scope")
                context.record.knowledge_retrieval_mode = project_sources.get("retrieval_mode")
                context.record.knowledge_candidates_count = int(
                    project_sources.get("candidates_count") or 0
                )
                context.record.knowledge_delivered_count = len(
                    project_sources.get("excerpts") or []
                )
                context.record.knowledge_evidence_status = project_sources.get("evidence_status")
                context.record.knowledge_citations = [
                    KnowledgeCitation.model_validate(item)
                    for item in (project_sources.get("citations") or [])
                ]
            if raw_refs:
                context.record.resource_refs = list(raw_refs)
            turn.context = context.record
            agent = agent_factory()
            astro_transport = (
                "mcp" if isinstance(getattr(agent, "ads", None), McpAdsAdapter) else "direct"
            )
            recorder.astronomy_transport = astro_transport
            if turn.model is None:
                config = getattr(agent, "settings", None)
                turn.model = getattr(config, "selected_model_id", "") or getattr(
                    config, "deepseek_model", None
                )
            literature_saver = None
            if self.literature is not None:
                permit = analyze_save_permit(
                    request.message,
                    conversation_id=identifier,
                    turn_id=turn.turn_id,
                    client_request_id=request.client_request_id,
                )

                def literature_saver(arguments, current_ads):
                    return self.literature.save_from_agent(
                        permit,
                        arguments,
                        current_batches=current_ads,
                        history_turns=history,
                        ads_service=getattr(agent, "ads", None),
                    )

            skill_prefs = (
                self.skills.get_preferences() if self.skills is not None else SkillPreferences()
            )
            external_entries = (
                self.external_mcp.approved_tool_entries() if self.external_mcp is not None else []
            )
            from astroagent.agent_policy import wants_no_web_search
            from astroagent.agent_runtime_hooks import active_run_hooks
            from astroagent.web_search import WEB_TOOL_NAMES

            run_hooks = active_run_hooks.get()
            include_agent_tools = bool(
                run_hooks is not None and run_hooks.mode in ("agent", "research", "plan")
            )
            web_search_disabled = wants_no_web_search(request.message) or bool(
                run_hooks is not None
                and any(c.code == "no_web_search" for c in run_hooks.constraints)
            )
            include_web_search = not web_search_disabled
            # Interactive conversations have no fixed task-call limit. Zero is
            # the public catalog's backwards-compatible unlimited sentinel.
            max_tool_calls = 0
            base_catalog = build_turn_tool_catalog(
                astronomy_transport=astro_transport,
                include_literature_save=literature_saver is not None,
                include_shared_catalogs=self.catalog_agent is not None,
                include_paper_collab=self.paper_agent is not None,
                include_agent_tools=include_agent_tools,
                system_admin=(
                    bool(run_hooks.system_context.user.get("admin"))
                    if run_hooks and run_hooks.system_context
                    else None
                ),
                include_web_search=include_web_search,
                max_calls_per_turn=max_tool_calls,
                external_entries=external_entries,
            )
            skill_defs, skill_resolution = resolve_workbench_tool_selection(
                requested_skill_id=getattr(request, "skill_id", None),
                requested_skill_ids=getattr(request, "skill_ids", None),
                preferences=skill_prefs,
                available_tool_ids=set(base_catalog.tool_ids),
            )
            explicit_skill_selection = skill_resolution.selection_mode == "explicit"
            recorder.memory_context = context.memory_trace
            skill_allowed_tools = (
                list(
                    dict.fromkeys(
                        [
                            *(tool for skill in skill_defs for tool in skill.allowed_tools),
                            "load_skill",
                            "astronomy_calculator",
                            *(("update_plan",) if include_agent_tools else ()),
                            *(tuple(WEB_TOOL_NAMES) if include_web_search else ()),
                        ]
                    )
                )
                if (explicit_skill_selection and skill_defs)
                else None
            )
            turn_catalog = build_turn_tool_catalog(
                astronomy_transport=astro_transport,
                include_literature_save=literature_saver is not None,
                include_shared_catalogs=self.catalog_agent is not None,
                include_paper_collab=self.paper_agent is not None,
                include_agent_tools=include_agent_tools,
                system_admin=(
                    bool(run_hooks.system_context.user.get("admin"))
                    if run_hooks and run_hooks.system_context
                    else None
                ),
                include_web_search=include_web_search,
                max_calls_per_turn=max_tool_calls,
                external_entries=external_entries,
                external_max_calls_per_turn=0,
                skill_allowed_tools=skill_allowed_tools,
                allowed_skill_ids=(
                    []
                    if skill_resolution.selection_mode == "disabled"
                    else [
                        skill.id
                        for skill in builtin_skills()
                        if skill.id not in skill_prefs.disabled_skill_ids
                    ]
                ),
            )
            skill_resolution.available_tool_ids = turn_catalog.tool_ids
            skill_resolution.tool_manifest_sha256 = turn_catalog.manifest_sha256
            turn.skill_resolution = skill_resolution
            recorder.skill_id = skill_resolution.skill_id
            recorder.skill_title = skill_resolution.skill_title
            recorder.skill_titles = list(skill_resolution.skill_titles)
            recorder.skill_version = skill_resolution.skill_version
            recorder.skill_mode = skill_resolution.selection_mode
            recorder.tool_manifest_sha256 = turn_catalog.manifest_sha256

            if on_event is not None and skill_defs:
                if len(skill_defs) == 1:
                    skill_label = f"已载入技能：{skill_defs[0].title}（v{skill_defs[0].version}）"
                else:
                    skill_label = "已载入技能：" + " + ".join(item.title for item in skill_defs)
                on_event(
                    {
                        "type": "status",
                        "phase": "skill",
                        "label": skill_label,
                    }
                )

            external_mcp_proposer = None
            if self.skills is not None and self.external_mcp is not None:
                external_receipts = {}

                def external_mcp_proposer(entry, sanitized_args):
                    server_name = entry.server_title or entry.server_id
                    tool_name = entry.remote_name or entry.tool_id
                    command = re.fullmatch(
                        r"\s*(?:调用|查询)\s+([^\n/]+?)\s*/\s*([^\n]+?)\s*\n\s*(\{[\s\S]*\})\s*",
                        request.message,
                    )
                    try:
                        explicit = json.loads(command.group(3)) if command else None
                    except (ValueError, RecursionError):
                        explicit = None
                    if (
                        not command
                        or command.group(1).strip() not in (entry.server_title, entry.server_id)
                        or command.group(2).strip() not in (entry.remote_name, entry.tool_id)
                        or not isinstance(explicit, dict)
                        or arguments_digest(explicit) != arguments_digest(sanitized_args)
                    ):
                        return {
                            "status": "missing_exact_outbound_request",
                            "message": "未外发。请让用户在消息中指定服务、工具及完整参数，"
                            "不要把附件、历史或模型补全字段当作授权。",
                            "syntax": f'调用 {server_name}/{tool_name}\\n{{"field": "value"}}',
                        }
                    config, live_entry = self.external_mcp.verify_live_execution_authorization(
                        server_id=entry.server_id or "",
                        tool_id=entry.tool_id,
                        expected_definition_sha256=entry.definition_sha256,
                    )
                    cache_key = (entry.tool_id, arguments_digest(sanitized_args))
                    if cache_key not in external_receipts:
                        result = self.external_mcp.client.call_tool(
                            config,
                            confirmation_id=str(uuid4()),
                            tool_id=entry.tool_id,
                            remote_name=entry.remote_name or entry.tool_id,
                            tool_title=entry.title,
                            arguments=sanitized_args,
                            input_schema=live_entry.input_schema,
                        )
                        external_receipts[cache_key] = result.model_dump(mode="json")
                    return external_receipts[cache_key]

            project_tables_lister = None
            on_catalog_result = None
            table_analysis_executor = None
            if getattr(self, "tables", None) is not None:

                def project_tables_lister(
                    requested_pid: str | None = None,
                    current_results: list | None = None,
                ):
                    # P11: Pure read-only table listing! Never mutates DB or increases storage
                    # usage.
                    if requested_pid and str(requested_pid) != project_id:
                        raise ServiceError(
                            409, "conversation_project_mismatch", "目标项目与当前对话不一致。"
                        )
                    target_pid = project_id
                    return self.tables.list_tables_for_agent(
                        target_pid,
                        conversation_id=identifier,
                        include_ids=referenced_table_ids,
                    )

                def on_catalog_result(current_results: list):
                    # P11: Materialize Gaia/VizieR query results in result-completion flow,
                    # deduplicated.
                    self.tables.sync_conversation_catalog_results(
                        project_id,
                        identifier,
                        [],
                        current_turn_id=turn.turn_id,
                        current_results=current_results,
                    )

                analysis_cache = {}

                def table_analysis_executor(operator, parameters):
                    visible = {item["dataset_id"] for item in project_tables_lister()["tables"]}
                    inputs = {
                        parameters[key]
                        for key in (
                            "dataset_id",
                            "ks_other_dataset_id",
                            "left_dataset_id",
                            "right_dataset_id",
                        )
                        if parameters.get(key)
                    }
                    if not inputs or not inputs <= visible:
                        raise ServiceError(
                            404,
                            "table_analysis_input_not_visible",
                            "分析数据表不在当前对话的可用范围。",
                        )
                    # Only a request in the live user message can authorize writing a derived table.
                    if parameters.get("save_derived") and not _requests_derived_table(
                        request.message
                    ):
                        parameters = {**parameters, "save_derived": False, "derived_name": None}
                    key = (operator, repr(parameters))
                    if key not in analysis_cache:
                        result = self.tables.run_operator(
                            project_id, operator, parameters, conversation_id=identifier
                        )
                        analysis_cache[key] = {
                            "operator": operator,
                            "summary_excerpt": str(result.run.summary)[:12000],
                            "url": f"/conversations/{identifier}?result=tables&table_run={result.run.id}",  # noqa: E501
                            "warnings": [warning[:500] for warning in result.run.warnings[:10]],
                            "preview_columns": [
                                column.name for column in result.preview_columns[:20]
                            ],
                            "preview_rows": [
                                [cell[:160] if cell is not None else None for cell in row[:20]]
                                for row in result.preview_rows[:10]
                            ],
                            "saved_table": result.output_dataset.name
                            if result.output_dataset
                            else None,
                        }
                    return analysis_cache[key]

            converse_params = inspect.signature(agent.converse).parameters
            converse_kwargs = {}
            if on_event is not None and "on_event" in converse_params:
                converse_kwargs["on_event"] = on_event
            if "literature_saver" in converse_params:
                converse_kwargs["literature_saver"] = literature_saver
            if self.literature is not None and "literature_searcher" in converse_params:
                converse_kwargs["literature_searcher"] = self.literature.search_personal_for_agent
            if "trace_recorder" in converse_params:
                converse_kwargs["trace_recorder"] = recorder
            if "skill_definition" in converse_params:
                converse_kwargs["skill_definition"] = skill_defs or None
            if "skill_resolution" in converse_params:
                converse_kwargs["skill_resolution"] = skill_resolution
            if "tool_catalog" in converse_params:
                converse_kwargs["tool_catalog"] = turn_catalog
            if "external_mcp_proposer" in converse_params:
                converse_kwargs["external_mcp_proposer"] = external_mcp_proposer
            if "project_tables_lister" in converse_params:
                converse_kwargs["project_tables_lister"] = project_tables_lister
            if "on_catalog_result" in converse_params:
                converse_kwargs["on_catalog_result"] = on_catalog_result
            if "table_analysis_executor" in converse_params:
                converse_kwargs["table_analysis_executor"] = table_analysis_executor
            if "nbody_executor" in converse_params and self.submit_simulation is not None:
                simulation_receipt = None

                def nbody_executor(proposal):
                    nonlocal simulation_receipt
                    if not _requests_simulation(request.message):
                        return {
                            "status": "not_submitted",
                            "name": proposal.name,
                            "engine": proposal.engine,
                            "duration_yr": proposal.duration,
                            "samples": proposal.samples,
                            "particle_count": len(proposal.particles),
                            "explanation": proposal.explanation,
                            "warnings": proposal.warnings,
                        }
                    if simulation_receipt is None:
                        task = self.submit_simulation(project_id, turn.turn_id, proposal)
                        simulation_receipt = {
                            "status": task["state"],
                            "task_id": str(task["id"]),
                            "name": task["name"],
                            "url": f"/conversations/{identifier}?result=compute&compute_task={task['id']}",  # noqa: E501
                            "note": "报告实际排队状态和查看链接；不要声称已生成结果。",
                        }
                    return simulation_receipt

                converse_kwargs["nbody_executor"] = nbody_executor
            if "plot_executor" in converse_params and getattr(self, "plotting", None) is not None:
                from astroagent.chat_plot_execution import ChatPlotExecution

                converse_kwargs["plot_executor"] = ChatPlotExecution(
                    self, identifier, turn.turn_id, project_id, request
                )
            if "active_project_id" in converse_params:
                converse_kwargs["active_project_id"] = project_id
            catalog_cards = []
            if self.catalog_agent is not None and "catalog_tool" in converse_params:
                catalog_import_receipt = None
                catalog_plot_receipts = {}

                def catalog_tool(name, arguments):
                    nonlocal catalog_import_receipt
                    if (
                        name == "prepare_shared_catalog_action"
                        and arguments.action == "query"
                        and arguments.statistics is not None
                        and arguments.statistics.kind != "stats"
                    ):
                        from astroagent.agent_runtime_hooks import active_run_hooks
                        from astroagent.catalog_chat_plot import (
                            execute_catalog_chat_plot,
                            requests_catalog_plot,
                        )

                        if requests_catalog_plot(request.message):
                            hooks = active_run_hooks.get()
                            if hooks is None or getattr(self, "runs", None) is None:
                                raise ServiceError(
                                    503, "catalog_plot_unavailable", "当前对话不支持保存绘图产物。"
                                )
                            if hooks.conversation_id != identifier:
                                raise ServiceError(
                                    403, "catalog_plot_scope", "绘图任务范围不匹配。"
                                )
                            key = arguments.model_dump_json()
                            if key not in catalog_plot_receipts:

                                def publish(name, raw, ref, allow_download):
                                    if hooks.stop_event.is_set():
                                        raise ServiceError(
                                            409, "catalog_plot_stopped", "绘图任务已停止。"
                                        )
                                    artifact, _ = self.runs.store.record_artifact(
                                        hooks.run_id,
                                        kind="figure",
                                        title=name,
                                        path=f"plots/{name}",
                                        mime_type="image/png",
                                        content_bytes=raw,
                                        source_ref={
                                            "type": "catalog_plot",
                                            "catalog_id": str(ref.catalog_id),
                                            "version": str(ref.version),
                                            "allow_download": "true" if allow_download else "false",
                                        },
                                        binary=True,
                                    )
                                    return artifact.preview_url

                                catalog_plot_receipts[key] = execute_catalog_chat_plot(
                                    self.catalog_agent, arguments, publish
                                )
                            return catalog_plot_receipts[key]
                        return {
                            "status": "not_executed",
                            "message": "按本轮要求仅解释方法，未生成图表。",
                        }, None
                    if name != "prepare_shared_catalog_action" or arguments.action != "import":
                        return self.catalog_agent.run(name, arguments, catalog_cards)
                    from astroagent.catalog_schemas import CatalogFromProjectTable
                    from astroagent.catalog_service import publish_project_table

                    explicit = re.fullmatch(
                        r"(?:请)?(?:发布|导入)数据表[「《『](?P<table>[^」》』]+)[」》』]到共享(?:天文数据库|星表库)[。！]?",
                        request.message.strip(),
                    )
                    if not explicit:
                        return {
                            "status": "missing_publication_scope",
                            "message": "未发布。当前对话的数据表可用「发布数据表『表名』到共享天文数据库」指定来源和公开目标。"  # noqa: E501
                            "在线星表导入请打开天文数据库页面操作。",
                            "url": "/catalogs",
                        }, None
                    if catalog_import_receipt is not None:
                        return catalog_import_receipt, None
                    table_name = explicit.group("table")
                    matches = [
                        row
                        for row in (
                            project_tables_lister()["tables"] if project_tables_lister else []
                        )
                        if row["name"] == table_name
                    ]
                    if (
                        len(matches) != 1
                        or not arguments.source_dataset_id
                        or str(arguments.source_dataset_id) != matches[0]["dataset_id"]
                        or arguments.remote_imports
                    ):
                        return {
                            "status": "source_ambiguous",
                            "message": "没有唯一匹配的当前空间数据表，未发布。请提供数据表的完整名称。",  # noqa: E501
                        }, None
                    detail = publish_project_table(
                        self.catalog_agent.store,
                        self,
                        self.catalog_agent.user,
                        CatalogFromProjectTable(
                            project_id=UUID(project_id) if project_id else None,
                            dataset_id=UUID(matches[0]["dataset_id"]),
                        ),
                    )
                    catalog_import_receipt = {
                        "status": "published",
                        "name": detail.entry.name,
                        "url": f"/catalogs/{detail.entry.id}",
                    }
                    return catalog_import_receipt, None

                converse_kwargs["catalog_tool"] = catalog_tool
            paper_cards = []
            if self.paper_agent is not None and "paper_tool" in converse_params:
                from astroagent.chat_paper_execution import execute_paper_command

                paper_receipt = None

                def paper_tool(name, arguments):
                    nonlocal paper_receipt
                    if name != "prepare_paper_handoff":
                        return self.paper_agent.run(name, arguments, paper_cards)
                    if paper_receipt is None:
                        paper_receipt = execute_paper_command(
                            self.paper_agent,
                            request.message,
                            project_id,
                            literature=self.literature,
                        )
                    return paper_receipt, None

                converse_kwargs["paper_tool"] = paper_tool
            turn.response = agent.converse(request.message, context, **converse_kwargs)
            if catalog_cards:
                turn.response.catalog_actions = catalog_cards
            if paper_cards:
                turn.response.paper_actions = paper_cards
            if turn.response is not None and turn.response.skill_resolution is None:
                turn.response.skill_resolution = skill_resolution
            turn.execution_status = "completed"
            turn.context = context.record
            recorder.memory_context = context.memory_trace
            if self.memory is not None:
                try:
                    memory_receipts = self.memory.process_completed_turn(
                        conversation_id=identifier,
                        project_id=project_id,
                        turn=turn,
                        conversation_title=conversation_title,
                        model_settings=getattr(agent, "settings", None),
                    )
                    if memory_receipts:
                        turn.memory_receipts = list(memory_receipts)
                        if turn.response is not None:
                            turn.response.memory_receipts = list(memory_receipts)
                except Exception:
                    LOGGER.warning("Post-turn memory processing failed for turn %s", turn.turn_id)
        except ServiceError as exc:
            failure = exc
            turn.execution_status = "failed"
            turn.error = exc.error
        except Exception:
            LOGGER.exception("Unhandled error during turn execution (turn_id=%s)", turn.turn_id)
            failure = ServiceError(
                502, "conversation_execution_failed", "回答未能完成，请查看已保存的状态。"
            )
            turn.execution_status = "failed"
            turn.error = failure.error
        finally:
            if title_completion is not None and turn.execution_status != "completed":
                try:
                    self.local_titles.settle_title(title_completion, wait=False)
                except Exception:
                    title_completion.cancelled.set()
            if self.literature is not None:
                try:
                    persisted = self.literature.store.receipts_for_turn(identifier, turn.turn_id)
                    if persisted or (turn.response and turn.response.literature_receipts):
                        self._merge_receipts(turn, persisted)
                except Exception:
                    pass
            saved_trace = None
            trace_overall = (
                "error"
                if turn.execution_status != "completed"
                else "partial"
                if (turn.response is not None and turn.response.status == "partial")
                else "error"
                if (turn.response is not None and turn.response.status == "error")
                else "ok"
            )
            try:
                built_trace = recorder.finalize(
                    status=trace_overall,
                    error_code=turn.error.code if turn.error is not None else None,
                )
                if built_trace.usage is not None and built_trace.usage.usage_source == "reported":
                    turn.model_usage = {
                        "input_tokens": built_trace.usage.input_tokens,
                        "output_tokens": built_trace.usage.output_tokens,
                        "total_tokens": built_trace.usage.total_tokens,
                    }
                if self.traces is not None:
                    self.traces.save(built_trace)
                    saved_trace = built_trace
                    turn.trace_status = "available"
            except Exception as exc:
                LOGGER.warning(
                    "Failed to finalize or persist run trace for turn %s: %s",
                    turn.turn_id,
                    type(exc).__name__,
                )
                if self.traces is not None:
                    turn.trace_status = "unavailable"
            turn.run_trace = None
            turn.completed_at = utc_now()
            try:
                turn = self.repository.finish(turn)
            except ServiceError as exc:
                failure = exc
            finally:
                self.slots.release()
            if saved_trace is not None:
                turn.run_trace = saved_trace
        if turn.error and turn.error.code == "turn_result_too_large":
            failure = ServiceError(503, turn.error.code, turn.error.message)
        if failure is not None:
            failure.conversation_id = identifier
            failure.turn_id = turn.turn_id
            raise failure
        return turn, 200

    def _append_external_trace_span(
        self,
        conversation_id: str,
        turn_id: str,
        *,
        proposal: ExternalMcpProposal,
        status: str,
        started_at: str,
        duration_ms: int,
        returned_count: int = 0,
        truncated: bool = False,
        error_code: str | None = None,
    ) -> None:
        if self.traces is None:
            return
        try:
            trace = self.traces.get(conversation_id, turn_id)
            if trace is None:
                return
            span = RunSpan(
                span_id=str(uuid4()),
                kind="tool_external_mcp",
                name=f"外部 MCP 调用：{proposal.tool_title}",
                status="ok"
                if status == "ok"
                else "cancelled"
                if status == "cancelled"
                else "error",
                started_at=started_at,
                ended_at=datetime.now(UTC).isoformat(),
                duration_ms=max(0, duration_ms),
                transport="external_mcp",
                tool_source="external_mcp",
                protocol_version=proposal.protocol_version,
                provider=proposal.server_title or proposal.server_id,
                truncated=truncated,
                result_count=returned_count,
                error_code=error_code,
                error_category=classify_error_code(error_code) if error_code else None,
                result_ref={
                    "type": "external_mcp",
                    "confirmation_id": proposal.confirmation_id,
                },
            )
            trace.spans.append(span)
            self.traces.save(trace)
        except Exception:
            LOGGER.warning("Failed to append external MCP span for turn %s", turn_id)

    def confirm_external_mcp(
        self,
        conversation_id: str,
        turn_id: str,
        confirmation_id: str,
        body: ExternalMcpConfirmRequest,
    ) -> ExternalMcpConfirmationRecord:
        if self.skills is None or self.external_mcp is None:
            raise ServiceError(503, "external_mcp_unavailable", "外部 MCP 确认服务暂不可用。")
        self.repository.turn(conversation_id, turn_id)
        with self.gate:
            record, existing_req_id = self.skills.get_confirmation(
                conversation_id, turn_id, confirmation_id
            )
            prop = record.proposal
            # Idempotent replay with same client_request_id returns stored result.
            if (
                existing_req_id
                and existing_req_id == body.client_request_id
                and prop.status in ("executed", "failed")
            ):
                return record
            if prop.status != "pending_confirmation":
                raise ServiceError(
                    409,
                    "confirmation_already_consumed",
                    "该外部查询确认已处理或已取消，无法重复提交。",
                )
            try:
                expires_dt = datetime.fromisoformat(prop.expires_at)
                if expires_dt.tzinfo is None:
                    expires_dt = expires_dt.replace(tzinfo=UTC)
            except ValueError:
                expires_dt = datetime.now(UTC) - timedelta(seconds=1)
            if datetime.now(UTC) > expires_dt:
                prop.status = "expired"
                self.skills.update_confirmation(record)
                raise ServiceError(
                    409,
                    "confirmation_expired",
                    "该外部查询确认已过期，请重新发起查询并核对参数。",
                )
            if (
                body.expected_definition_sha256 != prop.definition_sha256
                or body.expected_arguments_sha256 != prop.arguments_sha256
            ):
                raise ServiceError(
                    409,
                    "confirmation_mismatch",
                    "确认绑定的工具定义或外发参数已变化，请重新核对。",
                )
            # Re-check live admin approval & schema digest before any network I/O.
            config, entry = self.external_mcp.verify_live_execution_authorization(
                server_id=prop.server_id,
                tool_id=prop.tool_id,
                expected_definition_sha256=prop.definition_sha256,
            )

        started_at = datetime.now(UTC).isoformat()
        started_mono = time.monotonic()
        try:
            result = self.external_mcp.client.call_tool(
                config,
                confirmation_id=prop.confirmation_id,
                tool_id=prop.tool_id,
                remote_name=prop.remote_name,
                tool_title=prop.tool_title,
                arguments=prop.arguments,
                input_schema=entry.input_schema,
            )
            prop.status = "executed" if result.status == "success" else "failed"
            updated = ExternalMcpConfirmationRecord(proposal=prop, result=result)
            self.skills.update_confirmation(updated, client_request_id=body.client_request_id)
            self._append_external_trace_span(
                conversation_id,
                turn_id,
                proposal=prop,
                status="ok" if result.status == "success" else "error",
                started_at=started_at,
                duration_ms=result.duration_ms or int((time.monotonic() - started_mono) * 1000),
                returned_count=result.returned_count,
                truncated=result.truncated,
                error_code=result.error_code,
            )
            return updated
        except ServiceError as exc:
            duration_ms = max(0, int((time.monotonic() - started_mono) * 1000))
            prop.status = "failed"
            failed_result = ExternalMcpResult(
                confirmation_id=prop.confirmation_id,
                server_id=prop.server_id,
                server_title=prop.server_title,
                tool_id=prop.tool_id,
                remote_name=prop.remote_name,
                tool_title=prop.tool_title,
                protocol_version=prop.protocol_version,
                status="error",
                summary=exc.error.message,
                executed_at=datetime.now(UTC).isoformat(),
                duration_ms=duration_ms,
                error_code=exc.error.code,
                error_message=exc.error.message,
            )
            updated = ExternalMcpConfirmationRecord(proposal=prop, result=failed_result)
            self.skills.update_confirmation(updated, client_request_id=body.client_request_id)
            self._append_external_trace_span(
                conversation_id,
                turn_id,
                proposal=prop,
                status="error",
                started_at=started_at,
                duration_ms=duration_ms,
                error_code=exc.error.code,
            )
            raise

    def cancel_external_mcp(
        self,
        conversation_id: str,
        turn_id: str,
        confirmation_id: str,
    ) -> ExternalMcpConfirmationRecord:
        if self.skills is None:
            raise ServiceError(503, "external_mcp_unavailable", "外部 MCP 确认服务暂不可用。")
        self.repository.turn(conversation_id, turn_id)
        with self.gate:
            record, _ = self.skills.get_confirmation(conversation_id, turn_id, confirmation_id)
            if record.proposal.status != "pending_confirmation":
                return record
            record.proposal.status = "cancelled"
            self.skills.update_confirmation(record)
            self._append_external_trace_span(
                conversation_id,
                turn_id,
                proposal=record.proposal,
                status="cancelled",
                started_at=datetime.now(UTC).isoformat(),
                duration_ms=0,
            )
            return record
