import json
from pathlib import Path

import pytest

from astroagent.deliverable_tools import _DOCX_PDF_SCRIPT_TEMPLATE


def test_pdf_chinese_bullets_do_not_extract_nuls(tmp_path):
    pytest.importorskip("reportlab")
    reader = pytest.importorskip("pypdf").PdfReader
    if not Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc").is_file():
        pytest.skip("Requires the production sandbox's Chinese font")

    spec = {
        "filename": "moon.pdf",
        "format": "pdf",
        "title": "月球观测报告",
        "sections": [{"heading": "夜间观测", "bullets": ["**月相**：记录日期", "记录 < 真值"]}],
    }
    (tmp_path / "document_spec.json").write_text(json.dumps(spec), encoding="utf-8")
    script = _DOCX_PDF_SCRIPT_TEMPLATE.replace('"/input', f'"{tmp_path}').replace(
        '"/output', f'"{tmp_path}'
    )
    exec(compile(script, "<document generator>", "exec"), {})
    text = "".join(page.extract_text() for page in reader(tmp_path / "moon.pdf").pages)
    assert "月球观测报告" in text and "- 月相" in text and "记录 < 真值" in text
    assert "\x00" not in text and "**" not in text


def test_single_page_pdf_compact_layout_keeps_required_fields(tmp_path):
    pytest.importorskip("reportlab")
    reader = pytest.importorskip("pypdf").PdfReader
    if not Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc").is_file():
        pytest.skip("Requires the production sandbox's Chinese font")
    sections = [
        {
            "heading": f"观测区 {i + 1}",
            "table": {
                "headers": ["项目", "观测记录", "备注"],
                "rows": [[f"字段 {i + 1}-{j + 1}", "________________", ""] for j in range(4)],
            },
        }
        for i in range(4)
    ]
    spec = {
        "filename": "sheet.pdf",
        "format": "pdf",
        "single_page_pdf": True,
        "title": "观测记录表",
        "subtitle": "仅供填写，请保留真实数据",
        "sections": sections,
        "institute_branding": {"name": "大理大学天文与信息研究院"},
    }
    (tmp_path / "document_spec.json").write_text(json.dumps(spec), encoding="utf-8")
    script = _DOCX_PDF_SCRIPT_TEMPLATE.replace('"/input', f'"{tmp_path}').replace(
        '"/output', f'"{tmp_path}'
    )
    exec(compile(script, "<document generator>", "exec"), {})
    pdf = reader(tmp_path / "sheet.pdf")
    assert len(pdf.pages) == 1
    contents = pdf.pages[0].extract_text()
    for i in range(4):
        for j in range(4):
            assert f"字段 {i + 1}-{j + 1}" in contents
    assert "大理大学天文与信息研究院" in contents


def test_single_page_pdf_overflow_is_not_published(tmp_path):
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    if not Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc").is_file():
        pytest.skip("Requires the production sandbox's Chinese font")
    spec = {
        "filename": "overflow.pdf",
        "format": "pdf",
        "single_page_pdf": True,
        "title": "过长观测记录",
        "sections": [
            {"heading": f"观测区 {i}", "paragraphs": ["保留必要内容。" * 90]} for i in range(15)
        ],
    }
    (tmp_path / "document_spec.json").write_text(json.dumps(spec), encoding="utf-8")
    script = _DOCX_PDF_SCRIPT_TEMPLATE.replace('"/input', f'"{tmp_path}').replace(
        '"/output', f'"{tmp_path}'
    )
    with pytest.raises(ValueError, match="Single-page PDF required"):
        exec(compile(script, "<document generator>", "exec"), {})
    assert not (tmp_path / "overflow.pdf").exists()
