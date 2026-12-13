"""Direct chat paper operations with explicit action and exact user content."""

import json
import re
from contextvars import ContextVar

from pydantic import ValidationError

from astroagent.errors import ServiceError
from astroagent.paper_schemas import PaperHandoffApplyRequest, PaperHandoffCreateRequest

paper_request_runner = ContextVar("paper_request_runner", default=None)


async def apply_paper_command(request, paper_id, payload):
    from astroagent.api.papers import apply_paper_handoff, create_paper_from_research

    if paper_id is None:
        result = await create_paper_from_research(request, payload)
        return {
            "status": "created",
            "title": result.paper.title,
            "url": f"/papers/{result.paper.id}",
        }
    result = await apply_paper_handoff(request, paper_id, payload)
    return {"status": "applied", "message": result.message, "url": f"/papers/{result.paper_id}"}


def execute_paper_command(agent, message, project_id):
    command = re.fullmatch(r"\s*(编辑论文|创建论文)《([^》\n]+)》\s*\n\s*(\{[\s\S]*\})\s*", message)
    if not command:
        return {
            "status": "missing_paper_scope",
            "message": "请在本轮写明论文标题、操作、文件和实际内容。"
            "格式：编辑论文《标题》，下一行给出 JSON（action、target_file 和相应内容）；"
            "也可在论文协作页面直接编辑。",
        }
    runner = paper_request_runner.get()
    if runner is None:
        raise ServiceError(503, "paper_execution_unavailable", "当前无法执行论文操作。")
    try:
        fields = json.loads(command.group(3))
        if not isinstance(fields, dict) or any(k.startswith("ai_") for k in fields):
            raise ValueError("invalid fields")
        title = command.group(2)
        if command.group(1) == "创建论文":
            if set(fields) - set(PaperHandoffCreateRequest.model_fields) or any(
                key in fields for key in ("title", "project_id")
            ):
                raise ValueError("invalid fields")
            if fields.get("plot_run_id") and fields.get("plot_project_id") != project_id:
                raise ValueError("plot scope mismatch")
            payload = PaperHandoffCreateRequest.model_validate(
                {**fields, "title": title, "project_id": project_id}
            )
            return runner(None, payload)
        if "target_file" not in fields or set(fields) - set(PaperHandoffApplyRequest.model_fields):
            raise ValueError("missing target file or unknown field")
        if fields.get("plot_run_id") and fields.get("plot_project_id") != project_id:
            raise ValueError("plot scope mismatch")
        payload = PaperHandoffApplyRequest.model_validate(fields)
    except (ValueError, RecursionError, ValidationError) as exc:
        raise ServiceError(
            422, "paper_command_invalid", "请提供有效的论文操作、目标文件及完整内容。"
        ) from exc
    matches = [
        paper
        for paper in agent.store.list_papers(agent.user, scope="all").papers
        if paper.title == title
    ]
    if len(matches) != 1:
        raise ServiceError(422, "paper_scope_ambiguous", "找不到唯一匹配的协作论文，未写入。")
    return runner(matches[0].id, payload)
