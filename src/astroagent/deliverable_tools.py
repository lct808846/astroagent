# ruff: noqa: E501
"""High-reliability deliverable generators (.pptx, .docx, .pdf, .xlsx) executed inside the isolated sandbox."""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from astroagent.errors import ServiceError
from astroagent.sandbox_schemas import SandboxExecuteRequest

SYSTEM_AUTHOR = "苍穹数智系统"
DELIVERABLE_TOOL_NAMES = frozenset({"create_presentation", "create_document", "create_spreadsheet"})

_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(raw: str, default_stem: str, required_ext: str) -> str:
    base = Path(str(raw or "").strip()).name
    if not base:
        base = default_stem
    stem = Path(base).stem or default_stem
    stem = _SAFE_STEM_RE.sub("_", stem).strip("._-") or default_stem
    stem = stem[:72]
    ext = required_ext if required_ext.startswith(".") else f".{required_ext}"
    return f"{stem}{ext}"


# ---------------------------------------------------------------------------
# 1. Presentation (.pptx) schema & deterministic python-pptx + preview builder
# ---------------------------------------------------------------------------


class PresentationMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str = Field(
        min_length=1, max_length=40, description="核心数值/指标，如 '5,800+' 或 '136.2 pc'。"
    )
    label: str = Field(min_length=1, max_length=80, description="指标名称。")
    note: str = Field(default="", max_length=160, description="简短补充说明或单位。")


class PresentationCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    badge: str = Field(
        default="", max_length=32, description="卡片角标或序号，如 '01'、'类地行星' 或 'Mercury'。"
    )
    title: str = Field(min_length=1, max_length=80, description="卡片标题。")
    value: str = Field(
        default="", max_length=40, description="可选突出数值，如 '0.39 AU' 或 '464 °C'。"
    )
    body: str = Field(
        min_length=1, max_length=360, description="卡片核心描述（支持 **加粗** 突出关键词）。"
    )


class PresentationTimelineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phase: str = Field(
        min_length=1,
        max_length=36,
        description="阶段/轨道位置/年份标签，如 '0.39 AU'、'1977' 或 '阶段 1'。",
    )
    title: str = Field(min_length=1, max_length=60, description="节点主标题。")
    detail: str = Field(default="", max_length=220, description="节点精炼说明。")


class PresentationTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    headers: list[str] = Field(min_length=1, max_length=8)
    rows: list[list[str]] = Field(min_length=1, max_length=14)


class PresentationSlideSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    layout: Literal[
        "title",
        "section",
        "bullets",
        "cards_grid",
        "timeline",
        "two_column",
        "comparison",
        "metrics",
        "table",
        "image_text",
        "hero_image",
        "summary",
    ] = Field(default="bullets", description="单页版式。")
    kicker: str = Field(default="", max_length=60, description="顶部章节眉标/标签。")
    title: str = Field(min_length=1, max_length=140, description="该页主标题（建议有结论性）。")
    subtitle: str = Field(default="", max_length=260, description="副标题或一句话核心结论。")
    bullets: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="要点列表（支持 **关键词**：正文 富文本加粗）。",
    )
    cards: list[PresentationCard] = Field(
        default_factory=list,
        max_length=6,
        description="用于 cards_grid 版式的 2–6 张视觉卡片（适合分行星/多维度/多案例卡片矩阵）。",
    )
    timeline_items: list[PresentationTimelineItem] = Field(
        default_factory=list,
        max_length=6,
        description="用于 timeline 版式的 3–6 个水平进程/轨道顺序/里程碑节点。",
    )
    left_title: str = Field(default="", max_length=80)
    left_bullets: list[str] = Field(default_factory=list, max_length=7)
    right_title: str = Field(default="", max_length=80)
    right_bullets: list[str] = Field(default_factory=list, max_length=7)
    metrics: list[PresentationMetric] = Field(default_factory=list, max_length=4)
    table: PresentationTable | None = Field(default=None)
    image_path: str = Field(
        default="",
        max_length=240,
        description="可选：已存在于工作区或本轮沙箱生成的图片路径（如 figures/m45_cmd.png），支持 title / hero_image / image_text 版式。",
    )
    caption: str = Field(default="", max_length=200, description="图片或表格说明。")
    callout: str = Field(
        default="", max_length=280, description="可选底部高亮洞察条，点明本页核心结论。"
    )
    citation: str = Field(default="", max_length=180, description="页脚数据/文献出处。")
    notes: str = Field(default="", max_length=2000, description="演讲者备注（Speaker Notes）。")


class BrandedDeliverableInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_institute_branding: bool = Field(
        default=True,
        description="默认仅以文字添加大理大学天文与信息研究院全称，不自动嵌入院徽或图形。用户明确要求不加机构名称/署名、无品牌或采用不兼容模板时传 false，否则保留 true。",
    )
    branding_language: Literal["zh", "en"] = Field(
        default="zh", description="机构署名语言，按文档主体语言选择 zh 或 en。"
    )


def _institute_branding(spec: BrandedDeliverableInput) -> dict[str, str] | None:
    if not spec.include_institute_branding:
        return None
    name = (
        "Institute of Astronomy and Information, Dali University"
        if spec.branding_language == "en"
        else "大理大学天文与信息研究院"
    )
    return {"name": name}


class CreatePresentationInput(BrandedDeliverableInput):
    filename: str = Field(
        default="presentation.pptx",
        max_length=120,
        description="输出文件名（以 .pptx 结尾，例如 exoplanet_survey.pptx）。",
    )
    title: str = Field(min_length=1, max_length=160, description="演示文稿总标题。")
    subtitle: str = Field(default="", max_length=260, description="副标题。")
    author: str = Field(
        default=SYSTEM_AUTHOR,
        max_length=120,
        description="仅用户指定作者时填写；平台标识与作者分开。未指定时保留默认值，由生成器处理。",
    )

    @field_validator("author")
    @classmethod
    def normalize_system_author(cls, author):
        return SYSTEM_AUTHOR if author.strip().casefold() == "firmament" else author

    date_label: str = Field(default="", max_length=60, description="日期或会议名称。")
    theme: Literal[
        "observatory_dark",
        "editorial_light",
        "nebula_slate",
        "academic_ivory",
    ] = Field(
        default="observatory_dark",
        description="视觉配色主题：observatory_dark（深空天文）/ editorial_light（深浅三明治）/ nebula_slate（星云冷灰）/ academic_ivory（学术象牙纸）。",
    )
    slides: list[PresentationSlideSpec] = Field(
        min_length=1,
        max_length=20,
        description="逐页结构化幻灯片内容（用户指定页数时严格匹配，包含封面和总结；未指定时建议 6–12 页）。",
    )
    render_preview_sheet: bool = Field(
        default=True,
        description="是否同时生成一份高清幻灯片总览预览图（*_preview.png）供科研画布即时预览。",
    )


# ---------------------------------------------------------------------------
# 2. Document (.docx / .pdf) schema
# ---------------------------------------------------------------------------


class DocumentSectionSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    heading: str = Field(min_length=1, max_length=160)
    continuation: bool = False  # Internal layout: continue a section without repeating its heading.
    paragraphs: list[str] = Field(default_factory=list, max_length=16)
    bullets: list[str] = Field(default_factory=list, max_length=16)
    callout: str = Field(default="", max_length=600, description="高亮结论/提示框文本。")
    table: PresentationTable | None = Field(default=None)
    image_path: str = Field(default="", max_length=240, description="可选工作区/沙箱图件路径。")
    caption: str = Field(default="", max_length=220)


class CreateDocumentMetadataInput(BrandedDeliverableInput):
    """The only document schema sent to the model; body is generated separately."""

    filename: str = Field(
        default="research_report.docx",
        max_length=120,
        description="输出文件名（.docx 或 .pdf）。",
    )
    format: Literal["docx", "pdf", "both"] = Field(
        description="按用户请求选择 docx、pdf 或 both（同时生成两份）。"
    )
    title: str = Field(min_length=1, max_length=200, description="简短报告标题。")
    subtitle: str = Field(default="", max_length=280)
    author: str = Field(default=SYSTEM_AUTHOR, max_length=120)
    date_label: str = Field(default="", max_length=60)
    single_page_pdf: bool = Field(
        default=False,
        description="仅用户明确要求单页 PDF（例如一页观测记录表）时为 true；默认自然分页。",
    )
    expected_pdf_pages: int | None = Field(
        default=None,
        ge=1,
        le=100,
        description="用户指定 PDF 总页数时填写，否则留空。",
    )
    expected_docx_pages: int | None = Field(
        default=None,
        ge=1,
        le=100,
        description="用户指定 Word 总页数时填写，否则留空。",
    )
    figure_paths: list[Annotated[str, Field(min_length=1, max_length=240)]] = Field(
        default_factory=list,
        max_length=23,
        description="仅填已实际生成或用户提供的工作区图件路径；不填写正文或 Markdown。",
    )

    @model_validator(mode="after")
    def validate_expected_pages(self):
        if self.expected_pdf_pages is not None and self.format not in ("pdf", "both"):
            raise ValueError("PDF page count requires PDF output")
        if self.expected_docx_pages is not None and self.format not in ("docx", "both"):
            raise ValueError("Word page count requires DOCX output")
        if self.single_page_pdf and self.expected_pdf_pages not in (None, 1):
            raise ValueError("Conflicting PDF page requirements")
        return self

    @field_validator("author")
    @classmethod
    def normalize_system_author(cls, author):
        return SYSTEM_AUTHOR if author.strip().casefold() == "firmament" else author


class CreateDocumentInput(CreateDocumentMetadataInput):
    # Internal renderer and restored historical structured requests retain the full schema.
    format: Literal["docx", "pdf", "both"] = Field(default="docx")
    abstract: str = Field(default="", max_length=1600, description="文档摘要或核心发现总览。")
    # Long text reports are drafted as ordinary model text, then rendered by
    # the server. Existing explicit section/table/image specs remain supported.
    draft_from_context: bool = Field(
        default=False,
        description="长篇文字报告设为 true；仅提供标题、格式和文件名，服务端用已核实上下文撰写正文。",
    )
    sections: list[DocumentSectionSpec] = Field(default_factory=list, max_length=24)
    references: list[str] = Field(default_factory=list, max_length=40)

    @model_validator(mode="before")
    @classmethod
    def infer_metadata_mode(cls, data):
        if isinstance(data, dict) and "draft_from_context" not in data and not data.get("sections"):
            return {**data, "draft_from_context": True}
        return data

    @model_validator(mode="after")
    def validate_document_content(self):
        if not self.draft_from_context and not self.sections:
            raise ValueError("请提供 sections，或使用 draft_from_context=true 撰写文字报告。")
        if self.draft_from_context and self.sections:
            raise ValueError("正文撰写模式不应同时提供 sections。")
        if not self.draft_from_context and self.figure_paths:
            raise ValueError("结构化报告须在 sections 中指定图件。")
        return self


# ---------------------------------------------------------------------------
# 3. Spreadsheet (.xlsx) schema
# ---------------------------------------------------------------------------


class SpreadsheetChartSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["bar", "line"] = "bar"
    title: str = Field(min_length=1, max_length=120)
    category_col: int = Field(default=1, ge=1, le=26, description="分类轴列号（从 1 开始）。")
    value_cols: list[int] = Field(
        min_length=1, max_length=6, description="数值列号列表（从 1 开始）。"
    )


class SpreadsheetSheetSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=31, description="工作表名称（<=31 字符）。")
    description: str = Field(default="", max_length=240)
    headers: list[str] = Field(min_length=1, max_length=24)
    rows: list[list[Any]] = Field(default_factory=list, max_length=500)
    summary_formulas: dict[str, str] = Field(
        default_factory=dict,
        description="汇总行公式映射（键为列名或指标名，值为 Excel 公式，例如 {'G_mag': '=AVERAGE(C2:C50)'}）。",
    )
    chart: SpreadsheetChartSpec | None = None


class CreateSpreadsheetInput(BrandedDeliverableInput):
    filename: str = Field(default="analysis_workbook.xlsx", max_length=120)
    title: str = Field(default="科研数据分析工作簿", max_length=160)
    sheets: list[SpreadsheetSheetSpec] = Field(default_factory=list, max_length=12)
    import_csv_paths: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="可选：将工作区已有 CSV（如 Gaia/VizieR 查询表）直接导入为格式化工作表。",
    )


# ---------------------------------------------------------------------------
# Sandbox Python script generators (self-contained, CJK-safe, zero network)
# ---------------------------------------------------------------------------

