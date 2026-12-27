"""Real parser and isolated account fixtures. No external model traffic."""

import hashlib
import json
import threading
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_identity_postgres import account, post, synthetic_admin
from test_identity_postgres import identity_client as identity_client
from test_v3_literature_identity import synthetic_pdf
from test_v28_library import upload

from astroagent import pdf_translation as pdf
from astroagent.errors import ServiceError


def command(action, **kwargs):
    return pdf.PdfTranslationRequest(action=action, target="zh", page=1, **kwargs)


def wait_for(read, state="complete"):
    for _ in range(300):
        result = read()
        if result.job and result.job.state == state:
            return result
        time.sleep(0.04)
    pytest.fail(str(result.job))


def translator(tmp_path):
    raw = synthetic_pdf()
    digest = hashlib.sha256(raw).hexdigest()
    return pdf.PdfTranslation(tmp_path, digest, "zh", lambda content: raw if content else digest)


def test_parse_translate_cache(tmp_path, monkeypatch):
    calls = []

    def model(settings, target, batch, **kwargs):
        calls.append(batch)
        return {"0": "合成星团研究"}

    monkeypatch.setattr(pdf, "translate", model)
    worker = translator(tmp_path)
    assert not worker.handle(command("status")).cached
    worker.handle(command("start"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert not result.job.failed and result.blocks[0].source == "Synthetic cluster study"
    assert result.blocks[0].translation == "合成星团研究"
    reopened = translator(tmp_path)
    reopened.handle(command("start"))
    assert wait_for(lambda: reopened.handle(command("status"))).cached
    assert len(calls) == 1
    assert not translator(tmp_path / "another").handle(command("status")).cached
    assert (
        not pdf.PdfTranslation(tmp_path, worker.digest, "en", None).handle(command("status")).cached
    )
    assert not worker.handle(command("selection", text="cluster")).cached
    assert worker.handle(command("selection", text="cluster")).cached
    assert len(calls) == 2


def test_pause_prioritize_retry_missing_only(tmp_path, monkeypatch):
    started, release = threading.Event(), threading.Event()
    calls = []

    def translate(settings, target, batch, **kwargs):
        calls.append(batch)
        if len(calls) == 1:
            started.set()
            assert release.wait(4)
            return {"0": "第一段"}
        return {key: "译文" for key in batch}

    def read(raw, filename, pdf_page, pdf_layout=False):
        return {
            "pages": 4,
            "text": f"Part {pdf_page}.\n\nSecond paragraph." if pdf_page != 3 else "",
        }

    monkeypatch.setattr(pdf, "read_document_text", read)
    monkeypatch.setattr(pdf, "translate", translate)
    worker = translator(tmp_path)
    worker.handle(command("start", last=4))
    assert started.wait(4)
    with pytest.raises(ServiceError):
        worker.handle(command("start"))
    worker.handle(command("pause"))
    release.set()
    paused = wait_for(lambda: worker.handle(command("status")), "paused")
    assert paused.blocks[0].translation == "第一段"
    assert paused.job.remaining == [1, 2, 3, 4]
    worker.handle(pdf.PdfTranslationRequest(action="prioritize", target="zh", page=4))
    worker.handle(command("resume"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert calls[1]["0"] == "Part 4."
    assert calls[2] == {"1": "Second paragraph."}
    assert result.job.skipped == [3]
    assert not result.job.failed


def test_partial_response_and_restart(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    monkeypatch.setattr(pdf, "translate", lambda *args, **kwargs: {})
    worker.handle(command("start"))
    failed = wait_for(lambda: worker.handle(command("status")))
    assert failed.job.failed == [1]
    monkeypatch.setattr(pdf, "translate", lambda *args, **kwargs: {"0": "重试成功"})
    worker.handle(command("retry"))
    assert not wait_for(lambda: worker.handle(command("status"))).job.failed
    failed.job.state = "running"
    failed.job.remaining = [1]
    pdf.save(worker.progress, failed.job.model_dump())
    assert translator(tmp_path).handle(command("status")).job.state == "paused"


def test_structured_translation_and_errors(monkeypatch):
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **kw: None)

    def model(_, messages):
        assert json.loads(messages[1].content) == {"0": "0.32 mas"}
        return SimpleNamespace(content='{"0":"0.32 mas","1":"unrequested"}')

    monkeypatch.setattr(pdf, "invoke_model", model)
    assert pdf.translate(None, "zh", {"0": "0.32 mas"}) == {"0": "0.32 mas"}
    monkeypatch.setattr(pdf, "invoke_model", lambda *a: SimpleNamespace(content='{"0":"0.23 mas"}'))
    assert not pdf.translate(None, "zh", {"0": "0.32 mas"})
    assert pdf.measurements("−5 ± 0.1 mas") != pdf.measurements("5 ± 0.1 mas")
    monkeypatch.setattr(pdf, "invoke_model", lambda *a: SimpleNamespace(content="not json"))
    with pytest.raises(ServiceError, match="翻译未完成"):
        pdf.translate(None, "zh", {"0": "test"})


@pytest.mark.identity
@pytest.mark.postgres
def test_authenticated_pdf_translation(identity_client, monkeypatch):
    admin = identity_client
    with admin.store.connect() as db:
        db.execute(Path("migrations/0002_library.sql").read_text())
    synthetic_admin(admin)
    monkeypatch.setattr(pdf, "translate", lambda *args, **kwargs: {"0": "合成译文"})
    with closing(admin.fresh()) as reader:
        reader.store = admin.store
        account(reader, "reader@example.org")
        raw = synthetic_pdf()
        info = upload(admin, "library/inspect", raw)
        info["book"]["title"] = "Synthetic paper"
        info["book"]["authors"] = "QA"
        info["book"]["kind"] = "article"
        info["book"]["subjects"] = ["astronomy"]
        private = upload(admin, "literature/files", raw, info["book"])
        file_id = private["file_id"]
        path = f"library/translations/private/{file_id}"
        status = command("status").model_dump()
        assert post(reader, path, status).status_code == 404
        response = post(admin, path, command("start").model_dump())
        assert response.status_code == 200, response.text
        result = wait_for(
            lambda: pdf.PdfTranslationResponse.model_validate(post(admin, path, status).json())
        )
        assert result.blocks[0].translation == "合成译文"
        data = {"book": info["book"], "confirmed": True, "rights": "QA", "sha256": info["sha256"]}
        key = post(admin, f"library/submissions/from-private/{file_id}", data).json()["id"]
        public = f"library/translations/public/{key}"
        assert post(reader, public, status).status_code == 404
        decision = post(
            admin,
            f"admin/library/submissions/{key}/decision",
            {"action": "publish", "revision": 1, "sha256": info["sha256"]},
        )
        assert decision.is_success, decision.text
        assert not post(reader, public, status).json()["cached"]
        assert post(admin, public, status).json()["cached"]
        selection = command("selection", text="Synthetic").model_dump()
        assert post(reader, public, selection).json()["blocks"][0]["translation"] == "合成译文"
        assert not post(admin, public, selection).json()["cached"]
        removed = post(
            admin,
            "admin/library/editions/" + decision.json()["edition_id"],
            {"action": "remove", "reason": "test", "revision": 1},
            "PATCH",
        )
        assert removed.is_success, removed.text
        assert post(reader, public, selection).status_code == 404


def test_equivalent_dates_and_magnitudes():
    assert pdf.measurements("2014 July 25") == pdf.measurements("2014年7月25日")
    assert pdf.measurements("2014 July 25") != pdf.measurements("2014年8月25日")
    counts = pdf.measurements("between 77 and 161 million stars")
    assert counts == pdf.measurements("7700 万至 1.61 亿颗恒星")
    assert counts != pdf.measurements("7700 万至 1.61 万颗恒星")
    assert pdf.measurements("0.5 million stars") == pdf.measurements("50 万颗恒星")
    assert pdf.measurements("0.500 mas") != pdf.measurements("0.50 mas")


def test_column_continuation_caption_and_table_rows():
    lines = [
        (210, 800, 10, "Running title"),
        (40, 770, 10, "First paragraph."),
        (55, 758, 10, "A citation at the end of a column by Example et al."),
        (40, 746, 10, "(2018) followed by a sentence continuing into"),
        (330, 770, 10, "the second column:"),
        (330, 758, 10, "– First item."),
        (330, 746, 10, "– Second item."),
        (330, 718, 10, "Total 123 456"),
        (330, 706, 10, "Other 23 456"),
    ]
    assert [b.source for b in pdf.paragraphs("", lines)] == [
        "Running title",
        "First paragraph.",
        "A citation at the end of a column by Example et al. (2018) "
        "followed by a sentence continuing into the second column:",
        "– First item.",
        "– Second item.",
        "Total 123 456",
        "Other 23 456",
    ]


def test_wrapped_words_urls_and_equations(monkeypatch):
    lines = [
        (32, 700, 10, "Each obser-"),
        (32, 689, 10, "vation with G = 21"),
        (32, 678, 10, "is recorded."),
        (32, 610, 10, "https://example.org/catalogue/"),
        (32, 599, 10, "index.html"),
    ]
    blocks = pdf.paragraphs("", lines)
    assert [b.source for b in blocks] == [
        "Each obser\u00advation with G = 21 is recorded.",
        "https://example.org/catalogue/index.html",
    ]
    batches = []

    def invoke(_, messages):
        batches.append(json.loads(messages[1].content))
        return SimpleNamespace(content='{"0":"记录每个 G = 21 的观测。"}')

    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    monkeypatch.setattr(pdf, "invoke_model", invoke)
    assert pdf.translate(None, "zh", {"0": blocks[0].source})
    assert batches == [{"0": "Each observation with G = 21 is recorded."}]


def test_retry_only_invalid_blocks_once(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    requests = []
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    monkeypatch.setattr(
        pdf, "read_document_text", lambda *a, **k: {"pages": 1, "text": "Sect. 6\n\nSect. 7"}
    )

    def invoke(_, messages):
        requests.append(json.loads(messages[1].content))
        return SimpleNamespace(content='{"0":"第 2 节","1":"第 7 节"}')

    monkeypatch.setattr(pdf, "invoke_model", invoke)
    worker.handle(command("start"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert requests == [{"0": "Sect. 6", "1": "Sect. 7"}, {"0": "Sect. __PDFKEEP_A__"}]
    assert result.job.failed == [1]
    assert [b.translation for b in result.blocks] == ["", "第 7 节"]


def test_localized_paper_header_dates_and_dimensions():
    assert pdf.measurements("MNRAS 1–22; preprint 23 November 2026") == pdf.measurements(
        "MNRAS 1-22；预印本 2026年11月23日"
    )
    assert pdf.measurements("November 23, 2026") == pdf.measurements("2026年11月23日")
    assert pdf.measurements("2014 July 25") != pdf.measurements("2014年25月7日")
    assert pdf.measurements("3D position, 0.325 mas") == pdf.measurements("三维位置，0.325 mas")
    assert pdf.measurements("3D position, 0.325 mas") != pdf.measurements("二维位置，0.325 mas")


def test_protected_retry_keeps_distinct_numeric_values_and_rejects_missing(monkeypatch):
    monkeypatch.setattr(pdf, "chat_model", lambda *args, **kwargs: None)
    batch = {"3": "3D coordinates; 0.325 mas; Example (2024); qa96@example.org"}
    expected = "三维坐标；0.325 mas；Example (2024)；qa96@example.org"

    def invoke(_, messages):
        supplied = json.loads(messages[1].content)
        assert supplied == {
            "3": "__PDFKEEP_A__D coordinates; __PDFKEEP_B__ mas; "
            "Example (__PDFKEEP_C__); __PDFKEEP_D__"
        }
        return SimpleNamespace(
            content=json.dumps(
                {
                    "3": "__PDFKEEP_A__维坐标；__PDFKEEP_B__ mas；"
                    "Example (__PDFKEEP_C__)；__PDFKEEP_D__"
                }
            )
        )

    monkeypatch.setattr(pdf, "invoke_model", invoke)
    result = pdf.translate(None, "zh", batch, strict=True)
    assert result == {"3": expected.replace("三维", "3维")}

    monkeypatch.setattr(
        pdf,
        "invoke_model",
        lambda *a: SimpleNamespace(
            content='{"3":"__PDFKEEP_A__维，__PDFKEEP_B__ mas，__PDFKEEP_C__"}'
        ),
    )
    assert not pdf.translate(None, "zh", batch, strict=True)


def test_invalid_json_page_retries_only_once(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    monkeypatch.setattr(
        pdf, "read_document_text", lambda *a, **k: {"pages": 1, "text": "The angle is 1.25 mas."}
    )
    calls = []

    def invoke(_, messages):
        calls.append(json.loads(messages[1].content))
        return SimpleNamespace(
            content="invalid JSON" if len(calls) == 1 else '{"0":"角度是 __PDFKEEP_A__ mas。"}'
        )

    monkeypatch.setattr(pdf, "invoke_model", invoke)
    worker.handle(command("start"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert [b.translation for b in result.blocks] == ["角度是 1.25 mas。"]
    assert result.job.failed == []
    assert calls == [
        {"0": "The angle is 1.25 mas."},
        {"0": "The angle is __PDFKEEP_A__ mas."},
    ]


def test_inline_contact_footnote_preserves_email_and_repairs_wrapped_word(monkeypatch):
    batch = {"0": "Stars from one forma- ⋆ E-mail: qa96@example.org tion event (2024)."}
    monkeypatch.setattr(pdf, "chat_model", lambda *args, **kwargs: None)

    def model(_, messages):
        supplied = json.loads(messages[1].content)
        assert supplied == {"0": "Stars from one formation event (2024)."}
        return SimpleNamespace(content='{"0":"来自同一次形成事件的恒星（2024）。"}')

    monkeypatch.setattr(pdf, "invoke_model", model)
    assert pdf.translate(None, "zh", batch) == {
        "0": "来自同一次形成事件的恒星（2024）。\n⋆ 电子邮件：qa96@example.org"
    }
    assert pdf.translate(None, "zh", {"0": "⋆ E-mail: qa96@example.org"}) == {
        "0": "⋆ 电子邮件：qa96@example.org"
    }
