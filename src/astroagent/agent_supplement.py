"""Quick, independent acknowledgments for user steering during a running task."""

from __future__ import annotations

import threading
from contextlib import nullcontext
from contextvars import copy_context

from langchain_core.messages import HumanMessage, SystemMessage

from astroagent.agent_runtime_hooks import active_run_hooks
from astroagent.config import Settings
from astroagent.model_client import chat_model, invoke_model
from astroagent.trace_runtime import TraceRecorder, extract_message_usage
from astroagent.usage import account_usage

REPLY_WAIT_SECONDS = 8.0
# Supplemental replies are tiny concurrent model requests, not separate agent tasks.
# Reserve only a small number of connections; the fallback still confirms receipt.
_reply_slots = threading.BoundedSemaphore(2)

FALLBACK_REPLY = (
    "收到你的补充信息。即时模型回复暂未返回，"
    "当前已完成的结果会保留，未开始的步骤会按补充要求重新调整。"
)


def _reply_from_model(snapshot, text: str, auth_store, principal) -> str:
    settings = Settings().for_model(snapshot.model, user_id=principal["id"] if principal else None)
    bounded = settings.model_copy(
        update={
            "llm_timeout_seconds": min(settings.llm_timeout_seconds, 4.0),
            "llm_read_timeout_seconds": 4.0,
        }
    )
    # No tools or prior conversation/private reasoning are supplied. Only
    # the original user task and recorded step states support a truthful reply.
    recent_steps = "\n".join(f"- {step.title[:120]}：{step.status}" for step in snapshot.steps[-8:])
    recorded_progress = next(
        (
            str(event.payload.get("label") or event.summary)[:300]
            for event in reversed(getattr(snapshot, "events", []))
            if event.type == "step.progress"
        ),
        "暂无更详细的实时状态",
    )
    system = (
        "你是正在执行用户任务的科研助手。用户在任务途中发来一条补充消息。"
        "请立刻直接回应这条消息，不要重复最终报告，不调用工具。"
        "若是新的要求，明确你将如何调整接下来尚未执行的工作；"
        "若是问题，优先用已有信息给出简短答案，未知的事情如实说明。"
        "系统提供的步骤状态是唯一执行依据；不能谎称已完成、伪造进度或猜测等待原因。"
        "正在执行的步骤可能尚未结束，不承诺中断或撤销。"
        "无需宣布任何未发生的操作。回答用用户的语言，1至3句。"
    )
    context = (
        f"原任务：{snapshot.goal[:1200]}\n"
        f"任务状态：{snapshot.state}\n"
        f"最近已记录的可见进度（可能仍在等待响应）：{recorded_progress}\n"
        f"最近已记录的步骤（未列出不代表已执行）：\n{recent_steps or '尚无工具执行记录'}\n"
        f"用户补充：{text}"
    )
    with account_usage(auth_store, principal) if auth_store is not None else nullcontext():
        model = chat_model(bounded, max_tokens=320, parallel=False)
        hooks = active_run_hooks.get()
        if hooks is not None:
            trace = TraceRecorder(conversation_id=hooks.conversation_id, turn_id=hooks.run_id)
            sid, start, mono = trace.start_span(kind="model", name="回应补充")
        result = invoke_model(model, [SystemMessage(content=system), HumanMessage(content=context)])
        if hooks is not None:
            usage = extract_message_usage(
                result, provider=bounded.model_protocol, model=bounded.deepseek_model
            )
            span = trace.record_span(
                span_id=sid,
                started_at=start,
                started_mono=mono,
                kind="model",
                name="回应补充",
                status="ok",
                usage=usage,
                model=usage.model,
                provider=usage.provider,
                transport="internal",
            )
            hooks.add_reply_span(span.model_dump(mode="json", exclude_none=True))
    body = result.content
    if isinstance(body, str) and body.strip() and not result.tool_calls:
        return body.strip()[:600]
    return FALLBACK_REPLY


def supplement_reply(snapshot, text: str, auth_store=None, principal=None) -> str:
    """Bound only the short acknowledgment, never the user's substantive task."""
    if not _reply_slots.acquire(blocking=False):
        return FALLBACK_REPLY
    done = threading.Event()
    result: list[str] = []

    def ask_model():
        try:
            result.append(_reply_from_model(snapshot, text, auth_store, principal))
        except Exception:
            result.append(FALLBACK_REPLY)
        finally:
            _reply_slots.release()
            done.set()

    ctx = copy_context()
    try:
        threading.Thread(
            target=lambda: ctx.run(ask_model), name="agent-supplement-model", daemon=True
        ).start()
    except Exception:
        _reply_slots.release()
        return FALLBACK_REPLY
    return result[0] if done.wait(REPLY_WAIT_SECONDS) and result else FALLBACK_REPLY
