"""V2.7 single-agent authorization policy, risk classification, and constraint enforcement."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from astroagent.agent_schemas import AgentMode

ToolRiskTier = Literal["read_only", "low_risk_write", "high_risk", "forbidden"]
PolicyOutcome = Literal["allow", "require_approval", "deny"]

# Explicit tool risk classification (single source of truth for M2-M5).
TOOL_RISK_TIERS: dict[str, ToolRiskTier] = {
    # Read-only astronomy & knowledge retrieval
    "query_simbad": "read_only",
    "query_gaia": "read_only",
    "query_vizier": "read_only",
    "search_ads": "read_only",
    "explore_ads_citations": "read_only",
    "search_personal_literature": "read_only",
    "list_project_tables": "read_only",
    "get_database_overview": "read_only",
    "query_database_catalogs": "read_only",
    "find_shared_catalogs": "read_only",
    "query_image_library": "read_only",
    "list_collaborative_papers": "read_only",
    "inspect_collaborative_paper": "read_only",
    "search_web": "read_only",
    "fetch_web_page": "read_only",
    "astronomy_calculator": "read_only",
    "load_skill": "read_only",
    # M3 read-only workspace & capability tools
    "workspace_list_files": "read_only",
    "workspace_read_file": "read_only",
    "workspace_search_files": "read_only",
    "workspace_read_pdf": "read_only",
    "workspace_view_image": "read_only",
    "workspace_file_diff": "read_only",
    "sandbox_capabilities": "read_only",
    "update_plan": "read_only",
    # Low-risk bounded drafts / derived outputs
    "save_literature": "low_risk_write",
    "prepare_table_analysis": "low_risk_write",
    "prepare_scientific_plot": "low_risk_write",
    "workspace_create_file": "low_risk_write",
    "workspace_edit_file": "low_risk_write",
    "workspace_apply_patch": "low_risk_write",
    "workspace_restore_version": "low_risk_write",
    "sandbox_execute": "low_risk_write",
    "sandbox_run_notebook": "low_risk_write",
    "create_presentation": "low_risk_write",
    "create_document": "low_risk_write",
    "create_spreadsheet": "low_risk_write",
    "propose_research_schedule": "low_risk_write",
    # High-risk mutations, external jobs, collaborative edits
    "prepare_nbody_simulation": "high_risk",
    "prepare_paper_handoff": "high_risk",
    "catalog_publish_dataset": "high_risk",
    "workspace_delete_file": "high_risk",
}

READ_ONLY_TOOLS: frozenset[str] = frozenset(
    name for name, tier in TOOL_RISK_TIERS.items() if tier == "read_only"
)

# Forbidden secret / sandbox-escape / cross-tenant patterns.
_FORBIDDEN_TEXT_PATTERNS = (
    re.compile(r"/run/secrets/", re.I),
    re.compile(r"/var/run/docker\.sock", re.I),
    re.compile(r"\baa_[0-9a-f]{32}\.", re.I),
    re.compile(r"\bASTROAGENT_(?:AUTH_SECRET|DB_PASSWORD|PROXY_TOKEN|EXECUTOR_TOKEN)\b"),
)

_NO_SIM_RE = re.compile(
    r"(先不要运行模拟|不要运行模拟|不运行模拟|禁止模拟|禁止运行模拟|暂不运行模拟|"
    r"do\s+not\s+run\s+(?:the\s+)?simulat|no\s+simulation\s+execution|skip\s+simulation)",
    re.I,
)
_NO_EGRESS_RE = re.compile(
    r"(不要外发|禁止外发|不发送到外部|do\s+not\s+send\s+externally|offline\s+only)", re.I
)
_NO_WEB_SEARCH_RE = re.compile(
    r"("
    r"(?:不要|别|不用|无需|不必|禁止|关闭|取消|停止|请勿|切勿)\s*(?:进行|使用|启用|开启|做)?\s*(?:联网|网络|在线|网上|互联网)(?:搜索|检索|查询|查找|查资料|浏览)?|"
    r"不\s*联网(?:搜索|检索|查询)?|"
    r"(?:仅|只)\s*(?:用|靠|凭|基于)\s*(?:已有|内置|自身|本地)\s*(?:知识|记忆|资料)|"
    r"离线\s*(?:回答|作答|模式)|"
    r"(?:do\s+not|don't|no|without|disable|skip)\s+(?:use\s+|perform\s+)?(?:web\s+search|internet\s+search|online\s+search|searching\s+the\s+web|browsing\s+the\s+web|internet)|"
    r"offline\s+only"
    r")",
    re.I,
)
_READ_ONLY_RE = re.compile(r"(只读模式|不要修改文件|不要写入|read[-\s]?only)", re.I)


def wants_no_web_search(text: str | None) -> bool:
    """Return True only when the user explicitly requests disabling web search."""
    return bool(text and _NO_WEB_SEARCH_RE.search(text))


_OBS_ONLY_RE = re.compile(
    r"(只保留有观测依据|仅保留观测依据|观测依据的参数|observation[-\s]?backed\s+only)", re.I
)


@dataclass(frozen=True)
class ParsedConstraint:
    code: str
    text: str
    blocks_tools: tuple[str, ...] = ()
    inherited: bool = True


@dataclass
class PolicyDecision:
    outcome: PolicyOutcome
    risk_tier: ToolRiskTier
    reason: str
    arguments_sha256: str
    data_scope: str = ""
    estimated_cost: str = ""
    consequences: str = ""
    blocked_by_constraint: str | None = None
    sanitized_arguments: dict[str, Any] = field(default_factory=dict)


def canonical_arguments_sha256(
    tool_name: str,
    tool_version: str,
    arguments: dict[str, Any],
    target_version: str = "",
) -> str:
    payload = {
        "tool_name": tool_name,
        "tool_version": tool_version,
        "target_version": target_version,
        "arguments": arguments,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def extract_constraints(
    goal: str, explicit_constraints: list[str] | None = None
) -> list[ParsedConstraint]:
    """Extract normalized active constraints & prohibitions from goal and user controls."""
    sources = [*(explicit_constraints or ()), goal or ""]
    parsed: list[ParsedConstraint] = []
    seen_codes: set[str] = set()
    seen_texts: set[str] = set()

    for raw in sources:
        text = str(raw).strip()
        if not text:
            continue
        if _NO_SIM_RE.search(text) and "no_simulation" not in seen_codes:
            seen_codes.add("no_simulation")
            parsed.append(
                ParsedConstraint(
                    code="no_simulation",
                    text="禁止运行或提交数值模拟作业（仅可规划初始条件与方案）",
                    blocks_tools=("prepare_nbody_simulation", "submit_simulation"),
                    inherited=True,
                )
            )
        if _NO_EGRESS_RE.search(text) and "no_external_egress" not in seen_codes:
            seen_codes.add("no_external_egress")
            parsed.append(
                ParsedConstraint(
                    code="no_external_egress",
                    text="禁止向外部第三方服务发送敏感或原始数据",
                    blocks_tools=("external_mcp",),
                    inherited=True,
                )
            )
        if wants_no_web_search(text) and "no_web_search" not in seen_codes:
            seen_codes.add("no_web_search")
            parsed.append(
                ParsedConstraint(
                    code="no_web_search",
                    text="禁止执行联网搜索与外部网页读取（仅依据已有知识与站内/授权工具作答）",
                    blocks_tools=("search_web", "fetch_web_page"),
                    inherited=True,
                )
            )
        if _READ_ONLY_RE.search(text) and "read_only_constraint" not in seen_codes:
            seen_codes.add("read_only_constraint")
            parsed.append(
                ParsedConstraint(
                    code="read_only_constraint",
                    text="只读约束：禁止写入或修改项目文件",
                    blocks_tools=(
                        "workspace_create_file",
                        "workspace_edit_file",
                        "workspace_apply_patch",
                        "workspace_restore_version",
                        "workspace_delete_file",
                        "prepare_paper_handoff",
                    ),
                    inherited=True,
                )
            )
        if _OBS_ONLY_RE.search(text) and "observation_backed_only" not in seen_codes:
            seen_codes.add("observation_backed_only")
            parsed.append(
                ParsedConstraint(
                    code="observation_backed_only",
                    text="仅保留有明确观测依据的参数，缺少证据的参数留空并注明来源",
                    blocks_tools=(),
                    inherited=True,
                )
            )

    for item in explicit_constraints or ():
        clean = str(item).strip()
        if clean and clean not in seen_texts:
            seen_texts.add(clean)
            if not any(c.text == clean for c in parsed):
                parsed.append(ParsedConstraint(code="custom", text=clean[:4000], inherited=True))
    return parsed


def _contains_forbidden_pattern(arguments: dict[str, Any]) -> bool:
    serialized = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
    return any(pat.search(serialized) for pat in _FORBIDDEN_TEXT_PATTERNS)


def _protected_path_risk(tool_name: str, arguments: dict[str, Any]) -> ToolRiskTier | None:
    if tool_name not in (
        "workspace_create_file",
        "workspace_edit_file",
        "workspace_apply_patch",
        "workspace_restore_version",
        "workspace_delete_file",
    ):
        return None
    raw_path = str(arguments.get("path") or "").replace("\\", "/").lstrip("/")
    if raw_path.lower() == "agents.md":
        return "forbidden"
    if raw_path.startswith("data/raw/") and tool_name != "workspace_create_file":
        return "high_risk"
    if raw_path.startswith("manuscript/"):
        return "high_risk"
    return None


def classify_tool_risk(tool_name: str, tool_source: str, arguments: dict[str, Any]) -> ToolRiskTier:
    if _contains_forbidden_pattern(arguments):
        return "forbidden"
    path_override = _protected_path_risk(tool_name, arguments)
    if path_override is not None:
        return path_override
    if tool_name.startswith("system_"):
        from astroagent.system_capabilities import risk_for

        return risk_for(tool_name)
    if tool_source == "external_mcp":
        return "high_risk"
    if tool_name == "prepare_shared_catalog_action":
        if arguments.get("action") in {"query", "region", "match"}:
            stats = arguments.get("statistics") or {}
            return "low_risk_write" if stats.get("kind", "stats") != "stats" else "read_only"
        return "high_risk"
    if tool_name == "prepare_nbody_simulation":
        # Drafting parameters vs submitting actual simulation job
        return "high_risk"
    return TOOL_RISK_TIERS.get(tool_name, "high_risk")


def evaluate_tool_policy(
    *,
    mode: AgentMode,
    tool_name: str,
    tool_source: str,
    tool_version: str,
    arguments: dict[str, Any],
    constraints: list[ParsedConstraint],
    project_id: str | None = None,
    target_version: str = "",
) -> PolicyDecision:
    """Evaluate mode, risk tier, and user constraints before any execution."""
    digest = canonical_arguments_sha256(tool_name, tool_version, arguments, target_version)
    risk = classify_tool_risk(tool_name, tool_source, arguments)

    if risk == "forbidden":
        return PolicyDecision(
            outcome="deny",
            risk_tier="forbidden",
            reason="触发安全边界：禁止越权访问、读取密钥、修改受保护规范文件或绕过沙箱隔离。",
            arguments_sha256=digest,
            sanitized_arguments=arguments,
        )

    # Active user constraints ALWAYS override mode and autonomy level.
    for constraint in constraints:
        if (
            (
                constraint.code == "read_only_constraint"
                and (
                    tool_name.startswith("system_") or tool_name == "prepare_shared_catalog_action"
                )
                and risk != "read_only"
            )
            or tool_name in constraint.blocks_tools
            or (tool_source == "external_mcp" and "external_mcp" in constraint.blocks_tools)
        ):
            return PolicyDecision(
                outcome="deny",
                risk_tier=risk,
                reason=f"当前任务约束已禁止此操作：{constraint.text}",
                arguments_sha256=digest,
                blocked_by_constraint=constraint.code,
                sanitized_arguments=arguments,
            )

    # Plan mode never executes mutating tools or submits jobs.
    if mode == "plan":
        if risk == "read_only":
            return PolicyDecision(
                outcome="allow",
                risk_tier=risk,
                reason="计划模式下允许只读上下文检索。",
                arguments_sha256=digest,
                sanitized_arguments=arguments,
            )
        return PolicyDecision(
            outcome="deny",
            risk_tier=risk,
            reason="当前处于「计划」模式，仅保存研究计划，不执行写入、代码运行或作业提交；批准计划后再继续执行。",
            arguments_sha256=digest,
            sanitized_arguments=arguments,
        )

    if (
        tool_name.startswith("system_") or tool_name == "prepare_shared_catalog_action"
    ) and risk == "low_risk_write":
        return PolicyDecision(
            outcome="allow",
            risk_tier=risk,
            reason="账户范围内的受控操作",
            arguments_sha256=digest,
            sanitized_arguments=arguments,
        )

    # Chat mode restricts persistent project writes & sandbox code execution.
    if mode == "chat":
        if risk == "read_only" or tool_name in (
            "save_literature",
            "prepare_table_analysis",
            "prepare_scientific_plot",
            "prepare_nbody_simulation",
            "prepare_paper_handoff",
        ):
            # Keep existing chat-mode behavior & existing confirmation cards intact.
            return PolicyDecision(
                outcome="allow",
                risk_tier=risk,
                reason="对话模式下允许读取与受控工具调用。",
                arguments_sha256=digest,
                sanitized_arguments=arguments,
            )
        return PolicyDecision(
            outcome="deny",
            risk_tier=risk,
            reason="当前处于「对话」模式，不自动写入项目文件或启动持续任务；请切换至「Agent」模式。",
            arguments_sha256=digest,
            sanitized_arguments=arguments,
        )

    # Research mode allows read-only tools; writes & compute require explicit approval.
    if mode == "research":
        if risk == "read_only":
            return PolicyDecision(
                outcome="allow",
                risk_tier=risk,
                reason="研究模式下允许在授权范围内执行只读检索与数据查询。",
                arguments_sha256=digest,
                sanitized_arguments=arguments,
            )
        return PolicyDecision(
            outcome="require_approval",
            risk_tier=risk,
            reason="研究模式下写入、沙箱计算或外部操作需要明确授权确认。",
            arguments_sha256=digest,
            data_scope="当前项目" if project_id else "当前会话临时空间",
            estimated_cost="单次受控操作",
            consequences="将产生持久写入、计算任务或外部请求。",
            sanitized_arguments=arguments,
        )

    # Agent mode: allow read-only and low-risk workspace/sandbox ops; high-risk ALWAYS asks.
    if risk == "read_only":
        return PolicyDecision(
            outcome="allow",
            risk_tier=risk,
            reason="只读操作已在授权范围内放行。",
            arguments_sha256=digest,
            sanitized_arguments=arguments,
        )

    if risk == "low_risk_write":
        return PolicyDecision(
            outcome="allow",
            risk_tier=risk,
            reason="自动执行低风险派生/工作区与沙箱操作，并保留可恢复版本。",
            arguments_sha256=digest,
            sanitized_arguments=arguments,
        )

    # High-risk actions ALWAYS require explicit per-action approval.
    return PolicyDecision(
        outcome="require_approval",
        risk_tier="high_risk",
        reason="高风险操作（覆盖原始数据、提交数值模拟、协作论文修改或外部 MC"
        "P 调用）须逐次明确确认。",
        arguments_sha256=digest,
        data_scope="当前项目与外部/计算服务" if project_id else "当前会话与外部服务",
        estimated_cost="可能消耗计算配额或外部调用配额",
        consequences="提交后将产生外部作业、协作变更或不可逆覆盖。",
        sanitized_arguments=arguments,
    )
