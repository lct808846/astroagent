"""Verified built-in file delivery receipts are tied to actual persisted artifacts."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from astroagent.deliverable_tools import _checked_delivery_receipt, execute_deliverable_tool
from astroagent.sandbox_schemas import SandboxOutputFile


def output(filename, size=123, *, download=True):
    return {
        "path": f"results/{filename}",
        "sha256": "a" * 64,
        "size_bytes": size,
        "download_url": "/artifact/file?download=1" if download else None,
        "artifact_id": "file",
        "workspace_file_id": "file",
    }


def receipt(outputs, info, expected, **kwargs):
    return _checked_delivery_receipt(
        {"status": "success", "outputs": outputs}, json.dumps(info), expected, **kwargs
    )


def test_verified_ppt_is_deliverable_without_optional_preview():
    result = receipt(
        [output("moon.pptx")],
        {"verified": True, "filename": "moon.pptx", "size_bytes": 123, "slide_count": 3},
        ["moon.pptx"],
        slide_count=3,
    )
    verification = result["verification"]
    assert result["status"] == "success"
    assert verification["scope"] == "structural"
    assert verification["preview_generated"] is False
    assert verification["artifacts"] == [
        {
            "path": "results/moon.pptx",
            "size_bytes": 123,
            "download_url": "/artifact/file?download=1",
            "artifact_id": "file",
            "slides": 3,
        }
    ]


@pytest.mark.parametrize(
    "outputs,proof",
    [
        ([output("moon_preview.png")], {}),
        ([output("moon.pdf", size=0)], {}),
        ([output("moon.pdf", size=122)], {}),
        ([output("moon.pdf", download=False)], {}),
        ([output("other.pdf")], {}),
        ([output("moon.pdf")], {"verified": False}),
        ([output("moon.pdf")], {"pages": 0}),
        ([output("moon.pdf")], {"pages": True}),
    ],
)
def test_unverified_artifact_never_reports_success(outputs, proof):
    info = {"verified": True, "filename": "moon.pdf", "size_bytes": 123, "pages": 1}
    info.update(proof)
    result = receipt(outputs, info, ["moon.pdf"])
    assert result["status"] == "error"
    assert "verification" not in result
    assert "pdf_pages" not in result


def test_wrong_ppt_slide_count_fails():
    result = receipt(
        [output("moon.pptx")],
        {"verified": True, "filename": "moon.pptx", "size_bytes": 123, "slide_count": 2},
        ["moon.pptx"],
        slide_count=3,
    )
    assert result["status"] == "error"


def test_both_document_formats_require_distinct_actual_artifacts():
    info = {
        "verified": True,
        "files": [
            {"filename": "moon.docx", "size_bytes": 123},
            {"filename": "moon.pdf", "size_bytes": 123, "pages": 1},
        ],
    }
    expected = ["moon.docx", "moon.pdf"]
    incomplete = receipt([output("moon.pdf")], info, expected)
    assert incomplete["status"] == "error"
    result = receipt([output("moon.docx"), output("moon.pdf")], info, expected)
    assert result["pdf_pages"] == 1
    assert [a["path"] for a in result["verification"]["artifacts"]] == [
        "results/moon.docx",
        "results/moon.pdf",
    ]


@pytest.mark.parametrize("filename", ["moon.pdf", "QA_研究院星团 观测(一).pdf"])
def test_generator_receipt_parses_original_stdout_and_keeps_mount_path(filename):
    sandbox = SimpleNamespace(
        service=SimpleNamespace(workspace=Mock()),
        execute=Mock(
            return_value=SimpleNamespace(
                exec_id="exec",
                exit_code=0,
                wall_ms=32,
                stdout="diagnostics" * 500
                + "\n"
                + json.dumps(
                    {
                        "verified": True,
                        "files": [{"filename": filename, "size_bytes": 123, "pages": 1}],
                    }
                ),
                stderr="",
                outputs=[SandboxOutputFile(**output(filename))],
            )
        ),
    )
    result = execute_deliverable_tool(
        sandbox,
        "create_document",
        {
            "filename": filename,
            "format": "pdf",
            "title": "Moon",
            "sections": [
                {"heading": "Observation", "paragraphs": ["Record date"]},
            ],
        },
        project_id=None,
        conversation_id="c",
        run_id="r",
    )
    assert result["status"] == "success"
    assert result["pdf_pages"] == 1
    assert result["verification"]["artifacts"][0]["pages"] == 1
    assert result["outputs"][0]["next_input"] == f"/input/{filename}"
    assert result["filename"] == filename
    assert result["verification"]["artifacts"][0]["path"] == f"results/{filename}"
    assert len(result["stdout"]) == 4000
    assert sandbox.execute.call_count == 1


def test_failed_generator_does_not_claim_verified_even_if_proof_is_present():
    result = _checked_delivery_receipt(
        {"status": "error", "outputs": [output("moon.pdf")]},
        '{"verified":true}',
        ["moon.pdf"],
    )
    assert result["status"] == "error"
    assert "verification" not in result


def test_explicit_document_page_counts_require_verified_formats():
    info = {
        "verified": True,
        "files": [
            {
                "filename": "moon.docx",
                "size_bytes": 123,
                "pages": 1,
                "pagination_renderer": "libreoffice",
            },
            {"filename": "moon.pdf", "size_bytes": 123, "pages": 2},
        ],
    }
    outputs = [output("moon.docx"), output("moon.pdf")]
    expected = ["moon.docx", "moon.pdf"]
    counts = {".docx": 1, ".pdf": 2}
    result = receipt(outputs, info, expected, page_counts=counts)
    assert result["status"] == "success"
    assert result["verification"]["artifacts"][0]["pagination_renderer"] == "libreoffice"
    info["files"][1]["pages"] = 3
    assert receipt(outputs, info, expected, page_counts=counts)["status"] == "error"
    info["files"][1]["pages"] = 2
    info["files"][0].pop("pagination_renderer")
    assert receipt(outputs, info, expected, page_counts=counts)["status"] == "error"


def test_document_metadata_independent_counts():
    from pydantic import ValidationError

    from astroagent.deliverable_tools import CreateDocumentMetadataInput

    spec = CreateDocumentMetadataInput(
        title="Moon", format="both", expected_docx_pages=1, expected_pdf_pages=2
    )
    assert spec.expected_docx_pages == 1
    assert spec.expected_pdf_pages == 2
    with pytest.raises(ValidationError):
        CreateDocumentMetadataInput(title="Moon", format="pdf", expected_docx_pages=1)
    with pytest.raises(ValidationError):
        CreateDocumentMetadataInput(
            title="Moon", format="pdf", single_page_pdf=True, expected_pdf_pages=2
        )


def test_staged_verification_blocks_bad_page_count_before_archive():
    import base64

    from astroagent.deliverable_tools import _verify_staged_delivery

    raw = b"verified output placeholder"
    files = {"moon.pdf": {"base64": base64.b64encode(raw).decode()}}
    proof = {"verified": True, "filename": "moon.pdf", "size_bytes": len(raw), "pages": 3}
    with pytest.raises(ValueError, match="未满足要求"):
        _verify_staged_delivery(json.dumps(proof), files, ["moon.pdf"], page_counts={".pdf": 2})
    proof["pages"] = 2
    _verify_staged_delivery(json.dumps(proof), files, ["moon.pdf"], page_counts={".pdf": 2})
