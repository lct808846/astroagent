"""Translate real tool invocations inside AstroAgent._run into V2.7 timeline events."""

from __future__ import annotations

import difflib
import json
from typing import Any

from astroagent.schemas import (
    GaiaQueryResult,
    LiteratureSearchResult,
    QueryResult,
)
from astroagent.table_schemas import VizierQueryResult

TOOL_TITLE_MAP: dict[str, tuple[str, str]] = {
    "query_simbad": ("tool", "查询 SIMBAD"),
    "query_gaia": ("tool", "查询 Gaia DR4"),
    "query_vizier": ("tool", "查询 VizieR"),
    "search_ads": ("tool", "检索 ADS 文献"),
    "search_web": ("tool", "联网搜索"),
    "fetch_web_page": ("tool", "阅读网页"),
    "astronomy_calculator": ("tool", "天文物理计算"),
    "load_skill": ("tool", "加载专业技能"),
    "create_presentation": ("sandbox", "生成 PPT 演示文稿"),
    "create_document": ("sandbox", "生成 Word / PDF 报告"),
    "create_spreadsheet": ("sandbox", "生成 Excel 工作簿"),
    "explore_ads_citations": ("tool", "追踪 ADS 引文链"),
    "search_personal_literature": ("tool", "检索个人文献库"),
    "save_literature": ("tool", "保存文献条目"),
    "list_project_tables": ("tool", "查看项目数据表"),
    "prepare_table_analysis": ("tool", "分析数据表"),
    "prepare_scientific_plot": ("tool", "生成科研绘图"),
    "prepare_nbody_simulation": ("compute", "规划/提交 N 体模拟"),
    "get_database_overview": ("tool", "查看数据库总览"),
    "query_database_catalogs": ("tool", "查询共享星表"),
    "query_image_library": ("tool", "检索天文图像库"),
    "list_collaborative_papers": ("tool", "查看协作论文"),
    "inspect_collaborative_paper": ("file", "读取协作论文"),
    "prepare_paper_handoff": ("file", "编辑协作论文手稿"),
}


def _args_to_dict(arguments: Any) -> dict[str, Any]:
    if isinstance(arguments, dict):
        return dict(arguments)
    if hasattr(arguments, "model_dump"):
        try:
            return arguments.model_dump(mode="json", exclude_none=True)
        except Exception:
            return {}
    return {}