_PPTX_SCRIPT_TEMPLATE = r'''
import gc
import io
import json
import math
import random
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

SPEC = json.loads(Path("/input/presentation_spec.json").read_text(encoding="utf-8"))
BRAND = SPEC.get("institute_branding")

THEMES = {
    "observatory_dark": {
        "cover_bg": (8, 14, 28),
        "content_bg": (13, 21, 38),
        "card_bg": (22, 34, 60),
        "card_alt": (18, 28, 50),
        "card_border": (44, 64, 102),
        "primary": (56, 189, 248),
        "accent": (245, 158, 11),
        "tertiary": (167, 139, 250),
        "quaternary": (52, 211, 153),
        "pill_bg": (22, 46, 74),
        "callout_bg": (19, 39, 68),
        "title_fg": (248, 250, 252),
        "body_fg": (216, 226, 240),
        "muted_fg": (148, 163, 184),
        "table_hdr_bg": (24, 48, 104),
        "table_hdr_fg": (248, 250, 252),
        "table_row_a": (17, 27, 49),
        "table_row_b": (23, 35, 62),
        "cover_title": (248, 250, 252),
        "cover_sub": (186, 230, 253),
        "is_dark_content": True,
    },
    "editorial_light": {
        "cover_bg": (12, 22, 41),
        "content_bg": (245, 247, 251),
        "card_bg": (255, 255, 255),
        "card_alt": (241, 245, 251),
        "card_border": (203, 213, 225),
        "primary": (29, 78, 216),
        "accent": (217, 119, 6),
        "tertiary": (15, 118, 110),
        "quaternary": (124, 58, 237),
        "pill_bg": (219, 234, 254),
        "callout_bg": (239, 246, 255),
        "title_fg": (15, 23, 42),
        "body_fg": (51, 65, 85),
        "muted_fg": (100, 116, 139),
        "table_hdr_bg": (30, 58, 138),
        "table_hdr_fg": (255, 255, 255),
        "table_row_a": (255, 255, 255),
        "table_row_b": (241, 245, 249),
        "cover_title": (248, 250, 252),
        "cover_sub": (191, 219, 254),
        "is_dark_content": False,
    },
    "nebula_slate": {
        "cover_bg": (17, 24, 39),
        "content_bg": (241, 245, 249),
        "card_bg": (255, 255, 255),
        "card_alt": (238, 242, 255),
        "card_border": (203, 213, 225),
        "primary": (79, 70, 229),
        "accent": (13, 148, 136),
        "tertiary": (225, 29, 72),
        "quaternary": (217, 119, 6),
        "pill_bg": (224, 231, 255),
        "callout_bg": (238, 242, 255),
        "title_fg": (15, 23, 42),
        "body_fg": (51, 65, 85),
        "muted_fg": (100, 116, 139),
        "table_hdr_bg": (55, 48, 163),
        "table_hdr_fg": (255, 255, 255),
        "table_row_a": (255, 255, 255),
        "table_row_b": (238, 242, 255),
        "cover_title": (249, 250, 251),
        "cover_sub": (199, 210, 254),
        "is_dark_content": False,
    },
    "academic_ivory": {
        "cover_bg": (28, 25, 23),
        "content_bg": (250, 248, 244),
        "card_bg": (255, 254, 252),
        "card_alt": (245, 240, 232),
        "card_border": (214, 207, 198),
        "primary": (180, 83, 9),
        "accent": (30, 58, 138),
        "tertiary": (22, 101, 52),
        "quaternary": (126, 34, 206),
        "pill_bg": (254, 243, 199),
        "callout_bg": (247, 242, 234),
        "title_fg": (28, 25, 23),
        "body_fg": (68, 64, 60),
        "muted_fg": (120, 113, 108),
        "table_hdr_bg": (68, 64, 60),
        "table_hdr_fg": (250, 248, 245),
        "table_row_a": (255, 254, 252),
        "table_row_b": (245, 241, 235),
        "cover_title": (250, 248, 245),
        "cover_sub": (254, 215, 170),
        "is_dark_content": False,
    },
}

T = THEMES.get(SPEC.get("theme", "observatory_dark"), THEMES["observatory_dark"])
FONT_NAME = "Microsoft YaHei"
LATIN_FONT = "Segoe UI"
CARD_ACCENTS = [T["primary"], T["accent"], T["tertiary"], T["quaternary"]]


def rgb(triplet):
    return RGBColor(int(triplet[0]), int(triplet[1]), int(triplet[2]))


def hex_rgb(triplet):
    return f"{int(triplet[0]):02X}{int(triplet[1]):02X}{int(triplet[2]):02X}"


def mix_rgb(a, b, t):
    return (
        int(a[0] * (1.0 - t) + b[0] * t),
        int(a[1] * (1.0 - t) + b[1] * t),
        int(a[2] * (1.0 - t) + b[2] * t),
    )


def _visual_units(text):
    u = 0.0
    for ch in str(text or ""):
        u += 1.0 if ord(ch) > 255 else 0.54
    return max(1.0, u)


def fit_pt(text, box_w, box_h, base_pt, min_pt=10.5, line_spacing=1.24):
    raw = str(text or "").replace("**", "")
    if not raw.strip():
        return base_pt
    pt = float(base_pt)
    usable_w = max(0.4, box_w - 0.14)
    usable_h = max(0.24, box_h - 0.08)
    while pt > min_pt + 0.25:
        chars_per_line = max(4.0, (usable_w * 72.0) / (pt * 1.04))
        lines = 0
        for para in raw.split("\n"):
            lines += max(1, math.ceil(_visual_units(para) / chars_per_line))
        needed_h = lines * (pt * line_spacing / 72.0)
        if needed_h <= usable_h:
            break
        pt -= 1.0
    return max(min_pt, pt)


def make_backdrop_png(kind):
    """Render lightweight 1280x720 atmospheric slide backdrop PNG bytes (cached in RAM)."""
    w, h = 1280, 720
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    xn = xx / float(w)
    yn = yy / float(h)

    if kind in ("cover", "section", "summary"):
        base = np.array(T["cover_bg"], dtype=np.float32)
        c1 = np.array(T["primary"], dtype=np.float32)
        c2 = np.array(T["accent"], dtype=np.float32)
        if kind == "cover":
            g1 = np.exp(-(((xn - 0.84) ** 2) / 0.18 + ((yn - 0.24) ** 2) / 0.24)) * 0.22
            g2 = np.exp(-(((xn - 0.18) ** 2) / 0.25 + ((yn - 0.88) ** 2) / 0.18)) * 0.12
        elif kind == "section":
            g1 = np.exp(-(((xn - 0.80) ** 2) / 0.22 + ((yn - 0.50) ** 2) / 0.30)) * 0.20
            g2 = np.exp(-(((xn - 0.12) ** 2) / 0.18 + ((yn - 0.18) ** 2) / 0.20)) * 0.10
        else:
            g1 = np.exp(-(((xn - 0.16) ** 2) / 0.22 + ((yn - 0.82) ** 2) / 0.22)) * 0.18
            g2 = np.exp(-(((xn - 0.88) ** 2) / 0.20 + ((yn - 0.18) ** 2) / 0.22)) * 0.14
        arr = base[None, None, :] * (1.0 - g1[..., None] - g2[..., None]) + c1[None, None, :] * g1[..., None] + c2[None, None, :] * g2[..., None]
        img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB").convert("RGBA")
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        rng = random.Random(42 if kind == "cover" else (99 if kind == "section" else 77))

        # Subtle orbital arcs & starfield geometry
        cx, cy = (int(w * 0.86), int(h * 0.42)) if kind != "summary" else (int(w * 0.88), int(h * 0.22))
        for r_idx, (rx, ry, alpha) in enumerate([(220, 140, 42), (340, 215, 30), (470, 295, 22), (610, 385, 14)]):
            col = (*T["primary"], alpha) if r_idx % 2 == 0 else (*T["accent"], alpha)
            draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], outline=col, width=2 if r_idx < 2 else 1)

        if kind in ("cover", "section"):
            # Fine coordinate dots in upper-right quadrant
            for gx in range(int(w * 0.64), w - 36, 44):
                for gy in range(44, h - 44, 44):
                    if ((gx - cx) ** 2 + (gy - cy) ** 2) ** 0.5 < 560:
                        draw.ellipse([gx - 1, gy - 1, gx + 1, gy + 1], fill=(*T["cover_sub"], 26))
        # Subtle starfield speckles
        for _ in range(52 if kind == "cover" else 34):
            sx = rng.randint(24, w - 24)
            sy = rng.randint(20, h - 20)
            sr = rng.choice([1, 1, 1, 2])
            sa = rng.randint(35, 110)
            sc = T["cover_title"] if rng.random() > 0.25 else T["primary"]
            draw.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(*sc, sa))
        img = Image.alpha_composite(img, overlay).convert("RGB")
    else:
        base = np.array(T["content_bg"], dtype=np.float32)
        c1 = np.array(T["primary"], dtype=np.float32)
        c2 = np.array(T["accent"], dtype=np.float32)
        strength = 0.08 if T["is_dark_content"] else 0.045
        g1 = np.exp(-(((xn - 0.92) ** 2) / 0.18 + ((yn - 0.06) ** 2) / 0.16)) * strength
        g2 = np.exp(-(((xn - 0.06) ** 2) / 0.16 + ((yn - 0.96) ** 2) / 0.14)) * (strength * 0.65)
        arr = base[None, None, :] * (1.0 - g1[..., None] - g2[..., None]) + c1[None, None, :] * g1[..., None] + c2[None, None, :] * g2[..., None]
        img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB").convert("RGBA")
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        # Subtle top-right geometric arc accent
        arc_alpha = 26 if T["is_dark_content"] else 20
        draw.ellipse([w - 280, -170, w + 160, 210], outline=(*T["primary"], arc_alpha), width=2)
        draw.ellipse([w - 210, -110, w + 110, 160], outline=(*T["accent"], arc_alpha - 6), width=1)
        img = Image.alpha_composite(img, overlay).convert("RGB")

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    del yy, xx, xn, yn, arr, img
    return buf.getvalue()


BG_BYTES = {
    "cover": make_backdrop_png("cover"),
    "section": make_backdrop_png("section"),
    "content": make_backdrop_png("content"),
    "summary": make_backdrop_png("summary"),
}


def apply_backdrop(slide, kind):
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = rgb(T["cover_bg"] if kind != "content" else T["content_bg"])
    slide.shapes.add_picture(
        io.BytesIO(BG_BYTES[kind]), Inches(0), Inches(0), width=Inches(13.333), height=Inches(7.5)
    )


def apply_run_font(run, size, color, bold=False):
    run.font.name = FONT_NAME
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = rgb(color)
    rPr = run._r.get_or_add_rPr()
    for tag, face in (("a:latin", LATIN_FONT), ("a:ea", FONT_NAME), ("a:cs", FONT_NAME)):
        el = rPr.find(qn(tag))
        if el is None:
            el = parse_xml(
                f'<{tag} xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" typeface="{face}"/>'
            )
            rPr.append(el)
        else:
            el.set("typeface", face)


def add_rect(slide, left, top, width, height, fill_color, border_color=None, radius=False, border_pt=1.0, corner=0.06):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
    sh = slide.shapes.add_shape(shape_type, Inches(left), Inches(top), Inches(width), Inches(height))
    sh.fill.solid()
    sh.fill.fore_color.rgb = rgb(fill_color)
    if border_color:
        sh.line.color.rgb = rgb(border_color)
        sh.line.width = Pt(border_pt)
    else:
        sh.line.fill.background()
    if radius:
        try:
            sh.adjustments[0] = corner
        except Exception:
            pass
    return sh


def add_oval(slide, left, top, diameter, fill_color, border_color=None, border_pt=1.5):
    sh = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(left), Inches(top), Inches(diameter), Inches(diameter))
    sh.fill.solid()
    sh.fill.fore_color.rgb = rgb(fill_color)
    if border_color:
        sh.line.color.rgb = rgb(border_color)
        sh.line.width = Pt(border_pt)
    else:
        sh.line.fill.background()
    return sh


def add_pill(slide, left, top, width, height, text, bg_color, fg_color, size=10.5, bold=True, align=PP_ALIGN.CENTER):
    sh = add_rect(slide, left, top, width, height, bg_color, radius=True, corner=0.45)
    tf = sh.text_frame
    tf.word_wrap = False
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = Inches(0.08)
    tf.margin_right = Inches(0.08)
    tf.margin_top = Inches(0.01)
    tf.margin_bottom = Inches(0.01)
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = str(text)
    apply_run_font(r, size, fg_color, bold=bold)
    return sh


def add_textbox(slide, left, top, width, height, text, size=16, color=None, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, auto_fit=True, min_pt=10.5):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = Inches(0.05)
    tf.margin_right = Inches(0.05)
    tf.margin_top = Inches(0.03)
    tf.margin_bottom = Inches(0.03)
    p = tf.paragraphs[0]
    p.alignment = align
    p.line_spacing = 1.2
    eff_pt = fit_pt(text, width, height, size, min_pt=min_pt) if auto_fit else size
    r = p.add_run()
    r.text = _BOLD_SPAN_RE.sub(r"\1", str(text or ""))
    apply_run_font(r, eff_pt, color or T["body_fg"], bold=bold)
    return tb


_BOLD_SPAN_RE = re.compile(r"\*\*([^*]+)\*\*")


def write_rich_paragraph(p, text, size, body_color, lead_color=None, bold_lead=True):
    s = str(text or "").strip()
    lc = lead_color or T["title_fg"]
    if "**" in s:
        pos = 0
        for m in _BOLD_SPAN_RE.finditer(s):
            if m.start() > pos:
                r = p.add_run()
                r.text = s[pos:m.start()]
                apply_run_font(r, size, body_color, bold=False)
            rb = p.add_run()
            rb.text = m.group(1)
            apply_run_font(rb, size, lc, bold=True)
            pos = m.end()
        if pos < len(s):
            r = p.add_run()
            r.text = s[pos:]
            apply_run_font(r, size, body_color, bold=False)
        return

    if bold_lead:
        m = re.match(r"^([^：:\n]{1,22})([：:]\s*)(.+)$", s)
        if m:
            r1 = p.add_run()
            r1.text = m.group(1) + m.group(2)
            apply_run_font(r1, size, lc, bold=True)
            r2 = p.add_run()
            r2.text = m.group(3)
            apply_run_font(r2, size, body_color, bold=False)
            return

    r = p.add_run()
    r.text = s
    apply_run_font(r, size, body_color, bold=False)


def add_rich_textbox(slide, left, top, width, height, text, size=14.5, body_color=None, lead_color=None, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, min_pt=10.5):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = Inches(0.05)
    tf.margin_right = Inches(0.05)
    tf.margin_top = Inches(0.03)
    tf.margin_bottom = Inches(0.03)
    eff_pt = fit_pt(text, width, height, size, min_pt=min_pt)
    p = tf.paragraphs[0]
    p.alignment = align
    p.line_spacing = 1.24
    write_rich_paragraph(p, text, eff_pt, body_color or T["body_fg"], lead_color or T["title_fg"])
    return tb


def add_bullets(slide, left, top, width, height, bullets, color=None, lead_color=None, accent_color=None, size=14.5, space_after=8):
    items = [str(b).strip() for b in (bullets or []) if str(b).strip()]
    if not items:
        return None
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = Inches(0.04)
    tf.margin_right = Inches(0.04)
    tf.margin_top = Inches(0.03)
    tf.margin_bottom = Inches(0.03)
    joined = "\n".join(items)
    eff_pt = fit_pt(joined, width - 0.18, height - 0.08 * len(items), size, min_pt=11.0, line_spacing=1.26)
    bc = color or T["body_fg"]
    lc = lead_color or T["title_fg"]
    ac = accent_color or T["primary"]
    for idx, line in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(space_after if len(items) <= 5 else 5)
        p.line_spacing = 1.22
        r_dot = p.add_run()
        r_dot.text = "●  "
        apply_run_font(r_dot, max(9.0, eff_pt - 3.5), ac, bold=True)
        write_rich_paragraph(p, line, eff_pt, bc, lc, bold_lead=True)
    return tb


def add_callout_bar(slide, text, top_y, height=0.62, dark=False):
    if not str(text or "").strip():
        return
    bg = (21, 39, 68) if dark else T["callout_bg"]
    border = (56, 86, 134) if dark else T["card_border"]
    body_c = (232, 240, 250) if dark else T["body_fg"]
    lead_c = (248, 250, 252) if dark else T["primary"]
    add_rect(slide, 0.65, top_y, 12.03, height, bg, border, radius=True, corner=0.14)
    add_rect(slide, 0.65, top_y, 0.10, height, T["accent"])
    add_pill(
        slide,
        0.90,
        top_y + (height - 0.32) / 2.0,
        1.08,
        0.32,
        "核心洞察",
        mix_rgb(T["accent"], bg, 0.78),
        T["accent"],
        size=10,
        bold=True,
    )
    add_rich_textbox(
        slide,
        2.10,
        top_y + 0.05,
        10.42,
        height - 0.10,
        text,
        size=12.8,
        body_color=body_c,
        lead_color=lead_c,
        anchor=MSO_ANCHOR.MIDDLE,
        min_pt=10.5,
    )


def add_header(slide, sspec, page_num, total_pages, dark=False):
    kicker = str(sspec.get("kicker") or SPEC.get("title", "")[:28]).strip()
    fg_title = T["cover_title"] if dark else T["title_fg"]
    fg_muted = (148, 163, 184) if dark else T["muted_fg"]
    pill_bg = (22, 46, 74) if dark else T["pill_bg"]
    add_rect(slide, 0, 0, 13.333, 0.06, T["primary"])
    add_rect(slide, 0, 0, 2.8, 0.06, T["accent"])
    k_w = min(4.2, max(1.3, _visual_units(kicker.upper()) * 0.11 + 0.42))
    add_pill(slide, 0.65, 0.24, k_w, 0.28, kicker.upper(), pill_bg, T["primary"], size=9.5, bold=True)
    title_text = str(sspec.get("title", "")).strip()
    title_pt = fit_pt(title_text, 11.9, 0.56, 25 if len(title_text) <= 26 else 22, min_pt=17)
    add_textbox(slide, 0.65, 0.56, 12.0, 0.58, title_text, size=title_pt, color=fg_title, bold=True, auto_fit=False)
    if sspec.get("subtitle"):
        sub_pt = fit_pt(sspec["subtitle"], 12.0, 0.40, 13.0, min_pt=11.0)
        add_textbox(slide, 0.65, 1.15, 12.0, 0.40, sspec["subtitle"], size=sub_pt, color=fg_muted, auto_fit=False)
        line_y = 1.60
    else:
        line_y = 1.20
    add_rect(slide, 0.65, line_y, 12.03, 0.015, (52, 74, 112) if dark else T["card_border"])
    footer_left = sspec.get("citation") or SPEC.get("author") or ""
    footer_width = 6.25 if BRAND else 9.8
    add_textbox(slide, 0.65, 7.06, footer_width, 0.28, footer_left, size=9.5, color=fg_muted, auto_fit=True, min_pt=8)
    if BRAND:
        add_textbox(slide, 7.10, 7.06, 4.18, 0.28, BRAND["name"], size=9, color=fg_muted, align=PP_ALIGN.RIGHT, auto_fit=True, min_pt=7.5)
    add_textbox(slide, 11.4, 7.06, 1.28, 0.28, f"{page_num:02d} / {total_pages:02d}", size=9.5, color=fg_muted, align=PP_ALIGN.RIGHT, bold=True, auto_fit=False)
    return line_y + 0.20


def resolve_input_image(image_path):
    if not image_path:
        return None
    name = Path(str(image_path)).name
    cand = Path("/input") / name
    if cand.is_file():
        return cand
    return None


def place_image_contain(slide, img_path, left, top, width, height):
    with Image.open(img_path) as im:
        iw, ih = im.size
    if iw <= 0 or ih <= 0:
        return
    box_ratio = width / height
    img_ratio = iw / ih
    if img_ratio > box_ratio:
        draw_w = width
        draw_h = width / img_ratio
        dx = left
        dy = top + (height - draw_h) / 2.0
    else:
        draw_h = height
        draw_w = height * img_ratio
        dx = left + (width - draw_w) / 2.0
        dy = top
    slide.shapes.add_picture(str(img_path), Inches(dx), Inches(dy), width=Inches(draw_w), height=Inches(draw_h))


def style_table_cell(cell, fill_triplet, border_triplet, is_header=False):
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.set("marL", "91440")
    tcPr.set("marR", "91440")
    tcPr.set("marT", "54864")
    tcPr.set("marB", "54864")
    for tag in ("a:lnL", "a:lnR", "a:lnT", "a:lnB", "a:solidFill", "a:noFill"):
        old = tcPr.find(qn(tag))
        if old is not None:
            tcPr.remove(old)
    ns = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    b_w = "12700" if is_header else "6350"
    b_hex = hex_rgb(T["primary"] if is_header else border_triplet)
    lnL = parse_xml(f'<a:lnL {ns} w="0"><a:noFill/></a:lnL>')
    lnR = parse_xml(f'<a:lnR {ns} w="0"><a:noFill/></a:lnR>')
    lnT = parse_xml(f'<a:lnT {ns} w="0"><a:noFill/></a:lnT>')
    lnB = parse_xml(f'<a:lnB {ns} w="{b_w}"><a:solidFill><a:srgbClr val="{b_hex}"/></a:solidFill></a:lnB>')
    for idx_el, el in enumerate((lnL, lnR, lnT, lnB)):
        tcPr.insert(idx_el, el)
    cell.fill.solid()
    cell.fill.fore_color.rgb = rgb(fill_triplet)
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE


_NUMERIC_CELL_RE = re.compile(r"^[+-~≈<>≤≥]?\d[\d,.\s×^Ee+-]*(%|AU|km|m/s|km/s|kg/m³|g/cm³|K|°C|d|yr|h|天|年|倍|颗|个)?$")


prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
blank_layout = prs.slide_layouts[6]

slides_spec = list(SPEC.get("slides") or [])
if not slides_spec or slides_spec[0].get("layout") != "title":
    slides_spec.insert(
        0,
        {
            "layout": "title",
            "kicker": "ASTRONOMY & RESEARCH BRIEFING",
            "title": SPEC.get("title", "演示文稿"),
            "subtitle": SPEC.get("subtitle", ""),
            "citation": SPEC.get("author", ""),
        },
    )

total_slides = len(slides_spec)
section_idx = 0
embedded_images_count = 0
missing_images = []
layout_counts = {}
notes_count = 0

for idx, s in enumerate(slides_spec, start=1):
    slide = prs.slides.add_slide(blank_layout)
    layout = s.get("layout", "bullets")
    layout_counts[layout] = layout_counts.get(layout, 0) + 1
    callout = str(s.get("callout") or "").strip()
    callout_h = 0.62 if callout else 0.0
    callout_gap = 0.16 if callout else 0.0
    bottom_limit = 6.90 - callout_h - callout_gap

    if layout == "title":
        apply_backdrop(slide, "cover")
        add_rect(slide, 0, 0, 0.22, 7.5, T["primary"])
        add_rect(slide, 0.22, 0, 0.05, 7.5, T["accent"])
        hero_img = resolve_input_image(s.get("image_path"))
        if s.get("image_path") and not hero_img:
            missing_images.append(str(s.get("image_path")))

        if BRAND:
            add_textbox(slide, 0.95, 0.51, 11.55, 0.41, BRAND["name"], size=14, color=T["cover_title"], auto_fit=True)
        text_w = 6.95 if hero_img else 11.2
        kicker = str(s.get("kicker") or "FIRMAMENT BRIEFING").strip().upper()
        kw = min(4.6, max(1.6, _visual_units(kicker) * 0.115 + 0.5))
        add_pill(slide, 0.95, 1.38, kw, 0.36, kicker, mix_rgb(T["primary"], T["cover_bg"], 0.78), T["primary"], size=10.5, bold=True)
        t_txt = str(s.get("title") or SPEC.get("title", "")).strip()
        t_pt = fit_pt(t_txt, text_w, 2.05, 38 if not hero_img else 34, min_pt=24)
        add_textbox(slide, 0.95, 1.92, text_w, 2.10, t_txt, size=t_pt, color=T["cover_title"], bold=True, auto_fit=False)
        add_rect(slide, 0.95, 4.10, 1.55, 0.06, T["accent"])
        sub_txt = str(s.get("subtitle") or SPEC.get("subtitle", "")).strip()
        if sub_txt:
            sub_pt = fit_pt(sub_txt, text_w, 1.25, 17.5 if not hero_img else 15.5, min_pt=12.5)
            add_textbox(slide, 0.95, 4.32, text_w, 1.30, sub_txt, size=sub_pt, color=T["cover_sub"], auto_fit=False)
        if hero_img:
            embedded_images_count += 1
            add_rect(slide, 8.20, 0.95, 4.58, 5.15, (15, 25, 46), T["primary"], radius=True, border_pt=1.25, corner=0.05)
            place_image_contain(slide, hero_img, 8.34, 1.10, 4.30, 4.85)
        meta_parts = [p for p in [SPEC.get("author"), SPEC.get("date_label"), s.get("citation")] if p]
        add_rect(slide, 0.95, 6.22, 11.80, 0.015, (64, 84, 118))
        add_textbox(slide, 0.95, 6.38, 11.80, 0.42, "  ·  ".join(dict.fromkeys(meta_parts)), size=12.5, color=(160, 178, 204), auto_fit=False)

    elif layout == "section":
        section_idx += 1
        apply_backdrop(slide, "section")
        add_rect(slide, 0, 0, 13.333, 0.08, T["accent"])
        add_pill(slide, 0.95, 1.48, 1.48, 0.34, f"SECTION {section_idx:02d}", mix_rgb(T["accent"], T["cover_bg"], 0.78), T["accent"], size=10.5, bold=True)
        add_textbox(slide, 0.95, 1.92, 3.2, 1.25, f"{section_idx:02d}", size=66, color=T["primary"], bold=True, auto_fit=False)
        add_rect(slide, 0.95, 3.25, 1.9, 0.07, T["accent"])
        st_title = str(s.get("title", "")).strip()
        add_textbox(slide, 0.95, 3.52, 10.8, 1.35, st_title, size=fit_pt(st_title, 10.8, 1.35, 34, min_pt=24), color=T["cover_title"], bold=True, auto_fit=False)
        if s.get("subtitle"):
            add_textbox(slide, 0.95, 4.92, 10.4, 1.0, s["subtitle"], size=17, color=T["cover_sub"])
        if BRAND:
            add_textbox(slide, 0.95, 7.06, 10.2, 0.28, BRAND["name"], size=9.5, color=(148, 163, 184), auto_fit=False)
        add_textbox(slide, 11.4, 7.06, 1.28, 0.28, f"{idx:02d} / {total_slides:02d}", size=9.5, color=(148, 163, 184), align=PP_ALIGN.RIGHT, bold=True, auto_fit=False)

    elif layout == "summary":
        apply_backdrop(slide, "summary")
        top_y = add_header(slide, s, idx, total_slides, dark=True)
        bullets = [str(b).strip() for b in (s.get("bullets") or []) if str(b).strip()]
        n = max(1, len(bullets))
        card_h = min(1.04, (bottom_limit - top_y - 0.14 * max(0, n - 1)) / n)
        for bi_idx, item in enumerate(bullets):
            cy = top_y + bi_idx * (card_h + 0.13)
            ac = CARD_ACCENTS[bi_idx % len(CARD_ACCENTS)]
            add_rect(slide, 0.65, cy, 12.03, card_h, (20, 32, 56), (48, 70, 110), radius=True, corner=0.10)
            add_rect(slide, 0.65, cy, 0.10, card_h, ac)
            add_pill(slide, 0.92, cy + (card_h - 0.42) / 2.0, 0.56, 0.42, f"{bi_idx + 1:02d}", mix_rgb(ac, (20, 32, 56), 0.78), ac, size=13, bold=True)
            add_rich_textbox(slide, 1.66, cy + 0.06, 10.82, card_h - 0.12, item, size=14.8, body_color=(226, 234, 246), lead_color=(248, 250, 252), anchor=MSO_ANCHOR.MIDDLE, min_pt=11.0)
        if callout:
            add_callout_bar(slide, callout, bottom_limit + callout_gap, callout_h, dark=True)

    elif layout == "metrics":
        apply_backdrop(slide, "content")
        top_y = add_header(slide, s, idx, total_slides)
        metrics = list(s.get("metrics") or [])[:4]
        has_bullets = bool(s.get("bullets"))
        if metrics:
            m_count = len(metrics)
            gap = 0.24
            card_w = (12.03 - gap * (m_count - 1)) / m_count
            card_h = 2.55 if has_bullets else min(3.75, bottom_limit - top_y)
            for mi, m in enumerate(metrics):
                cx = 0.65 + mi * (card_w + gap)
                ac = CARD_ACCENTS[mi % len(CARD_ACCENTS)]
                add_rect(slide, cx, top_y, card_w, card_h, T["card_bg"], T["card_border"], radius=True, corner=0.07)
                add_rect(slide, cx, top_y, card_w, 0.09, ac)
                val_txt = str(m.get("value", ""))
                val_pt = fit_pt(val_txt, card_w - 0.40, 0.92, 34 if m_count <= 3 else 28, min_pt=19)
                add_textbox(slide, cx + 0.20, top_y + 0.26, card_w - 0.40, 0.92, val_txt, size=val_pt, color=ac, bold=True, auto_fit=False)
                add_textbox(slide, cx + 0.20, top_y + 1.24, card_w - 0.40, 0.46, m.get("label", ""), size=14, color=T["title_fg"], bold=True)
                if m.get("note"):
                    add_textbox(slide, cx + 0.20, top_y + 1.72, card_w - 0.40, card_h - 1.84, m["note"], size=11.8, color=T["muted_fg"])
            if has_bullets:
                by = top_y + card_h + 0.22
                bh = max(1.1, bottom_limit - by)
                add_rect(slide, 0.65, by, 12.03, bh, T["card_bg"], T["card_border"], radius=True, corner=0.06)
                add_rect(slide, 0.65, by, 0.09, bh, T["primary"])
                add_bullets(slide, 0.92, by + 0.16, 11.55, bh - 0.28, s["bullets"], size=14.0, space_after=6)
        elif has_bullets:
            add_bullets(slide, 0.65, top_y, 12.03, bottom_limit - top_y, s["bullets"], size=15.5)
        if callout:
            add_callout_bar(slide, callout, bottom_limit + callout_gap, callout_h, dark=T["is_dark_content"])

    elif layout == "cards_grid":
        apply_backdrop(slide, "content")
        top_y = add_header(slide, s, idx, total_slides)
        cards = list(s.get("cards") or [])[:6]
        if not cards and s.get("bullets"):
            for bi_i, btxt in enumerate(s["bullets"][:6]):
                parts = re.split(r"[：:]", str(btxt), maxsplit=1)
                cards.append({
                    "badge": f"{bi_i + 1:02d}",
                    "title": parts[0].replace("**", "").strip(),
                    "value": "",
                    "body": parts[1].strip() if len(parts) > 1 else str(btxt),
                })
        n_cards = len(cards)
        if n_cards > 0:
            cols = 2 if n_cards in (2, 4) else (3 if n_cards in (3, 5, 6) else 1)
            rows = math.ceil(n_cards / cols)
            gx, gy = 0.24, 0.22
            cw = (12.03 - gx * (cols - 1)) / cols
            ch = (bottom_limit - top_y - gy * (rows - 1)) / rows
            for ci, c in enumerate(cards):
                r_i, c_i = divmod(ci, cols)
                cx = 0.65 + c_i * (cw + gx)
                cy = top_y + r_i * (ch + gy)
                ac = CARD_ACCENTS[ci % len(CARD_ACCENTS)]
                add_rect(slide, cx, cy, cw, ch, T["card_bg"], T["card_border"], radius=True, corner=0.06)
                add_rect(slide, cx, cy, cw, 0.08, ac)
                badge_txt = str(c.get("badge") or f"{ci + 1:02d}").strip()
                bw = min(cw * 0.50, max(0.62, _visual_units(badge_txt) * 0.115 + 0.34))
                add_pill(slide, cx + 0.20, cy + 0.20, bw, 0.30, badge_txt, mix_rgb(ac, T["card_bg"], 0.80), ac, size=10, bold=True)
                if c.get("value"):
                    add_textbox(slide, cx + 0.20 + bw + 0.10, cy + 0.16, cw - bw - 0.50, 0.38, c["value"], size=16 if cols == 2 else 14, color=ac, bold=True, align=PP_ALIGN.RIGHT)
                title_y = cy + 0.58
                add_textbox(slide, cx + 0.20, title_y, cw - 0.40, 0.42, c.get("title", ""), size=16.5 if cols == 2 else 14.8, color=T["title_fg"], bold=True)
                add_rect(slide, cx + 0.20, title_y + 0.44, cw - 0.40, 0.012, T["card_border"])
                body_y = title_y + 0.52
                body_h = max(0.55, cy + ch - body_y - 0.14)
                add_rich_textbox(slide, cx + 0.20, body_y, cw - 0.40, body_h, c.get("body", ""), size=13.5 if rows == 2 else 14.5, body_color=T["body_fg"], lead_color=T["title_fg"], min_pt=10.5)
        if callout:
            add_callout_bar(slide, callout, bottom_limit + callout_gap, callout_h, dark=T["is_dark_content"])

    elif layout == "timeline":
        apply_backdrop(slide, "content")
        top_y = add_header(slide, s, idx, total_slides)
        items = list(s.get("timeline_items") or [])[:6]
        if not items and s.get("bullets"):
            for ti, btxt in enumerate(s["bullets"][:5]):
                parts = re.split(r"[：:]", str(btxt), maxsplit=1)
                items.append({
                    "phase": f"0{ti + 1}",
                    "title": parts[0].replace("**", "").strip(),
                    "detail": parts[1].strip() if len(parts) > 1 else str(btxt),
                })
        n_it = len(items)
        if n_it > 0:
            track_y = top_y + 0.88
            add_rect(slide, 1.10, track_y, 11.13, 0.05, T["card_border"])
            add_rect(slide, 1.10, track_y, 11.13 * 0.45, 0.05, T["primary"])
            gap = 0.18
            cw = (12.03 - gap * (n_it - 1)) / n_it
            card_top = track_y + 0.46
            card_h = max(1.8, bottom_limit - card_top)
            for ti, item in enumerate(items):
                cx = 0.65 + ti * (cw + gap)
                mid_x = cx + cw / 2.0
                ac = CARD_ACCENTS[ti % len(CARD_ACCENTS)]
                # Phase pill above node
                pw = min(cw - 0.10, max(0.95, _visual_units(item.get("phase", "")) * 0.11 + 0.36))
                add_pill(slide, mid_x - pw / 2.0, top_y + 0.10, pw, 0.34, item.get("phase", ""), mix_rgb(ac, T["content_bg"], 0.80), ac, size=10.5, bold=True)
                # Circular milestone node
                add_oval(slide, mid_x - 0.20, track_y - 0.175, 0.40, ac, T["content_bg"], border_pt=2.0)
                add_textbox(slide, mid_x - 0.20, track_y - 0.16, 0.40, 0.36, str(ti + 1), size=11, color=(255, 255, 255) if not T["is_dark_content"] else (11, 17, 32), bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, auto_fit=False)
                # Connector stem
                add_rect(slide, mid_x - 0.015, track_y + 0.22, 0.03, 0.24, ac)
                # Detail card
                add_rect(slide, cx, card_top, cw, card_h, T["card_bg"], T["card_border"], radius=True, corner=0.06)
                add_rect(slide, cx, card_top, cw, 0.07, ac)
                add_textbox(slide, cx + 0.16, card_top + 0.20, cw - 0.32, 0.56, item.get("title", ""), size=14.5 if n_it <= 4 else 13.0, color=T["title_fg"], bold=True)
                add_rich_textbox(slide, cx + 0.16, card_top + 0.80, cw - 0.32, card_h - 0.94, item.get("detail", ""), size=12.5 if n_it <= 4 else 11.5, body_color=T["body_fg"], lead_color=T["title_fg"], min_pt=10.0)
        if callout:
            add_callout_bar(slide, callout, bottom_limit + callout_gap, callout_h, dark=T["is_dark_content"])

    elif layout == "hero_image":
        apply_backdrop(slide, "content")
        top_y = add_header(slide, s, idx, total_slides)
        img_file = resolve_input_image(s.get("image_path"))
        if s.get("image_path") and not img_file:
            missing_images.append(str(s.get("image_path")))
        takeaways = [str(b).strip() for b in (s.get("bullets") or []) if str(b).strip()][:3]
        bottom_cards_h = 1.08 if takeaways else 0.0
        img_area_h = bottom_limit - top_y - (bottom_cards_h + 0.18 if takeaways else 0.0)
        cap_h = 0.32 if s.get("caption") else 0.0
        if img_file:
            embedded_images_count += 1
            add_rect(slide, 0.65, top_y, 12.03, img_area_h - cap_h, T["card_bg"], T["card_border"], radius=True, corner=0.04)
            place_image_contain(slide, img_file, 0.80, top_y + 0.10, 11.73, img_area_h - cap_h - 0.20)
            if s.get("caption"):
                add_textbox(slide, 0.65, top_y + img_area_h - cap_h + 0.03, 12.03, 0.28, s["caption"], size=10.5, color=T["muted_fg"], align=PP_ALIGN.CENTER, auto_fit=False)
        else:
            add_rect(slide, 0.65, top_y, 12.03, img_area_h, T["card_bg"], T["card_border"], radius=True, corner=0.04)
            add_textbox(slide, 1.0, top_y + 0.5, 11.3, 1.2, s.get("caption") or "视觉主图占位", size=16, color=T["muted_fg"], align=PP_ALIGN.CENTER)
        if takeaways:
            ty = top_y + img_area_h + 0.16
            tw = (12.03 - 0.20 * (len(takeaways) - 1)) / len(takeaways)
            for ki, ktxt in enumerate(takeaways):
                kx = 0.65 + ki * (tw + 0.20)
                ac = CARD_ACCENTS[ki % len(CARD_ACCENTS)]
                add_rect(slide, kx, ty, tw, bottom_cards_h, T["card_bg"], T["card_border"], radius=True, corner=0.08)
                add_rect(slide, kx, ty, 0.08, bottom_cards_h, ac)
                add_rich_textbox(slide, kx + 0.20, ty + 0.08, tw - 0.30, bottom_cards_h - 0.16, ktxt, size=12.4, body_color=T["body_fg"], lead_color=T["title_fg"], anchor=MSO_ANCHOR.MIDDLE, min_pt=10.0)
        if callout:
            add_callout_bar(slide, callout, bottom_limit + callout_gap, callout_h, dark=T["is_dark_content"])

    elif layout in ("two_column", "comparison"):
        apply_backdrop(slide, "content")
        top_y = add_header(slide, s, idx, total_slides)
        col_w = 5.82
        col_h = bottom_limit - top_y
        hdr_h = 0.56
        # Left card with colored header band
        add_rect(slide, 0.65, top_y, col_w, col_h, T["card_bg"], T["card_border"], radius=True, corner=0.05)
        add_rect(slide, 0.65, top_y, col_w, hdr_h, mix_rgb(T["primary"], T["card_bg"], 0.80), radius=False)
        add_rect(slide, 0.65, top_y, col_w, 0.07, T["primary"])
        l_title = s.get("left_title") or ("方案 A" if layout == "comparison" else "核心维度一")
        add_textbox(slide, 0.88, top_y + 0.10, col_w - 0.46, hdr_h - 0.12, l_title, size=16.5, color=T["primary"], bold=True, anchor=MSO_ANCHOR.MIDDLE)
        left_items = s.get("left_bullets") or s.get("bullets", [])[: len(s.get("bullets", [])) // 2]
        add_bullets(slide, 0.88, top_y + hdr_h + 0.18, col_w - 0.46, col_h - hdr_h - 0.32, left_items, accent_color=T["primary"], size=14.2, space_after=9)
        # Right card with colored header band
        rx = 0.65 + col_w + 0.39
        add_rect(slide, rx, top_y, col_w, col_h, T["card_bg"], T["card_border"], radius=True, corner=0.05)
        add_rect(slide, rx, top_y, col_w, hdr_h, mix_rgb(T["accent"], T["card_bg"], 0.80), radius=False)
        add_rect(slide, rx, top_y, col_w, 0.07, T["accent"])
        r_title = s.get("right_title") or ("方案 B" if layout == "comparison" else "核心维度二")
        add_textbox(slide, rx + 0.23, top_y + 0.10, col_w - 0.46, hdr_h - 0.12, r_title, size=16.5, color=T["accent"], bold=True, anchor=MSO_ANCHOR.MIDDLE)
        right_items = s.get("right_bullets") or s.get("bullets", [])[len(s.get("bullets", [])) // 2 :]
        add_bullets(slide, rx + 0.23, top_y + hdr_h + 0.18, col_w - 0.46, col_h - hdr_h - 0.32, right_items, accent_color=T["accent"], size=14.2, space_after=9)
        if layout == "comparison":
            vx = 0.65 + col_w + 0.195 - 0.25
            vy = top_y + hdr_h / 2.0 - 0.25
            add_oval(slide, vx, vy, 0.50, T["content_bg"], T["card_border"], border_pt=1.5)
            add_textbox(slide, vx, vy + 0.02, 0.50, 0.46, "VS", size=11, color=T["accent"], bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, auto_fit=False)
        if callout:
            add_callout_bar(slide, callout, bottom_limit + callout_gap, callout_h, dark=T["is_dark_content"])

    elif layout == "table" and s.get("table"):
        apply_backdrop(slide, "content")
        top_y = add_header(slide, s, idx, total_slides)
        tbl_spec = s["table"]
        headers = list(tbl_spec.get("headers") or [])
        rows = list(tbl_spec.get("rows") or [])
        nrows = len(rows) + 1
        ncols = max(1, len(headers))
        has_extra = bool(s.get("bullets"))
        avail_h = (bottom_limit - top_y - (1.15 if has_extra else 0.0))
        tbl_h = min(avail_h, max(1.5, nrows * 0.44))
        tbl_shape = slide.shapes.add_table(nrows, ncols, Inches(0.65), Inches(top_y), Inches(12.03), Inches(tbl_h))
        table = tbl_shape.table
        # Detect numeric columns for clean right-alignment
        numeric_cols = set()
        for c_idx in range(1, ncols):
            vals = [str(row[c_idx]).strip() for row in rows if c_idx < len(row) and str(row[c_idx]).strip()]
            if vals and sum(1 for v in vals if _NUMERIC_CELL_RE.match(v)) >= max(1, len(vals) * 0.6):
                numeric_cols.add(c_idx)
        for c_idx, h_text in enumerate(headers):
            cell = table.cell(0, c_idx)
            style_table_cell(cell, T["table_hdr_bg"], T["primary"], is_header=True)
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.RIGHT if c_idx in numeric_cols else PP_ALIGN.LEFT
            r = p.add_run()
            r.text = str(h_text)
            apply_run_font(r, 11.8 if ncols <= 6 else 10.5, T["table_hdr_fg"], bold=True)
        for r_idx, row in enumerate(rows, start=1):
            row_bg = T["table_row_a"] if r_idx % 2 == 1 else T["table_row_b"]
            for c_idx in range(ncols):
                val = str(row[c_idx]) if c_idx < len(row) else ""
                cell = table.cell(r_idx, c_idx)
                style_table_cell(cell, row_bg, T["card_border"], is_header=False)
                p = cell.text_frame.paragraphs[0]
                p.alignment = PP_ALIGN.RIGHT if c_idx in numeric_cols else PP_ALIGN.LEFT
                r = p.add_run()
                r.text = val
                apply_run_font(
                    r,
                    11.2 if ncols <= 6 else 10.2,
                    T["title_fg"] if c_idx == 0 else T["body_fg"],
                    bold=(c_idx == 0),
                )
        if has_extra:
            by = top_y + tbl_h + 0.16
            add_bullets(slide, 0.65, by, 12.03, max(0.75, bottom_limit - by), s["bullets"], size=12.8, space_after=4)
        elif s.get("caption") and not callout:
            add_textbox(slide, 0.65, top_y + tbl_h + 0.12, 12.03, 0.42, s["caption"], size=11.5, color=T["muted_fg"])
        if callout:
            add_callout_bar(slide, callout, bottom_limit + callout_gap, callout_h, dark=T["is_dark_content"])

    elif layout == "image_text":
        apply_backdrop(slide, "content")
        top_y = add_header(slide, s, idx, total_slides)
        img_file = resolve_input_image(s.get("image_path"))
        if s.get("image_path") and not img_file:
            missing_images.append(str(s.get("image_path")))
        avail_h = bottom_limit - top_y
        if img_file:
            embedded_images_count += 1
            cap_h = 0.36 if s.get("caption") else 0.0
            add_rect(slide, 0.65, top_y, 7.35, avail_h - cap_h, T["card_bg"], T["card_border"], radius=True, corner=0.04)
            place_image_contain(slide, img_file, 0.78, top_y + 0.12, 7.09, avail_h - cap_h - 0.24)
            if s.get("caption"):
                add_textbox(slide, 0.65, top_y + avail_h - cap_h + 0.04, 7.35, 0.30, s["caption"], size=10.5, color=T["muted_fg"], auto_fit=False)
            rx = 8.22
            rw = 4.46
            add_rect(slide, rx, top_y, rw, avail_h, T["card_bg"], T["card_border"], radius=True, corner=0.05)
            add_rect(slide, rx, top_y, rw, 0.08, T["accent"])
            add_pill(slide, rx + 0.22, top_y + 0.22, 1.15, 0.30, "核心解读", mix_rgb(T["accent"], T["card_bg"], 0.80), T["accent"], size=10, bold=True)
            add_bullets(slide, rx + 0.20, top_y + 0.62, rw - 0.40, avail_h - 0.76, s.get("bullets") or [], accent_color=T["accent"], size=13.8, space_after=9)
        else:
            add_rect(slide, 0.65, top_y, 12.03, avail_h, T["card_bg"], T["card_border"], radius=True, corner=0.05)
            add_bullets(slide, 0.95, top_y + 0.24, 11.4, avail_h - 0.42, s.get("bullets") or [], size=15.5)
        if callout:
            add_callout_bar(slide, callout, bottom_limit + callout_gap, callout_h, dark=T["is_dark_content"])

    else:  # bullets — upgraded to structured numbered point cards (no plain wall-of-text!)
        apply_backdrop(slide, "content")
        top_y = add_header(slide, s, idx, total_slides)
        avail_h = bottom_limit - top_y
        items = [str(b).strip() for b in (s.get("bullets") or [s.get("subtitle", "")]) if str(b).strip()]
        n_items = len(items)
        if 2 <= n_items <= 4:
            gap = 0.16
            ch = min(1.22, (avail_h - gap * (n_items - 1)) / n_items)
            for bi_i, btxt in enumerate(items):
                cy = top_y + bi_i * (ch + gap)
                ac = CARD_ACCENTS[bi_i % len(CARD_ACCENTS)]
                add_rect(slide, 0.65, cy, 12.03, ch, T["card_bg"], T["card_border"], radius=True, corner=0.08)
                add_rect(slide, 0.65, cy, 0.09, ch, ac)
                add_pill(slide, 0.92, cy + (ch - 0.42) / 2.0, 0.56, 0.42, f"{bi_i + 1:02d}", mix_rgb(ac, T["card_bg"], 0.80), ac, size=13, bold=True)
                add_rich_textbox(slide, 1.66, cy + 0.08, 10.80, ch - 0.16, btxt, size=14.8, body_color=T["body_fg"], lead_color=T["title_fg"], anchor=MSO_ANCHOR.MIDDLE, min_pt=11.0)
        elif n_items >= 5:
            cols = 2
            rows = math.ceil(min(n_items, 6) / cols)
            gx, gy = 0.24, 0.18
            cw = (12.03 - gx) / cols
            ch = (avail_h - gy * (rows - 1)) / rows
            for bi_i, btxt in enumerate(items[:6]):
                r_i, c_i = divmod(bi_i, cols)
                cx = 0.65 + c_i * (cw + gx)
                cy = top_y + r_i * (ch + gy)
                ac = CARD_ACCENTS[bi_i % len(CARD_ACCENTS)]
                add_rect(slide, cx, cy, cw, ch, T["card_bg"], T["card_border"], radius=True, corner=0.07)
                add_rect(slide, cx, cy, 0.08, ch, ac)
                add_pill(slide, cx + 0.20, cy + 0.18, 0.50, 0.32, f"{bi_i + 1:02d}", mix_rgb(ac, T["card_bg"], 0.80), ac, size=11, bold=True)
                add_rich_textbox(slide, cx + 0.82, cy + 0.12, cw - 0.98, ch - 0.24, btxt, size=13.4, body_color=T["body_fg"], lead_color=T["title_fg"], anchor=MSO_ANCHOR.MIDDLE, min_pt=10.5)
        else:
            add_rect(slide, 0.65, top_y, 12.03, avail_h, T["card_bg"], T["card_border"], radius=True, corner=0.06)
            add_rect(slide, 0.65, top_y, 0.10, avail_h, T["primary"])
            add_bullets(slide, 1.02, top_y + 0.28, 11.35, avail_h - 0.48, items, size=16.0)
        if callout:
            add_callout_bar(slide, callout, bottom_limit + callout_gap, callout_h, dark=T["is_dark_content"])

    if s.get("notes"):
        notes_count += 1
        slide.notes_slide.notes_text_frame.text = str(s["notes"])

out_pptx = Path("/output") / SPEC["filename"]
prs.save(str(out_pptx))

# Reload structural verification
verify_prs = Presentation(str(out_pptx))
verified_slide_count = len(verify_prs.slides)
if verified_slide_count != total_slides:
    raise ValueError("PPTX slide count does not match the requested slides")
pptx_size_bytes = out_pptx.stat().st_size

# Release python-pptx DOM & backdrop buffers before rendering lightweight contact-sheet preview
del prs, verify_prs
gc.collect()

quality_warnings = []
if missing_images:
    quality_warnings.append(f"以下图片路径未找到，已降级渲染: {', '.join(missing_images)}")
plain_bullets_ratio = layout_counts.get("bullets", 0) / max(1, total_slides)
if total_slides >= 6 and plain_bullets_ratio > 0.4:
    quality_warnings.append("普通要点页占比偏高，建议使用 cards_grid / timeline / hero_image / comparison 提升视觉节奏")
if total_slides >= 6 and embedded_images_count < 2:
    quality_warnings.append("嵌入配图偏少，建议先生成主题融合的高清科研图表并嵌入关键页面")

preview_generated = False
preview_error = ""

# Ultra-fast, memory-safe (<25 MB RAM) pure Pillow visual contact-sheet preview of all slides
if SPEC.get("render_preview_sheet", True):
    try:
        def _find_font(bold=False):
            candidates = (
                [
                    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
                    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
                    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
                ]
                if bold
                else [
                    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
                    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
                    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
                ]
            )
            for fpath, fidx in candidates:
                if Path(fpath).is_file():
                    return fpath, fidx
            return None, 0

        FONT_REG_PATH, FONT_REG_IDX = _find_font(False)
        FONT_BOLD_PATH, FONT_BOLD_IDX = _find_font(True)
        _font_cache = {}

        def _font(sz, bold=False):
            key = (int(sz), bold)
            if key not in _font_cache:
                path, idx_f = (FONT_BOLD_PATH, FONT_BOLD_IDX) if bold else (FONT_REG_PATH, FONT_REG_IDX)
                if path:
                    try:
                        _font_cache[key] = ImageFont.truetype(path, int(sz), index=idx_f)
                    except Exception:
                        _font_cache[key] = ImageFont.truetype(path, int(sz))
                else:
                    _font_cache[key] = ImageFont.load_default()
            return _font_cache[key]

        _PREVIEW_GLYPH_MAP = str.maketrans({
            "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
            "⊕": "E", "⊙": "S", "▸": "•",
        })

        def _clean_preview_text(text):
            return str(text or "").replace("**", "").translate(_PREVIEW_GLYPH_MAP).strip()

        def _wrap_px(draw, text, font, max_w, max_lines=3):
            clean = _clean_preview_text(text)
            if not clean:
                return []
            out = []
            for para in clean.split("\n"):
                cur = ""
                for ch in para:
                    cand = cur + ch
                    if draw.textlength(cand, font=font) <= max_w or not cur:
                        cur = cand
                    else:
                        out.append(cur)
                        cur = ch
                        if len(out) >= max_lines:
                            break
                if cur and len(out) < max_lines:
                    out.append(cur)
                if len(out) >= max_lines:
                    break
            return out[:max_lines]

        def _draw_wrapped(draw, x, y, text, font, fill, max_w, max_lines=2, line_gap=3):
            lines = _wrap_px(draw, text, font, max_w, max_lines)
            lh = int(font.size * 1.24) if hasattr(font, "size") else 14
            for li, ln in enumerate(lines):
                draw.text((x, y + li * (lh + line_gap)), ln, font=font, fill=fill)
            return y + len(lines) * (lh + line_gap)

        def _paste_contain(canvas, img_path, box):
            bx, by, bw, bh = box
            with Image.open(img_path) as im_raw:
                im = im_raw.convert("RGB")
                im.thumbnail((max(16, int(bw)), max(16, int(bh))), Image.Resampling.LANCZOS)
                iw, ih = im.size
                px = int(bx + (bw - iw) / 2)
                py = int(by + (bh - ih) / 2)
                canvas.paste(im, (px, py))

        cols = 2 if total_slides <= 4 else 3
        rows = math.ceil(total_slides / cols)
        tw, th = 560, 315
        pad = 22
        hdr_h = 54
        sheet_w = pad + cols * (tw + pad)
        sheet_h = hdr_h + pad + rows * (th + pad)
        sheet_bg = (9, 15, 29) if T["is_dark_content"] else (226, 232, 240)
        sheet = Image.new("RGB", (sheet_w, sheet_h), sheet_bg)
        draw = ImageDraw.Draw(sheet)

        # Contact sheet top bar
        draw.rectangle([0, 0, sheet_w, hdr_h], fill=T["cover_bg"])
        draw.rectangle([0, hdr_h - 3, sheet_w, hdr_h], fill=T["primary"])
        draw.text((pad, 14), _clean_preview_text(SPEC.get("title", "演示文稿"))[:44], font=_font(20, True), fill=T["cover_title"])
        meta_r = f"{total_slides} Slides  ·  {SPEC.get('theme', 'observatory_dark')}"
        mw = draw.textlength(meta_r, font=_font(13, False))
        draw.text((sheet_w - pad - mw, 19), meta_r, font=_font(13, False), fill=T["cover_sub"])

        # Pre-resize cached backdrop thumbnails for crisp tile visuals
        tile_bgs = {}
        for k_bg, raw_b in BG_BYTES.items():
            with Image.open(io.BytesIO(raw_b)) as bim:
                tile_bgs[k_bg] = bim.resize((tw, th), Image.Resampling.BILINEAR)
        BG_BYTES.clear()

        prev_sec_idx = 0
        for idx_i, s in enumerate(slides_spec):
            r_i, c_i = divmod(idx_i, cols)
            ox = pad + c_i * (tw + pad)
            oy = hdr_h + pad + r_i * (th + pad)
            ly = s.get("layout", "bullets")
            bg_key = "cover" if ly == "title" else ("section" if ly == "section" else ("summary" if ly == "summary" else "content"))
            sheet.paste(tile_bgs[bg_key], (ox, oy))
            draw.rectangle([ox, oy, ox + tw, oy + th], outline=T["card_border"], width=1)
            is_dark = bg_key != "content" or T["is_dark_content"]
            fg_t = T["cover_title"] if is_dark else T["title_fg"]
            fg_b = T["cover_sub"] if bg_key != "content" else T["body_fg"]
            fg_m = (148, 163, 184) if is_dark else T["muted_fg"]

            if ly == "title":
                draw.rectangle([ox, oy, ox + 10, oy + th], fill=T["primary"])
                draw.rectangle([ox + 10, oy, ox + 13, oy + th], fill=T["accent"])
                hero = resolve_input_image(s.get("image_path"))
                tw_txt = 290 if hero else (tw - 80)
                _draw_wrapped(draw, ox + 38, oy + 76, s.get("title", ""), _font(22, True), T["cover_title"], tw_txt, 3, 4)
                draw.rectangle([ox + 38, oy + 178, ox + 112, oy + 182], fill=T["accent"])
                _draw_wrapped(draw, ox + 38, oy + 194, s.get("subtitle") or SPEC.get("subtitle", ""), _font(12, False), T["cover_sub"], tw_txt, 2, 3)
                if hero:
                    draw.rounded_rectangle([ox + 345, oy + 40, ox + tw - 24, oy + th - 48], radius=8, fill=(15, 25, 46), outline=T["primary"], width=1)
                    _paste_contain(sheet, hero, (ox + 351, oy + 46, tw - 381, th - 100))
            elif ly == "section":
                prev_sec_idx += 1
                draw.rectangle([ox, oy, ox + tw, oy + 4], fill=T["accent"])
                draw.text((ox + 42, oy + 72), f"{prev_sec_idx:02d}", font=_font(38, True), fill=T["primary"])
                draw.rectangle([ox + 42, oy + 134, ox + 126, oy + 138], fill=T["accent"])
                _draw_wrapped(draw, ox + 42, oy + 150, s.get("title", ""), _font(20, True), T["cover_title"], tw - 84, 2, 4)
                _draw_wrapped(draw, ox + 42, oy + 214, s.get("subtitle", ""), _font(12, False), T["cover_sub"], tw - 84, 2, 3)
            else:
                draw.rectangle([ox, oy, ox + tw, oy + 3], fill=T["primary"])
                draw.rectangle([ox, oy, ox + 110, oy + 3], fill=T["accent"])
                _draw_wrapped(draw, ox + 26, oy + 20, s.get("title", ""), _font(15, True), fg_t, tw - 76, 1, 2)
                draw.line([ox + 26, oy + 48, ox + tw - 26, oy + 48], fill=T["card_border"], width=1)
                has_callout = bool(str(s.get("callout") or "").strip())
                callout_px = 30 if has_callout else 0
                bx, by, bw, bh = ox + 26, oy + 58, tw - 52, th - 84 - callout_px
                if ly == "metrics" and s.get("metrics"):
                    ms = s["metrics"][:4]
                    mw_c = (bw - 10 * (len(ms) - 1)) / len(ms)
                    mh_c = min(bh, 138)
                    for mi, m in enumerate(ms):
                        mx = int(bx + mi * (mw_c + 10))
                        ac = CARD_ACCENTS[mi % len(CARD_ACCENTS)]
                        draw.rounded_rectangle([mx, by, int(mx + mw_c), by + mh_c], radius=6, fill=T["card_bg"], outline=T["card_border"])
                        draw.rectangle([mx, by, int(mx + mw_c), by + 4], fill=ac)
                        _draw_wrapped(draw, mx + 9, by + 16, m.get("value", ""), _font(17, True), ac, mw_c - 18, 1)
                        _draw_wrapped(draw, mx + 9, by + 54, m.get("label", ""), _font(10, True), T["title_fg"], mw_c - 18, 2, 2)
                        if m.get("note"):
                            _draw_wrapped(draw, mx + 9, by + 84, m.get("note", ""), _font(8.5, False), fg_m, mw_c - 18, 2, 2)
                elif ly == "cards_grid" and (s.get("cards") or s.get("bullets")):
                    cs = list(s.get("cards") or [])[:6]
                    ccols = 2 if len(cs) in (2, 4) else (3 if len(cs) in (3, 5, 6) else 1)
                    crows = max(1, math.ceil(len(cs) / ccols))
                    cw_c = (bw - 10 * (ccols - 1)) / ccols
                    ch_c = (bh - 10 * (crows - 1)) / crows
                    for ci, c in enumerate(cs):
                        cr, cc = divmod(ci, ccols)
                        cx_c = int(bx + cc * (cw_c + 10))
                        cy_c = int(by + cr * (ch_c + 10))
                        ac = CARD_ACCENTS[ci % len(CARD_ACCENTS)]
                        draw.rounded_rectangle([cx_c, cy_c, int(cx_c + cw_c), int(cy_c + ch_c)], radius=6, fill=T["card_bg"], outline=T["card_border"])
                        draw.rectangle([cx_c, cy_c, int(cx_c + cw_c), cy_c + 4], fill=ac)
                        badge_t = _clean_preview_text(c.get("badge") or f"{ci + 1:02d}")[:10]
                        draw.text((cx_c + 8, cy_c + 8), badge_t, font=_font(8.5, True), fill=ac)
                        if c.get("value"):
                            vt = _clean_preview_text(c["value"])[:12]
                            vw = draw.textlength(vt, font=_font(9, True))
                            draw.text((int(cx_c + cw_c - 8 - vw), cy_c + 8), vt, font=_font(9, True), fill=ac)
                        _draw_wrapped(draw, cx_c + 8, cy_c + 24, c.get("title", ""), _font(10.5, True), T["title_fg"], cw_c - 16, 1)
                        _draw_wrapped(draw, cx_c + 8, cy_c + 42, c.get("body", ""), _font(8.5, False), T["body_fg"], cw_c - 16, 3, 2)
                elif ly == "timeline" and (s.get("timeline_items") or s.get("bullets")):
                    tits = list(s.get("timeline_items") or [])[:6]
                    ty_line = by + 34
                    draw.line([bx + 20, ty_line, bx + bw - 20, ty_line], fill=T["primary"], width=2)
                    tw_i = (bw - 8 * max(0, len(tits) - 1)) / max(1, len(tits))
                    for ti, item in enumerate(tits):
                        tx_i = int(bx + ti * (tw_i + 8))
                        mx_i = int(tx_i + tw_i / 2)
                        ac = CARD_ACCENTS[ti % len(CARD_ACCENTS)]
                        pt = _clean_preview_text(item.get("phase", ""))[:14]
                        pw_t = draw.textlength(pt, font=_font(8.5, True))
                        draw.text((int(mx_i - pw_t / 2), by + 4), pt, font=_font(8.5, True), fill=ac)
                        draw.ellipse([mx_i - 8, ty_line - 8, mx_i + 8, ty_line + 8], fill=ac)
                        draw.rounded_rectangle([tx_i, ty_line + 18, int(tx_i + tw_i), by + bh - 4], radius=5, fill=T["card_bg"], outline=T["card_border"])
                        draw.rectangle([tx_i, ty_line + 18, int(tx_i + tw_i), ty_line + 21], fill=ac)
                        _draw_wrapped(draw, tx_i + 7, ty_line + 26, item.get("title", ""), _font(9.5, True), T["title_fg"], tw_i - 14, 2, 2)
                        if item.get("detail"):
                            _draw_wrapped(draw, tx_i + 7, ty_line + 56, item.get("detail", ""), _font(8, False), T["body_fg"], tw_i - 14, 4, 2)
                elif ly == "hero_image" and resolve_input_image(s.get("image_path")):
                    ih_box = bh - 46 if s.get("bullets") else bh
                    draw.rounded_rectangle([bx, by, bx + bw, by + ih_box], radius=6, fill=T["card_bg"], outline=T["card_border"])
                    _paste_contain(sheet, resolve_input_image(s.get("image_path")), (bx + 6, by + 6, bw - 12, ih_box - 12))
                    if s.get("bullets"):
                        _draw_wrapped(draw, bx + 6, by + ih_box + 8, "  ·  ".join(_clean_preview_text(b)[:26] for b in s["bullets"][:3]), _font(8.5, False), fg_b, bw - 12, 2, 2)
                elif ly == "image_text" and resolve_input_image(s.get("image_path")):
                    iw_box = int(bw * 0.60)
                    draw.rounded_rectangle([bx, by, bx + iw_box, by + bh], radius=6, fill=T["card_bg"], outline=T["card_border"])
                    _paste_contain(sheet, resolve_input_image(s.get("image_path")), (bx + 5, by + 5, iw_box - 10, bh - 10))
                    rx_p = bx + iw_box + 10
                    rw_p = bw - iw_box - 10
                    draw.rounded_rectangle([rx_p, by, rx_p + rw_p, by + bh], radius=6, fill=T["card_bg"], outline=T["card_border"])
                    draw.rectangle([rx_p, by, rx_p + rw_p, by + 4], fill=T["accent"])
                    y_cur = by + 12
                    for b in (s.get("bullets") or [])[:5]:
                        y_cur = _draw_wrapped(draw, rx_p + 8, y_cur, f"• {b}", _font(8.5, False), T["body_fg"], rw_p - 16, 2, 2) + 4
                elif ly == "table" and s.get("table"):
                    hdrs = list(s["table"].get("headers") or [])[:6]
                    nc_t = max(1, len(hdrs))
                    cw_t = bw / nc_t
                    draw.rectangle([bx, by, bx + bw, by + 22], fill=T["table_hdr_bg"])
                    for ci_t, h_t in enumerate(hdrs):
                        draw.text((int(bx + ci_t * cw_t + 6), by + 4), _clean_preview_text(h_t)[:10], font=_font(8.5, True), fill=T["table_hdr_fg"])
                    for ri, row in enumerate((s["table"].get("rows") or [])[:8]):
                        ry = by + 23 + ri * 20
                        if ry + 18 > by + bh:
                            break
                        draw.rectangle([bx, ry, bx + bw, ry + 19], fill=T["table_row_a"] if ri % 2 == 0 else T["table_row_b"])
                        for ci_t in range(nc_t):
                            val_t = _clean_preview_text(row[ci_t] if ci_t < len(row) else "")[:11]
                            draw.text((int(bx + ci_t * cw_t + 6), ry + 3), val_t, font=_font(8.2, ci_t == 0), fill=T["title_fg"] if ci_t == 0 else T["body_fg"])
                elif ly in ("two_column", "comparison"):
                    hw = (bw - 12) // 2
                    for side, (ac, t_k, b_k) in enumerate([(T["primary"], "left_title", "left_bullets"), (T["accent"], "right_title", "right_bullets")]):
                        sx = bx + side * (hw + 12)
                        draw.rounded_rectangle([sx, by, sx + hw, by + bh], radius=6, fill=T["card_bg"], outline=T["card_border"])
                        draw.rectangle([sx, by, sx + hw, by + 24], fill=mix_rgb(ac, T["card_bg"], 0.78))
                        draw.text((sx + 8, by + 5), _clean_preview_text(s.get(t_k) or "")[:20], font=_font(9.5, True), fill=ac)
                        y_cur = by + 32
                        for b in (s.get(b_k) or [])[:5]:
                            y_cur = _draw_wrapped(draw, sx + 8, y_cur, f"• {b}", _font(8.5, False), T["body_fg"], hw - 16, 2, 2) + 3
                else:
                    all_b = list(s.get("bullets") or [])[:5]
                    ch_b = min(44, max(26, (bh - 6 * max(0, len(all_b) - 1)) // max(1, len(all_b))))
                    for bi_i, b in enumerate(all_b):
                        cy_b = by + bi_i * (ch_b + 6)
                        if cy_b + 18 > by + bh:
                            break
                        ac = CARD_ACCENTS[bi_i % len(CARD_ACCENTS)]
                        card_c = (20, 32, 56) if ly == "summary" else T["card_bg"]
                        draw.rounded_rectangle([bx, cy_b, bx + bw, cy_b + ch_b], radius=5, fill=card_c, outline=T["card_border"])
                        draw.rectangle([bx, cy_b, bx + 4, cy_b + ch_b], fill=ac)
                        _draw_wrapped(draw, bx + 14, cy_b + 6, b, _font(9.5, False), fg_b, bw - 22, 2, 2)

                if has_callout:
                    cy_co = by + bh + 6
                    co_bg = (21, 39, 68) if bg_key != "content" or T["is_dark_content"] else T["callout_bg"]
                    draw.rounded_rectangle([bx, cy_co, bx + bw, cy_co + 24], radius=4, fill=co_bg, outline=T["card_border"])
                    draw.rectangle([bx, cy_co, bx + 4, cy_co + 24], fill=T["accent"])
                    _draw_wrapped(draw, bx + 12, cy_co + 5, s["callout"], _font(8.2, False), fg_b, bw - 18, 1)

            if BRAND:
                if ly == "title":
                    _draw_wrapped(draw, ox + 40, oy + 24, BRAND["name"], _font(9, True), T["cover_title"], tw - 62, 1)
                else:
                    _draw_wrapped(draw, ox + 27, oy + th - 19, BRAND["name"], _font(8.5, False), fg_m, tw - 80, 1)
            # Slide number pill in bottom-right corner
            draw.text((ox + tw - 34, oy + th - 19), f"{idx_i + 1:02d}", font=_font(10, True), fill=T["accent"])

        preview_path = Path("/output") / (out_pptx.stem + "_preview.png")
        sheet.save(str(preview_path), format="PNG", optimize=True)
        preview_generated = True
        del sheet, tile_bgs
        gc.collect()
    except Exception as exc:
        preview_error = str(exc)[:300]

print(json.dumps({
    "verified": True,
    "filename": out_pptx.name,
    "slide_count": verified_slide_count,
    "size_bytes": pptx_size_bytes,
    "preview_generated": preview_generated,
    "preview_error": preview_error,
    "embedded_images_count": embedded_images_count,
    "missing_images": missing_images,
    "layout_distribution": layout_counts,
    "notes_coverage": f"{notes_count}/{total_slides}",
    "quality_warnings": quality_warnings,
}, ensure_ascii=False))
'''

