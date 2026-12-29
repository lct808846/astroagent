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


def test_pdf_scientific_glyphs_keep_exact_meaning(tmp_path):
    pytest.importorskip("reportlab")
    reader = pytest.importorskip("pypdf").PdfReader
    if not Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc").is_file():
        pytest.skip("Requires the production sandbox's Chinese font")
    spec = {
        "filename": "cluster.pdf",
        "format": "pdf",
        "title": "星团科学符号",
        "sections": [
            {
                "heading": "参数",
                "paragraphs": ["**ϖ** ≲ 2 mas、v ≳ −1 km/s", "r₀ 与 cm⁻²"],
                "table": {"headers": ["参数"], "rows": [["ϖ ≳ −0.1"]]},
            }
        ],
    }
    (tmp_path / "document_spec.json").write_text(json.dumps(spec), encoding="utf-8")
    script = _DOCX_PDF_SCRIPT_TEMPLATE.replace('"/input', f'"{tmp_path}').replace(
        '"/output', f'"{tmp_path}'
    )
    exec(compile(script, "<document generator>", "exec"), {})
    text = "".join(page.extract_text() for page in reader(tmp_path / "cluster.pdf").pages)
    assert all(char in text for char in "ϖ≲≳−")
    assert "\x00" not in text and "**" not in text


def test_create_document_verifies_both_real_artifacts(tmp_path, capsys):
    """Exercise the actual built-in rendering/receipt bridge with the sandbox font set."""
    from types import SimpleNamespace
    from unittest.mock import Mock

    pytest.importorskip("docx")
    pytest.importorskip("reportlab")
    reader = pytest.importorskip("pypdf").PdfReader
    if not Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc").is_file():
        pytest.skip("Requires the production sandbox's Chinese font")

    from astroagent.deliverable_tools import execute_deliverable_tool
    from astroagent.sandbox_schemas import SandboxOutputFile

    def stage(_kind, _scope, *, path, content, **kwargs):
        (tmp_path / Path(path).name).write_text(content, encoding="utf-8")

    def execute(_kind, _scope, req, **kwargs):
        script = req.code.replace('"/input', f'"{tmp_path}').replace('"/output', f'"{tmp_path}')
        exec(compile(script, "<document generator>", "exec"), {})
        captured = capsys.readouterr()
        outputs = [
            SandboxOutputFile(
                path=f"results/{file.name}",
                sha256="",
                size_bytes=file.stat().st_size,
                download_url=f"/artifact/{file.name}",
                artifact_id=file.name,
            )
            for file in (tmp_path / "cluster.pdf", tmp_path / "cluster.docx")
        ]
        return SimpleNamespace(
            exec_id="test",
            exit_code=0,
            wall_ms=1,
            stdout=captured.out,
            stderr=captured.err,
            outputs=outputs,
        )

    sandbox = SimpleNamespace(
        service=SimpleNamespace(workspace=SimpleNamespace(write_file=stage)),
        execute=Mock(side_effect=execute),
    )
    result = execute_deliverable_tool(
        sandbox,
        "create_document",
        {
            "filename": "cluster.docx",
            "format": "both",
            "title": "星团数学符号",
            "sections": [{"heading": "科学参数", "paragraphs": ["ϖ ≲ 2、v ≳ −1"]}],
        },
        project_id=None,
        conversation_id="fixture",
        run_id="fixture",
    )
    assert result["status"] == "success"
    assert result["verification"]["status"] == "passed"
    assert {item["path"] for item in result["verification"]["artifacts"]} == {
        "results/cluster.pdf",
        "results/cluster.docx",
    }
    assert sandbox.execute.call_count == 1
    text = "".join(page.extract_text() for page in reader(tmp_path / "cluster.pdf").pages)
    assert all(c in text for c in "ϖ≲≳−") and "\x00" not in text


def test_exact_two_page_pdf_rejects_short_document(tmp_path):
    pytest.importorskip("reportlab")
    pytest.importorskip("pypdf")
    if not Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc").is_file():
        pytest.skip("Requires the production sandbox's Chinese font")
    spec = {
        "filename": "wrong.pdf",
        "format": "pdf",
        "title": "短报告",
        "expected_pdf_pages": 2,
        "sections": [{"heading": "观测区", "paragraphs": ["短内容。"]}],
    }
    (tmp_path / "document_spec.json").write_text(json.dumps(spec), encoding="utf-8")
    script = _DOCX_PDF_SCRIPT_TEMPLATE.replace('"/input', f'"{tmp_path}').replace(
        '"/output', f'"{tmp_path}'
    )
    with pytest.raises(ValueError, match="2-page PDF required; rendered 1 pages"):
        exec(compile(script, "<document generator>", "exec"), {})
    assert not (tmp_path / "wrong.pdf").exists()


def test_explicit_word_page_count_rendered_not_metadata(tmp_path):
    import shutil

    pytest.importorskip("docx")
    pytest.importorskip("pypdf")
    if not shutil.which("soffice"):
        pytest.skip("Requires LibreOffice in document sandbox")
    spec = {
        "filename": "word.docx",
        "format": "docx",
        "title": "Observation log",
        "expected_docx_pages": 1,
        "sections": [{"heading": "Fields", "paragraphs": ["Date and object"]}],
    }
    path = tmp_path / "document_spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    script = _DOCX_PDF_SCRIPT_TEMPLATE.replace('"/input', f'"{tmp_path}').replace(
        '"/output', f'"{tmp_path}'
    )
    exec(compile(script, "<document generator>", "exec"), {})
    assert (tmp_path / "word.docx").is_file()
    spec["expected_docx_pages"] = 2
    path.write_text(json.dumps(spec), encoding="utf-8")
    with pytest.raises(ValueError, match="2-page DOCX required; rendered 1 pages"):
        exec(compile(script, "<document generator>", "exec"), {})
