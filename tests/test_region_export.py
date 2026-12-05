"""跨库天区导出：每表独立选列、整体拒绝、zip 布局、请求模型限制。"""

from __future__ import annotations

import io
import json
import zipfile
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from astroagent import catalog_service
from astroagent.catalog_schemas import CatalogRegionExport
from astroagent.errors import ServiceError

CONE = {"ra_deg": 10.0, "dec_deg": 20.0, "radius_deg": 0.5}


def make_request(*items, fmt="csv"):
    return CatalogRegionExport.model_validate(
        {
            "catalogs": [
                {"catalog_id": cid, "version": version, "columns": columns}
                for cid, version, columns in items
            ],
            "cone": CONE,
            "format": fmt,
        }
    )


class FakeStore:
    def __init__(self, keys):
        self.keys = keys
        self.actions = []

    def access(self, user, action, catalog_id, version):
        self.actions.append((action, catalog_id, version))
        return nullcontext("db")

    def detail(self, db, user, catalog_id, version):
        return SimpleNamespace(entry=SimpleNamespace(key=self.keys[catalog_id]))


@pytest.fixture
def env(monkeypatch):
    calls = []
    denied = set()

    def require_permission(details, permission):
        assert permission == "allow_download"
        if details[0].entry.key in denied:
            raise catalog_service._invalid("无下载权限", "catalog_download_forbidden")

    def read_selection(db, detail, query, *, all_rows=False, row_cap=None):
        calls.append((detail.entry.key, query, all_rows))
        return SimpleNamespace(key=detail.entry.key)

    def export_bundle(table, fmt, metadata):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as inner:
            inner.writestr(f"result.{fmt}", table.key)
            inner.writestr("provenance.json", json.dumps(metadata))
        return buffer.getvalue()

    monkeypatch.setattr(catalog_service, "require_permission", require_permission)
    monkeypatch.setattr(catalog_service, "read_selection", read_selection)
    monkeypatch.setattr(
        catalog_service,
        "result_table",
        lambda detail, result: SimpleNamespace(key=detail.entry.key),
    )
    monkeypatch.setattr(
        catalog_service, "provenance", lambda detail, result: {"key": detail.entry.key}
    )
    monkeypatch.setattr(catalog_service, "export_bundle", export_bundle)
    return SimpleNamespace(calls=calls, denied=denied)


def three_catalogs():
    a, b, c = uuid4(), uuid4(), uuid4()
    return a, b, c, FakeStore({a: "gaia", b: "hip", c: "wise"})


def test_each_catalog_gets_its_own_columns(env):
    a, b, c, store = three_catalogs()
    request = make_request((a, 1, ["ra", "dec"]), (b, 2, None), (c, 3, ["w1"]))
    catalog_service.export_region(store, object(), request)
    assert [(key, query.columns) for key, query, _ in env.calls] == [
        ("gaia", ["ra", "dec"]),
        ("hip", None),
        ("wise", ["w1"]),
    ]
    assert all(all_rows for _, _, all_rows in env.calls)
    assert all(query.cone.radius_deg == 0.5 for _, query, _ in env.calls)
    assert {action for action, _, _ in store.actions} == {"export"}


def test_zip_has_one_folder_per_catalog(env):
    a, b, _, store = three_catalogs()
    data = catalog_service.export_region(store, object(), make_request((a, 1, None), (b, 2, None)))
    names = sorted(zipfile.ZipFile(io.BytesIO(data)).namelist())
    assert names == [
        "gaia-v1/provenance.json",
        "gaia-v1/result.csv",
        "hip-v2/provenance.json",
        "hip-v2/result.csv",
    ]


def test_any_denied_catalog_rejects_whole_request_before_reading(env):
    a, b, _, store = three_catalogs()
    env.denied.add("hip")
    with pytest.raises(ServiceError):
        catalog_service.export_region(store, object(), make_request((a, 1, None), (b, 2, None)))
    assert env.calls == []


def test_duplicate_catalog_version_is_rejected(env):
    a, _, _, store = three_catalogs()
    with pytest.raises(ServiceError):
        catalog_service.export_region(store, object(), make_request((a, 1, None), (a, 1, ["ra"])))
    assert env.calls == []


@pytest.mark.parametrize("columns", [[], ["a"] * 65])
def test_schema_rejects_bad_column_lists(columns):
    with pytest.raises(ValidationError):
        make_request((uuid4(), 1, columns))


def test_schema_limits_catalog_count():
    with pytest.raises(ValidationError):
        make_request()
    assert len(make_request(*[(uuid4(), 1, None) for _ in range(10)]).catalogs) == 10
    with pytest.raises(ValidationError):
        make_request(*[(uuid4(), 1, None) for _ in range(11)])


def test_schema_defaults_to_all_columns_and_ecsv():
    request = CatalogRegionExport.model_validate(
        {"catalogs": [{"catalog_id": uuid4(), "version": 1}], "cone": CONE}
    )
    assert request.catalogs[0].columns is None
    assert request.format == "ecsv"


def test_schema_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        CatalogRegionExport.model_validate(
            {"catalogs": [{"catalog_id": uuid4(), "version": 1}], "cone": CONE, "extra": 1}
        )


def test_unknown_column_name_is_rejected():
    with pytest.raises(ServiceError):
        catalog_service._column({"ra": (0, SimpleNamespace(name="ra"))}, "nope")
