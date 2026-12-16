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
