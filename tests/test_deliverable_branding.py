import base64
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
        assert brand["name"] == NAME
        assert base64.b64decode(brand["emblem_png"]).startswith(b"\x89PNG")
    for spec in _inputs(include_institute_branding=False):
        assert _institute_branding(spec) is None
    for spec in _inputs(branding_language="en"):
        assert _institute_branding(spec)["name"] == (
            "Institute of Astronomy and Information, Dali University"
        )


def _render(tmp_path, spec, filename, template, output):
    payload = spec.model_dump(mode="json")
    payload["filename"] = output
    payload["institute_branding"] = _institute_branding(spec)
    (tmp_path / filename).write_text(json.dumps(payload), encoding="utf-8")
    script = template.replace('"/input', f'"{tmp_path}').replace('"/output', f'"{tmp_path}')
    exec(compile(script, "<deliverable generator>", "exec"), {})


@pytest.mark.parametrize("branded", [True, False])
def test_pptx_brand_and_author(tmp_path, branded):
    pptx = pytest.importorskip("pptx")
    pytest.importorskip("numpy")
    pytest.importorskip("PIL")
    spec, _, _ = _inputs(include_institute_branding=branded)
    _render(tmp_path, spec, "presentation_spec.json", _PPTX_SCRIPT_TEMPLATE, "m45.pptx")
    slides = pptx.Presentation(str(tmp_path / "m45.pptx")).slides
    for slide in slides:
        text = " ".join(s.text for s in slide.shapes if s.has_text_frame)
        assert (NAME in text) is branded
    assert "Test author" in " ".join(s.text for s in slides[0].shapes if s.has_text_frame)
    # Pictures include procedural backgrounds regardless of branding; identify the exact emblem.
    emblem = base64.b64decode(_institute_branding(_inputs()[0])["emblem_png"])
    assert (
        any(shape.shape_type == 13 and shape.image.blob == emblem for shape in slides[0].shapes)
        is branded
    )


@pytest.mark.parametrize("branded", [True, False])
def test_word_pdf_brand_and_author(tmp_path, branded):
    docx = pytest.importorskip("docx")
    pytest.importorskip("reportlab")
    reader = pytest.importorskip("pypdf").PdfReader
    if not Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc").is_file():
        pytest.skip("Requires production sandbox font")
    _, spec, _ = _inputs(include_institute_branding=branded)
    _render(tmp_path, spec, "document_spec.json", _DOCX_PDF_SCRIPT_TEMPLATE, "m45.docx")
    document = docx.Document(str(tmp_path / "m45.docx"))
    header = document.sections[0].header.paragraphs[0]
    assert (NAME in header.text) is branded
    assert bool(header._p.xpath(".//w:drawing")) is branded
    assert any("Test author" in p.text for p in document.paragraphs)
    text = "".join(p.extract_text() for p in reader(tmp_path / "m45.pdf").pages)
    assert (NAME in text) is branded
    assert "Test author" in text


@pytest.mark.parametrize("branded", [True, False])
def test_workbook_brand_preserves_data_coordinates(tmp_path, branded):
    openpyxl = pytest.importorskip("openpyxl")
    pytest.importorskip("PIL")
    _, _, spec = _inputs(include_institute_branding=branded)
    _render(tmp_path, spec, "spreadsheet_spec.json", _XLSX_SCRIPT_TEMPLATE, "m45.xlsx")
    workbook = openpyxl.load_workbook(tmp_path / "m45.xlsx")
    data = workbook["Data"]
    assert data["A1"].value == "Value"
    assert data["A2"].value == 1
    assert data["A4"].value == "=SUM(A2:A3)"
    assert ("文档信息" in workbook.sheetnames) is branded
    if branded:
        assert workbook["文档信息"]["B1"].value == NAME
        assert workbook["文档信息"]._images
        assert data.oddFooter.center.text == NAME
