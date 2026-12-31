"""Lean model-facing tool schemas; execution continues to use the full contract."""

from typing import Any

# These keywords annotate the schema; they do not restrict accepted values.
_ANNOTATIONS = frozenset({"title", "default", "examples", "$comment", "description"})
_SCHEMA_MAPS = frozenset({"properties", "patternProperties", "$defs", "definitions"})
_SCHEMA_LISTS = frozenset({"anyOf", "oneOf", "allOf", "prefixItems"})
_SCHEMA_CHILDREN = frozenset(
    {"items", "additionalProperties", "contains", "not", "if", "then", "else", "propertyNames"}
)

# Keep the non-obvious conditions and units; types and bounds remain in the schema itself.
_FIELD_GUIDANCE: dict[str, dict[str, str]] = {
    # Keep rich document *structure* and constraints, not repeated examples in schemas.
    # Guidance below retains the non-obvious layout, unit, branding, and format semantics.
    "create_presentation": {
        "filename": "输出 .pptx 文件名。",
        "author": "只有用户指定作者才填写。",
        "date_label": "日期或会议名。",
        "theme": "深空、编辑、冷灰或象牙色主题。",
        "slides": "逐页内容，指定页数含封面和总结。",
        "render_preview_sheet": "默认生成高清预览总览。",
        "layout": "选择与内容匹配的单页布局。",
        "bullets": "要点，支持 **加粗**。",
        "cards": "cards_grid 版式的 2–6 卡片。",
        "timeline_items": "timeline 版式的 3–6 节点。",
        "body": "卡片正文，支持 **加粗**。",
        "image_path": "真实工作区图件路径，用于 title/hero_image/image_text。",
        "caption": "图、表说明。",
        "callout": "底部高亮结论。",
        "citation": "真实来源脚注。",
        "notes": "演讲者备注。",
        "include_institute_branding": "默认研究院全称文字，不加院徽；用户明确不要署名时 false。",
        "branding_language": "按文档主体语言。",
    },
    "create_spreadsheet": {
        "include_institute_branding": "默认研究院全称文字，不增额外工作表；用户拒绝时 false。",
        "branding_language": "按文档主体语言。",
        "summary_formulas": "列名/指标名到 Excel 公式的映射。",
        "category_col": "分类轴列号，1 起。",
        "value_cols": "数值列号，1 起。",
        "import_csv_paths": "真实工作区 CSV 路径，可直接导入工作表。",
    },
    "search_ads": {
        "query": "ADS 检索式，URL 编码后 ≤1000 字符，固定 astronomy。",
        "start": "0 起偏移；start + rows ≤100。",
    },
    "explore_ads_citations": {
        "bibcode": "真实 ADS bibcode。",
        "start": "0 起偏移；start + rows ≤100。",
        "relation": "citations=施引；references=参考；similar=相似。",
    },
    "search_personal_literature": {"query": "标题、作者、标识、标签或笔记；空值看最近收藏。"},
    "search_web": {
        "query": "联网搜索关键词（中英文均可，精炼准确）。",
        "max_results": "返回条数（1–10，默认 6）。",
        "domain": "可选限定站点域名，如 nasa.gov、docs.python.org。",
        "freshness": "时效：any/day/week/month/year。",
    },
    "fetch_web_page": {
        "url": "要阅读正文内容的公开 http/https 网页链接。",
        "max_chars": "最多返回字符数（500–16000，默认 8000）。",
    },
    "query_gaia": {
        "mode": "source_id 仅编号；cone 必填中心坐标和半径，可以加过滤条件。",
        "source_id": "DR4 正 64 位十进制字符串，不转数值。",
        "ra_deg": "ICRS 赤经（度）。",
        "dec_deg": "ICRS 赤纬（度）。",
        "radius_arcmin": "半径（角分）。",
        "parallax_snr_min": "视差/视差误差。",
        "parallax_min": "视差下限（mas）。",
        "parallax_max": "视差上限（mas）。",
        "pmra_min": "赤经自行（含 cos δ）下限，mas/yr。",
        "pmra_max": "赤经自行（含 cos δ）上限，mas/yr。",
        "pmdec_min": "赤纬自行下限，mas/yr。",
        "pmdec_max": "赤纬自行上限，mas/yr。",
        "g_mag_max": "Gaia G 星等上限。",
        "estimate_distance": "正视差且 S/N≥10 时近似 1000/视差（pc）。",
    },
    "query_vizier": {
        "catalog_id": "真实 VizieR 表编号，如 II/246/out。",
        "ra_deg": "ICRS 赤经（度）。与 object_name 互斥。",
        "dec_deg": "ICRS 赤纬（度）。与 object_name 互斥。",
        "radius_arcmin": "半径（角分）。",
        "object_name": "用 SIMBAD 解析对象；不要同时传坐标。",
    },
    "prepare_nbody_simulation": {
        "engine": "rebound=少体高精度；petar=多体星团。",
        "duration": "总时长（年）。",
        "mass": "质量（太阳质量）。",
        "position": "初始 [x,y,z]（AU）。",
        "velocity": "初始 [vx,vy,vz]（AU/yr）。",
    },
    "prepare_scientific_plot": {
        "data_source_kind": "本轮 Gaia、历史 Gaia、CSV/TSV 附件、项目数据集或项目数据表。",
        "source_turn_id": "history_turn_gaia 时填。",
        "gaia_query_index": "Gaia 结果序号，0 起。",
        "attachment_filename": "attachment_csv 时填。",
        "dataset_id": "project_dataset 或 project_table 时用实际数据 ID。",
        "columns": "使用与表头完全匹配的列名。",
        "script": "脚本读 /input/data.csv，写 /output/figure.png 和 figure.pdf；无围栏。",
    },
    "inspect_collaborative_paper": {
        "paper_id": "来自协作论文清单；也可按唯一标题匹配。",
        "focus": "overview=结构；file=源码；activity=修改历史；audit=投稿检查。",
        "file_path": "file 模式下的相对路径；默认主文档。",
        "from_version": "activity 比对起始版本。",
        "to_version": "activity 比对终止版本；省略则对比当前稿。",
    },
    "prepare_paper_handoff": {
        "action": "真文献入稿、插入 LaTeX、附图、审阅或新建；只生成确认卡。",
        "paper_id": "来自协作论文清单；新建可省略。",
        "bibtex_entries": "仅真实已核验条目。",
        "insert_mode": "文档末尾前、文件末尾或审阅建议。",
        "target_file": "项目内相对路径。",
        "latex_snippet": "插入、附图或新建时提供的 LaTeX 片段。",
        "quote_text": "审阅锚点，必须与目标源码逐字匹配。",
        "figure_target_path": "项目内目标相对路径。",
    },
    "save_literature": {
        "source_scope": "本轮或历史真实 ADS 批次，历史须提供 source_turn_id。",
        "paper_indices": "批次内序号，从 1 起。",
        "bibcodes": "须来自目标 ADS 批次。",
        "tags": "仅用户本轮明确给出的标签。",
    },
    "query_image_library": {
        "match": "covers=足迹含点；overlaps=与圆相交；center=中心在圆内。",
    },
}


def compact_builtin_schema(tool_id: str, schema: dict[str, Any]) -> dict[str, Any]:
    """Compact annotations without walking values of const, enum, or data property names."""
    field_guidance = _FIELD_GUIDANCE.get(tool_id)

    def visit(node: Any, name: str | None = None, *, root: bool = False) -> Any:
        if not isinstance(node, dict):
            return node
        result = {}
        for key, value in node.items():
            if key in _ANNOTATIONS:
                continue
            if key in _SCHEMA_MAPS and isinstance(value, dict):
                result[key] = {
                    child: visit(
                        item, child if key in {"properties", "patternProperties"} else None
                    )
                    for child, item in value.items()
                }
            elif key in _SCHEMA_LISTS and isinstance(value, list):
                result[key] = [visit(item, name) for item in value]
            elif key in _SCHEMA_CHILDREN:
                result[key] = visit(value, name)
            else:
                result[key] = value
        if not root and "description" in node:
            # Unreviewed tools keep their original field semantics, including operator parameters.
            hint = node["description"] if field_guidance is None else field_guidance.get(name or "")
            if hint:
                result["description"] = hint
        return result

    return visit(schema, root=True)