_DOCX_PDF_SCRIPT_TEMPLATE = r"""
import json
from pathlib import Path

SPEC = json.loads(Path("/input/document_spec.json").read_text(encoding="utf-8"))
FMT = SPEC.get("format", "docx")
STEM = Path(SPEC["filename"]).stem
BRAND = SPEC.get("institute_branding")


def resolve_img(p):
    if not p:
        return None
    cand = Path("/input") / Path(str(p)).name
    return cand if cand.is_file() else None


created = []

if FMT in ("docx", "both"):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement, parse_xml
    from docx.oxml.ns import nsdecls, qn
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    # Keep the default unrestricted Word layout unchanged. Exact page requests
    # can use a bounded compact layout on the same structured content.
    table_spacers = []
    expected_docx_pages = SPEC.get("expected_docx_pages")
    for sec in doc.sections:
        sec.top_margin = Inches(0.85)
        sec.bottom_margin = Inches(0.85)
        sec.left_margin = Inches(0.95)
        sec.right_margin = Inches(0.95)
        if BRAND:
            sec.header_distance = Inches(0.30)
            header = sec.header.paragraphs[0]
            header.paragraph_format.space_after = Pt(0)
            run = header.add_run(BRAND["name"])
            run.font.name = "Microsoft YaHei"
            run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Microsoft YaHei")
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(71, 85, 105)

    normal = doc.styles["Normal"]
    normal.font.name = "Microsoft YaHei"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(30, 41, 59)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

    p_title = doc.add_paragraph()
    p_title.paragraph_format.space_after = Pt(4)
    r = p_title.add_run(SPEC["title"])
    r.bold = True
    r.font.size = Pt(22)
    r.font.name = "Microsoft YaHei"
    r.font.color.rgb = RGBColor(15, 23, 42)

    p_sub = None
    if SPEC.get("subtitle"):
        p_sub = doc.add_paragraph()
        p_sub.paragraph_format.space_after = Pt(6)
        rs = p_sub.add_run(SPEC["subtitle"])
        rs.font.size = Pt(12.5)
        rs.font.color.rgb = RGBColor(71, 85, 105)

    meta_line = " · ".join(p for p in [SPEC.get("author"), SPEC.get("date_label")] if p)
    if meta_line:
        pm = doc.add_paragraph()
        pm.paragraph_format.space_after = Pt(12)
        rm = pm.add_run(meta_line)
        rm.font.size = Pt(9.5)
        rm.font.color.rgb = RGBColor(100, 116, 139)

    if SPEC.get("abstract"):
        pa = doc.add_paragraph()
        pa.paragraph_format.left_indent = Inches(0.2)
        pa.paragraph_format.space_after = Pt(12)
        ra_lbl = pa.add_run("摘要：")
        ra_lbl.bold = True
        ra_lbl.font.color.rgb = RGBColor(30, 64, 175)
        pa.add_run(SPEC["abstract"])

    for sec_spec in SPEC.get("sections", []):
        if not sec_spec.get("continuation"):
            h = doc.add_heading(sec_spec["heading"], level=1)
            for run in h.runs:
                run.font.name = "Microsoft YaHei"
                run.font.color.rgb = RGBColor(30, 58, 138)
        for para in sec_spec.get("paragraphs", []):
            p = doc.add_paragraph(para)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.line_spacing = 1.25
        for b in sec_spec.get("bullets", []):
            pb = doc.add_paragraph(b, style="List Bullet")
            pb.paragraph_format.space_after = Pt(3)
        if sec_spec.get("callout"):
            pc = doc.add_paragraph()
            pc.paragraph_format.left_indent = Inches(0.22)
            pc.paragraph_format.space_before = Pt(4)
            pc.paragraph_format.space_after = Pt(8)
            rc = pc.add_run("要点提示：" + sec_spec["callout"])
            rc.bold = True
            rc.font.color.rgb = RGBColor(15, 118, 110)
        if sec_spec.get("table"):
            t_spec = sec_spec["table"]
            headers = t_spec.get("headers", [])
            rows = t_spec.get("rows", [])
            tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
            tbl.style = "Table Grid"
            for ci, hv in enumerate(headers):
                cell = tbl.cell(0, ci)
                cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="1E3A8A"/>'))
                run = cell.paragraphs[0].add_run(str(hv))
                run.bold = True
                run.font.size = Pt(9.5)
                run.font.color.rgb = RGBColor(255, 255, 255)
            for ri, row in enumerate(rows, start=1):
                for ci in range(len(headers)):
                    cell = tbl.cell(ri, ci)
                    if ri % 2 == 0:
                        cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="F1F5F9"/>'))
                    run = cell.paragraphs[0].add_run(str(row[ci]) if ci < len(row) else "")
                    run.font.size = Pt(9.5)
            table_spacers.append(doc.add_paragraph())
        img = resolve_img(sec_spec.get("image_path"))
        if img:
            p_img = doc.add_paragraph()
            p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_img.add_run().add_picture(str(img), width=Inches(5.8))
            if sec_spec.get("caption"):
                p_cap = doc.add_paragraph(sec_spec["caption"])
                p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for run in p_cap.runs:
                    run.font.size = Pt(9)
                    run.font.color.rgb = RGBColor(100, 116, 139)

    if SPEC.get("references"):
        hr = doc.add_heading("参考文献与来源", level=1)
        for run in hr.runs:
            run.font.name = "Microsoft YaHei"
            run.font.color.rgb = RGBColor(30, 58, 138)
        for idx_r, ref in enumerate(SPEC["references"], start=1):
            pr = doc.add_paragraph(f"[{idx_r}] {ref}")
            pr.paragraph_format.space_after = Pt(3)
            for run in pr.runs:
                run.font.size = Pt(9.5)

    def compact_word_layout(*, dense=False):
        # Fit page-constrained documents through layout, never text deletion.
        single_page = expected_docx_pages == 1
        for sec in doc.sections:
            if single_page:
                # A4 is the expected printable document size, also used by the
                # PDF renderer. Do not alter paper size of ordinary reports.
                sec.page_width = Inches(210 / 25.4)
                sec.page_height = Inches(297 / 25.4)
            sec.top_margin = Inches(0.60 if dense else 0.72)
            sec.bottom_margin = Inches(0.60 if dense else 0.72)
            sec.left_margin = Inches(0.65 if dense else 0.76)
            sec.right_margin = Inches(0.65 if dense else 0.76)
        normal.font.size = Pt(10 if dense else 10.5)
        heading = doc.styles["Heading 1"]
        heading.font.size = Pt(12 if dense else 13)
        heading.font.name = "Microsoft YaHei"
        heading._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Microsoft YaHei")
        heading.paragraph_format.space_before = Pt(6 if dense else 8)
        heading.paragraph_format.space_after = Pt(3 if dense else 4)
        heading.paragraph_format.line_spacing = 1.08
        spacer_elements = {spacer._p for spacer in table_spacers}
        for p in doc.paragraphs:
            pf = p.paragraph_format
            if p._p is p_title._p:
                for run in p.runs:
                    run.font.size = Pt(17 if dense else 18)
                pf.space_after = Pt(3 if dense else 4)
            elif p_sub is not None and p._p is p_sub._p:
                for run in p.runs:
                    run.font.size = Pt(10.5 if dense else 11)
                pf.space_after = Pt(3 if dense else 4)
            elif p.style.name == "Heading 1":
                continue
            elif p._p in spacer_elements:
                # The generated spacer is only decorative, not a user field.
                pf.space_before = Pt(0)
                pf.space_after = Pt(0)
                pf.line_spacing = Pt(4 if dense else 6)
                continue
            else:
                pf.space_before = Pt(min(pf.space_before.pt, 2)) if pf.space_before else Pt(0)
                if pf.space_after is None:
                    pf.space_after = Pt(2 if dense else 3)
                else:
                    pf.space_after = Pt(min(pf.space_after.pt, 3 if dense else 4))
            pf.line_spacing = 1.08 if dense else 1.15
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    for paragraph in cell.paragraphs:
                        paragraph.paragraph_format.space_before = Pt(0)
                        paragraph.paragraph_format.space_after = Pt(1 if dense else 2)
                        paragraph.paragraph_format.line_spacing = 1.08 if dense else 1.12
        if single_page:
            # Retain the embedded original and aspect ratio. Constrain only its
            # displayed height to leave space for accompanying text and captions.
            max_height = Inches(3.0 if dense else 3.75)
            for shape in doc.inline_shapes:
                if shape.height > max_height:
                    shape.width = int(shape.width * max_height / shape.height)
                    shape.height = max_height

    docx_path = Path("/output") / f"{STEM}.docx"
    if expected_docx_pages == 1:
        compact_word_layout()
    doc.save(str(docx_path))
    docx_pagination = {}
    if expected_docx_pages is not None:
        import subprocess
        import tempfile
        import time
        from pypdf import PdfReader

        # A DOCX is reflowable. Count the pages of an actual headless office
        # render, not its stale document-property page count. Share one bounded
        # time budget across both possible renders in the same sandbox call.
        deadline = time.monotonic() + 32

        def rendered_word_pages():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError("Word pagination could not be verified within the layout budget")
            with tempfile.TemporaryDirectory(prefix="docx-layout-") as tmp:
                profile = (Path(tmp) / "profile").as_uri()
                try:
                    convert = subprocess.run(
                        ["soffice", "-env:UserInstallation=" + profile, "--headless",
                         "--convert-to", "pdf", "--outdir", tmp, str(docx_path)],
                        capture_output=True, timeout=min(25, remaining),
                    )
                except subprocess.TimeoutExpired:
                    raise ValueError("Word pagination could not be verified within the layout budget") from None
                rendered = Path(tmp) / f"{STEM}.pdf"
                if convert.returncode or not rendered.is_file():
                    raise ValueError("Word pagination could not be verified by LibreOffice")
                return len(PdfReader(str(rendered)).pages)

        try:
            pages = rendered_word_pages()
            attempts = [pages]
            layout = "compact" if expected_docx_pages == 1 else "standard"
            if pages > expected_docx_pages:
                # At most one further layout attempt. Reuse all original
                # paragraphs, tables, images and references; no new model call.
                compact_word_layout(dense=True)
                doc.save(str(docx_path))
                pages = rendered_word_pages()
                attempts.append(pages)
                layout = "compact_dense"
            if pages != expected_docx_pages:
                raise ValueError(
                    f"{expected_docx_pages}-page DOCX required; rendered {pages} pages. "
                    f"Layout attempts: {attempts}. "
                    "Revise content length or organization while preserving every required field; "
                    "do not repeat the same content unchanged."
                )
        except Exception:
            # Never leave a wrong-page or unchecked intermediate DOCX for
            # callers outside the archive validation boundary.
            docx_path.unlink(missing_ok=True)
            raise
        docx_pagination = {
            "pages": pages,
            "pagination_renderer": "libreoffice",
            "pagination_layout": layout,
            "pagination_attempts": attempts,
        }

    # Reopen the final generated package before advertising structural verification.
    verified_doc = Document(str(docx_path))
    if not any(p.text.strip() for p in verified_doc.paragraphs):
        raise ValueError("DOCX contains no readable text")
    del verified_doc
    docx_receipt = {"filename": docx_path.name, "size_bytes": docx_path.stat().st_size,
                    **docx_pagination}
    created.append(docx_receipt)

if FMT in ("pdf", "both"):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from PIL import Image as PILImage
    from xml.sax.saxutils import escape
    import re

    # WQY lacks several scientific superscripts and subscripts. Keep the
    # exponent and sign legible both on the page and in extracted plain text.
    powers = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻₀₁₂₃₄₅₆₇₈₉₊₋", "0123456789+-0123456789+-")

    font_path = "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"
    primary_font = TTFont("WQY", font_path, subfontIndex=0)
    pdfmetrics.registerFont(primary_font)
    # The CJK font does not cover all scientific glyphs (e.g. ≲, ≳, ϖ, −).
    # Use the already bundled TrueType mathematical fallback, keeping code
    # points intact rather than changing their scientific meaning.
    fallback_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if not fallback_path.is_file():
        import matplotlib
        fallback_path = Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSans.ttf"
    fallback_font = TTFont("ScientificFallback", str(fallback_path))
    pdfmetrics.registerFont(fallback_font)
    primary_chars = primary_font.face.charToGlyph
    fallback_chars = fallback_font.face.charToGlyph

    def pdf_text(value):
        value = re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+", lambda m: "^" + m[0].translate(powers), str(value))
        value = re.sub(r"[₀₁₂₃₄₅₆₇₈₉₊₋]+", lambda m: "_" + m[0].translate(powers), value)
        # Escape untrusted content before introducing the supported markup.
        parts = []
        for char in value:
            if char.isspace() or primary_chars.get(ord(char)):
                parts.append(escape(char))
            elif fallback_chars.get(ord(char)):
                parts.append('<font name="ScientificFallback">' + escape(char) + '</font>')
            else:
                raise ValueError(f"PDF font missing Unicode glyph U+{ord(char):04X}")
        return re.sub(r"\*\*([^*\r\n]+)\*\*", r"<b>\1</b>", "".join(parts))

    pdf_path = Path("/output") / f"{STEM}.pdf"
    expected_pages = SPEC.get("expected_pdf_pages") or (1 if SPEC.get("single_page_pdf") else None)
    single_page = expected_pages == 1
    # One-page printable forms need a compact but still legible layout.
    # Keep ordinary multi-page reports unchanged; never truncate body content.
    doc_pdf = SimpleDocTemplate(str(pdf_path), pagesize=A4,
        leftMargin=(1.5 if single_page else 2.1) * cm,
        rightMargin=(1.5 if single_page else 2.1) * cm,
        topMargin=(1.8 if single_page else 2.0) * cm,
        bottomMargin=(1.4 if single_page else 2.0) * cm)
    st_title = ParagraphStyle("TitleZH", fontName="WQY", fontSize=17 if single_page else 20, leading=21 if single_page else 26, textColor=colors.HexColor("#0F172A"), spaceAfter=4 if single_page else 6)
    st_sub = ParagraphStyle("SubZH", fontName="WQY", fontSize=10.5 if single_page else 11.5, leading=13 if single_page else 16, textColor=colors.HexColor("#475569"), spaceAfter=5 if single_page else 10)
    st_h1 = ParagraphStyle("H1ZH", fontName="WQY", fontSize=12 if single_page else 14, leading=15 if single_page else 20, textColor=colors.HexColor("#1E3A8A"), spaceBefore=6 if single_page else 14, spaceAfter=3 if single_page else 6)
    st_body = ParagraphStyle("BodyZH", fontName="WQY", fontSize=10.2, leading=13 if single_page else 16, textColor=colors.HexColor("#1E293B"), spaceAfter=3 if single_page else 6)
    st_bullet = ParagraphStyle("BulletZH", fontName="WQY", fontSize=10.0, leading=13 if single_page else 15, leftIndent=14, textColor=colors.HexColor("#1E293B"), spaceAfter=2 if single_page else 4)
    st_cap = ParagraphStyle("CapZH", fontName="WQY", fontSize=9 if single_page else 8.8, leading=11 if single_page else 12, textColor=colors.HexColor("#64748B"), spaceAfter=2 if single_page else 8)

    story = [Paragraph(pdf_text(SPEC["title"]), st_title)]
    if SPEC.get("subtitle"):
        story.append(Paragraph(pdf_text(SPEC["subtitle"]), st_sub))
    meta_line = " · ".join(p for p in [SPEC.get("author"), SPEC.get("date_label")] if p)
    if meta_line:
        story.append(Paragraph(pdf_text(meta_line), st_cap))
    if SPEC.get("abstract"):
        story.append(Paragraph("<b>摘要：</b>" + pdf_text(SPEC["abstract"]), st_body))
    story.append(Spacer(1, 3 if single_page else 6))

    for sec_spec in SPEC.get("sections", []):
        if not sec_spec.get("continuation"):
            story.append(Paragraph(pdf_text(sec_spec["heading"]), st_h1))
        for para in sec_spec.get("paragraphs", []):
            story.append(Paragraph(pdf_text(para), st_body))
        for b in sec_spec.get("bullets", []):
            # Use a glyph present in the embedded CJK font. U+2022 can map to
            # .notdef and produce a literal NUL when a PDF reader extracts it.
            story.append(Paragraph("- " + pdf_text(b), st_bullet))
        if sec_spec.get("callout"):
            story.append(Paragraph("<b>要点提示：</b>" + pdf_text(sec_spec["callout"]), st_body))
        if sec_spec.get("table"):
            t_spec = sec_spec["table"]
            data = [t_spec.get("headers", [])] + list(t_spec.get("rows", []))
            wrapped = [[Paragraph(pdf_text(str(cell)), st_cap if r_i > 0 else ParagraphStyle("TH", parent=st_cap, textColor=colors.white)) for cell in row] for r_i, row in enumerate(data)]
            # Compact printable forms still require real handwriting space.
            # Empty cells otherwise collapse to only the tiny table padding.
            min_row_heights = [0] + [
                24 if single_page and any(not str(cell).strip().strip("_＿-— ") for cell in row) else 0
                for row in data[1:]
            ]
            t_obj = Table(wrapped, repeatRows=1, minRowHeights=min_row_heights)
            t_obj.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F5F9")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 2 if single_page else 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2 if single_page else 3),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]))
            story.append(t_obj)
            story.append(Spacer(1, 4 if single_page else 8))
        img = resolve_img(sec_spec.get("image_path"))
        if img:
            with PILImage.open(img) as pil_im:
                iw, ih = pil_im.size
            max_w = 15.5 * cm
            draw_h = max_w * (ih / max(1, iw))
            max_h = (7 if single_page else 10.5) * cm
            if draw_h > max_h:
                draw_h = max_h
                max_w = draw_h * (iw / max(1, ih))
            story.append(RLImage(str(img), width=max_w, height=draw_h))
            if sec_spec.get("caption"):
                story.append(Paragraph(pdf_text(sec_spec["caption"]), st_cap))

    if SPEC.get("references"):
        story.append(Paragraph("参考文献与来源", st_h1))
        for idx_r, ref in enumerate(SPEC["references"], start=1):
            story.append(Paragraph(pdf_text(f"[{idx_r}] {ref}"), st_cap))

    def draw_brand(canvas, document):
        _, page_h = document.pagesize
        x, y = document.leftMargin, page_h - 42
        canvas.saveState()
        canvas.setFont("WQY", 9)
        canvas.setFillColor(colors.HexColor("#475569"))
        canvas.drawString(x, y + 8, BRAND["name"])
        canvas.restoreState()

    if BRAND:
        doc_pdf.build(story, onFirstPage=draw_brand, onLaterPages=draw_brand)
    else:
        doc_pdf.build(story)
    from pypdf import PdfReader
    pdf_reader = PdfReader(str(pdf_path))
    pages = len(pdf_reader.pages)
    if any("\x00" in page.extract_text() for page in pdf_reader.pages):
        pdf_path.unlink(missing_ok=True)
        raise ValueError("PDF contains unsupported glyphs")
    if not pages:
        pdf_path.unlink(missing_ok=True)
        raise ValueError("PDF has no pages")
    if expected_pages is not None and pages != expected_pages:
        # Do not publish an incorrect intermediate PDF; the model can revise
        # the layout or explicitly report that the requested content will not fit.
        pdf_reader = None
        pdf_path.unlink()
        label = "Single-page PDF required" if expected_pages == 1 else f"{expected_pages}-page PDF required"
        raise ValueError(f"{label}; rendered {pages} pages. Revise layout or content length while preserving every required field, then retry.")
    created.append({"filename": pdf_path.name, "size_bytes": pdf_path.stat().st_size,"pages":pages})

print(json.dumps({"verified": True, "files": created}, ensure_ascii=False))
"""

