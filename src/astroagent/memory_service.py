"""V2.2 长期记忆、跨会话历史检索与长对话摘要协调服务。"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from uuid import uuid4

from astroagent.conversation_schemas import Turn
from astroagent.conversations import utc_now
from astroagent.embeddings import LocalEmbedder
from astroagent.errors import ServiceError
from astroagent.knowledge_text import checksum
from astroagent.memory_extractor import (
    build_local_conversation_summary,
    classify_memory_category,
    compute_omitted_turns_sha256,
    contains_policy_override,
    contains_sensitive_data,
    infer_query_category_boosts,
    memory_dedup_key,
    normalize_memory_text,
    parse_explicit_remember,
    score_lexical_relevance,
    select_summary_source_turns,
)
from astroagent.memory_judgment import judge_automatic_memories
from astroagent.memory_schemas import (
    MAX_HISTORY_SNIPPETS,
    MAX_INJECTED_MEMORIES,
    MAX_MEMORIES_PER_ACCOUNT,
    MAX_SUMMARY_BYTES,
    PRESERVED_RECORD_CATEGORIES,
    ConversationSummaryRecord,
    HistorySnippet,
    MemoryContextTrace,
    MemoryCreateRequest,
    MemoryHistoryRef,
    MemoryItem,
    MemoryPreferences,
    MemoryPreferencesUpdate,
    MemorySaveReceipt,
    MemoryScope,
    MemorySource,
    MemorySummaryEntry,
    MemorySummaryOverview,
    MemorySummarySection,
    MemoryVectorStatus,
    RetrievalMode,
)
from astroagent.memory_store import MemoryStore

LOGGER = logging.getLogger(__name__)
MAX_CROSS_SESSION_SCAN_TURNS = 200
HISTORY_MIN_RELEVANCE = 2.0
MEMORY_MIN_RELEVANCE = 2.0


@dataclass
class TurnMemoryBundle:
    memories: list[MemoryItem] = field(default_factory=list)
    history_snippets: list[HistorySnippet] = field(default_factory=list)
    summary: ConversationSummaryRecord | None = None
    trace: MemoryContextTrace = field(default_factory=MemoryContextTrace)
    memory_hint: str = ""


class MemoryService:
    def __init__(self, conversations, settings=None, *, store: MemoryStore | None = None):
        self.conversations = conversations
        self.repo = conversations.repository
        self.settings = settings if settings is not None else getattr(self.repo, "settings", None)
        self.store = store if store is not None else MemoryStore(self.repo)
        self.embedder = LocalEmbedder(self.settings) if self.settings is not None else None

    def initialize(self) -> None:
        self.store.initialize()

    def _verify_project_scope(self, db, scope: MemoryScope, project_id: str | None) -> str | None:
        if scope == "global":
            if project_id is not None:
                raise ServiceError(422, "memory_scope_invalid", "全局个人记忆不能绑定项目。")
            return None
        if not project_id:
            raise ServiceError(422, "memory_scope_invalid", "项目记忆必须指定有效的所属项目。")
        exists, name = self.store.project_exists(db, project_id)
        if not exists:
            raise ServiceError(404, "project_not_found", "所选项目不存在或无访问权限。")
        return name

    def get_preferences(self) -> MemoryPreferences:
        return self.store.get_preferences()

    def update_preferences(self, body: MemoryPreferencesUpdate) -> MemoryPreferences:
        return self.store.save_preferences(
            auto_extract=body.auto_extract,
            cross_session_injection=body.cross_session_injection,
            history_retrieval=body.history_retrieval,
            expected_revision=body.expected_revision,
        )

    def vector_status(self) -> MemoryVectorStatus:
        active_memories = self.store.list_memories(status="active")
        if self.settings is None or self.embedder is None:
            return MemoryVectorStatus(
                embedding_configured=False,
                semantic_ready=False,
                active_memory_count=len(active_memories),
                degraded_reason="embedding_not_configured",
            )
        configured = bool(self.settings.rag_model_path and self.settings.rag_model_sha256)
        if not configured:
            return MemoryVectorStatus(
                embedding_configured=False,
                semantic_ready=False,
                model_name=self.settings.rag_model_name,
                dimension=self.settings.rag_dimension,
                active_memory_count=len(active_memories),
                degraded_reason="embedding_not_configured",
            )
        if not getattr(self.settings, "rag_semantic_enabled", True):
            return MemoryVectorStatus(
                embedding_configured=True,
                semantic_ready=False,
                model_name=self.settings.rag_model_name,
                dimension=self.settings.rag_dimension,
                active_memory_count=len(active_memories),
                degraded_reason="semantic_disabled",
            )
        try:
            model_sha = self.embedder.identity()
        except ServiceError as exc:
            return MemoryVectorStatus(
                embedding_configured=True,
                semantic_ready=False,
                model_name=self.settings.rag_model_name,
                dimension=self.settings.rag_dimension,
                active_memory_count=len(active_memories),
                degraded_reason=exc.error.code,
            )
        indexed = self.store.vector_indexed_count(
            model_sha256=model_sha, dimension=self.settings.rag_dimension
        )
        return MemoryVectorStatus(
            embedding_configured=True,
            semantic_ready=True,
            model_name=self.settings.rag_model_name,
            dimension=self.settings.rag_dimension,
            indexed_count=indexed,
            active_memory_count=len(active_memories),
            degraded_reason=None if indexed >= len(active_memories) else "index_incomplete",
        )

    def rebuild_vectors(self) -> MemoryVectorStatus:
        status = self.vector_status()
        if not status.semantic_ready or self.embedder is None or self.settings is None:
            return status
        active = self.store.list_memories(status="active")
        if not active:
            return self.vector_status()
        try:
            model_sha = self.embedder.identity()
            vectors = self.embedder.encode([item.summary for item in active])
            for item, vec in zip(active, vectors, strict=True):
                self.store.upsert_vector(
                    item.id,
                    model_sha256=model_sha,
                    dimension=self.settings.rag_dimension,
                    text_sha256=checksum(item.summary),
                    vector=vec,
                )
        except ServiceError as exc:
            return status.model_copy(
                update={"semantic_ready": False, "degraded_reason": exc.error.code}
            )
        return self.vector_status()

    def summary_overview(self) -> MemorySummaryOverview:
        """Summarize active memories without exposing their source records."""
        prefs = self.store.get_preferences()
        enabled = bool(
            prefs.auto_extract or prefs.cross_session_injection or prefs.history_retrieval
        )
        active = self.store.list_memories(status="active")
        if not active:
            return MemorySummaryOverview(
                enabled=enabled,
                has_memory=False,
                summary_text="",
                sections=[],
                updated_at=prefs.updated_at,
                preferences=prefs,
            )

        def _join_clauses(items: list[MemoryItem], *, max_chars: int = 420) -> str:
            clauses: list[str] = []
            seen: set[str] = set()
            total = 0
            for item in items:
                text = item.summary.strip().rstrip("。！？!?;；")
                if not text:
                    continue
                if item.scope == "project" and item.project_name:
                    text = f"在「{item.project_name}」项目中，{text}"
                norm = normalize_memory_text(text)
                if norm in seen:
                    continue
                seen.add(norm)
                if total + len(text) > max_chars and clauses:
                    break
                clauses.append(text)
                total += len(text)
            if not clauses:
                return ""
            return "；".join(clauses) + "。"

        focus_items = [
            m
            for m in active
            if m.scope == "global" and m.category in ("research_focus", "background")
        ]
        habit_items = [
            m for m in active if m.scope == "global" and m.category in ("tool_habit", "preference")
        ]
        project_items = [m for m in active if m.scope == "project"]
        other_items = [
            m
            for m in active
            if m.scope == "global"
            and m.category not in ("research_focus", "background", "tool_habit", "preference")
        ]

        sections = []
        for title, items in (
            ("研究方向与背景", focus_items),
            ("常用工具与偏好", habit_items),
            ("科研项目脉络", project_items),
            ("补充信息", other_items),
        ):
            if not items:
                continue
            entries = [
                MemorySummaryEntry(
                    id=item.id,
                    revision=item.revision,
                    text=f"「{item.project_name}」{item.summary}"
                    if item.project_name
                    else item.summary,
                )
                for item in items
            ]
            sections.append(
                MemorySummarySection(title=title, content=_join_clauses(items), entries=entries)
            )

        summary_text = "\n".join(f"{sec.title}：{sec.content}" for sec in sections if sec.content)
        latest_updated = max(
            (m.updated_at for m in active if m.updated_at), default=prefs.updated_at
        )
        return MemorySummaryOverview(
            enabled=enabled,
            has_memory=bool(sections),
            summary_text=summary_text,
            sections=sections,
            updated_at=latest_updated,
            preferences=prefs,
        )

    @staticmethod
    def _find_scope_matches(
        db,
        *,
        scope: MemoryScope,
        project_id: str | None,
        category: str,
        normalized_key: str,
    ) -> tuple[MemoryItem | None, MemoryItem | None]:
        """Return (exact_duplicate, category_conflict) among active items in the same scope."""
        if project_id is None:
            rows = db.execute(
                "SELECT record FROM memories WHERE status='active' AND scope=? "
                "AND project_id IS NULL",
                (scope,),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT record FROM memories WHERE status='active' AND scope=? AND project_id=?",
                (scope, project_id),
            ).fetchall()
        conflict = None
        for row in rows:
            item = MemoryItem.model_validate_json(row[0])
            if item.status != "active" or item.scope != scope or item.project_id != project_id:
                continue
            if item.category != category:
                continue
            if item.normalized_key == normalized_key:
                return item, conflict
            if conflict is None and category not in PRESERVED_RECORD_CATEGORIES:
                conflict = item
        return None, conflict

    @staticmethod
    def _require_memory_capacity(db) -> None:
        count = db.execute("SELECT COUNT(*) FROM memories WHERE status != 'superseded'").fetchone()[
            0
        ]
        if count >= MAX_MEMORIES_PER_ACCOUNT:
            raise ServiceError(
                409,
                "memory_limit_reached",
                f"单账号最多保存 {MAX_MEMORIES_PER_ACCOUNT} 条有效记忆，请先整理旧记录。",
            )

    def create_memory(self, body: MemoryCreateRequest) -> MemoryItem:
        sensitive = contains_sensitive_data(body.summary)
        if sensitive:
            raise ServiceError(
                422,
                "memory_sensitive_rejected",
                "记忆内容疑似包含密钥、密码或个人敏感联系方式，无法保存。",
            )
        override = contains_policy_override(body.summary)
        if override:
            raise ServiceError(
                422,
                "memory_policy_rejected",
                "记忆内容不能用于授权工具自动执行或覆盖系统安全规则。",
            )
        now = utc_now()
        resolved_category = body.category or classify_memory_category(
            body.summary, scope=body.scope
        )
        dedup = memory_dedup_key(resolved_category, body.summary)
        with self.repo.connection() as db, self.repo.transaction(db):
            self.store._ensure_ready(db)
            project_name = self._verify_project_scope(db, body.scope, body.project_id)
            exact, conflict = self._find_scope_matches(
                db,
                scope=body.scope,
                project_id=body.project_id,
                category=resolved_category,
                normalized_key=dedup,
            )
            if exact is not None:
                if project_name:
                    exact.project_name = project_name
                return exact

            supersedes_id = None
            if conflict is not None and body.conflict_resolution == "replace":
                conflict.status = "superseded"
                conflict.revision += 1
                conflict.updated_at = now
                self.store.save_memory_with_db(db, conflict)
                supersedes_id = conflict.id
            elif conflict is not None and body.conflict_resolution == "merge":
                conflict.summary = body.summary
                conflict.normalized_key = dedup
                conflict.revision += 1
                conflict.updated_at = now
                conflict.source = MemorySource(
                    source_type="manual",
                    source_label="用户手工录入",
                    project_id=body.project_id,
                    verification_status=body.verification_status,
                    validity="valid",
                )
                if project_name:
                    conflict.project_name = project_name
                self.store.save_memory_with_db(db, conflict)
                return conflict
            else:
                self._require_memory_capacity(db)

            item = MemoryItem(
                id=str(uuid4()),
                scope=body.scope,
                project_id=body.project_id,
                project_name=project_name,
                category=resolved_category,
                summary=body.summary,
                normalized_key=dedup,
                status="active",
                revision=1,
                supersedes_memory_id=supersedes_id,
                source=MemorySource(
                    source_type="manual",
                    source_label="用户手工录入",
                    project_id=body.project_id,
                    verification_status=body.verification_status,
                    validity="valid",
                ),
                created_at=now,
                updated_at=now,
            )
            self.store.save_memory_with_db(db, item)
            return item

    def delete_memory(self, memory_id: str, *, expected_revision: int | None = None) -> None:
        self.store.delete_memory(memory_id, expected_revision=expected_revision)

    def _retrieve_memories(
        self,
        message: str,
        *,
        custom_project_id: str | None,
        project_only: bool = False,
    ) -> tuple[list[MemoryItem], RetrievalMode, list[str]]:
        candidates = self.store.list_active_for_turn(
            custom_project_id=custom_project_id,
            project_only=project_only,
        )
        if not candidates:
            return [], "lexical", []

        category_boosts = infer_query_category_boosts(message)
        lexical_scores: dict[str, float] = {}
        for item in candidates:
            norm_text = normalize_memory_text(item.summary)
            lexical_scores[item.id] = score_lexical_relevance(
                message,
                norm_text,
                category=item.category,
                category_boosts=category_boosts,
            )

        semantic_scores: dict[str, float] = {}
        retrieval_mode: RetrievalMode = "lexical"
        degraded_reasons: list[str] = []

        if (
            self.settings is not None
            and self.embedder is not None
            and self.settings.rag_model_path is not None
            and bool(self.settings.rag_model_sha256)
            and getattr(self.settings, "rag_semantic_enabled", True)
        ):
            try:
                model_sha = self.embedder.identity()
                indexed = self.store.vector_indexed_count(
                    model_sha256=model_sha, dimension=self.settings.rag_dimension
                )
                if indexed > 0:
                    qvec = self.embedder.encode([message])[0]
                    raw_sem = self.store.semantic_scores(
                        memory_ids=[item.id for item in candidates],
                        model_sha256=model_sha,
                        dimension=self.settings.rag_dimension,
                        query_vector=qvec,
                        limit=20,
                    )
                    max_dist = float(getattr(self.settings, "rag_max_cosine_distance", 0.65))
                    min_sim = 1.0 - max_dist
                    semantic_scores = {mid: sim for mid, sim in raw_sem.items() if sim >= min_sim}
                    retrieval_mode = "hybrid"
                else:
                    retrieval_mode = "lexical_fallback"
                    degraded_reasons.append("memory_vector_index_empty")
            except ServiceError as exc:
                retrieval_mode = "lexical_fallback"
                degraded_reasons.append(exc.error.code)
            except Exception:
                retrieval_mode = "lexical_fallback"
                degraded_reasons.append("memory_semantic_unavailable")

        ranked: list[tuple[float, int, MemoryItem]] = []
        for item in candidates:
            lex = lexical_scores.get(item.id, 0.0)
            sem = semantic_scores.get(item.id, 0.0)
            combined = lex + (sem * 5.0 if sem > 0 else 0.0)
            # Project-scoped memory gets mild priority within its own project when already relevant.
            if combined >= MEMORY_MIN_RELEVANCE:
                if (
                    item.scope == "project"
                    and custom_project_id
                    and item.project_id == custom_project_id
                ):
                    combined += 0.6
                ranked.append((combined, 1 if item.scope == "project" else 0, item))

        ranked.sort(key=lambda entry: (-entry[0], -entry[1], entry[2].updated_at))
        selected = [entry[2] for entry in ranked[:MAX_INJECTED_MEMORIES]]
        return selected, retrieval_mode, degraded_reasons

    def _retrieve_history_snippets(
        self,
        message: str,
        *,
        current_conversation_id: str,
        custom_project_id: str | None,
    ) -> list[HistorySnippet]:
        with self.repo.connection() as db:
            if custom_project_id:
                rows = db.execute(
                    "SELECT t.conversation_id, c.title, t.id, t.ordinal, t.record, pc.project_id "
                    "FROM turns t "
                    "JOIN conversations c ON c.id=t.conversation_id "
                    "JOIN project_conversations pc ON pc.conversation_id=t.conversation_id "
                    "WHERE t.state='completed' AND t.conversation_id != ? AND pc.project_id=? "
                    "ORDER BY c.updated_at DESC, t.ordinal DESC LIMIT ?",
                    (current_conversation_id, custom_project_id, MAX_CROSS_SESSION_SCAN_TURNS),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT t.conversation_id, c.title, t.id, t.ordinal, "
                    "t.record, pc.project_id "
                    "FROM turns t "
                    "JOIN conversations c ON c.id=t.conversation_id "
                    "LEFT JOIN project_conversations pc "
                    "ON pc.conversation_id=t.conversation_id "
                    "WHERE t.state='completed' AND t.conversation_id != ? "
                    "AND pc.project_id IS NULL "
                    "ORDER BY c.updated_at DESC, t.ordinal DESC LIMIT ?",
                    (current_conversation_id, MAX_CROSS_SESSION_SCAN_TURNS),
                ).fetchall()
        hits: list[HistorySnippet] = []
        seen_turn_ids: set[str] = set()
        for row in rows:
            try:
                turn = Turn.model_validate_json(row[4])
            except Exception:
                continue
            if turn.response is None or turn.turn_id in seen_turn_ids:
                continue
            user_msg = re.sub(r"\s+", " ", (turn.message or "").strip())
            answer_text = re.sub(r"\s+", " ", (turn.response.answer or "").strip())
            searchable = normalize_memory_text(f"{user_msg} {answer_text[:600]}")
            score = score_lexical_relevance(message, searchable)
            if score < HISTORY_MIN_RELEVANCE:
                continue
            seen_turn_ids.add(turn.turn_id)
            has_tools = bool(
                turn.response.results
                or turn.response.gaia_results
                or turn.response.literature_results
                or turn.response.nbody_proposals
                or turn.response.plot_proposals
            )
            excerpt = f"用户曾问：{user_msg[:180]}"
            if answer_text:
                excerpt += f"｜历史回答要点：{answer_text[:220]}"
            hits.append(
                HistorySnippet(
                    conversation_id=row[0],
                    conversation_title=str(row[1] or "历史会话"),
                    turn_id=turn.turn_id,
                    turn_revision=int(turn.revision),
                    project_id=row[5] if custom_project_id else None,
                    received_at=turn.received_at,
                    snippet=excerpt,
                    historical_label="历史",
                    score=score,
                    match_mode="lexical",
                    has_tools=has_tools,
                    source_url=f"/conversations/{row[0]}?turn={turn.turn_id}",
                )
            )
        hits.sort(key=lambda item: (-item.score, item.received_at))
        return hits[:MAX_HISTORY_SNIPPETS]

    def _get_or_build_summary(
        self,
        conversation_id: str,
        custom_project_id: str | None,
        omitted_completed: list,
    ) -> tuple[ConversationSummaryRecord | None, list[str]]:
        if not omitted_completed:
            return None, []
        degraded: list[str] = []
        covered = select_summary_source_turns(omitted_completed)
        expected_sha = compute_omitted_turns_sha256(covered)
        expected_ids = [t.turn_id for t in covered]
        expected_revs = {t.turn_id: int(t.revision) for t in covered}
        try:
            cached = self.store.get_summary(conversation_id)
            if (
                cached is not None
                and cached.status == "active"
                and cached.source_sha256 == expected_sha
                and cached.covered_turn_ids == expected_ids
                and cached.turn_revisions == expected_revs
                and cached.summary_bytes <= MAX_SUMMARY_BYTES
            ):
                return cached, degraded
        except Exception:
            degraded.append("summary_cache_read_failed")

        try:
            summary = build_local_conversation_summary(
                conversation_id,
                custom_project_id,
                omitted_completed,
                max_bytes=MAX_SUMMARY_BYTES,
            )
            try:
                self.store.save_summary(summary)
            except Exception:
                degraded.append("summary_cache_write_failed")
            return summary, degraded
        except Exception:
            degraded.append("summary_generation_failed")
            return None, degraded

    def prepare_turn_memory(
        self,
        *,
        conversation_id: str,
        project_id: str | None,
        message: str,
        omitted_completed: list,
        project_only: bool = False,
    ) -> TurnMemoryBundle:
        bundle = TurnMemoryBundle()
        try:
            prefs = self.store.get_preferences()
        except Exception:
            bundle.trace.degraded_reasons.append("memory_preferences_unavailable")
            return bundle

        custom_project_id = None
        if project_id:
            try:
                with self.repo.connection():
                    custom_project_id = project_id
            except Exception:
                custom_project_id = None

        degraded_reasons: list[str] = []
        retrieval_mode: RetrievalMode = "disabled"

        if prefs.cross_session_injection:
            try:
                selected, retrieval_mode, mem_degraded = self._retrieve_memories(
                    message,
                    custom_project_id=custom_project_id,
                    project_only=project_only,
                )
                bundle.memories = selected
                degraded_reasons.extend(mem_degraded)
            except Exception:
                retrieval_mode = "lexical_fallback"
                degraded_reasons.append("memory_retrieval_failed")

        if prefs.history_retrieval:
            try:
                bundle.history_snippets = self._retrieve_history_snippets(
                    message,
                    current_conversation_id=conversation_id,
                    custom_project_id=custom_project_id,
                )
                if retrieval_mode == "disabled":
                    retrieval_mode = "lexical"
            except Exception:
                degraded_reasons.append("history_retrieval_failed")

        if omitted_completed:
            summary, sum_degraded = self._get_or_build_summary(
                conversation_id, custom_project_id, omitted_completed
            )
            bundle.summary = summary
            degraded_reasons.extend(sum_degraded)

        bundle.memory_hint = " ".join(item.summary for item in bundle.memories)
        bundle.trace = MemoryContextTrace(
            memory_ids=[item.id for item in bundle.memories],
            memory_scopes=[item.scope for item in bundle.memories],
            memory_count=len(bundle.memories),
            history_refs=[
                MemoryHistoryRef(
                    conversation_id=h.conversation_id,
                    conversation_title=h.conversation_title,
                    turn_id=h.turn_id,
                    turn_revision=h.turn_revision,
                    historical_label="历史",
                    match_mode=h.match_mode,
                )
                for h in bundle.history_snippets
            ],
            history_count=len(bundle.history_snippets),
            summary_id=bundle.summary.summary_id if bundle.summary else None,
            summary_first_turn_id=bundle.summary.first_turn_id if bundle.summary else None,
            summary_last_turn_id=bundle.summary.last_turn_id if bundle.summary else None,
            summary_covered_count=len(bundle.summary.covered_turn_ids) if bundle.summary else 0,
            summary_bytes=bundle.summary.summary_bytes if bundle.summary else 0,
            retrieval_mode=retrieval_mode,
            degraded_reasons=list(dict.fromkeys(degraded_reasons)),
            memory_context_bytes=0,
            skill_assisted_by_memory=False,
        )
        return bundle

    def process_completed_turn(
        self,
        *,
        conversation_id: str,
        project_id: str | None,
        turn: Turn,
        conversation_title: str = "",
        model_settings=None,
    ) -> list[MemorySaveReceipt]:
        """Handle explicit direct save and optional automatic extraction after completion."""
        if turn.execution_status != "completed":
            return []
        receipts: list[MemorySaveReceipt] = []
        now = utc_now()
        try:
            with self.repo.connection() as db:
                custom_project_id = project_id
        except Exception:
            custom_project_id = None

        # 1. Explicit direct-save works even when auto_extract is OFF.
        explicit = parse_explicit_remember(turn.message, project_id=custom_project_id)
        if explicit is not None:
            if explicit.rejected_reason:
                receipts.append(
                    MemorySaveReceipt(
                        receipt_id=str(uuid4()),
                        action="needs_clarification",
                        scope="global",
                        category=explicit.category,
                        summary=explicit.summary,
                        message=explicit.rejected_reason,
                    )
                )
                return receipts
            if explicit.ambiguous_scope:
                receipts.append(
                    MemorySaveReceipt(
                        receipt_id=str(uuid4()),
                        action="needs_clarification",
                        scope=explicit.scope,
                        category=explicit.category,
                        summary=explicit.summary,
                        message="范围不够明确：请说明要保存为全局个人记忆，或在具体科研项目中再次确认。",
                    )
                )
                return receipts
            dedup = memory_dedup_key(explicit.category, explicit.summary)
            try:
                with self.repo.connection() as db, self.repo.transaction(db):
                    self.store._ensure_ready(db)
                    project_name = self._verify_project_scope(
                        db, explicit.scope, explicit.project_id
                    )
                    exact, conflict = self._find_scope_matches(
                        db,
                        scope=explicit.scope,
                        project_id=explicit.project_id,
                        category=explicit.category,
                        normalized_key=dedup,
                    )
                    title_label = conversation_title or "当前会话"
                    source = MemorySource(
                        source_type="conversation_turn",
                        source_label=f"对话直接保存（{title_label} · r{turn.revision}）",
                        conversation_id=conversation_id,
                        conversation_title=conversation_title or None,
                        turn_id=turn.turn_id,
                        turn_revision=turn.revision,
                        project_id=explicit.project_id,
                        quote=turn.message[:280],
                        verification_status="user_confirmed",
                        validity="valid",
                    )
                    if exact is not None:
                        receipts.append(
                            MemorySaveReceipt(
                                receipt_id=str(uuid4()),
                                action="already_saved",
                                memory_id=exact.id,
                                scope=exact.scope,
                                project_id=exact.project_id,
                                category=exact.category,
                                summary=exact.summary,
                                message="该记忆已保存，无需重复写入。",
                            )
                        )
                        return receipts
                    supersedes_id = None
                    if conflict is not None and explicit.explicit_replace:
                        conflict.status = "superseded"
                        conflict.revision += 1
                        conflict.updated_at = now
                        self.store.save_memory_with_db(db, conflict)
                        supersedes_id = conflict.id
                    else:
                        self._require_memory_capacity(db)
                    item = MemoryItem(
                        id=str(uuid4()),
                        scope=explicit.scope,
                        project_id=explicit.project_id,
                        project_name=project_name,
                        category=explicit.category,
                        summary=explicit.summary,
                        normalized_key=dedup,
                        status="active",
                        revision=1,
                        supersedes_memory_id=supersedes_id,
                        source=source,
                        created_at=now,
                        updated_at=now,
                    )
                    self.store.save_memory_with_db(db, item)
                    receipts.append(
                        MemorySaveReceipt(
                            receipt_id=str(uuid4()),
                            action="saved",
                            memory_id=item.id,
                            scope=item.scope,
                            project_id=item.project_id,
                            category=item.category,
                            summary=item.summary,
                            message="已保存到记忆，记忆摘要已更新。",
                        )
                    )
                    return receipts
            except Exception as exc:
                if isinstance(exc, ServiceError) and exc.error.code == "memory_limit_reached":
                    receipts.append(
                        MemorySaveReceipt(
                            receipt_id=str(uuid4()),
                            action="limit_reached",
                            scope=explicit.scope,
                            project_id=explicit.project_id,
                            category=explicit.category,
                            summary=explicit.summary,
                            message=exc.error.message,
                        )
                    )
                else:
                    LOGGER.warning(
                        "Direct memory save failed for turn %s: %s",
                        turn.turn_id,
                        type(exc).__name__,
                    )
                return receipts

        # The model judges only the user's current text, never tool results or attachments.
        # Scope, source validation, limits and deduplication remain server-owned.
        try:
            if model_settings is None or not self.store.get_preferences().auto_extract:
                return receipts
            choices = judge_automatic_memories(
                turn.message, model_settings, in_project=bool(custom_project_id)
            )
            if not choices or not self.store.get_preferences().auto_extract:
                return receipts
            scope: MemoryScope = "project" if custom_project_id else "global"
            with self.repo.connection() as db, self.repo.transaction(db):
                self.store._ensure_ready(db)
                self.repo._conversation(db, conversation_id)
                membership = db.execute(
                    "SELECT project_id FROM project_conversations WHERE conversation_id=?",
                    (conversation_id,),
                ).fetchone()
                if (membership[0] if membership else None) != custom_project_id:
                    return receipts
                project_name = self._verify_project_scope(db, scope, custom_project_id)
                for choice in choices:
                    summary = choice.quote
                    key = memory_dedup_key(choice.category, summary)
                    exact, _ = self._find_scope_matches(
                        db,
                        scope=scope,
                        project_id=custom_project_id,
                        category=choice.category,
                        normalized_key=key,
                    )
                    if exact is not None:
                        continue
                    self._require_memory_capacity(db)
                    item = MemoryItem(
                        id=str(uuid4()),
                        scope=scope,
                        project_id=custom_project_id,
                        project_name=project_name,
                        category=choice.category,
                        summary=summary,
                        normalized_key=key,
                        status="active",
                        source=MemorySource(
                            source_type="conversation_turn",
                            source_label="从对话自动保存",
                            conversation_id=conversation_id,
                            conversation_title=conversation_title[:120] or None,
                            turn_id=turn.turn_id,
                            turn_revision=turn.revision,
                            project_id=custom_project_id,
                            quote=summary,
                            verification_status="unverified",
                        ),
                        created_at=now,
                        updated_at=now,
                    )
                    self.store.save_memory_with_db(db, item)
                    receipts.append(
                        MemorySaveReceipt(
                            receipt_id=str(uuid4()),
                            action="saved",
                            memory_id=item.id,
                            scope=item.scope,
                            project_id=item.project_id,
                            category=item.category,
                            summary=item.summary,
                            message="已自动保存到记忆。",
                        )
                    )
        except Exception as exc:
            LOGGER.warning("Automatic memory save skipped: %s", type(exc).__name__)
            return []
        return receipts
