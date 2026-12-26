"""Plotting must honor the selected sample rather than expand the query."""

from types import SimpleNamespace

from astroagent.catalog_plot3d import _fetch
from astroagent.catalog_schemas import CatalogQuery


def test_fetch_preserves_sample_row_limit(monkeypatch):
    calls = []
    column = SimpleNamespace(name="ra")
    detail = SimpleNamespace(data=SimpleNamespace(columns=[column]))

    def selection(db, detail, query):
        calls.append(query)
        count = min(query.page_size, 1000 - query.offset)
        return SimpleNamespace(
            rows=[[str(i)] for i in range(count)], total_rows=1000, columns=[column]
        )

    monkeypatch.setattr("astroagent.catalog_plot3d.read_selection", selection)
    _, rows, total = _fetch(None, detail, CatalogQuery(row_limit=500), ["ra"], 50000)
    assert len(rows) == 500 and total == 1000
    assert all(query.row_limit == 500 for query in calls)
    assert [query.offset for query in calls] == [0, 100, 200, 300, 400]