def _infer_target_and_query(name: str, args: dict[str, Any]) -> tuple[str, str | None, str | None]:
    query_text: str | None = None
    code_text: str | None = None
    target = ""
    if name.startswith("workspace_"):
        target = str(args.get("path") or args.get("query") or args.get("file_id") or "")
    elif name in ("sandbox_execute", "sandbox_run_notebook"):
        language = "Jupyter" if name == "sandbox_run_notebook" else "Python"
        target = str(args.get("entry_path") or args.get("language") or language)
        code_text = str(args.get("code") or "")[:24000]
    elif name == "query_simbad":
        target = str(args.get("object_name") or args.get("identifier") or "")
        query_text = f"SIMBAD object={target}" if target else None
    elif name == "query_gaia":
        mode = str(args.get("mode") or "cone")
        if mode == "source_id":
            target = f"source_id {args.get('source_id', '')}".strip()
        else:
            ra = args.get("ra_deg")
            dec = args.get("dec_deg")
            rad = args.get("radius_arcmin")
            target = (
                f"({ra}, {dec}) r={rad}′"
                if ra is not None and dec is not None
                else f"Gaia {args.get('release', 'DR4')} 视场查询"
            )
        query_text = json.dumps(args, ensure_ascii=False, indent=2)
    elif name == "query_vizier":
        cat = str(args.get("catalog") or args.get("catalog_id") or "")
        obj = str(args.get("object_name") or "")
        target = f"{cat} {obj}".strip()
        query_text = json.dumps(args, ensure_ascii=False, indent=2)
    elif name in ("search_ads", "explore_ads_citations", "search_personal_literature"):
        q = str(args.get("query") or args.get("bibcode") or "")
        target = q[:120]
        query_text = q or None
    elif name == "search_web":
        q = str(args.get("query") or "")
        dom = str(args.get("domain") or "").strip()
        target = f"{q} ({dom})" if dom else q
        query_text = target or None
    elif name == "fetch_web_page":
        u = str(args.get("url") or "")
        target = u[:120]
        query_text = u or None
    elif name == "astronomy_calculator":
        op = str(args.get("operation") or "")
        target = op or "天文物理计算"
        query_text = json.dumps(args, ensure_ascii=False, indent=2)
    elif name == "load_skill":
        sid = str(args.get("skill_id") or "")
        target = sid or "技能清单"
    elif name in ("create_presentation", "create_document", "create_spreadsheet"):
        target = str(args.get("filename") or args.get("title") or name)
    elif name == "prepare_scientific_plot":
        target = str(args.get("title") or args.get("engine") or "科研图")
        script = args.get("script")
        if isinstance(script, str) and script.strip():
            code_text = script
    elif name == "prepare_nbody_simulation":
        target = str(args.get("name") or args.get("engine") or "N 体模拟")
        query_text = json.dumps(
            {k: v for k, v in args.items() if k != "particles"},
            ensure_ascii=False,
            indent=2,
        )
    elif name == "prepare_table_analysis":
        target = str(args.get("operation") or args.get("dataset_id") or "数据表分析")
        query_text = json.dumps(args, ensure_ascii=False, indent=2)
    elif name == "query_database_catalogs":
        sql_stmt = args.get("statement") or args.get("sql")
        target = str(args.get("catalog_id") or args.get("action") or "共享星表")
        if isinstance(sql_stmt, str) and sql_stmt.strip():
            query_text = sql_stmt
        else:
            query_text = json.dumps(args, ensure_ascii=False, indent=2)
    elif name in ("inspect_collaborative_paper", "prepare_paper_handoff"):
        target = str(args.get("path") or args.get("paper_id") or args.get("title") or "论文")
    else:
        for candidate in (
            "title",
            "name",
            "query",
            "path",
            "dataset_id",
            "catalog_id",
            "object_name",
        ):
            val = args.get(candidate)
            if isinstance(val, str) and val.strip():
                target = val.strip()[:120]
                break
    return target[:200], query_text, code_text


def build_step_started_event(
    *,
    step_id: str,
    name: str,
    entry: Any,
    arguments: Any,
    attempt: int = 1,
) -> dict[str, Any]:
    args = _args_to_dict(arguments)
    default_kind, default_title = TOOL_TITLE_MAP.get(
        name, ("tool", getattr(entry, "title", None) or name)
    )
    if name == "query_gaia":
        default_title = f"查询 Gaia {args.get('release', 'DR4')}"
    if getattr(entry, "source", None) == "external_mcp":
        default_title = f"外部 MCP · {getattr(entry, 'title', name)}"
    target, query_text, code_text = _infer_target_and_query(name, args)
    return {
        "type": "step_started",
        "step_id": step_id,
        "attempt": attempt,
        "kind": default_kind,
        "action": name,
        "title": default_title,
        "target": target,
        "tool_version": getattr(entry, "protocol_version", None) or "",
        "arguments": args,
        "query_text": query_text,
        "code_text": code_text,
    }


def _unified_diff(before: str, after: str, path: str) -> tuple[str, int, int]:
    lines_a = before.splitlines(keepends=True)
    lines_b = after.splitlines(keepends=True)
    diff_lines = list(
        difflib.unified_diff(lines_a, lines_b, fromfile=f"a/{path}", tofile=f"b/{path}", n=3)
    )
    added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    return "".join(diff_lines), added, removed


