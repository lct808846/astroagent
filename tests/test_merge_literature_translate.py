from types import SimpleNamespace

import pytest

from astroagent import model_client, paper_ai
from astroagent.errors import ServiceError
from astroagent.literature_schemas import LiteratureTranslateRequest
from astroagent.literature_service import LiteratureService


def translator(monkeypatch, text):
    service = LiteratureService.__new__(LiteratureService)
    service.store = SimpleNamespace(
        get_item=lambda _: SimpleNamespace(title="Title: orbit", abstract="First. Second.")
    )
    monkeypatch.setattr(paper_ai, "resolve_model_settings_and_label", lambda _: (None, "", ""))
    monkeypatch.setattr(model_client, "chat_model", lambda *args, **kwargs: object())
    monkeypatch.setattr(
        model_client, "invoke_model", lambda *args, **kwargs: SimpleNamespace(content=text)
    )
    return service


def test_title_and_multiline_abstract(monkeypatch):
    service = translator(monkeypatch, "Title: 轨道：示例\nAbstract: 第一段。\n\n第二段。")
    result = service.translate_item(
        LiteratureTranslateRequest(
            item_id="de5c3b6e-4105-4a08-9c42-a6f55c1e0055", fields="title_abstract"
        )
    )
    assert result.translated_title == "轨道：示例"
    assert result.translated_abstract == "第一段。\n\n第二段。"
    assert result.title == "Title: orbit"


def test_missing_field_is_not_reported_as_success(monkeypatch):
    service = translator(monkeypatch, "Abstract: 摘要。")
    with pytest.raises(ServiceError) as error:
        service.translate_item(
            LiteratureTranslateRequest(
                item_id="de5c3b6e-4105-4a08-9c42-a6f55c1e0055", fields="title_abstract"
            )
        )
    assert error.value.status_code == 502


def test_abstract_only(monkeypatch):
    service = translator(monkeypatch, "摘要译文。")
    result = service.translate_item(
        LiteratureTranslateRequest(item_id="de5c3b6e-4105-4a08-9c42-a6f55c1e0055")
    )
    assert result.translated_abstract == "摘要译文。"
    assert result.translated_title == ""
