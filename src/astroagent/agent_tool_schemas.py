"""Pydantic input schemas for V2.7 Agent workspace, sandbox, and research schedule tools."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

AGENT_WORKSPACE_TOOL_NAMES = frozenset(
    {
        "workspace_list_files",
        "workspace_read_file",
        "workspace_search_files",
        "workspace_create_file",
        "workspace_edit_file",
        "workspace_apply_patch",
        "workspace_file_diff",
        "workspace_restore_version",
    }
)

AGENT_SANDBOX_TOOL_NAMES = frozenset(
    {
        "sandbox_capabilities",
        "sandbox_execute",
        "sandbox_run_notebook",
    }
)

AGENT_SCHEDULE_TOOL_NAMES = frozenset(
    {
        "propose_research_schedule",
    }
)

AGENT_PLAN_TOOL_NAMES = frozenset(
    {
        "update_plan",
    }
)

AGENT_V27_TOOL_NAMES = (
    AGENT_WORKSPACE_TOOL_NAMES
    | AGENT_SANDBOX_TOOL_NAMES
    | AGENT_SCHEDULE_TOOL_NAMES
    | AGENT_PLAN_TOOL_NAMES
)


class WorkspaceListFilesQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prefix: str = Field(
        default="",
        max_length=160,
        description=(
            "可选目录前缀，例如 scripts/、data/processed/ 或 results/；留空列出全部工作区文件。"
        ),
    )


class WorkspaceReadFileQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: str | None = Field(default=None, max_length=64, description="工作区文件 ID。")
    path: str | None = Field(
        default=None, max_length=240, description="工作区相对路径，与 file_id 二选一。"
    )
    version: int | None = Field(default=None, ge=1, description="可选历史版本号；默认读取最新版。")
    start_line: int | None = Field(default=None, ge=1, description="起始行号（1 起）。")
    end_line: int | None = Field(default=None, ge=1, description="结束行号（含）。")


class WorkspaceSearchFilesQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=200, description="搜索文件名或文本关键词。")


class WorkspaceCreateFileQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(
        ...,
        min_length=1,
        max_length=240,
        description=(
            "新建相对路径（建议放于 scripts/、notebooks/、results/、data/processed/ 等目录）。"
        ),
    )
    content: str = Field(default="", max_length=500_000, description="完整文件内容。")
    summary: str = Field(default="", max_length=200, description="简短变更说明。")


class WorkspaceEditFileQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(..., min_length=1, max_length=240, description="目标文件相对路径。")
    content: str = Field(default="", max_length=500_000, description="更新后的完整文件内容。")
    expected_version: int | None = Field(
        default=None, ge=0, description="乐观锁期望版本号，避免覆盖并发修改。"
    )
    summary: str = Field(default="", max_length=200, description="变更摘要。")


class WorkspaceApplyPatchQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: str | None = Field(default=None, max_length=64, description="目标文件 ID。")
    path: str | None = Field(
        default=None, max_length=240, description="目标相对路径，与 file_id 二选一。"
    )
    expected_version: int = Field(..., ge=1, description="期望当前版本号。")
    old_text: str = Field(
        ..., min_length=1, max_length=200_000, description="文件中需被替换的原文片段。"
    )
    new_text: str = Field(default="", max_length=200_000, description="替换后的新文本片段。")
    summary: str = Field(default="", max_length=200, description="补丁说明。")


class WorkspaceFileDiffQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: str = Field(..., min_length=1, max_length=64, description="工作区文件 ID。")
    from_version: int = Field(default=0, ge=0, description="起始版本号（0 表示空内容）。")
    to_version: int = Field(..., ge=1, description="目标版本号。")


class WorkspaceRestoreVersionQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: str = Field(..., min_length=1, max_length=64, description="工作区文件 ID。")
    target_version: int = Field(..., ge=1, description="要恢复的历史版本号（将创建新版本）。")
    expected_version: int | None = Field(default=None, ge=1, description="可选乐观锁当前版本。")
    summary: str = Field(default="", max_length=200, description="恢复说明。")


class SandboxCapabilitiesQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SandboxExecuteToolQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Literal["python", "r", "c", "cpp", "fortran"] = Field(
        default="python", description="运行语言环境（均在无网隔离容器执行）。"
    )
    code: str = Field(
        default="",
        max_length=120_000,
        description=(
            "完整可执行源码；若留空且指定已存在于工作区的 entry_path，则直接运行该工作区脚本。"
        ),
    )
    entry_path: str = Field(
        default="",
        max_length=240,
        description=(
            "可选工作区脚本路径，如 scripts/analyze.py（提供 code 时会先保存，"
            "留空 code 时直接运行该已有脚本）。"
        ),
    )
    input_file_ids: list[str] = Field(
        default_factory=list,
        max_length=12,
        description="挂载到只读 /input 目录的工作区文件 ID 列表。",
    )
    input_paths: list[str] = Field(
        default_factory=list,
        max_length=12,
        description=(
            "挂载到只读 /input/<文件名> 目录的工作区相对路径列表，例如 ['data/"
            "queries/gaia_dr4_step2.csv']。"
        ),
    )
    save_outputs: bool = Field(
        default=True, description="是否将 /output 生成的文件自动归档到工作区。"
    )


class SandboxRunNotebookQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(
        default="",
        max_length=180_000,
        description=(
            "nbformat v4 JSON 格式的 Jupyter Notebook 内容；留空时直接运行 "
            "entry_path 指向的已有 notebook。"
        ),
    )
    entry_path: str = Field(
        default="notebooks/analysis.ipynb",
        max_length=240,
        description="保存到工作区或待执行的 notebook 路径。",
    )
    input_file_ids: list[str] = Field(
        default_factory=list,
        max_length=12,
        description="挂载到只读 /input 的工作区文件 ID 列表。",
    )
    input_paths: list[str] = Field(
        default_factory=list,
        max_length=12,
        description="挂载到只读 /input/<文件名> 的工作区相对路径列表。",
    )
    save_outputs: bool = Field(default=True, description="是否保存执行后的 notebook 与输出文件。")


class ProposeResearchScheduleQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=120, description="定时研究任务标题。")
    cadence: Literal["once", "daily", "weekly", "monthly"] = Field(
        default="weekly", description="周期频率。"
    )
    timezone: str = Field(
        default="Asia/Shanghai", max_length=64, description="IANA 时区名称，如 Asia/Shanghai。"
    )
    hour: int = Field(default=9, ge=0, le=23, description="触发小时（0-23）。")
    minute: int = Field(default=0, ge=0, le=59, description="触发分钟（0-59）。")
    weekday: int | None = Field(
        default=0, ge=0, le=6, description="weekly 时星期几（0=周一 .. 6=周日）。"
    )
    day_of_month: int | None = Field(
        default=1, ge=1, le=28, description="monthly 时每月几号（1-28）。"
    )
    sources: list[str] = Field(
        default_factory=lambda: ["ads"],
        max_length=8,
        description="监听来源列表，如 ['ads', 'gaia', 'catalogs']。",
    )
    query_spec: dict = Field(
        default_factory=dict,
        description="结构化检索或监控条件（如 query、target、filters）。",
    )
    output_template: Literal["literature_digest", "catalog_monitor", "research_report"] = Field(
        default="literature_digest", description="自动生成报告模板。"
    )
    channels: list[str] = Field(
        default_factory=lambda: ["in_app"],
        max_length=4,
        description="交付通知渠道，如 ['in_app', 'email']。",
    )


class UpdatePlanStepInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1, max_length=40, description="步骤稳定标识，例如 s1、s2。")
    title: str = Field(..., min_length=1, max_length=160, description="简短明确的阶段目标描述。")
    status: Literal["pending", "running", "completed", "failed", "skipped"] = Field(
        default="pending",
        description=(
            "步骤当前状态：pending（待执行）、running（进行中）、"
            "completed（已完成）、failed（失败）、skipped（跳过）。"
        ),
    )
    expected_output: str = Field(default="", max_length=240, description="可选预期产出说明。")

    @field_validator("status", mode="before")
    @classmethod
    def _normalize_status(cls, value: object) -> object:
        if isinstance(value, str):
            low = value.strip().lower()
            if low in ("in_progress", "active", "working"):
                return "running"
            if low in ("done", "finished", "success", "succeeded"):
                return "completed"
            if low in ("todo", "queued", "waiting"):
                return "pending"
            if low in ("error",):
                return "failed"
            return low
        return value


class UpdatePlanQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(
        default="执行计划",
        min_length=1,
        max_length=120,
        description="计划标题或阶段总览（简短清晰）。",
    )
    steps: list[UpdatePlanStepInput] = Field(
        ...,
        min_length=2,
        max_length=12,
        description="按执行顺序排列的完整步骤清单；每次更新传入完整列表并同步最新 status。",
    )
