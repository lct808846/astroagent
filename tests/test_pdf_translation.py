"""Real parser and isolated account fixtures. No external model traffic."""

import hashlib
import json
import threading
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import httpx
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
    monkeypatch.setattr(pdf, "invoke_model", lambda *a: SimpleNamespace(content="0.23 mas"))
    assert pdf.translate(None, "zh", {"0": "0.32 mas"}) == {"0": "0.23 mas"}
    assert pdf._quality_warning("0.32 mas", "0.23 mas", "zh", ())
    assert pdf.measurements("−5 ± 0.1 mas") != pdf.measurements("5 ± 0.1 mas")
    monkeypatch.setattr(pdf, "invoke_model", lambda *a: SimpleNamespace(content='{ "0":'))
    with pytest.raises(ServiceError, match="翻译未完成"):
        pdf.translate(None, "zh", {"0": "test"})


@pytest.mark.identity
@pytest.mark.postgres
def test_authenticated_pdf_translation(identity_client, monkeypatch):  # noqa: F811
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


def test_retry_only_missing_blocks_once(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    requests = []
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    monkeypatch.setattr(
        pdf, "read_document_text", lambda *a, **k: {"pages": 1, "text": "Sect. 6\n\nSect. 7"}
    )

    def invoke(_, messages):
        requests.append(json.loads(messages[1].content))
        return SimpleNamespace(content="[[1]] 第 7 节" if len(requests) == 1 else "第六节")

    monkeypatch.setattr(pdf, "invoke_model", invoke)
    worker.handle(command("start"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert requests == [{"0": "Sect. 6", "1": "Sect. 7"}, {"0": "Sect. 6"}]
    assert result.job.failed == []
    assert [b.translation for b in result.blocks] == ["第六节", "第 7 节"]
    assert "核验" in result.job.message


def test_numeric_difference_never_blocks_or_retries_page(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    monkeypatch.setattr(
        pdf, "read_document_text", lambda *a, **k: {"pages": 1, "text": "Six stars, 0.500 mas"}
    )
    calls = []

    def invoke(_, messages):
        calls.append(messages[1].content)
        return SimpleNamespace(content="六颗恒星，0.5 mas")

    monkeypatch.setattr(pdf, "invoke_model", invoke)
    worker.handle(command("start"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert [b.translation for b in result.blocks] == ["六颗恒星，0.5 mas"]
    assert result.job.failed == [] and len(calls) == 1
    assert "核验" in result.job.message


def test_localized_paper_header_dates_and_dimensions():
    assert pdf.measurements("MNRAS 1–22; preprint 23 November 2026") == pdf.measurements(
        "MNRAS 1-22；预印本 2026年11月23日"
    )
    assert pdf.measurements("November 23, 2026") == pdf.measurements("2026年11月23日")
    assert pdf.measurements("2014 July 25") != pdf.measurements("2014年25月7日")
    assert pdf.measurements("3D position, 0.325 mas") == pdf.measurements("三维位置，0.325 mas")
    assert pdf.measurements("3D position, 0.325 mas") != pdf.measurements("二维位置，0.325 mas")


def test_direct_single_paragraph_keeps_original_scientific_context(monkeypatch):
    monkeypatch.setattr(pdf, "chat_model", lambda *args, **kwargs: None)
    batch = {"3": "3D coordinates; 0.325 mas; Example (2024); qa96@example.org"}
    expected = "三维坐标；0.325 mas；Example (2024)；qa96@example.org"

    def invoke(_, messages):
        assert json.loads(messages[1].content) == batch
        assert "只输出译文" in messages[0].content and "__PDFKEEP" not in messages[0].content
        return SimpleNamespace(content=expected)

    monkeypatch.setattr(pdf, "invoke_model", invoke)
    assert pdf.translate(None, "zh", batch, strict=True) == {"3": expected}
    assert not pdf._quality_warning(batch["3"], expected, "zh", ())


def test_invalid_json_page_retries_only_once(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    monkeypatch.setattr(
        pdf, "read_document_text", lambda *a, **k: {"pages": 1, "text": "The angle is 1.25 mas."}
    )
    calls = []

    def invoke(_, messages):
        calls.append(json.loads(messages[1].content))
        return SimpleNamespace(content='{ "0":' if len(calls) == 1 else "角度是 1.25 mas。")

    monkeypatch.setattr(pdf, "invoke_model", invoke)
    worker.handle(command("start"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert [b.translation for b in result.blocks] == ["角度是 1.25 mas。"]
    assert result.job.failed == []
    assert calls == [
        {"0": "The angle is 1.25 mas."},
        {"0": "The angle is 1.25 mas."},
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


@pytest.mark.parametrize(
    "month, number",
    list(zip("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), range(1, 13), strict=True))
    + [("Sept", 9)],
)
def test_abbreviated_dates_are_equal_only_when_same_day(month, number):
    expected = pdf.measurements(f"2026年{number}月20日")
    assert pdf.measurements(f"20 {month} 2026") == expected
    if month != "May":
        assert pdf.measurements(f"{month}. 20, 2026") == expected
    assert pdf.measurements(f"2026 {month.upper()} 20") == expected
    assert pdf.measurements(f"20 {month} 2026") != pdf.measurements(f"2026年{number}月21日")
    assert pdf.measurements("2 . 29 kpc") == pdf.measurements("2.29 kpc")
    assert pdf.measurements("2 . 29 kpc") != pdf.measurements("2.92 kpc")
    assert pdf.measurements("0 . 500 mas") != pdf.measurements("0.50 mas")


def test_arxiv_metadata_and_cached_failed_footer_without_model(tmp_path, monkeypatch):
    stamp = "arXiv:2611.27262v1 [astro-ph.GA] 20 Nov 2026"
    assert pdf._verbatim_metadata(stamp)
    assert not pdf._verbatim_metadata("We discuss " + stamp)
    assert not pdf._verbatim_metadata(stamp + " in this paper")
    protected, replacements = pdf._protect_batch({"0": "See arXiv:2611.27262v1 on 20 Nov 2026"})
    assert protected["0"] == "See __PDFKEEP_A__ on __PDFKEEP_B__"
    assert (
        pdf._restore_block(protected["0"], replacements["0"])
        == "See arXiv:2611.27262v1 on 20 Nov 2026"
    )
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: pytest.fail("metadata needs no model"))
    assert pdf.translate(None, "zh", {"0": stamp}) == {"0": stamp}
    worker = translator(tmp_path)
    worker.persist(
        1, [pdf.PdfParagraph(source="正文", translation="保留译文"), pdf.PdfParagraph(source=stamp)]
    )
    pdf.save(
        worker.progress,
        pdf.PdfProgress(first=1, last=1, state="complete", remaining=[], failed=[1]).model_dump(),
    )
    worker.handle(command("retry"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert result.job.failed == []
    assert [block.translation for block in result.blocks] == ["保留译文", stamp]


def test_model_text_blocks_json_fence_and_duplicate_keys(monkeypatch):
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    monkeypatch.setattr(
        pdf,
        "invoke_model",
        lambda *a: SimpleNamespace(
            content=[
                {"type": "reasoning", "text": "do not consume"},
                {"type": "text", "text": '```json\n{"0":"2026年11月20日"}\n```'},
            ]
        ),
    )
    assert pdf.translate(None, "zh", {"0": "20 Nov 2026"}) == {"0": "2026年11月20日"}
    monkeypatch.setattr(
        pdf,
        "invoke_model",
        lambda *a: SimpleNamespace(content='{"0":"2026年11月20日","0":"2026年11月21日"}'),
    )
    with pytest.raises(ServiceError, match="翻译未完成"):
        pdf.translate(None, "zh", {"0": "20 Nov 2026"})


def test_failed_layout_falls_back_to_plain_text(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    calls = []

    def read(raw, filename, pdf_page, pdf_layout=False):
        calls.append((pdf_page, pdf_layout))
        if pdf_layout:
            raise ServiceError(422, "library_invalid", "layout unavailable")
        return {"pages": 1, "text": "A star cluster."}

    monkeypatch.setattr(pdf, "read_document_text", read)
    monkeypatch.setattr(pdf, "translate", lambda *a, **k: {"0": "一个星团。"})
    worker.handle(command("start"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert calls == [(0, False), (1, True), (1, False)]
    assert result.job.failed == [] and result.blocks[0].translation == "一个星团。"


def test_provider_timeout_pauses_preserves_and_resumes(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf, "_retry_delay", lambda *a: 0)
    worker = translator(tmp_path)
    worker.persist(
        1,
        [
            pdf.PdfParagraph(source="Already translated", translation="已有译文"),
            pdf.PdfParagraph(source="3 stars"),
        ],
    )
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    calls = []

    def invoke(_, messages):
        calls.append(json.loads(messages[1].content))
        raise httpx.ReadTimeout("private upstream detail")

    monkeypatch.setattr(pdf, "invoke_model", invoke)
    worker.handle(command("start"))
    result = wait_for(lambda: worker.handle(command("status")), "paused")
    assert result.job.remaining == [1] and "超时" in result.job.message
    assert "private" not in result.job.message
    assert calls == [{"1": "3 stars"}] * 4
    monkeypatch.setattr(pdf, "invoke_model", lambda *a: SimpleNamespace(content='{"1":"3 颗恒星"}'))
    worker.handle(command("resume"))
    completed = wait_for(lambda: worker.handle(command("status")))
    assert completed.job.failed == []
    assert [b.translation for b in completed.blocks] == ["已有译文", "3 颗恒星"]


def test_large_batch_only_corrects_unresolved_in_smaller_groups(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    blocks = [pdf.PdfParagraph(source=chr(65 + i) * 1000) for i in range(3)]
    worker.persist(1, blocks)
    calls = []

    def translate(settings, target, batch, strict=False, glossary=()):
        calls.append((list(batch), strict))
        assert sum(map(len, batch.values())) <= (1200 if strict else 3000)
        return {key: "已译" for key in batch if strict or key == "0"}

    monkeypatch.setattr(pdf, "translate", translate)
    worker.handle(command("start"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert calls == [(["0", "1", "2"], False), (["1"], True), (["2"], True)]
    assert result.job.failed == [] and all(b.translation for b in result.blocks)


def test_pdf_worker_holds_deployment_admission_until_completion(tmp_path, monkeypatch):
    from astroagent.deployment_gate import Gate

    fcntl = pytest.importorskip("fcntl")
    gate = Gate(tmp_path / "deployment")
    monkeypatch.setattr(pdf, "configured_gate", lambda: gate)
    worker = translator(tmp_path)
    worker.persist(1, [pdf.PdfParagraph(source="Test article")])
    started, release = threading.Event(), threading.Event()

    def translate(*args, **kwargs):
        started.set()
        assert release.wait(4)
        return {"0": "测试论文"}

    monkeypatch.setattr(pdf, "translate", translate)
    worker.handle(command("start"))
    try:
        assert started.wait(4)
        with gate.lock("requests.lock", fcntl.LOCK_EX) as idle:
            assert not idle
    finally:
        release.set()
    wait_for(lambda: worker.handle(command("status")))
    with gate.lock("requests.lock", fcntl.LOCK_EX) as idle:
        assert idle


def test_common_scientific_number_formatting_preserves_values_and_distinct_fields():
    assert pdf.measurements("114,439 stars") == pdf.measurements("114439 颗恒星")
    assert pdf.measurements("114\u202f439 stars") == pdf.measurements("114439 颗恒星")
    assert pdf.measurements("114,439 stars") != pdf.measurements("114438 颗恒星")
    assert pdf.measurements("1, 234") != pdf.measurements("1234")
    assert pdf.measurements("[1,234]") != pdf.measurements("[1234]")
    assert pdf.measurements("(1,234)") != pdf.measurements("(1234)")
    assert pdf.measurements("1 234") != pdf.measurements("1234")
    assert pdf.measurements("− 0.29 mas") == pdf.measurements("-0.29 mas")
    assert pdf.measurements("− 0.29 mas") != pdf.measurements("0.29 mas")
    assert pdf.measurements("2026-11-20") == pdf.measurements("2026年11月20日")
    assert pdf.measurements("2026-11-20") != pdf.measurements("2026年11月21日")
    source = "114,439 stars and − 0.29 mas at 2 . 29 kpc"
    protected, replacements = pdf._protect_batch({"0": source})
    assert protected["0"] == "__PDFKEEP_A__ stars and __PDFKEEP_B__ mas at __PDFKEEP_C__ kpc"
    assert pdf._restore_block(protected["0"], replacements["0"]) == source


def test_empty_layout_is_recovered_by_plain_parser(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    monkeypatch.setattr(
        pdf,
        "read_document_text",
        lambda raw, filename, pdf_page, pdf_layout=False: {
            "pages": 1,
            "text": "" if pdf_layout else "One paragraph.",
        },
    )
    monkeypatch.setattr(pdf, "translate", lambda *a, **k: {"0": "一段正文。"})
    worker.handle(command("start"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert result.job.skipped == [] and result.job.failed == []
    assert result.blocks[0].translation == "一段正文。"


@pytest.mark.parametrize(
    "status, expected",
    [(429, "model_rate_limited"), (401, "model_authentication_failed"), (503, "model_unavailable")],
)
def test_openai_status_failure_is_actionable_without_raw_provider_details(
    monkeypatch, status, expected
):
    from openai import APIStatusError

    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)

    def invoke(*args):
        response = httpx.Response(
            status,
            headers={"Retry-After": "17"},
            request=httpx.Request("POST", "https://example.org/v1/chat/completions"),
        )
        raise APIStatusError("private backend detail", response=response, body={})

    monkeypatch.setattr(pdf, "invoke_model", invoke)
    with pytest.raises(ServiceError) as error:
        pdf.translate(None, "zh", {"0": "A scientific paragraph"})
    assert error.value.error.code == expected
    if status == 429:
        assert error.value.retry_after == 17
    assert "private backend detail" not in str(error.value)


def test_glossary_isolation_and_locked_terms(tmp_path, monkeypatch):
    term = pdf.PdfTerm(en="proper motion", zh="自行")
    raw = synthetic_pdf()
    reader = translator(tmp_path)
    custom = pdf.PdfTranslation(tmp_path, reader.digest, "zh", reader.read, [term])
    assert reader.root != custom.root
    assert custom.source() == raw
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    replies = []

    def invoke(_, messages):
        batch = json.loads(messages[1].content)
        assert "proper motion" in batch["0"].lower()
        assert '"translation": "自行"' in messages[0].content
        assert '"locked": true' in messages[0].content
        replies.append(batch)
        return SimpleNamespace(content="自行 12.4 mas, 自行")

    monkeypatch.setattr(pdf, "invoke_model", invoke)
    batch = {"0": "Proper motion 12.4 mas, proper motion"}
    assert pdf.translate(None, "zh", batch, glossary=[term], strict=True) == {
        "0": "自行 12.4 mas, 自行"
    }
    assert len(replies) == 1
    monkeypatch.setattr(pdf, "invoke_model", lambda *a: SimpleNamespace(content="固有运动 12.4"))
    result = pdf.translate(None, "zh", batch, glossary=[term])
    assert result == {"0": "固有运动 12.4"}
    assert pdf._quality_warning(batch["0"], result["0"], "zh", [term])


def test_ocr_cannot_replace_original_text(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    cmd = command("ocr", scan=[{"text": "A star", "box": [0.2, 0.1, 0.4, 0.2]}])
    with pytest.raises(ServiceError):
        worker.handle(cmd)
    with pytest.raises(ValueError):
        command("ocr", scan=[{"text": "X", "box": [0.4, 0.3, 0.1, 0.4]}])
    worker.persist(1, [])
    monkeypatch.setattr(pdf, "translate", lambda *a, **k: {"0": "恒星"})
    worker.handle(cmd)
    result = wait_for(lambda: worker.handle(command("status")))
    assert result.blocks[0].translation == "恒星"
    assert result.blocks[0].box == (0.2, 0.1, 0.4, 0.2)
    with pytest.raises(ServiceError):
        worker.handle(cmd)


def test_study_reads_current_page_without_polluting_translation(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)

    def answer(_, messages):
        data = json.loads(messages[1].content)
        assert data["page"] == 1 and "Synthetic cluster" in data["context"]
        assert data["history"] == "previous answer"
        return SimpleNamespace(content="合成样本。")

    monkeypatch.setattr(pdf, "invoke_model", answer)
    result = worker.handle(
        command("study", text="cluster", question="解释", history="previous answer")
    )
    assert result.blocks[0].translation == "合成样本。"
    assert not worker.handle(command("status")).cached


def test_scientific_prose_spaced_thousands_and_month_year():
    assert pdf.measurements("a list of 14 000 minor planets") == pdf.measurements("14000 颗小行星")
    assert pdf.measurements("a list of 14 000 minor planets") != pdf.measurements("14001 颗小行星")
    assert pdf.measurements("14 000") != pdf.measurements("14000")
    assert pdf.measurements("started in July 2014") == pdf.measurements("始于2014年7月")
    assert pdf.measurements("started in July 2014") != pdf.measurements("始于2014年8月")
    assert pdf.measurements("20 July 2014") != pdf.measurements("2014年7月")
    raw = {"0": "a list of 14 000 minor planets and July 2014"}
    protected, replacements = pdf._protect_batch(raw)
    assert pdf._restore_block(protected["0"], replacements["0"]) == raw["0"]


@pytest.mark.parametrize(
    "source,translated",
    [
        ("100 Myr", "1亿年"),
        ("0.1 Gyr", "1 亿年"),
        ("100 million years", "1亿年"),
        ("100000000 yr", "1亿年"),
        ("25 kyr", "2.5万年"),
        ("1 Myr", "100万年"),
        ("1960s", "20世纪60年代"),
        ("1960s", "1960年代"),
        ("A 100 Myr interval in the 1960s", "20世纪60年代的1亿年间隔"),
    ],
)
def test_equivalent_duration_and_decade_do_not_warn(source, translated):
    assert pdf.measurements(source) == pdf.measurements(translated)
    assert not pdf._quality_warning(source, translated, "zh", ())
    assert not pdf._quality_warning(translated, source, "en", ())


@pytest.mark.parametrize(
    "source,translated",
    [
        ("100 Myr", "10亿年"),
        ("100 Myr", "100亿颗恒星"),
        ("100 Myr", "1亿秒"),
        ("100 Myr", "100 Gyr"),
        ("-100 Myr", "1亿年"),
        ("1960s", "20世纪70年代"),
        ("1960s", "19世纪60年代"),
        ("1960s", "1960年"),
        ("100 Myr and 0.32 mas", "1亿年和0.23 mas"),
    ],
)
def test_incorrect_duration_decade_or_other_value_still_warns(source, translated):
    assert pdf.measurements(source) != pdf.measurements(translated)
    assert pdf._quality_warning(source, translated, "zh", ())


def test_approximate_count_is_not_exact_count():
    assert pdf.measurements("a few 100 m s−1") == pdf.measurements("几百 m s−1")
    assert pdf.measurements("a few 100 m s−1") != pdf.measurements("100 m s−1")
    assert pdf.measurements("a few 100 m s−1") != pdf.measurements("几千 m s−1")
    assert pdf.measurements("several thousand stars") == pdf.measurements("数千颗恒星")


def test_grouped_counts_with_chinese_context_and_approximate_phrases():
    assert pdf.measurements("a list of 14 000 planets") == pdf.measurements("14 000个行星")
    assert pdf.measurements("a list of 14 000 planets") == pdf.measurements("为 14 000 个行星")
    assert pdf.measurements("a total of 7 224 631 sources") != pdf.measurements(
        "包含 7 个 224 631 源"
    )
    assert pdf.measurements("a total of 7 224 631 sources") == pdf.measurements(
        "包含 7 224 631 个源"
    )
    assert pdf.measurements("several hundred thousand stars") == pdf.measurements("几十万颗恒星")
    assert pdf.measurements("a few 100 m s−1") == pdf.measurements("几 100 m s−1")


def test_grouped_counts_with_prose_punctuation():
    assert pdf.measurements("(104 243 at µ > 100 mas, 12 431 at µ > 200 mas)") == pdf.measurements(
        "（µ > 100 mas 的有 104 243 颗，µ > 200 mas 的有 12 431 颗）"
    )
    assert pdf.measurements("some hundred thousand objects") == pdf.measurements("数十万个天体")


def test_unlabeled_multi_paragraph_fallback_and_no_guessed_alignment(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    worker.persist(1, [pdf.PdfParagraph(source="First text"), pdf.PdfParagraph(source="Second")])
    calls = []

    def invoke(_, messages):
        batch = json.loads(messages[1].content)
        calls.append(batch)
        return SimpleNamespace(content=["只有一段译文", "第一段译文", ""][len(calls) - 1])

    monkeypatch.setattr(pdf, "invoke_model", invoke)
    worker.handle(command("start"))
    result = wait_for(lambda: worker.handle(command("status")))
    assert result.job.failed == [1] and not result.job.remaining
    assert [b.translation for b in result.blocks] == ["第一段译文", ""]
    assert calls == [{"0": "First text", "1": "Second"}, {"0": "First text"}, {"1": "Second"}]


def test_scaled_text_matrix_preserves_paragraphs():
    from astroagent.library_parser import _translation_page

    class PublisherPage:
        def extract_text(self, visitor_text):
            parts = [("A continuous sentence\n", 500), ("without a new paragraph.\n", 489)]
            for text, y in parts:
                visitor_text(text, [1, 0, 0, 1, 0, 0], [10, 0, 0, 10, 25, y], None, 1)
            return "".join(text for text, _ in parts)

    text, lines = _translation_page(PublisherPage())
    assert len(lines) == 2 and all(line[2] == 10 for line in lines)
    assert [b.source for b in pdf.paragraphs(text, lines)] == [
        "A continuous sentence without a new paragraph."
    ]


def test_old_incomplete_layout_reparses_without_losing_finished_translation(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    # Old cache format: no layout marker, just extracted but untranslated fragments.
    pdf.save(worker.page_path(1), [pdf.PdfParagraph(source="broken fragment").model_dump()])
    pdf.save(
        worker.page_path(2),
        [pdf.PdfParagraph(source="old complete", translation="完成").model_dump()],
    )
    monkeypatch.setattr(
        pdf, "read_document_text", lambda *a, **k: {"pages": 2, "text": "Whole paragraph."}
    )
    monkeypatch.setattr(pdf, "translate", lambda *a, **k: {"0": "完整译文。"})
    worker.handle(command("start", last=2))
    result = wait_for(lambda: worker.handle(command("status")))
    assert result.job.failed == []
    assert result.blocks[0].source == "Whole paragraph."
    assert worker.blocks(2)[0].translation == "完成"
    assert worker.layout_marker(1).exists()


def test_unexpected_worker_error_logs_only_safe_category_and_stage(tmp_path, monkeypatch, caplog):
    worker = translator(tmp_path)
    worker.persist(1, [pdf.PdfParagraph(source="private paper detail")])

    def fail(*args, **kwargs):
        raise RuntimeError("private provider secret")

    monkeypatch.setattr(pdf, "translate", fail)
    worker.handle(command("start"))
    paused = wait_for(lambda: worker.handle(command("status")), "paused")
    assert paused.job.remaining == [1]
    assert "stage=translate" in caplog.text and "RuntimeError" in caplog.text
    assert (
        "private paper detail" not in caplog.text and "private provider secret" not in caplog.text
    )


def test_copied_clear_prose_is_not_marked_translated(monkeypatch):
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    source = "The cluster members remain in the same region over time."
    monkeypatch.setattr(pdf, "invoke_model", lambda *a: SimpleNamespace(content=source))
    with pytest.raises(ServiceError, match="翻译未完成"):
        pdf.translate(None, "zh", {"0": source})
    monkeypatch.setattr(pdf, "invoke_model", lambda *a: SimpleNamespace(content="NGC 869"))
    assert pdf.translate(None, "zh", {"0": "NGC 869"}) == {"0": "NGC 869"}


def test_numbered_url_footnote_is_preserved_without_model(monkeypatch):
    source = "4 https://example.org/science/paper/data/catalog/file/name.html"
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: pytest.fail("URL needs no model"))
    assert pdf.translate(None, "zh", {"0": source}) == {"0": source}


def test_math_table_variable_labels_may_be_retained_verbatim(monkeypatch):
    source = "a1 Mc rhi N tc rt rv rthi Tdis trh 0 r rhf hf M Mf ecl β trh 8"
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: None)
    monkeypatch.setattr(pdf, "invoke_model", lambda *a: SimpleNamespace(content=source))
    assert pdf.translate(None, "zh", {"0": source}) == {"0": source}


def test_nonblocking_quality_warning_survives_resume(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    worker.persist(1, [pdf.PdfParagraph(source="A precision of 0.500 mas")])
    worker.persist(2, [pdf.PdfParagraph(source="A second text")])
    interrupted = False

    def translate(settings, target, batch, **kwargs):
        nonlocal interrupted
        if "precision" in batch["0"]:
            return {"0": "精度为 0.5 mas"}
        if not interrupted:
            interrupted = True
            raise ServiceError(504, "model_timeout", "模型超时。", retryable=True)
        return {"0": "第二段"}

    monkeypatch.setattr(pdf, "translate", translate)
    worker.handle(command("start", last=2))
    result = wait_for(lambda: worker.handle(command("status")))
    assert worker.quality_marker(1).exists()
    assert not result.job.failed and "核验" in result.job.message
    assert worker.blocks(2)[0].translation == "第二段"


def test_rate_limit_retry_after_releases_slot_and_keeps_checkpoint(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    worker.persist(
        1,
        [
            pdf.PdfParagraph(source="Already translated", translation="已有译文"),
            pdf.PdfParagraph(source="A cluster"),
        ],
    )
    calls = []
    waiting = threading.Event()

    def translate(settings, target, batch, **kwargs):
        calls.append(batch)
        if len(calls) == 1:
            failure = ServiceError(503, "model_rate_limited", "模型限流", retryable=True)
            failure.retry_after = 1.2
            waiting.set()
            raise failure
        return {"1": "一个星团"}

    monkeypatch.setattr(pdf, "translate", translate)
    monkeypatch.setattr(pdf, "_retry_delay", lambda attempt, failure: failure.retry_after)
    worker.handle(command("start"))
    assert waiting.wait(3)
    for _ in range(100):
        if "自动等待" in worker.handle(command("status")).job.message:
            break
        time.sleep(0.02)
    else:
        pytest.fail("retry wait never started")
    # During retry delay all three slots are available.
    for _ in range(40):
        acquired = [pdf._slots.acquire(blocking=False) for _ in range(3)]
        for success in acquired:
            if success:
                pdf._slots.release()
        if all(acquired):
            break
        time.sleep(0.02)
    else:
        pytest.fail("retry wait did not release the translation slot")
    result = wait_for(lambda: worker.handle(command("status")))
    assert [b.translation for b in result.blocks] == ["已有译文", "一个星团"]
    assert calls == [{"1": "A cluster"}] * 2


def test_user_pause_during_retry_wait_does_not_auto_resume(tmp_path, monkeypatch):
    worker = translator(tmp_path)
    calls = []

    def translate(settings, target, batch, **kwargs):
        calls.append(batch)
        raise ServiceError(503, "model_rate_limited", "模型限流", retryable=True)

    monkeypatch.setattr(pdf, "translate", translate)
    monkeypatch.setattr(pdf, "_retry_delay", lambda *a: 1)
    worker.handle(command("start"))
    for _ in range(150):
        if "自动等待" in worker.handle(command("status")).job.message:
            break
        time.sleep(0.02)
    worker.handle(command("pause"))
    result = wait_for(lambda: worker.handle(command("status")), "paused")
    assert "已暂停" in result.job.message and result.job.remaining == [1]
    time.sleep(1.1)
    assert len(calls) == 1


@pytest.mark.identity
@pytest.mark.postgres
def test_authenticated_translation_ignores_only_agent_cap(identity_client, monkeypatch):  # noqa: F811
    from langchain_core.messages import AIMessage

    from astroagent.model_client import invoke_model
    from astroagent.usage import AccountLimits, account_usage, limits_key, translation_usage_key

    admin = identity_client
    with admin.store.connect() as db:
        db.execute(Path("migrations/0002_library.sql").read_text())
    synthetic_admin(admin)
    with admin.store.connect() as db:
        principal = db.execute("SELECT id,namespace FROM public.auth_users").fetchone()
        db.execute(
            "INSERT INTO public.auth_meta(key,value) VALUES (%s,%s)",
            (limits_key(principal["id"]), AccountLimits(model_requests=1).model_dump_json()),
        )
    model = SimpleNamespace(
        invoke=lambda *a: AIMessage(
            content="合成星团研究",
            usage_metadata={"input_tokens": 11, "output_tokens": 5, "total_tokens": 16},
        )
    )
    with account_usage(admin.store, principal):
        invoke_model(model, [])
        with pytest.raises(ServiceError) as limited:
            invoke_model(model, [])
        assert limited.value.error.code == "model_requests_quota"
    monkeypatch.setattr(pdf, "chat_model", lambda *a, **k: model)
    raw = synthetic_pdf()
    info = upload(admin, "library/inspect", raw)
    info["book"]["title"] = "Synthetic paper"
    info["book"]["authors"] = "QA"
    info["book"]["kind"] = "article"
    info["book"]["subjects"] = ["astronomy"]
    private = upload(admin, "literature/files", raw, info["book"])
    path = "library/translations/private/" + private["file_id"]
    assert post(admin, path, command("start").model_dump()).status_code == 200
    result = wait_for(
        lambda: pdf.PdfTranslationResponse.model_validate(
            post(admin, path, command("status").model_dump()).json()
        )
    )
    assert result.blocks[0].translation == "合成星团研究"
    with account_usage(admin.store, principal), pytest.raises(ServiceError) as still_limited:
        invoke_model(model, [])
    assert still_limited.value.error.code == "model_requests_quota"
    with admin.store.connect() as db:
        entry = next(
            iter(
                json.loads(
                    db.execute(
                        "SELECT value FROM public.auth_meta WHERE key=%s",
                        (translation_usage_key(principal["id"]),),
                    ).fetchone()["value"]
                ).values()
            )
        )
    assert entry["calls"] == entry["succeeded"] == 1
    assert entry["total_tokens"] == 16
    summary = admin.get("/api/v1/profile/summary")
    assert summary.is_success, summary.text
    assert sum(m["translation_calls"] for m in summary.json()["models"]) == 1
