"""Offline regression cases for project saves, metadata imports and citation writes."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from astroagent.chat_paper_execution import _REFERENCE, _reference_edit
from astroagent.errors import ServiceError
from astroagent.library import Classification, classify, classify_item
from astroagent.library_parser import _document
from astroagent.postgres import Record
from astroagent.table_store import TableStore


def test_saved_version_uses_record_values(monkeypatch):
    monkeypatch.setattr("astroagent.table_store.ready", lambda db: True)
    db = Mock()
    db.execute.return_value.fetchall.return_value = [
        Record(name="M67 v1", record='{"version_label": "v1"}'),
        Record(name="M67 v2", record='{"version_label": "v2"}'),
    ]
    assert TableStore(Mock()).next_version_label(db, "project", "M67") == "v3"


def test_library_classifies_without_rewriting_legacy_metadata():
    assert Classification(subjects=["humanities", "math"], kind="book").subjects == ["other"]
    assert classify("unrelated", "txt")[0] == ["other"]
    item = SimpleNamespace(
        title="Gaia DR4 star clusters",
        publication="Journal",
        abstract=None,
        arxiv_id=None,
        provider="ADS",
    )
    assert classify_item(item).subjects == ["astronomy.stellar"]


def test_html_is_only_exposed_as_text():
    page = _document(b"<h1>Heading</h1><script>hidden()</script><p>Body</p>", "html")
    assert page["chapters"][0]["text"] == "Heading\nBody"


def test_reference_requires_explicit_personal_scope():
    message = (
        "我想将我个人文献库中的《研究甲》文献加入至我的论文《稿件乙》的参考文献，"
        "请你撰写latex代码并加入"
    )
    match = _REFERENCE.fullmatch(message)
    assert match and match["item"] == "《研究甲》" and match["title"] == "《稿件乙》"
    assert not _REFERENCE.fullmatch("不要" + message)
    assert not _REFERENCE.fullmatch("附件说" + message)
    assert not _REFERENCE.fullmatch(message + "可以吗？")


def test_reference_visibility_and_idempotence():
    text = "\\begin{document}\n正文\n\\bibliography{references}\n\\end{document}"
    anchor, draft = _reference_edit(text, "key", None, "references.bib")
    assert draft == "\\nocite{key}\n\\bibliography{references}"
    applied = text.replace(anchor, draft)
    assert _reference_edit(applied, "key", None, "references.bib") == (anchor, anchor)
    with pytest.raises(ServiceError):
        _reference_edit(text, "key", "二", "references.bib")


def test_legacy_catalog_query_receipt_does_not_suggest_hidden_form():
    from contextlib import nullcontext
    from uuid import uuid4

    from astroagent.catalog_agent import CatalogAgent
    from astroagent.catalog_schemas import CatalogLocator, CatalogWorkbenchTool

    store = Mock()
    store.access.return_value = nullcontext(object())
    store.detail.return_value = SimpleNamespace(
        entry=SimpleNamespace(policy=SimpleNamespace(allow_model_summary=False))
    )
    ref = CatalogLocator(catalog_id=uuid4(), version=1)
    result, actual = CatalogAgent(store, {}).run(
        "prepare_shared_catalog_action", CatalogWorkbenchTool(action="query", reference=ref), []
    )
    assert actual == ref
    assert result["summary"] is None
    assert result["detail_url"] == f"/catalogs/{ref.catalog_id}?version=1"
    assert "未获得可供模型展示" in result["message"]
    assert "操作卡片已" not in result["message"]