def build_step_finished_events(
    *,
    step_id: str,
    name: str,
    started_event: dict[str, Any],
    duration_ms: int,
    new_spans: list[Any],
    new_messages: list[Any],
    new_results: list[Any],
    new_plots: list[Any],
    new_nbodies: list[Any],
    new_tables: list[Any],
    new_lit_receipts: list[Any],
    attempt: int = 1,
) -> list[dict[str, Any]]:
    """Build step_completed/step_failed + optional artifact_created events from real outputs."""
    span = new_spans[-1] if new_spans else None
    if span is not None:
        span.step_id = step_id
        span.attempt = attempt

    msg_payload: dict[str, Any] = {}
    if new_messages:
        raw_content = getattr(new_messages[-1], "content", None)
        if isinstance(raw_content, str):
            try:
                parsed = json.loads(raw_content)
                if isinstance(parsed, dict):
                    msg_payload = parsed
            except ValueError:
                pass

    failed = False
    error_code: str | None = None
    error_message: str | None = None
    result_count: int | None = span.result_count if span is not None else None
    truncated: bool | None = span.truncated if span is not None else None
    result_ref: dict[str, str] | None = span.result_ref if span is not None else None
    trace_span_id: str | None = span.span_id if span is not None else None
    sources: list[dict[str, str]] = []
    result_summary: str | None = None
    query_text: str | None = started_event.get("query_text")
    code_text: str | None = started_event.get("code_text")
    stdout_excerpt: str | None = None
    stderr_excerpt: str | None = None
    diff_text: str | None = None
    diff_stats: dict[str, int] | None = None
    artifacts: list[dict[str, Any]] = []

    if span is not None and span.status in ("error", "interrupted", "cancelled"):
        failed = True
        error_code = span.error_code
    status_str = str(msg_payload.get("status") or "").lower()
    if status_str in ("error", "rejected", "validation_error", "failed", "policy_denied"):
        failed = True
        error_code = error_code or str(msg_payload.get("code") or status_str)
        error_message = str(msg_payload.get("message") or msg_payload.get("error") or "") or None

    if (
        name.startswith("sandbox_")
        or name in ("create_presentation", "create_document", "create_spreadsheet")
    ) and msg_payload.get("exit_code") is not None:
        raw_stdout = str(msg_payload.get("stdout") or "").strip()
        raw_stderr = str(msg_payload.get("stderr") or "").strip()
        if raw_stdout:
            stdout_excerpt = raw_stdout[:4000]
        if raw_stderr:
            stderr_excerpt = raw_stderr[:4000]
        outputs_list = msg_payload.get("outputs")
        out_count = len(outputs_list) if isinstance(outputs_list, list) else 0
        if not failed and name == "create_presentation":
            fname = str(msg_payload.get("filename") or "presentation.pptx")
            scount = msg_payload.get("slide_count")
            result_summary = f"已生成 {fname}" + (f"（{scount} 页）" if scount else "")
        elif not failed and name in ("create_document", "create_spreadsheet"):
            fname = str(msg_payload.get("filename") or "")
            result_summary = f"已生成 {fname}" + (
                f"（共 {out_count} 个文件）" if out_count > 1 else ""
            )
        else:
            result_summary = f"Exit {msg_payload['exit_code']}" + (
                f" · 生成 {out_count} 个产物" if out_count else ""
            )
        if failed:
            error_message = str(raw_stderr or error_message or result_summary)[:1000]
            if error_message.strip():
                result_summary = error_message.strip().splitlines()[-1][:160]
    elif name == "astronomy_calculator" and not failed and status_str == "success":
        op = str(msg_payload.get("operation") or "")
        result_summary = f"已完成 {op} 精确计算" if op else "计算完成"
    elif name == "load_skill" and not failed and status_str == "success":
        title = str(msg_payload.get("title") or "")
        result_summary = (
            f"已载入技能《{title}》"
            if title
            else f"已列出 {len(msg_payload.get('skills') or [])} 项内置技能"
        )
    if name.startswith("workspace_") and not failed and status_str == "success":
        if "added_lines" in msg_payload:
            diff_stats = {
                "added": int(msg_payload.get("added_lines") or 0),
                "removed": int(msg_payload.get("removed_lines") or 0),
            }
        if msg_payload.get("path"):
            result_ref = {"type": "workspace", "path": str(msg_payload["path"])}
    if name == "search_web" and not failed:
        web_items = msg_payload.get("results")
        if isinstance(web_items, list):
            result_count = len(web_items)
            result_summary = (
                f"找到 {len(web_items)} 条网页结果" if web_items else "未找到匹配网页结果"
            )
            sources = [
                {
                    "label": str(it.get("domain") or it.get("title") or "Web")[:48],
                    "url": str(it.get("url") or ""),
                }
                for it in web_items[:8]
                if isinstance(it, dict) and it.get("url")
            ]
    elif name == "fetch_web_page" and not failed and status_str == "success":
        page_title = str(msg_payload.get("title") or msg_payload.get("domain") or "网页")
        char_count = int(msg_payload.get("char_count") or 0)
        result_summary = f"已读取《{page_title[:40]}》" + (
            f"（{char_count} 字符）" if char_count else ""
        )
        page_url = str(msg_payload.get("url") or "")
        if page_url:
            sources = [{"label": page_title[:48], "url": page_url}]
    if new_results:
        res = new_results[-1]
        if getattr(res, "error", None) is not None and res.status != "not_found":
            failed = True
            error_code = res.error.code
            error_message = res.error.message
        if isinstance(res, LiteratureSearchResult):
            result_count = res.returned_count
            truncated = bool(res.has_more)
            result_summary = f"返回 {res.returned_count} 篇文献（命中 {res.total_found}）"
            sources = [
                {"label": p.bibcode or (p.title or "ADS")[:48], "url": p.source.url}
                for p in res.papers[:8]
            ]
        elif isinstance(res, GaiaQueryResult):
            result_count = res.returned_count
            truncated = bool(res.truncated)
            result_summary = f"返回 {res.returned_count} 行 {res.release} 记录" + (
                "（已截断）" if res.truncated else ""
            )
            if res.adql:
                query_text = res.adql
            sources = [{"label": f"{res.release} Archive", "url": res.source.url}]
        elif isinstance(res, VizierQueryResult):
            result_count = res.returned_count
            truncated = bool(res.truncated)
            result_summary = f"返回 {res.returned_count} 行 VizieR 记录"
            sources = [{"label": f"VizieR {res.catalog_id}", "url": res.source.url}]
        elif isinstance(res, QueryResult):
            if res.status == "success":
                identifier = (res.data.main_id if res.data else None) or res.object_name
                result_summary = f"已解析 {identifier}"
                sources = [{"label": identifier or "SIMBAD", "url": res.source.url}]
            elif res.status == "not_found":
                result_summary = "SIMBAD 未匹配到该天体"

        if res.status == "error":
            result_count = None
            truncated = None
            result_summary = error_message or "查询失败，未取得数据。"
            sources = []
        elif res.status == "not_found" and isinstance(res, GaiaQueryResult):
            result_summary = f"{res.release} 查询完成，无匹配记录"
            failed = False
            error_message = error_code = None
    if new_plots:
        plot = new_plots[-1]
        engine = getattr(plot, "engine", "python")
        ext = "plt" if engine == "gnuplot" else "py"
        script_text = getattr(plot, "script", "") or ""
        title = getattr(plot, "title", None) or f"plot.{ext}"
        path = f"figures/plot_{step_id}.{ext}"
        if script_text:
            code_text = script_text
            dtext, added, removed = _unified_diff("", script_text, path)
            diff_text = dtext
            diff_stats = {"added": added, "removed": removed}
            artifacts.append(
                {
                    "kind": "diff",
                    "path": path,
                    "title": f"绘图脚本 · {title}",
                    "mime_type": "text/x-python" if ext == "py" else "text/plain",
                    "diff_text": dtext,
                    "before_content": "",
                    "after_content": script_text,
                    "added_lines": added,
                    "removed_lines": removed,
                    "source_ref": {"type": "plot", "step_id": step_id},
                }
            )
        result_summary = result_summary or f"已生成 {engine} 绘图方案：{title}"

    if name == "prepare_nbody_simulation":
        if status_str == "not_submitted":
            result_summary = "仅生成参数方案，未提交计算任务"
        elif msg_payload.get("task_id"):
            result_ref = {"type": "compute", "id": str(msg_payload["task_id"])}
            result_summary = {
                "queued": "已提交计算任务，正在排队",
                "running": "计算任务正在运行",
                "succeeded": "计算任务已完成",
                "cancelling": "计算任务正在取消",
                "cancelled": "计算任务已取消",
                "interrupted": "计算任务已中断",
                "failed": "计算任务失败",
            }.get(status_str, "已返回计算任务回执，请查看任务状态")
            if status_str in {"cancelled", "interrupted"}:
                failed = True
                error_code = error_code or status_str
        elif status_str == "error":
            result_summary = error_message or "提交计算任务失败"

    if new_nbodies:
        nbody = new_nbodies[-1]
        result_summary = (
            result_summary
            or f"已准备 {getattr(nbody, 'engine', 'rebound')} 模拟：{getattr(nbody, 'name', '')}"
        )

    if new_tables:
        tbl = new_tables[-1]
        result_summary = result_summary or f"已完成数据表分析：{getattr(tbl, 'operation', '')}"

    if new_lit_receipts:
        rec = new_lit_receipts[-1]
        result_summary = result_summary or f"已处理文献：{(getattr(rec, 'title', None) or '')[:60]}"

    if name in {"search_web", "fetch_web_page"} and msg_payload.get("reused_from_turn"):
        result_summary = (
            "已复用本轮检索结果，未再次请求"
            if not failed
            else "已复用本轮失败记录，未重复请求该来源"
        )

    if name in {"search_ads", "explore_ads_citations"} and msg_payload.get("reused_from_turn"):
        result_summary = "已复用相同 ADS 查询的真实结果，未再次请求"
        if type(msg_payload.get("returned_count")) is int:
            result_count = msg_payload["returned_count"]
        truncated = msg_payload.get("has_more")
    if msg_payload.get("reused_from_checkpoint"):
        result_summary = "已沿用中断前完成的结果"
    if not result_summary and msg_payload:
        if isinstance(msg_payload.get("summary"), str) and msg_payload["summary"].strip():
            result_summary = msg_payload["summary"].strip()[:160]
        elif isinstance(msg_payload.get("message"), str) and msg_payload["message"].strip():
            result_summary = msg_payload["message"].strip()[:160]
        elif result_count is not None:
            result_summary = f"返回 {result_count} 条结果"
        elif not failed:
            result_summary = "已完成"

    events: list[dict[str, Any]] = []
    for art in artifacts:
        events.append({"type": "artifact_created", "step_id": step_id, "attempt": attempt, **art})

    events.append(
        {
            "type": "step_failed" if failed else "step_completed",
            "step_id": step_id,
            "attempt": attempt,
            "duration_ms": max(0, int(duration_ms)),
            "result_summary": result_summary,
            "result_count": result_count,
            "truncated": truncated,
            "query_text": query_text,
            "code_text": code_text,
            "stdout_excerpt": stdout_excerpt,
            "stderr_excerpt": stderr_excerpt,
            "diff_text": diff_text,
            "diff_stats": diff_stats,
            "sources": sources,
            "result_ref": result_ref,
            "trace_span_id": trace_span_id,
            "error_code": error_code,
            "error_message": error_message,
        }
    )
    return events
