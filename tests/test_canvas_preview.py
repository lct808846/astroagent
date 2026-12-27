"""Raw spreadsheet values are parsed inside the restricted document worker."""

import io
import json
from zipfile import ZipFile

import pytest

from astroagent.errors import ServiceError
from astroagent.library import read_document_text


def preview(raw, filename):
    return json.loads(read_document_text(raw, filename)["chapters"][0]["text"])


def test_delimited_preview_preserves_scientific_ids_and_multiline_text():
    result = preview(b'ID,notes\r\n5853498713190525696,"one,\ntwo"', "demo.csv")
    assert result["sheets"][0]["rows"][1] == ["5853498713190525696", "one,\ntwo"]
    assert not result["truncated"]
    result = preview(b"ID\tvalue\n" * 402, "output.tsv")
    assert result["truncated"]
    assert len(result["sheets"][0]["rows"]) == 401


def test_workbook_sparse_cells_and_unevaluated_formulas():
    data = io.BytesIO()
    with ZipFile(data, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            '<workbook xmlns:r="urn:rel"><sheets><sheet name="Gaia" r:id="a"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<R><Relationship Id="a" Target="/xl/worksheets/sheet1.xml"/></R>',
        )
        z.writestr("xl/sharedStrings.xml", "<sst><si><t>source_id</t></si></sst>")
        z.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet><sheetData><row><c r="A1" t="s"><v>0</v></c></row>'
            '<row><c r="A2" t="inlineStr"><is><t>5853498713190525696</t></is></c>'
            '<c r="C2"><f>SUM(B1:B2)</f></c></row></sheetData></worksheet>',
        )
    sheet = preview(data.getvalue(), "sources.xlsx")["sheets"][0]
    assert sheet["name"] == "Gaia"
    assert sheet["rows"] == [["source_id"], ["5853498713190525696", "", "=SUM(B1:B2)"]]
    with pytest.raises(ServiceError):
        preview(b"Invalid ZIP", "sources.xlsx")
