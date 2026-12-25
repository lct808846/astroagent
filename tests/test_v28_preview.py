"""Bounded selections must not change full dataset operations."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from astroagent.catalog_schemas import CatalogQuery
from astroagent.catalog_service import read_selection
from astroagent.errors import ServiceError
from astroagent.table_schemas import TableColumnMeta


class SelectionCursor:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def execute(self, statement, arguments):
        sql = statement.as_string()
        self.calls.append((sql, list(arguments)))
        assert "count(" not in sql.lower()
        assert "ORDER BY" in sql and "NULLS LAST, ordinal LIMIT" in sql
        assert "OFFSET" not in sql
        return self

    def fetchall(self):
        return [{"cells": [str(i)]} for i in range(min(self.rows, self.calls[-1][1][-1]))]


def detail():
    return SimpleNamespace(
        entry=SimpleNamespace(id=uuid4(), asset_type="catalog"),
        data=SimpleNamespace(
            version=2, columns=[TableColumnMeta(name="g", kind="number", unit="mag")]
        ),
    )


@pytest.mark.parametrize("rows", [0, 1, 49, 50, 51, 730])
def test_probe_never_counts_or_overstates_total(rows):
    db = SelectionCursor(rows)
    query = CatalogQuery(order_by="g", page_size=100, row_limit=200)
    result = read_selection(db, detail(), query, preview=True)
    assert len(db.calls) == 1 and db.calls[0][1][-1] == 51
    assert result.returned_rows == len(result.rows) == min(rows, 50)
    assert result.has_more == (rows > 50)
    assert result.total_rows == (rows if rows <= 50 else None)
    assert result.columns[0].unit == "mag"
    assert result.query.row_limit == query.row_limit == 200
    assert query.page_size == 100


def test_small_limit_and_offset():
    db = SelectionCursor(730)
    query = CatalogQuery(order_by="g", row_limit=12)
    result = read_selection(db, detail(), query, preview=True)
    assert result.limit_reached and not result.has_more
    assert result.total_rows is None and result.returned_rows == 12
    assert db.calls[0][1][-1] == 12
    with pytest.raises(ServiceError):
        read_selection(db, detail(), CatalogQuery(offset=50), preview=True)
    assert len(db.calls) == 1
