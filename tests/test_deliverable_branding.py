import json
from pathlib import Path

import pytest

from astroagent.deliverable_tools import (
    _DOCX_PDF_SCRIPT_TEMPLATE,
    _PPTX_SCRIPT_TEMPLATE,
    _XLSX_SCRIPT_TEMPLATE,
    CreateDocumentInput,
    CreatePresentationInput,
    CreateSpreadsheetInput,
    _institute_branding,
)

NAME = "大理大学天文与信息研究院"
NAME_EN = "Institute of Astronomy and Information, Dali University"


def _inputs(**overrides):
    return (
        CreatePresentationInput(
            title="M45",
            author="Test author",
            slides=[{"layout": "title", "title": "M45"}, {"title": "Results"}],
            **overrides,
        ),
        CreateDocumentInput(
            title="M45",
            author="Test author",
            format="both",
            sections=[{"heading": "Results", "paragraphs": ["Test content"]}],
            **overrides,
        ),
        CreateSpreadsheetInput(
            title="M45",
            sheets=[
                {
                    "name": "Data",
                    "headers": ["Value"],
                    "rows": [[1], [2]],
                    "summary_formulas": {"Value": "=SUM(A2:A3)"},
                }
            ],
            **overrides,
        ),
    )


def test_brand_default_and_semantic_override():
    for spec in _inputs():
        brand = _institute_branding(spec)
        assert brand == {"name": NAME}
    for spec in _inputs(include_institute_branding=False):
        assert _institute_branding(spec) is None
    for spec in _inputs(branding_language="en"):
        assert _institute_branding(spec) == {"name": NAME_EN}


def _render(tmp_path, spec, filename, template, output):
    payload = spec.model_dump(mode="json")
    payload["filename"] = output
    payload["institute_branding"] = _institute_branding(spec)
    (tmp_path / filename).write_text(json.dumps(payload), encoding="utf-8")
    script = template.replace('"/input', f'"{tmp_path}').replace('"/output', f'"{tmp_path}')
    exec(compile(script, "<deliverable generator>", "exec"), {})


@pytest.mark.parametrize("branded,language", [(True, "zh"), (False, "zh"), (True, "en")])
def test_pptx_brand_and_author(tmp_path, branded, language):
    pptx = pytest.importorskip("pptx")
    pytest.importorskip("numpy")
    pytest.importorskip("PIL")
    spec, _, _ = _inputs(include_institute_branding=branded, branding_language=language)
    _render(tmp_path, spec, "presentation_spec.json", _PPTX_SCRIPT_TEMPLATE, "m45.pptx")
    slides = pptx.Presentation(str(tmp_path / "m45.pptx")).slides
    for slide in slides:
        text = " ".join(s.text for s in slide.shapes if s.has_text_frame)
        assert ((NAME_EN if language == "en" else NAME) in text) is branded
    assert "Test author" in " ".join(s.text for s in slides[0].shapes if s.has_text_frame)
    # With no content photos, each slide contains only its procedural background.
    assert all(sum(shape.shape_type == 13 for shape in slide.shapes) == 1 for slide in slides)


@pytest.mark.parametrize("branded,language", [(True, "zh"), (False, "zh"), (True, "en")])
def test_word_pdf_brand_and_author(tmp_path, branded, language):
    docx = pytest.importorskip("docx")
    pytest.importorskip("reportlab")
    reader = pytest.importorskip("pypdf").PdfReader
    if not Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc").is_file():
        pytest.skip("Requires production sandbox font")
    _, spec, _ = _inputs(include_institute_branding=branded, branding_language=language)
    _render(tmp_path, spec, "document_spec.json", _DOCX_PDF_SCRIPT_TEMPLATE, "m45.docx")
    document = docx.Document(str(tmp_path / "m45.docx"))
    header = document.sections[0].header.paragraphs[0]
    name = NAME_EN if language == "en" else NAME
    assert (name in header.text) is branded
    assert not header._p.xpath(".//w:drawing")
    assert any("Test author" in p.text for p in document.paragraphs)
    pages = reader(tmp_path / "m45.pdf").pages
    text = "".join(p.extract_text() for p in pages)
    assert (name in text) is branded
    assert all(not page.images for page in pages)
    assert "Test author" in text


@pytest.mark.parametrize("branded,language", [(True, "zh"), (False, "zh"), (True, "en")])
def test_workbook_brand_preserves_data_coordinates(tmp_path, branded, language):
    openpyxl = pytest.importorskip("openpyxl")
    pytest.importorskip("PIL")
    _, _, spec = _inputs(include_institute_branding=branded, branding_language=language)
    _render(tmp_path, spec, "spreadsheet_spec.json", _XLSX_SCRIPT_TEMPLATE, "m45.xlsx")
    workbook = openpyxl.load_workbook(tmp_path / "m45.xlsx")
    data = workbook["Data"]
    assert data["A1"].value == "Value"
    assert data["A2"].value == 1
    assert data["A4"].value == "=SUM(A2:A3)"
    sheet_name = "Document info" if language == "en" else "文档信息"
    assert (sheet_name in workbook.sheetnames) is branded
    assert all(not worksheet._images for worksheet in workbook.worksheets)
    if branded:
        name = NAME_EN if language == "en" else NAME
        assert workbook[sheet_name]["B1"].value == name
        assert data.oddFooter.center.text == name


def test_generation_stages_author_and_institute_separately(monkeypatch):
    from astroagent import deliverable_tools

    seen = []

    def generator(*args, **kwargs):
        seen.append(kwargs["spec_payload"])
        return {"status": "success"}

    monkeypatch.setattr(deliverable_tools, "_run_sandbox_generator", generator)
    base = {
        "title": "M45",
        "format": "pdf",
        "sections": [{"heading": "Results", "paragraphs": ["Test content"]}],
    }
    for overrides in ({}, {"author": "Test author"}, {"include_institute_branding": False}):
        deliverable_tools.execute_deliverable_tool(
            object(),
            "create_document",
            base | overrides,
            project_id=None,
            conversation_id="synthetic",
            run_id="synthetic",
        )
    assert seen[0]["author"] == ""
    assert seen[0]["institute_branding"] == {"name": NAME}
    assert seen[1]["author"] == "Test author"
    assert seen[1]["institute_branding"] == {"name": NAME}
    assert seen[2]["institute_branding"] is None