_XLSX_SCRIPT_TEMPLATE = r"""
import csv
import json
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

SPEC = json.loads(Path("/input/spreadsheet_spec.json").read_text(encoding="utf-8"))
BRAND = SPEC.get("institute_branding")

wb = Workbook()
wb.remove(wb.active)

hdr_fill = PatternFill("solid", fgColor="1E3A8A")
hdr_font = Font(name="Microsoft YaHei", size=10.5, bold=True, color="FFFFFF")
body_font = Font(name="Microsoft YaHei", size=10, color="1E293B")
zebra_fill = PatternFill("solid", fgColor="F1F5F9")
sum_fill = PatternFill("solid", fgColor="E0F2FE")
sum_font = Font(name="Microsoft YaHei", size=10, bold=True, color="0F172A")
thin = Side(border_style="thin", color="CBD5E1")
border = Border(left=thin, right=thin, top=thin, bottom=thin)


def coerce_cell(v):
    if isinstance(v, (int, float, bool)) or v is None:
        return v
    s = str(v).strip()
    if s.startswith("="):
        return s
    try:
        if "." in s or "e" in s.lower():
            return float(s)
        return int(s)
    except ValueError:
        return s


def populate_sheet(ws, headers, rows, summary_formulas=None, chart_spec=None):
    ws.append([str(h) for h in headers])
    for ci in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=ci)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border
    ws.row_dimensions[1].height = 24

    for r_idx, row in enumerate(rows, start=2):
        vals = [coerce_cell(row[i] if i < len(row) else "") for i in range(len(headers))]
        ws.append(vals)
        for ci in range(1, len(headers) + 1):
            c = ws.cell(row=r_idx, column=ci)
            c.font = body_font
            c.border = border
            if r_idx % 2 == 1:
                c.fill = zebra_fill

    data_end_row = max(2, len(rows) + 1)

    if summary_formulas:
        sum_row = data_end_row + 1
        ws.cell(row=sum_row, column=1, value="汇总 / 统计").font = sum_font
        ws.cell(row=sum_row, column=1).fill = sum_fill
        ws.cell(row=sum_row, column=1).border = border
        hdr_index = {str(h): idx + 1 for idx, h in enumerate(headers)}
        for k, formula in summary_formulas.items():
            col_i = hdr_index.get(str(k))
            if col_i:
                cell = ws.cell(row=sum_row, column=col_i, value=str(formula))
                cell.font = sum_font
                cell.fill = sum_fill
                cell.border = border

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(max(1, len(headers)))}{data_end_row}"

    for ci in range(1, len(headers) + 1):
        col_letter = get_column_letter(ci)
        max_len = max(len(str(ws.cell(row=r, column=ci).value or "")) for r in range(1, min(data_end_row + 2, 120)))
        ws.column_dimensions[col_letter].width = min(42, max(12, max_len * 1.25 + 3))

    if chart_spec and len(rows) >= 2:
        ch = LineChart() if chart_spec.get("kind") == "line" else BarChart()
        ch.title = str(chart_spec.get("title") or ws.title)
        ch.style = 10
        ch.width = 16
        ch.height = 9
        cat_col = int(chart_spec.get("category_col") or 1)
        cats = Reference(ws, min_col=cat_col, min_row=2, max_row=data_end_row)
        for vc in chart_spec.get("value_cols") or []:
            data_ref = Reference(ws, min_col=int(vc), min_row=1, max_row=data_end_row)
            ch.add_data(data_ref, titles_from_data=True)
        ch.set_categories(cats)
        anchor = f"{get_column_letter(min(len(headers) + 2, 20))}2"
        ws.add_chart(ch, anchor)


used_names = set()


def safe_sheet_name(raw):
    clean = "".join(ch for ch in str(raw or "Sheet") if ch not in r'[]:*?/\\').strip()[:31] or "Sheet"
    cand = clean
    i = 2
    while cand in used_names:
        suffix = f"_{i}"
        cand = clean[: 31 - len(suffix)] + suffix
        i += 1
    used_names.add(cand)
    return cand


for s_spec in SPEC.get("sheets") or []:
    ws = wb.create_sheet(title=safe_sheet_name(s_spec["name"]))
    populate_sheet(
        ws,
        s_spec.get("headers") or [],
        s_spec.get("rows") or [],
        summary_formulas=s_spec.get("summary_formulas"),
        chart_spec=s_spec.get("chart"),
    )

for csv_path in SPEC.get("import_csv_paths") or []:
    cand = Path("/input") / Path(str(csv_path)).name
    if not cand.is_file():
        continue
    with cand.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = list(csv.reader(f))
    if not reader:
        continue
    ws = wb.create_sheet(title=safe_sheet_name(cand.stem))
    populate_sheet(ws, reader[0], reader[1:1001])

if not wb.sheetnames:
    ws = wb.create_sheet(title="Summary")
    populate_sheet(ws, ["Item", "Value"], [["Title", SPEC.get("title", "Workbook")]])

if BRAND:
    for data_sheet in wb.worksheets:
        data_sheet.oddFooter.center.text = BRAND["name"]
        data_sheet.oddFooter.center.size = 9
    # Keep existing data coordinates, formulas, filters and imported CSVs intact.
    info = wb.create_sheet(title=safe_sheet_name("文档信息" if SPEC.get("branding_language") != "en" else "Document info"))
    info.sheet_view.showGridLines = False
    info.column_dimensions["A"].width = 3
    info.column_dimensions["B"].width = 76
    info.row_dimensions[1].height = 30
    info.row_dimensions[2].height = 24
    info["B1"] = BRAND["name"]
    info["B1"].font = Font(name="Microsoft YaHei", size=14, bold=True, color="1E3A8A")
    info["B1"].alignment = Alignment(vertical="center", wrap_text=True)
    info["B2"] = SPEC.get("title", "Workbook")
    info["B2"].font = body_font

out_path = Path("/output") / SPEC["filename"]
wb.save(str(out_path))
checked = load_workbook(str(out_path), read_only=True)
try:
    if not checked.sheetnames or checked.sheetnames != wb.sheetnames:
        raise ValueError("XLSX sheet names do not match generated workbook")
finally:
    checked.close()
print(json.dumps({
    "verified": True,
    "filename": out_path.name,
    "sheet_names": wb.sheetnames,
    "size_bytes": out_path.stat().st_size,
}, ensure_ascii=False))
"""


