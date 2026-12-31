"""Public-facing failure projections. Never use tool/model error prose as UI copy."""

from __future__ import annotations

from astroagent.agent_schemas import (
    AgentEvent,
    AgentRunSnapshot,
    AgentRunSummary,
    AgentStep,
    ConversationTimelineResponse,
)
from astroagent.conversation_schemas import Turn


# Structured error codes are control data, not natural-language intent routing.
# Unrecognized diagnostic text must not cross this boundary.
def failure_message(code: str | None, action: str = "") -> str:
    key = str(code or "").lower()
    if key in {"simbad_timeout", "simbad_unavailable"}:
        return (
            "目标名称解析暂时不可用，未取得数据。"
            if action == "query_vizier"
            else "SIMBAD 暂时不可用，未取得数据。"
        )
    if key == "skill_not_found":
        return "所选技能不可用。"
    if key == "vizier_object_unresolved":
        return "未能解析目标坐标。"
    if key in {"policy_denied", "forbidden", "permission_denied", "unauthorized"}:
        return "当前操作未获授权。"
    if "rate_limit" in key or "quota" in key:
        return "服务请求暂时受限，请稍后重试。"
    if "timeout" in key:
        return "服务响应超时，未完成操作。"
    if "not_found" in key:
        return "未找到匹配结果。"
    if key == "run_resume_uncertain_write":
        return "上次写入结果尚未确认，请先查看现有记录，避免重复操作。"
    if key == "run_resume_uncertain_artifact":
        return "已保留上次的文件，但无法确认是否完整。请先查看成果，再补做缺失部分。"
    if key in {"interrupted", "generation_stopped", "cancelled", "lease_lost"}:
        return "操作已中断。"
    if key in {"validation_error", "invalid_arguments", "invalid_tool_arguments"}:
        return "操作参数未通过校验。"
    if action.startswith(("query_", "search_", "fetch_", "explore_")):
        return "查询未完成，未取得数据。"
    return "操作未完成，已保留可用结果。"


def public_event(event: AgentEvent) -> AgentEvent:
    payload = dict(event.payload)
    if event.type == "step.failed" or (
        event.type == "run.finished" and payload.get("error_message")
    ):
        label = failure_message(payload.get("error_code"), str(payload.get("action") or ""))
        payload.update(error_message=label, result_summary=label)
        for key in ("stderr_excerpt", "stdout_excerpt", "retry_reason"):
            payload.pop(key, None)
        return event.model_copy(update={"summary": label, "payload": payload})
    if event.type == "step.started" and payload.get("retry_reason"):
        payload["retry_reason"] = "正在重试。"
        return event.model_copy(update={"payload": payload})
    return event


def public_step(step: AgentStep) -> AgentStep:
    attempts = []
    for attempt in step.attempts:
        updates = {}
        if attempt.retry_reason:
            updates["retry_reason"] = "正在重试。"
        if attempt.status == "failed":
            label = failure_message(attempt.error_code, step.action)
            updates.update(
                error_message=label, result_summary=label, stderr_excerpt=None, stdout_excerpt=None
            )
        attempts.append(attempt.model_copy(update=updates) if updates else attempt)
    updates = {"attempts": attempts}
    if step.status == "failed":
        label = failure_message(step.error_code, step.action)
        updates.update(error_message=label, result_summary=label)
    return step.model_copy(update=updates)


def public_summary(run: AgentRunSummary) -> AgentRunSummary:
    return (
        run.model_copy(update={"error_message": failure_message(run.error_code)})
        if run.error_message
        else run
    )


def public_run(run: AgentRunSnapshot) -> AgentRunSnapshot:
    return run.model_copy(
        update={
            "error_message": failure_message(run.error_code) if run.error_message else None,
            "steps": [public_step(step) for step in run.steps],
            "events": [public_event(event) for event in run.events],
        }
    )


def public_timeline(timeline: ConversationTimelineResponse) -> ConversationTimelineResponse:
    return timeline.model_copy(
        update={
            "runs": [public_run(run) for run in timeline.runs],
            "legacy_turns": [
                trace.model_copy(update={"steps": [public_step(step) for step in trace.steps]})
                for trace in timeline.legacy_turns
            ],
        }
    )


def public_turn(turn: Turn) -> Turn:
    """Protect historical astronomical error messages without changing stored/model context."""
    response = turn.response
    turn_updates = {}
    if turn.error is not None:
        turn_updates["error"] = turn.error.model_copy(
            update={"message": failure_message(turn.error.code)}
        )
    if response is None:
        return turn.model_copy(update=turn_updates)
    updates = {}
    for field, action in (
        ("results", "query_simbad"),
        ("gaia_results", "query_gaia"),
        ("vizier_results", "query_vizier"),
        ("literature_results", "search_ads"),
    ):
        values = getattr(response, field)
        updates[field] = [
            row.model_copy(
                update={
                    "error": row.error.model_copy(
                        update={"message": failure_message(row.error.code, action)}
                    )
                }
            )
            if row.error is not None and row.status == "error"
            else row
            for row in values
        ]
    turn_updates["response"] = response.model_copy(update=updates)
    return turn.model_copy(update=turn_updates)
