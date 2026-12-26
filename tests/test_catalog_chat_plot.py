"""Do not expose catalog sample arrays or turn a read-only plot into a preparation card."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from astroagent.catalog_chat_plot import execute_catalog_chat_plot, requests_catalog_plot
from astroagent.catalog_schemas import CatalogWorkbenchTool
from astroagent.errors import ServiceError


@pytest.mark.parametrize("kind", ["sky", "cmd", "scatter", "hist", "density"])
def test_real_png_and_summary_only_receipt(monkeypatch, kind):
    from astroagent.catalog_schemas import CatalogPlotResult

    recorded = []
    store = Mock()
    store.access.return_value = nullcontext(object())
    store.detail.return_value = SimpleNamespace(
        entry=SimpleNamespace(
            name="Synthetic cluster",
            key="cluster",
            asset_type="catalog",
            policy=SimpleNamespace(
                allow_model_summary=True, allow_model_rows=False, allow_download=True
            ),
        ),
        data=SimpleNamespace(
            coordinates=SimpleNamespace(longitude="ra", latitude="dec"),
            columns=[
                SimpleNamespace(name="ra", unit="deg"),
                SimpleNamespace(name="dec", unit="deg"),
            ],
        ),
    )

    def compute(_db, _detail, options):
        assert options.selection.row_limit == 500
        assert options.kind == kind
        return CatalogPlotResult(samples=2, total_rows=1000, x=[10.2, 10.3], y=[2.3, 2.5])

    monkeypatch.setattr("astroagent.catalog_chat_plot.catalog_plot", compute)

    def publish(name, raw, ref, allow_download):
        assert allow_download is True
        recorded.append((name, raw, ref))
        return "/api/v1/runs/synthetic/artifacts/figure/content"

    args = CatalogWorkbenchTool.model_validate(
        {
            "action": "query",
            "reference": {"catalog_id": uuid4(), "version": 1},
            "statistics": {"kind": kind, "x": "ra", "y": "dec", "selection": {"row_limit": 500}},
        }
    )
    receipt, reference = execute_catalog_chat_plot(
        SimpleNamespace(store=store, user={}), args, publish
    )
    assert reference == args.reference
    assert receipt["status"] == "completed" and receipt["samples"] == 2
    assert receipt["total_matching_rows"] == 1000
    assert not {"x", "y", "rows", "sample_rows"} & receipt.keys()
    assert len(recorded) == 1 and recorded[0][1].startswith(b"\x89PNG\r\n\x1a\n")
    assert receipt["download_url"].endswith("?download=1")


def test_model_summary_denied_does_not_execute_or_publish(monkeypatch):
    store = Mock()
    store.access.return_value = nullcontext(object())
    store.detail.return_value = SimpleNamespace(
        entry=SimpleNamespace(
            asset_type="catalog", policy=SimpleNamespace(allow_model_summary=False)
        )
    )
    compute, publish = Mock(), Mock()
    monkeypatch.setattr("astroagent.catalog_chat_plot.catalog_plot", compute)
    args = CatalogWorkbenchTool.model_validate(
        {
            "action": "query",
            "reference": {"catalog_id": uuid4(), "version": 1},
            "statistics": {"kind": "scatter", "x": "ra", "y": "dec"},
        }
    )
    with pytest.raises(ServiceError) as exc:
        execute_catalog_chat_plot(SimpleNamespace(store=store, user={}), args, publish)
    assert exc.value.status_code == 403
    compute.assert_not_called()
    publish.assert_not_called()


def test_requests_plot_without_treating_privacy_constraints_as_negation():
    assert requests_catalog_plot("请画 ra、dec 散点图，不要把原始行传给模型。")
    assert requests_catalog_plot("直接绘制散点图")
    assert requests_catalog_plot("把 ra/dec 的分布可视化一下")
    assert requests_catalog_plot("绘个图")
    assert requests_catalog_plot("看一下 ra 和 dec 的关系")
    assert not requests_catalog_plot("怎么绘图？")
    assert not requests_catalog_plot("先别绘图")
    assert not requests_catalog_plot("只提供代码")