def _checked_delivery_receipt(
    result: dict[str, Any],
    stdout: str,
    expected: list[str],
    *,
    slide_count: int | None = None,
    page_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Match trusted generator proof to exact persisted artifacts, not preview images.

    This is structural validation (reopen/count/extract), never a claim of visual
    inspection. The optional PPT contact sheet is not required for delivery.
    """
    if result["status"] != "success":
        return result
    try:
        info = json.loads(stdout.strip().splitlines()[-1])
        if not isinstance(info, dict) or info.get("verified") is not True:
            raise ValueError("missing generator verification")
        entries = info.get("files") or [info]
        if not isinstance(entries, list) or len(entries) != len(expected):
            raise ValueError("missing file verification")
        if not all(isinstance(entry, dict) for entry in entries):
            raise ValueError("invalid file verification")
        artifacts = []
        for filename in expected:
            entry = next(item for item in entries if item.get("filename") == filename)
            output = next(
                item
                for item in result["outputs"]
                if item.get("path") == f"results/{filename}"
                and item.get("download_url")
                and type(item.get("size_bytes")) is int
                and item["size_bytes"] > 0
            )
            if (
                type(entry.get("size_bytes")) is not int
                or entry["size_bytes"] != output["size_bytes"]
            ):
                raise ValueError("artifact size mismatch")
            artifact = {
                "path": output["path"],
                "size_bytes": output["size_bytes"],
                "download_url": output["download_url"],
                "artifact_id": output.get("artifact_id"),
            }
            suffix = Path(filename).suffix
            required_pages = (page_counts or {}).get(suffix)
            if required_pages is not None:
                if type(entry.get("pages")) is not int or entry["pages"] != required_pages:
                    raise ValueError("explicit page count mismatch")
                if suffix == ".docx":
                    if entry.get("pagination_renderer") != "libreoffice":
                        raise ValueError("DOCX pagination not rendered")
                    artifact["pages"] = entry["pages"]
                    artifact["pagination_renderer"] = "libreoffice"
            if suffix == ".pdf":
                if type(entry.get("pages")) is not int or entry["pages"] < 1:
                    raise ValueError("invalid PDF page count")
                artifact["pages"] = entry["pages"]
                result["pdf_pages"] = entry["pages"]
            elif suffix == ".pptx":
                if type(info.get("slide_count")) is not int or info["slide_count"] != slide_count:
                    raise ValueError("invalid slide count")
                artifact["slides"] = info["slide_count"]
            elif suffix == ".xlsx":
                names = info.get("sheet_names")
                if (
                    not isinstance(names, list)
                    or not names
                    or not all(isinstance(n, str) for n in names)
                ):
                    raise ValueError("invalid worksheet names")
                artifact["sheet_names"] = names
            artifacts.append(artifact)
    except (ValueError, TypeError, KeyError, IndexError, StopIteration):
        result.pop("pdf_pages", None)
        result.update(
            status="error", message="交付物未通过结构或归档核验，请检查实际文件，不要声称已交付。"
        )
        return result

    result["verification"] = {
        "status": "passed",
        "scope": "structural",
        "artifacts": artifacts,
        "guidance": (
            "以上文件已真实生成、重新打开并核对归档大小及适用的页数/工作表数量，"
            "可直接预览下载。不是逐页视觉验收；普通交付无需重复生成或另行调用 pdftoppm，"
            "仅在用户明确需要或发现具体问题时进行针对性检查。"
        ),
    }
    if slide_count is not None:
        result["verification"]["preview_kind"] = "contact_sheet"
        preview_path = f"figures/{Path(expected[0]).stem}_preview.png"
        result["verification"]["preview_generated"] = bool(
            info.get("preview_generated")
            and any(
                item.get("path") == preview_path
                and item.get("size_bytes", 0) > 0
                and item.get("download_url")
                for item in result["outputs"]
            )
        )
        result["verification"]["quality_warnings"] = info.get("quality_warnings") or []
    return result


def _verify_staged_delivery(
    stdout: str,
    raw_files: dict[str, Any],
    expected: list[str],
    *,
    slide_count: int | None = None,
    page_counts: dict[str, int] | None = None,
) -> None:
    """Validate structural proof before any output enters the user's archive."""
    try:
        info = json.loads(stdout.strip().splitlines()[-1])
        if not isinstance(info, dict) or info.get("verified") is not True:
            raise ValueError("无有效的文件验证回执")
        entries = info.get("files") or [info]
        if not isinstance(entries, list) or len(entries) != len(expected):
            raise ValueError("生成的文件数量不符")
        for filename in expected:
            entry = next(
                e for e in entries if isinstance(e, dict) and e.get("filename") == filename
            )
            raw = base64.b64decode(raw_files[filename]["base64"], validate=True)
            if (
                not raw
                or type(entry.get("size_bytes")) is not int
                or entry["size_bytes"] != len(raw)
            ):
                raise ValueError("归档文件大小不符")
            suffix = Path(filename).suffix
            count = (page_counts or {}).get(suffix)
            if suffix == ".pdf" and (type(entry.get("pages")) is not int or entry["pages"] < 1):
                raise ValueError("PDF 页数无效")
            if count is not None:
                if type(entry.get("pages")) is not int or entry["pages"] != count:
                    raise ValueError(f"{filename} 未满足要求的 {count} 页")
                if suffix == ".docx" and entry.get("pagination_renderer") != "libreoffice":
                    raise ValueError("Word 未进行实际分页渲染")
            if suffix == ".pptx" and (
                type(info.get("slide_count")) is not int or info["slide_count"] != slide_count
            ):
                raise ValueError("PPT 页数不符")
            if suffix == ".xlsx" and (
                not isinstance(info.get("sheet_names"), list)
                or not info["sheet_names"]
                or not all(isinstance(v, str) for v in info["sheet_names"])
            ):
                raise ValueError("工作簿结构无效")
    except (IndexError, StopIteration, KeyError, TypeError) as exc:
        raise ValueError("文件验证回执与实际输出不符") from exc


def _run_sandbox_generator(
    sandbox_service,
    *,
    scope_kind: str,
    scope_id: str,
    run_id: str,
    step_id: str | None,
    spec_filename: str,
    spec_payload: dict[str, Any],
    script_code: str,
    entry_path: str,
    input_paths: list[str],
    expected_filenames: list[str],
    expected_slide_count: int | None = None,
    expected_page_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Stage JSON spec into workspace, run deterministic generator in isolated sandbox, return artifact links."""
    ws = getattr(sandbox_service.service, "workspace", None)
    staged_inputs = list(dict.fromkeys([p for p in input_paths if p]))
    if len(staged_inputs) >= 20:
        raise ServiceError(422, "sandbox_input_count", "交付物最多可同时引用 19 个输入文件。")
    if ws is not None:
        ws.write_file(
            scope_kind,
            scope_id,
            path=f"scripts/{run_id}/{spec_filename}",
            content=json.dumps(spec_payload, ensure_ascii=False, indent=2),
            summary=f"结构化交付物生成配置（{spec_filename}）",
            author_kind="agent",
            run_id=run_id,
            step_id=step_id,
        )
        staged_inputs.append(f"scripts/{run_id}/{spec_filename}")

    req = SandboxExecuteRequest(
        language="python",
        code=script_code.strip(),
        entry_path=entry_path,
        input_paths=staged_inputs,
        save_outputs=True,
        run_id=run_id,
        step_id=step_id,
    )
    res = sandbox_service.execute(
        scope_kind,
        scope_id,
        req,
        publish_on_success=True,
        validate_outputs=lambda stdout, files: _verify_staged_delivery(
            stdout,
            files,
            expected_filenames,
            slide_count=expected_slide_count,
            page_counts=expected_page_counts,
        ),
    )
    deliverables = [
        {
            **out_file.model_dump(mode="json"),
            **(
                {"next_input": f"/input/{Path(out_file.path).name}"}
                if out_file.workspace_file_id
                else {}
            ),
        }
        for out_file in res.outputs
    ]
    result = {
        "status": "success" if res.exit_code == 0 else "error",
        "exec_id": res.exec_id,
        "exit_code": res.exit_code,
        "wall_ms": res.wall_ms,
        "stdout": res.stdout[:4000],
        "stderr": res.stderr[:4000],
        "outputs": deliverables,
    }
    # Parse the original stdout, not the display-truncated console excerpt.
    return _checked_delivery_receipt(
        result,
        res.stdout,
        expected_filenames,
        slide_count=expected_slide_count,
        page_counts=expected_page_counts,
    )


def execute_deliverable_tool(
    sandbox_service,
    tool_name: str,
    args: dict[str, Any],
    *,
    project_id: str | None,
    conversation_id: str,
    run_id: str,
    step_id: str | None = None,
) -> dict[str, Any]:
    scope_kind = "project" if project_id else "conversation"
    scope_id = project_id or conversation_id

    if tool_name == "create_presentation":
        parsed = CreatePresentationInput.model_validate(args)
        safe_name = _safe_filename(parsed.filename, "astronomy_presentation", ".pptx")
        spec = parsed.model_dump(mode="json")
        spec["filename"] = safe_name
        spec["institute_branding"] = _institute_branding(parsed)
        if spec["institute_branding"] and spec.get("author") == SYSTEM_AUTHOR:
            spec["author"] = ""
        img_paths = [s.image_path for s in parsed.slides if s.image_path]
        result = _run_sandbox_generator(
            sandbox_service,
            scope_kind=scope_kind,
            scope_id=scope_id,
            run_id=run_id,
            step_id=step_id,
            spec_filename="presentation_spec.json",
            spec_payload=spec,
            script_code=_PPTX_SCRIPT_TEMPLATE,
            entry_path=f"scripts/build_{Path(safe_name).stem}.py",
            input_paths=img_paths,
            expected_filenames=[safe_name],
            expected_slide_count=len(parsed.slides),
        )
        result["deliverable_type"] = "presentation"
        result["filename"] = safe_name
        result["slide_count"] = len(parsed.slides)
        result["theme"] = parsed.theme
        return result

    if tool_name == "create_document":
        parsed = CreateDocumentInput.model_validate(args)
        if parsed.draft_from_context:
            raise ValueError("Document draft must be prepared before rendering.")
        req_ext = ".pdf" if parsed.format == "pdf" else ".docx"
        safe_name = _safe_filename(parsed.filename, "research_report", req_ext)
        spec = parsed.model_dump(mode="json")
        spec["filename"] = safe_name
        spec["institute_branding"] = _institute_branding(parsed)
        if spec["institute_branding"] and spec.get("author") == SYSTEM_AUTHOR:
            spec["author"] = ""
        img_paths = [s.image_path for s in parsed.sections if s.image_path]
        result = _run_sandbox_generator(
            sandbox_service,
            scope_kind=scope_kind,
            scope_id=scope_id,
            run_id=run_id,
            step_id=step_id,
            spec_filename="document_spec.json",
            spec_payload=spec,
            script_code=_DOCX_PDF_SCRIPT_TEMPLATE,
            entry_path=f"scripts/build_{Path(safe_name).stem}.py",
            input_paths=img_paths,
            expected_page_counts={
                ext: count
                for ext, count in (
                    (".pdf", parsed.expected_pdf_pages or (1 if parsed.single_page_pdf else None)),
                    (".docx", parsed.expected_docx_pages),
                )
                if count is not None
            },
            expected_filenames=(
                [safe_name, f"{Path(safe_name).stem}.pdf"]
                if parsed.format == "both"
                else [safe_name]
            ),
        )
        result["deliverable_type"] = "document"
        result["format"] = parsed.format
        result["filename"] = safe_name
        return result

    if tool_name == "create_spreadsheet":
        parsed = CreateSpreadsheetInput.model_validate(args)
        safe_name = _safe_filename(parsed.filename, "analysis_workbook", ".xlsx")
        spec = parsed.model_dump(mode="json")
        spec["filename"] = safe_name
        spec["institute_branding"] = _institute_branding(parsed)
        result = _run_sandbox_generator(
            sandbox_service,
            scope_kind=scope_kind,
            scope_id=scope_id,
            run_id=run_id,
            step_id=step_id,
            spec_filename="spreadsheet_spec.json",
            spec_payload=spec,
            script_code=_XLSX_SCRIPT_TEMPLATE,
            entry_path=f"scripts/build_{Path(safe_name).stem}.py",
            input_paths=list(parsed.import_csv_paths),
            expected_filenames=[safe_name],
        )
        result["deliverable_type"] = "spreadsheet"
        result["filename"] = safe_name
        return result

    return {"status": "error", "message": f"不支持的交付物生成工具：{tool_name}"}
