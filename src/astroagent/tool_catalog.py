"""V2.1 统一服务端工具目录：单一来源生成模型工具定义、执行白名单与摘要。"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from astroagent.agent_tool_schemas import (
    AGENT_V27_TOOL_NAMES,
    ProposeResearchScheduleQuery,
    SandboxCapabilitiesQuery,
    SandboxExecuteToolQuery,
    SandboxRunNotebookQuery,
    UpdatePlanQuery,
    WorkspaceApplyPatchQuery,
    WorkspaceCreateFileQuery,
    WorkspaceEditFileQuery,
    WorkspaceFileDiffQuery,
    WorkspaceListFilesQuery,
    WorkspaceReadFileQuery,
    WorkspaceRestoreVersionQuery,
    WorkspaceSearchFilesQuery,
)
from astroagent.astro_calc import ASTRO_CALC_TOOL_NAMES, AstronomyCalculatorQuery
from astroagent.catalog_schemas import CATALOG_TOOL_NAMES, CatalogFindTool, CatalogWorkbenchTool
from astroagent.database_schemas import (
    DATABASE_TOOL_NAMES,
    CatalogReadTool,
    DatabaseOverviewTool,
    ImageLibraryTool,
)
from astroagent.deliverable_tools import (
    DELIVERABLE_TOOL_NAMES,
    CreateDocumentInput,
    CreateDocumentMetadataInput,
    CreatePresentationInput,
    CreateSpreadsheetInput,
)
from astroagent.literature_schemas import (
    ExploreAdsCitationsQuery,
    SaveLiteratureQuery,
    SearchPersonalLiteratureQuery,
)
from astroagent.paper_schemas import (
    PAPER_TOOL_NAMES,
    InspectCollaborativePaperQuery,
    ListCollaborativePapersQuery,
    PreparePaperHandoffQuery,
)
from astroagent.schemas import (
    GaiaQuery,
    LiteratureQuery,
    NBodyProposalQuery,
    ObjectQuery,
    PlotProposalQuery,
)
from astroagent.skill_schemas import LoadSkillQuery
from astroagent.table_schemas import (
    ProjectTablesListQuery,
    TableAnalysisProposalQuery,
    VizierQuery,
)
from astroagent.tool_model_schema import compact_builtin_schema
from astroagent.tool_schemas import (
    ToolAccessScope,
    ToolCatalogItem,
    ToolSideEffectLevel,
    ToolSource,
)
from astroagent.web_search import WEB_TOOL_NAMES, WebFetchQuery, WebSearchQuery

BUILTIN_TOOL_NAMES = frozenset(
    {
        "query_simbad",
        "search_ads",
        "explore_ads_citations",
        "search_personal_literature",
        "query_gaia",
        "query_vizier",
        "list_project_tables",
        "prepare_table_analysis",
        "prepare_nbody_simulation",
        "prepare_scientific_plot",
        "save_literature",
        "load_skill",
        *ASTRO_CALC_TOOL_NAMES,
        *DELIVERABLE_TOOL_NAMES,
        *WEB_TOOL_NAMES,
        *CATALOG_TOOL_NAMES,
        *DATABASE_TOOL_NAMES,
        *PAPER_TOOL_NAMES,
        *AGENT_V27_TOOL_NAMES,
    }
)

EXTERNAL_TOOL_ID_RE = re.compile(r"^mcp__([a-z][a-z0-9_-]{1,31})__([A-Za-z0-9_.-]{1,64})$")


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def compute_tool_definition_sha256(
    *,
    name: str,
    description: str,
    input_schema: dict[str, Any],
    output_schema: dict[str, Any] | None = None,
    annotations: dict[str, Any] | None = None,
) -> str:
    payload = {
        "name": name,
        "description": description,
        "input_schema": input_schema,
        "output_schema": output_schema,
        "annotations": annotations,
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def make_external_tool_id(server_id: str, remote_name: str) -> str:
    """Create a collision-free model-safe tool ID isolated by server_id."""
    safe_remote = re.sub(r"[^A-Za-z0-9_-]", "_", remote_name)
    candidate = f"mcp__{server_id}__{safe_remote}"
    if candidate in BUILTIN_TOOL_NAMES:
        raise ValueError("External tool name collides with built-in tool")
    if len(candidate) > 64:
        suffix = hashlib.sha256(f"{server_id}:{remote_name}".encode()).hexdigest()[:8]
        candidate = f"mcp__{server_id[:16]}__{safe_remote[:28]}_{suffix}"
    return candidate


@dataclass(frozen=True, slots=True)
class ToolCatalogEntry:
    tool_id: str
    title: str
    description: str
    source: ToolSource
    access_scope: ToolAccessScope
    side_effect_level: ToolSideEffectLevel
    input_schema: dict[str, Any]
    input_model: type[BaseModel] | None = None
    output_schema: dict[str, Any] | None = None
    server_id: str | None = None
    server_title: str | None = None
    server_host: str = ""
    remote_name: str | None = None
    protocol_version: str | None = None
    requires_confirmation: bool = False
    availability_conditions: tuple[str, ...] = ()
    max_calls_per_turn: int = 0
    failure_categories: tuple[str, ...] = ()
    definition_sha256: str = ""
    status_label: str = ""

    def to_model_tool_definition(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.tool_id,
                "description": self.description,
                "parameters": (
                    self.input_schema
                    if self.source == "external_mcp"
                    else compact_builtin_schema(
                        self.tool_id,
                        CreateDocumentMetadataInput.model_json_schema()
                        if self.tool_id == "create_document"
                        else self.input_schema,
                    )
                ),
            },
        }

    def to_public_item(
        self, *, available: bool = True, unavailable_reason: str | None = None
    ) -> ToolCatalogItem:
        return ToolCatalogItem(
            tool_id=self.tool_id,
            title=self.title,
            description=self.description,
            source=self.source,
            server_id=self.server_id,
            server_title=self.server_title,
            remote_name=self.remote_name,
            protocol_version=self.protocol_version,
            access_scope=self.access_scope,
            side_effect_level=self.side_effect_level,
            requires_confirmation=self.requires_confirmation,
            availability_conditions=list(self.availability_conditions),
            available=available,
            unavailable_reason=unavailable_reason,
            max_calls_per_turn=self.max_calls_per_turn,
            failure_categories=list(self.failure_categories),
            definition_sha256=self.definition_sha256,
        )


def builtin_tool_entries(
    *,
    astronomy_transport: str = "direct",
    include_literature_save: bool = True,
    include_shared_catalogs: bool = False,
    include_paper_collab: bool = False,
    include_agent_tools: bool = False,
    include_web_search: bool = True,
    max_calls_per_turn: int = 0,
    allowed_skill_ids: tuple[str, ...] | list[str] | None = None,
) -> list[ToolCatalogEntry]:
    astro_source: ToolSource = "local_mcp" if astronomy_transport == "mcp" else "builtin"
    astro_proto = "2026-07-28" if astronomy_transport == "mcp" else None
    specs: list[
        tuple[
            str,
            str,
            str,
            ToolSource,
            ToolAccessScope,
            ToolSideEffectLevel,
            type[BaseModel],
            bool,
            tuple[str, ...],
            tuple[str, ...],
            str,
            str | None,
        ]
    ] = [
        (
            "query_simbad",
            "SIMBAD 天体查询",
            "按天体名称或标识符查询 SIMBAD，返回真实坐标、类型、光谱及来源；"
            "自动尝试官方镜像，全部不可用时不要重复，已有可靠坐标或 DR4 编号可独立查 Gaia。",
            astro_source,
            "account_readonly",
            "readonly",
            ObjectQuery,
            False,
            ("天体名称或标识符明确", "根据实际任务需要调用"),
            ("validation", "not_found", "timeout", "upstream", "mcp_subprocess", "mcp_protocol"),
            "正在查询 SIMBAD 天体数据库…",
            astro_proto,
        ),
        (
            "search_ads",
            "NASA ADS 文献检索",
            "检索真实 ADS 天文文献；返回单页书目信息、摘要、检索条件与来源。",
            astro_source,
            "account_readonly",
            "readonly",
            LiteratureQuery,
            False,
            ("服务端已配置 ADS API Token", "检索条件有效且在分页上限内"),
            (
                "validation",
                "not_found",
                "timeout",
                "rate_limit",
                "upstream",
                "mcp_subprocess",
                "mcp_protocol",
            ),
            "正在检索 NASA ADS 天文文献…",
            astro_proto,
        ),
        (
            "explore_ads_citations",
            "ADS 引文与参考文献追踪",
            (
                "按单篇真实 NASA ADS bibcode 只读查询施引文献（citations）、参考文献（references）"
                "或主题相似文献（similar），返回真实书目、被引数、arXiv 编号与 ADS 链接。"
            ),
            astro_source,
            "account_readonly",
            "readonly",
            ExploreAdsCitationsQuery,
            False,
            ("服务端已配置 ADS API Token", "提供真实 ADS bibcode"),
            (
                "validation",
                "not_found",
                "timeout",
                "rate_limit",
                "upstream",
                "mcp_subprocess",
                "mcp_protocol",
            ),
            "正在查询 NASA ADS 引文与参考文献脉络…",
            astro_proto,
        ),
        (
            "search_personal_literature",
            "检索个人天文文献库",
            (
                "在当前账号已收藏的个人天文文献库中按关键词、标签或发表年份执行只读检索，"
                "返回真实已存书目、bibcode/citekey、个人标签与是否已关联项目知识库，"
                "避免重复搜索 ADS 或遗漏用户已收藏文献。"
            ),
            "builtin",
            "account_readonly",
            "readonly",
            SearchPersonalLiteratureQuery,
            False,
            ("已登录有效账号",),
            ("validation", "not_found"),
            "正在检索个人天文文献库…",
            None,
        ),
        (
            "query_gaia",
            "Gaia 星表查询",
            "默认 DR4，明确指定 DR3 时用 release=DR3；按所选版本编号或 ICRS 圆锥查询。",
            astro_source,
            "account_readonly",
            "readonly",
            GaiaQuery,
            False,
            ("提供所选版本合法 source_id 或 ICRS 坐标与半径（<=30 角分）", "根据实际任务需要调用"),
            ("validation", "not_found", "timeout", "upstream", "mcp_subprocess", "mcp_protocol"),
            "正在查询 Gaia 星表数据…",
            astro_proto,
        ),
        (
            "query_vizier",
            "VizieR 星表检索",
            (
                "只读检索 CDS VizieR 星表（内置 2MASS、AllWISE、Pan-STARRS、"
                "LAMOST、Cantat-Gaudin+2020 等预设或指定合法星表 ID），"
                "返回真实列单位、参考历元、截断状态与 CDS 来源链接。"
            ),
            astro_source,
            "account_readonly",
            "readonly",
            VizierQuery,
            False,
            ("提供合法 VizieR 星表编号及 ICRS 坐标或天体名", "根据实际任务需要调用"),
            ("validation", "not_found", "timeout", "upstream", "mcp_subprocess", "mcp_protocol"),
            "正在检索 CDS VizieR 星表…",
            astro_proto,
        ),
        (
            "search_web",
            "实时联网搜索",
            "在公开互联网实时检索最新资讯、技术文档、通用事实、新闻动态或天文公告；"
            "返回带标题、摘要和原始链接的检索结果。查询精确天体坐标/星表/正"
            "式天文论文仍优先用 SIMBAD/Gaia/VizieR/ADS"
            "。",
            "builtin",
            "account_readonly",
            "readonly",
            WebSearchQuery,
            False,
            ("未明确禁用联网搜索",),
            ("validation", "not_found", "timeout", "upstream"),
            "正在联网搜索…",
            None,
        ),
        (
            "fetch_web_page",
            "读取公开网页正文",
            "安全读取指定公开 http/https 网页的提取正文与标题，用"
            "于核实 search_web 命中链接或用户提供链接中的详细内容"
            "。",
            "builtin",
            "account_readonly",
            "readonly",
            WebFetchQuery,
            False,
            ("未明确禁用联网搜索", "仅限公开 http/https 网页"),
            ("validation", "timeout", "upstream"),
            "正在阅读网页内容…",
            None,
        ),
        (
            "astronomy_calculator",
            "精确天文物理计算器",
            "基于 Astropy 执行精确的天文计算：ICRS/银道/黄道坐标转换（coordinate_transform）、"
            "两目标角距与方位角（angular_separation）、视差/距离/距离模数/绝对星等换算（distance_modulus）、"
            "Planck18 宇宙学红移距离与回溯时间（cosmology）"
            "、光谱与天文物理单位换算（unit_convert）、"
            "黑体维恩峰值与光度计算（blackbody）以及指定台址/时间的高度角、大气质量与月距可观测性评估（observability）。",
            "builtin",
            "account_readonly",
            "readonly",
            AstronomyCalculatorQuery,
            False,
            ("输入合法物理量或坐标",),
            ("validation",),
            "正在执行天文物理计算…",
            None,
        ),
        (
            "load_skill",
            "加载内置专业技能指南",
            "按需加载专业工作流；从 skill_id 枚举中直接选择正确技能，留空查看清单。",
            "builtin",
            "account_readonly",
            "readonly",
            LoadSkillQuery,
            False,
            ("始终可用",),
            ("not_found",),
            "正在加载专业技能规范…",
            None,
        ),
        (
            "get_database_overview",
            "读取站内数据库总览",
            "实时读取天文数据库、农业数据库及独立天文图像库的汇总。"
            "database=all 查看全部；也可指定 astronomy、agriculture 或 images。"
            "返回分类、资产类型、波段、最新版本星表行数，以及图像库公开图像数、"
            "设施、来源和观测时间范围等。不同库可能收录同一图像，不要直接合计。"
            "按返回的权限范围说明数字，区分空库与不可用。",
            "builtin",
            "account_readonly",
            "readonly",
            DatabaseOverviewTool,
            False,
            ("已登录有效账号",),
            ("authorization", "timeout", "not_found"),
            "正在读取站内数据库总览…",
            None,
        ),
        (
            "query_database_catalogs",
            "执行站内星表查询",
            "在当前账号下直接执行真实查询并回传结果。request.action 支持 find（目录检索）、"
            "describe（查看字段、单位和来源）、select（筛选及计数）、sql（只读 SQL/ADQL）、"
            "region（跨库天区查询）、match（两表匹配）、multi_match（多表匹配）、"
            "positions（坐标列表匹配）、statistics（统计或读取绘图样本）、"
            "resources（资源下载清单）、tasks（当前账号的任务状态）。"
            "用真实 catalog_id 和 version。SQL 使用 find 返回的 cat.表名，不能访问其他系统表。"
            "单表 COUNT(*) 可在仅开放模型摘要的星表上执行，其他 SQL 结果需要行级读取权限；"
            "仅摘要时可用 select 或 statistics。标明截断、分页与匹配范围。"
            "农业库使用 domain=agriculture，支持目录、详情、筛选、通用统计及资源清单。",
            "builtin",
            "account_readonly",
            "readonly",
            CatalogReadTool,
            False,
            ("已登录有效账号", "遵守各数据集的模型读取权限"),
            ("authorization", "validation", "timeout", "not_found"),
            "正在执行站内星表查询…",
            None,
        ),
        (
            "query_image_library",
            "检索站内天文图像库",
            "按目标、ICRS 坐标和覆盖范围、波段、观测时间、设备、曝光、产品类型等条件"
            "直接检索站内 PostgreSQL 图像库，或用真实 image_id 查看观测详情。"
            "查覆盖某天体中心点的图像时使用 match=covers 并省略 radius。"
            "查与指定圆形天区相交的图像时使用 match=overlaps 并给出半径（度）。"
            "以 applied_position 为准解释匹配数。fov_diameter_deg 是视场角直径（度）。"
            "cutout 可按像素框或 ICRS 天区框准备 FITS / PNG 裁切链接，用户打开时生成。"
            "模型读取公开或已解禁图像的观测元数据，按返回路径提供详情、预览、下载或裁切入口。"
            "位置检索可能截断，按结果如实说明。",
            "builtin",
            "account_readonly",
            "readonly",
            ImageLibraryTool,
            False,
            ("已登录有效账号", "图像公开或已解禁"),
            ("authorization", "validation", "timeout", "not_found"),
            "正在检索站内天文图像库…",
            None,
        ),
        (
            "find_shared_catalogs",
            "检索天文数据库",
            "按名称、说明、波段、仪器、目标名或标签检索天文星表数据库。"
            'search 支持单个或空格分隔的多个关键词，留空 "" 可列出当前完整目录；'
            "也可用 band（optical/nir/mir/fir/uv/xray/radio/multi）按波段精确筛选。"
            "模型只接收允许外发摘要的条目。",
            "builtin",
            "account_readonly",
            "readonly",
            CatalogFindTool,
            False,
            ("已登录有效账号",),
            ("authorization", "not_found"),
            "正在检索天文数据库…",
            None,
        ),
        (
            "prepare_shared_catalog_action",
            "打开天文数据库操作",
            "在工作台准备天文星表的查询、导入、跨库查询、匹配或管理卡片。"
            "查表有真实星表编号时传 reference，否则传用户提供的 search。"
            "筛选列与条件必须严格使用 find_shared_catalogs 返回的真实 columns 名称。"
            "用户明确要求绘图时，直接使用 action=query 和 statistics 指定图表类型、真实字段"
            "及 selection 行数和筛选；"
            "将执行绘图并交付实际图像，不要求用户点击卡片再次执行。"
            "筛选通过 query 提交；用户要求统计分布时直接在同一次 action=query 调用中附带 "
            'statistics={"kind": "stats"}（无需手写聚合 SQL）。'
            "需要复杂筛选或连接时可构造只读 SELECT/ADQL 并传 statement。"
            "读取统计和样本受星表策略约束。"
            "跨库查询或交叉匹配可传明确给出的星表名称 targets、ICRS 天区 cone "
            "和匹配角秒 radius_arcsec。"
            "从外部查表并添加到共享天文数据库时使用 action=import 和 remote_imports。"
            "为每张表指定 source、query、source_table、唯一 key 和 name。"
            "用户没说分类时省略 category。"
            "线上导入通过天文数据库页面；对话发布当前数据表需要明确指定名称与共享目标。"
            "若要把对话中刚上传的本地 FITS / 表格或已有空间数据表转存到天文数据库，"
            "先调用 list_project_tables 获取 dataset_id，"
            "再传 action=import、source_dataset_id 和可选 import_name。",
            "builtin",
            "project_draft",
            "draft_only",
            CatalogWorkbenchTool,
            True,
            ("使用已获准的星表或用户给出的名称",),
            ("authorization", "validation", "not_found"),
            "正在准备星表操作…",
            None,
        ),
        (
            "list_project_tables",
            "列出项目数据表",
            "只读列出当前科研项目中已保存的天文数据表编号（dataset_id）、行数、列名、数据类型、物理单位与参考历元。",
            "builtin",
            "account_readonly",
            "readonly",
            ProjectTablesListQuery,
            False,
            ("当前对话可访问数据表",),
            ("validation", "authorization", "not_found"),
            "正在读取项目数据表清单…",
            None,
        ),
        (
            "prepare_table_analysis",
            "天文数据表确定性分析",
            (
                "基于项目内真实数据表构建统计检验、白名单筛选/派生列、坐标变换、交叉匹配或曲线拟合参数方案，"
                "请求明确时由服务端 Astropy/SciPy 直接执行并返回结果。仅方案请求不要调用。"
            ),
            "builtin",
            "project_draft",
            "internal_write",
            TableAnalysisProposalQuery,
            False,
            (
                "引用 list_project_tables 返回的真实 dataset_id 与列名",
                "仅处理当前对话可用的数据表；只在用户明确要求时保存输出表",
            ),
            ("validation",),
            "正在构建天文数据表确定性分析方案…",
            None,
        ),
        (
            "prepare_nbody_simulation",
            "N 体模拟参数方案",
            (
                "根据用户需求自动计算并生成孤立牛顿 N 体模拟参数方案（REBOUND 或 PeTar），"
                "固定单位 AU、yr、M_sun、AU/yr（G=4*pi^2）；用户本轮明确要求运行时提交，否则仅提供参数。"  # noqa: E501
            ),
            "builtin",
            "project_draft",
            "internal_write",
            NBodyProposalQuery,
            False,
            ("2–128 粒子孤立点质量参数合法", "仅明确要求运行时提交，且受队列配额和引擎状态限制"),
            ("validation",),
            "正在构建 N 体模拟初始条件与参数方案…",
            None,
        ),
        (
            "prepare_scientific_plot",
            "科研绘图方案与脚本",
            (
                "基于本轮或历史 Gaia 查询结果或用户 CSV/TSV 附件生成独立 Python(Matplotlib) 或 "
                "Gnuplot 科研绘图方案。工作台仅直接运行支持的标准 Matplotlib 图，不自动执行自定义脚本。"  # noqa: E501
            ),
            "builtin",
            "project_draft",
            "internal_write",
            PlotProposalQuery,
            False,
            ("引用真实 Gaia/附件数据列", "仅在用户明确要求出图时运行隔离的标准模板"),
            ("validation",),
            "正在生成科研绘图方案与脚本…",
            None,
        ),
        (
            "list_collaborative_papers",
            "列出协作 LaTeX 论文",
            (
                "只读列出当前账号可访问的论文协作项目（含我创建的与合作者共享的），返回 paper_id、"
                "标题、主入口文件、角色权限、最新版本号、未解决审阅数与编译状态。"
            ),
            "builtin",
            "account_readonly",
            "readonly",
            ListCollaborativePapersQuery,
            False,
            ("已登录有效账号",),
            ("authorization", "not_found"),
            "正在读取论文协作清单…",
            None,
        ),
        (
            "inspect_collaborative_paper",
            "读取与核查协作论文",
            (
                "深入读取指定协作论文：focus='overview' 查看结构/大纲/引文键/编译状态；"
                "focus='file' 读取任意 .tex/.bib 源码；focus='activity' 追踪谁在什么时候修改了论文"
                "（版本快照、实时 Yjs 协同编辑记录、批注与可选版本 diff）；"
                "focus='audit' 执行投稿前确定性体检（缺失引文、未定义标签、缺图与占位符）。"
            ),
            "builtin",
            "account_readonly",
            "readonly",
            InspectCollaborativePaperQuery,
            False,
            ("目标论文在当前账号访问权限内",),
            ("authorization", "validation", "not_found"),
            "正在读取协作论文内容与协作记录…",
            None,
        ),
        (
            "prepare_paper_handoff",
            "执行论文协作操作",
            (
                "针对本轮明确指定的论文命令直接执行以下动作之一："
                "sync_bibtex（将本人文献库中明确指定的文献同步至协作论文，"
                "服务端生成 BibTeX 和引用代码）、"
                "insert_latex_draft（将三线表/方法/结果等 LaTeX 插入论文或发为多人审阅建议）、"
                "attach_plot_figure（将科研绘图 figure.pdf/png 导入论文并附带 figure 环境代码）、"
                "post_review_note（将科学核查意见作为批注/建议发往论文）、"
                "create_paper_from_research（基于当前研究成果一键新建一篇协作论文初稿）。"
            ),
            "builtin",
            "project_draft",
            "internal_write",
            PreparePaperHandoffQuery,
            False,
            (
                "所有引文与数值来自真实工具输出",
                "必须由用户提供准确目标与内容；不从外部资料补全授权",
            ),
            ("authorization", "validation", "not_found"),
            "正在处理论文协作操作…",
            None,
        ),
    ]
    if include_literature_save:
        specs.append(
            (
                "save_literature",
                "个人文献库直接入库",
                (
                    "仅在用户当前消息明确要求保存或加入文献库且目标范围唯一确定时调用。"
                    "仅提交可核对的 ADS 批次与 1 起序号或真实 bibcode 引用；由服务端校验并入库。"
                ),
                "builtin",
                "account_write",
                "internal_write",
                SaveLiteratureQuery,
                False,
                ("用户当前消息明确要求保存且条目范围唯一", "仅限已核验的 ADS 检索结果"),
                ("validation", "authorization", "not_found", "storage"),
                "正在核验并写入个人文献库…",
                None,
            )
        )
    if include_agent_tools:
        specs.extend(
            [
                (
                    "workspace_list_files",
                    "列出工作区文件树",
                    "只读列出当前项目或会话文件工作区的目录与文件清单、版本号和大小。",
                    "builtin",
                    "account_readonly",
                    "readonly",
                    WorkspaceListFilesQuery,
                    False,
                    ("当前对话或项目工作区可用",),
                    ("validation", "not_found"),
                    "正在查看工作区文件目录…",
                    None,
                ),
                (
                    "workspace_read_file",
                    "读取工作区文件",
                    "按 file_id 或路径只读读取工作区文件内容、指定历史版本及行号切片。",
                    "builtin",
                    "account_readonly",
                    "readonly",
                    WorkspaceReadFileQuery,
                    False,
                    ("目标文件存在且在当前工作区范围内",),
                    ("validation", "not_found"),
                    "正在读取工作区文件…",
                    None,
                ),
                (
                    "workspace_search_files",
                    "搜索工作区文本",
                    "在当前项目或会话工作区中按文件名或关键词执行只读文本搜索。",
                    "builtin",
                    "account_readonly",
                    "readonly",
                    WorkspaceSearchFilesQuery,
                    False,
                    ("工作区可用",),
                    ("validation",),
                    "正在搜索工作区文件…",
                    None,
                ),
                (
                    "workspace_create_file",
                    "创建工作区文件",
                    "在项目或会话工作区新建脚本、数据笔记或报告文件，自动生成不可变版本号与差异记录。",
                    "builtin",
                    "project_draft",
                    "internal_write",
                    WorkspaceCreateFileQuery,
                    False,
                    ("遵守受保护路径与只读约束",),
                    ("validation", "authorization", "conflict"),
                    "正在创建工作区文件…",
                    None,
                ),
                (
                    "workspace_edit_file",
                    "编辑工作区文件",
                    "覆盖更新工作区已有文件，支持 expected_version "
                    "乐观锁并保留完整历史版本与 diff。",
                    "builtin",
                    "project_draft",
                    "internal_write",
                    WorkspaceEditFileQuery,
                    False,
                    ("遵守受保护路径、乐观锁与只读约束",),
                    ("validation", "authorization", "conflict"),
                    "正在更新工作区文件…",
                    None,
                ),
                (
                    "workspace_apply_patch",
                    "应用文件差异补丁",
                    "按 expected_version 对工作区文件执行精确文本片"
                    "段替换，生成新版本并记录行级 diff。",
                    "builtin",
                    "project_draft",
                    "internal_write",
                    WorkspaceApplyPatchQuery,
                    False,
                    ("old_text 须与当前版本完全匹配",),
                    ("validation", "authorization", "conflict"),
                    "正在应用工作区文件补丁…",
                    None,
                ),
                (
                    "workspace_file_diff",
                    "查看文件版本差异",
                    "只读比较同一工作区文件两个版本号之间的行级统一差异（unified diff）。",
                    "builtin",
                    "account_readonly",
                    "readonly",
                    WorkspaceFileDiffQuery,
                    False,
                    ("目标文件与版本号存在",),
                    ("validation", "not_found"),
                    "正在计算文件版本差异…",
                    None,
                ),
                (
                    "workspace_restore_version",
                    "恢复工作区历史版本",
                    "将工作区文件恢复为指定历史版本（作为新版本写入，不覆盖历史版本）。",
                    "builtin",
                    "project_draft",
                    "internal_write",
                    WorkspaceRestoreVersionQuery,
                    False,
                    ("目标历史版本存在",),
                    ("validation", "authorization", "conflict"),
                    "正在恢复文件历史版本…",
                    None,
                ),
                (
                    "sandbox_capabilities",
                    "查询沙箱可用环境",
                    "只读查询隔离科研计算沙箱当前已构建的语言与引擎版本（Python"
                    "/Jupyter/R/C/C++/Fortran/LaTeX/N"
                    "-body 等）。",
                    "builtin",
                    "account_readonly",
                    "readonly",
                    SandboxCapabilitiesQuery,
                    False,
                    ("已登录有效账号",),
                    ("unavailable",),
                    "正在检测隔离科研沙箱环境…",
                    None,
                ),
                (
                    "sandbox_execute",
                    "隔离沙箱运行代码",
                    "在无网非 root 隔离容器中运行 Python/R/C/C++"
                    "/Fortran 代码，只读挂载指定工作区输入文件并归档 /ou"
                    "tput 产物与日志。每次执行环境独立；"
                    "复用已有产物时通过 input_paths 挂载至 /input/。"
                    "可选外部程序（例如 pdftoppm、LibreOffice）并非沙箱必备；"
                    "使用前在同一次执行中通过 shutil.which 检测，"
                    "普通 PDF 页数/文字完整性检查使用已安装的 pypdf，PDF 可直接在科研画布预览。",
                    "builtin",
                    "project_draft",
                    "internal_write",
                    SandboxExecuteToolQuery,
                    False,
                    ("隔离沙箱镜像已就绪且通过策略闸门",),
                    ("validation", "timeout", "unavailable"),
                    "正在隔离沙箱中执行科研脚本…",
                    None,
                ),
                (
                    "sandbox_run_notebook",
                    "隔离沙箱执行 Notebook",
                    "在全新无网隔离容器中按顺序从头执行 Jupyter Notebo"
                    "ok（.ipynb），写回带输出单元格的 executed.ip"
                    "ynb 与产物。",
                    "builtin",
                    "project_draft",
                    "internal_write",
                    SandboxRunNotebookQuery,
                    False,
                    ("隔离沙箱镜像已就绪且通过策略闸门",),
                    ("validation", "timeout", "unavailable"),
                    "正在隔离沙箱中顺序执行 Notebook…",
                    None,
                ),
                (
                    "create_presentation",
                    "生成 PowerPoint 演示文稿 (.pptx)",
                    "在隔离沙箱中生成视觉精良的 16:9 PowerPoint 演示"
                    "文稿（.pptx）与高清页面总览预览图（*_preview.pn"
                    "g），"
                    "内置程序化氛围背景、中英混排字体绑定、**关键词加粗**与专业细线表格，支持深空天文/深浅三明治/星云/学术象牙四套主题、"
                    "封面/章节/卡片网格(cards_grid)/时间轴(timeline)/大图特写(hero_image)/图文混排(image_text)/指标卡(metrics)/对比(comparison)/双栏/数据表/要点卡/总结十二种版式、"
                    "底部洞察条(callout)、嵌入高分辨率科研配图以及演讲者备注。产物自动显示在对话卡片与右侧科研画布中供直接预览与下载。"
                    "已返回结构核验通过的演示文稿时直接交付，不另跑重复生成或验证脚本。",
                    "builtin",
                    "project_draft",
                    "internal_write",
                    CreatePresentationInput,
                    False,
                    ("隔离沙箱镜像已就绪",),
                    ("validation", "timeout", "unavailable"),
                    "正在生成 PowerPoint 演示文稿…",
                    None,
                ),
                (
                    "create_document",
                    "生成 Word / PDF 正式报告",
                    "生成 Word（docx）、PDF（pdf）或两者（both）的正式报告。"
                    "只填写标题、格式和可选短元数据（已生成图件可填写 figure_paths）；"
                    "禁止传正文、摘要、章节、参考文献或嵌套 JSON。"
                    "系统直接用已获取资料独立撰写完整正文、表格与参考文献，再生成可下载文件。"
                    "一页 PDF 观测表等普通表格仍适用此工具，明确单页时设置 single_page_pdf=true，"
                    "服务端采用紧凑排版并核验页数；"
                    "返回结构核验通过的文件时直接交付，无需额外渲染脚本。"
                    "用户要求特殊复杂版式时可以使用 sandbox_execute 定制。",
                    "builtin",
                    "project_draft",
                    "internal_write",
                    CreateDocumentInput,
                    False,
                    ("隔离沙箱镜像已就绪",),
                    ("validation", "timeout", "unavailable"),
                    "正在生成正式文档报告…",
                    None,
                ),
                (
                    "create_spreadsheet",
                    "生成 Excel 数据工作簿 (.xlsx)",
                    "在隔离沙箱中生成多工作表 Excel 工作簿（.xlsx），支持"
                    "真实 Excel 公式（如 =AVERAGE(...)）、"
                    "直接导入工作区 Gaia/VizieR CSV 数据表、表头着色"
                    "、冻结首行、筛选器与原生柱状/折线图表。",
                    "builtin",
                    "project_draft",
                    "internal_write",
                    CreateSpreadsheetInput,
                    False,
                    ("隔离沙箱镜像已就绪",),
                    ("validation", "timeout", "unavailable"),
                    "正在生成 Excel 数据工作簿…",
                    None,
                ),
                (
                    "update_plan",
                    "创建或更新执行计划",
                    "仅当你判断任务属于较长的多阶段任务（通常含 4 个及以上阶段，如"
                    "多步调研+编写运行脚本+绘图/报告流水线），"
                    "或用户明确要求开启计划模式时，才调用此工具在当前执行位置展示或更新阶段执行计划。"
                    "普通问答或 1–3 次常规查询不要调用此工具。可在初步探索确认任"
                    "务复杂度后再中途调用，并在推进时同步最新步骤状态。",
                    "builtin",
                    "account_readonly",
                    "readonly",
                    UpdatePlanQuery,
                    False,
                    ("仅用于较长多阶段任务或用户主动要求开启计划模式",),
                    ("validation",),
                    "正在更新执行计划…",
                    None,
                ),
                (
                    "propose_research_schedule",
                    "提议长期定时科研任务",
                    "为当前项目创建一条待用户显式确认的定时文献追踪、星表监测或定期研究报告草稿（不会未经确认自动开启）。",
                    "builtin",
                    "project_draft",
                    "draft_only",
                    ProposeResearchScheduleQuery,
                    True,
                    ("关联有效科研项目", "须经用户确认启用"),
                    ("validation", "authorization"),
                    "正在生成定时研究任务方案…",
                    None,
                ),
            ]
        )

    entries: list[ToolCatalogEntry] = []
    for (
        tool_id,
        title,
        description,
        source,
        access_scope,
        side_effect_level,
        model_cls,
        requires_confirmation,
        conditions,
        failures,
        label,
        proto,
    ) in specs:
        if tool_id in (CATALOG_TOOL_NAMES | DATABASE_TOOL_NAMES) and not include_shared_catalogs:
            continue
        if tool_id in PAPER_TOOL_NAMES and not include_paper_collab:
            continue
        if tool_id in WEB_TOOL_NAMES and not include_web_search:
            continue
        schema = model_cls.model_json_schema()
        if tool_id == "load_skill":
            # Expose the machine-readable registered choices, not whole skill prompts.
            from astroagent.skills import builtin_skills

            enabled = set(allowed_skill_ids) if allowed_skill_ids is not None else None
            ids = sorted(
                skill.id for skill in builtin_skills() if enabled is None or skill.id in enabled
            )
            schema["properties"]["skill_id"]["enum"] = ["", *ids]
            schema["properties"]["skill_id"]["description"] = (
                "选择实际技能 ID；空字符串列出已启用技能。"
            )
        digest = compute_tool_definition_sha256(
            name=tool_id,
            description=description,
            input_schema=schema,
        )
        entries.append(
            ToolCatalogEntry(
                tool_id=tool_id,
                title=title,
                description=description,
                source=source,
                access_scope=access_scope,
                side_effect_level=side_effect_level,
                input_schema=schema,
                input_model=model_cls,
                protocol_version=proto,
                requires_confirmation=requires_confirmation,
                availability_conditions=conditions,
                max_calls_per_turn=max_calls_per_turn,
                failure_categories=failures,
                definition_sha256=digest,
                status_label=label,
            )
        )
    return entries


class TurnToolCatalog:
    """Immutable per-turn tool catalog powering both model definitions and execution allowlist."""

    def __init__(
        self,
        entries: list[ToolCatalogEntry],
        *,
        external_max_calls_per_turn: int = 0,
    ):
        by_id: dict[str, ToolCatalogEntry] = {}
        ordered: list[ToolCatalogEntry] = []
        for entry in entries:
            if entry.tool_id in by_id:
                continue
            by_id[entry.tool_id] = entry
            ordered.append(entry)
        self._entries = tuple(ordered)
        self._by_id = by_id
        self.external_max_calls_per_turn = max(0, external_max_calls_per_turn)
        manifest_payload = [
            {
                "tool_id": item.tool_id,
                "source": item.source,
                "definition_sha256": item.definition_sha256,
            }
            for item in self._entries
        ]
        self.manifest_sha256 = hashlib.sha256(
            canonical_json(manifest_payload).encode("utf-8")
        ).hexdigest()

    @property
    def entries(self) -> tuple[ToolCatalogEntry, ...]:
        return self._entries

    @property
    def tool_ids(self) -> list[str]:
        return [entry.tool_id for entry in self._entries]

    def get(self, tool_id: str) -> ToolCatalogEntry | None:
        return self._by_id.get(tool_id)

    def model_tool_definitions(self) -> list[dict[str, Any]]:
        return [entry.to_model_tool_definition() for entry in self._entries]

    def public_items(self) -> list[ToolCatalogItem]:
        return [entry.to_public_item() for entry in self._entries]

    def label_for(self, tool_id: str) -> str:
        entry = self._by_id.get(tool_id)
        if entry is None:
            return f"正在调用 {tool_id}…"
        if entry.status_label:
            return entry.status_label
        if entry.source == "external_mcp":
            return f"正在准备外部 MCP 查询「{entry.title}」确认参数…"
        return f"正在调用 {entry.title}…"


def build_turn_tool_catalog(
    *,
    astronomy_transport: str = "direct",
    include_literature_save: bool = False,
    include_shared_catalogs: bool = False,
    include_paper_collab: bool = False,
    include_agent_tools: bool = False,
    include_web_search: bool = True,
    max_calls_per_turn: int = 0,
    external_entries: list[ToolCatalogEntry] | None = None,
    external_max_calls_per_turn: int = 0,
    system_admin: bool | None = None,
    skill_allowed_tools: tuple[str, ...] | list[str] | None = None,
    allowed_skill_ids: tuple[str, ...] | list[str] | None = None,
) -> TurnToolCatalog:
    """Compute the exact intersection of server catalog, user context, and active skill scope."""
    builtins = builtin_tool_entries(
        astronomy_transport=astronomy_transport,
        include_literature_save=include_literature_save,
        include_shared_catalogs=include_shared_catalogs,
        include_paper_collab=include_paper_collab,
        include_agent_tools=include_agent_tools,
        include_web_search=include_web_search,
        max_calls_per_turn=max_calls_per_turn,
        allowed_skill_ids=allowed_skill_ids,
    )
    if system_admin is not None:
        from astroagent.system_capabilities import entries

        builtins.extend(entries(system_admin))
    if skill_allowed_tools is not None:
        allowed_set = set(skill_allowed_tools)
        builtins = [entry for entry in builtins if entry.tool_id in allowed_set]

    combined = list(builtins)
    if external_entries:
        for ext in external_entries:
            if (
                ext.tool_id in BUILTIN_TOOL_NAMES
                or ext.tool_id.startswith("system_")
                or ext.source != "external_mcp"
            ):
                continue
            combined.append(ext)

    return TurnToolCatalog(
        combined,
        external_max_calls_per_turn=external_max_calls_per_turn,
    )
