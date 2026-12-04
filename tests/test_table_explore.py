"""Deterministic tests for project 3D/2D plotting, unified filtering, statistics, and export."""

from __future__ import annotations

import csv
import io
import json
import math
from zipfile import ZipFile

from astroagent.table_explore import build_explore_export, evaluate_table_explore
from astroagent.table_io import ParsedTable
from astroagent.table_schemas import (
    AnalysisDataset,
    ExploreCategoryFilter,
    ExploreFilterSpec,
    ExploreMissingRule,
    ExploreNumericRangeFilter,
    TableColumnMeta,
    TableExploreExportRequest,
    TableExploreRequest,
    TableLineage,
)


def _sample_3d_dataset() -> tuple[AnalysisDataset, ParsedTable]:
    cols = [
        TableColumnMeta(name="id", kind="identifier", dtype="string"),
        TableColumnMeta(name="group", kind="text", dtype="string"),
        TableColumnMeta(name="t", kind="number", dtype="float64", unit="Myr"),
        TableColumnMeta(name="x", kind="number", dtype="float64", unit="pc"),
        TableColumnMeta(name="y", kind="number", dtype="float64", unit="pc"),
        TableColumnMeta(name="z", kind="number", dtype="float64", unit="pc", missing=1),
        TableColumnMeta(name="mass", kind="number", dtype="float64", unit="Msun"),
    ]
    rows = [
        ["1", "Core", "0.0", "1.0", "2.0", "10.0", "1.5"],
        ["2", "Core", "1.0", "2.0", "4.0", "20.0", "2.5"],
        ["3", "Core", "2.0", "3.0", "6.0", "30.0", "3.5"],
        ["4", "Halo", "0.5", "4.0", "8.0", "40.0", "4.5"],
        ["5", "Halo", "1.5", "5.0", "10.0", "50.0", "5.5"],
        ["6", "Halo", "2.5", "6.0", "12.0", None, "6.5"],
    ]
    parsed = ParsedTable(
        columns=cols,
        rows=rows,
        format="ecsv",
        coordinate_frame="ICRS",
        ref_epoch="J2016.0",
        warnings=["未自动校正消光或零点。"],
    )
    ds = AnalysisDataset(
        id="11111111-1111-1111-1111-111111111111",
        project_id="22222222-2222-2222-2222-222222222222",
        name="Cluster 3D Kinematics",
        source="upload",
        format="ecsv",
        source_sha256="a" * 64,
        data_sha256="b" * 64,
        row_count=len(rows),
        column_count=len(cols),
        columns=cols,
        coordinate_frame="ICRS",
        ref_epoch="J2016.0",
        lineage=TableLineage(source="upload"),
        warnings=["未自动校正消光或零点。"],
        created_at="2026-12-01T00:00:00Z",
        updated_at="2026-12-01T00:00:00Z",
    )
    return ds, parsed


def test_explore_known_stats_unified_filtering_and_exports():
    ds, parsed = _sample_3d_dataset()

    # 1. Baseline (unfiltered): 6 rows, z has 5 valid and 1 missing -> [10, 20, 30, 40, 50]
    base_res, _ = evaluate_table_explore(
        ds,
        parsed,
        TableExploreRequest(mode="3d_trajectory", x_col="x", y_col="y", z_col="z", order_col="t"),
    )
    assert base_res.has_valid_3d is True
    assert base_res.dataset_total_rows == 6
    assert base_res.filtered_rows == 6
    assert base_res.plot.mode == "3d_trajectory"
    assert base_res.plot.plotted_rows == 5
    assert base_res.plot.axis_missing_rows == 1
    assert base_res.plot.x_unit == "pc" and base_res.plot.z_unit == "pc"

    z_stat = next(s for s in base_res.statistics if s.name == "z")
    assert z_stat.valid == 5 and z_stat.missing == 1
    assert z_stat.unit == "pc"
    assert z_stat.min == 10.0 and z_stat.max == 50.0 and z_stat.range_span == 40.0
    assert z_stat.median == 30.0
    assert z_stat.iqr == 20.0
    assert z_stat.mad == 10.0
    assert math.isclose(z_stat.std, math.sqrt(250.0), rel_tol=1e-9)

    # 2. Unified filter: x in [2, 6], group == "Halo" OR missing z excluded -> rows 4, 5 only!
    req = TableExploreRequest(
        mode="3d_scatter",
        x_col="x",
        y_col="y",
        z_col="z",
        filters=ExploreFilterSpec(
            numeric_ranges=[ExploreNumericRangeFilter(column="x", min_value=2.0, max_value=6.0)],
            category_filters=[ExploreCategoryFilter(column="group", values=["Halo"])],
            missing_rules=[ExploreMissingRule(column="z", mode="not_null")],
            group_column="group",
        ),
    )
    filtered_res, filtered_table = evaluate_table_explore(ds, parsed, req)
    assert filtered_res.dataset_total_rows == 6
    assert filtered_res.filtered_rows == 2
    assert filtered_res.excluded_rows == 4
    assert len(filtered_table.rows) == 2
    assert filtered_res.plot.plotted_rows == 2
    assert filtered_res.plot.x == [4.0, 5.0]
    assert filtered_res.plot.y == [8.0, 10.0]
    assert filtered_res.plot.z == [40.0, 50.0]

    fz = next(s for s in filtered_res.statistics if s.name == "z")
    assert fz.valid == 2 and fz.missing == 0
    assert fz.min == 40.0 and fz.max == 50.0 and fz.median == 45.0

    # 3. Export bundle uses exact same 2-row filtered sample and attaches provenance/filters/basis
    export_req = TableExploreExportRequest(**req.model_dump(), format="bundle", title="Halo 3D")
    zip_bytes, media, _ = build_explore_export(ds, parsed, export_req)
    assert media == "application/zip"
    with ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = set(zf.namelist())
        assert {
            "figure.png",
            "filtered_data.csv",
            "statistics.json",
            "metadata.json",
            "README.md",
        } <= names
        assert zf.read("figure.png").startswith(b"\x89PNG\r\n\x1a\n")
        csv_rows = list(csv.DictReader(io.StringIO(zf.read("filtered_data.csv").decode("utf-8"))))
        assert [r["id"] for r in csv_rows] == ["4", "5"]
        stats_json = json.loads(zf.read("statistics.json").decode("utf-8"))
        assert stats_json["filtered_rows"] == 2
        meta_json = json.loads(zf.read("metadata.json").decode("utf-8"))
        assert meta_json["provenance"]["dataset_name"] == "Cluster 3D Kinematics"
        assert any("x ∈ [2, 6]" in item for item in meta_json["provenance"]["filter_summary"])
        assert "样本口径" in meta_json["provenance"]["statistical_basis"]


def test_explore_2d_dataset_falls_back_to_2d():
    cols = [
        TableColumnMeta(name="bp_rp", kind="number", dtype="float64", unit="mag"),
        TableColumnMeta(name="phot_g_mean_mag", kind="number", dtype="float64", unit="mag"),
    ]
    rows = [["0.8", "14.2"], ["1.2", "15.6"], ["1.5", "16.1"]]
    parsed = ParsedTable(columns=cols, rows=rows, format="csv")
    ds = AnalysisDataset(
        id="11111111-1111-1111-1111-111111111111",
        project_id="22222222-2222-2222-2222-222222222222",
        name="2D CMD",
        source="upload",
        format="csv",
        source_sha256="c" * 64,
        data_sha256="d" * 64,
        row_count=3,
        column_count=2,
        columns=cols,
        lineage=TableLineage(source="upload"),
        created_at="2026-12-01T00:00:00Z",
        updated_at="2026-12-01T00:00:00Z",
    )
    res, _ = evaluate_table_explore(ds, parsed, TableExploreRequest(mode="3d_scatter"))
    assert res.has_valid_3d is False
    assert res.plot.mode == "2d_scatter"
    assert res.plot.invert_y is True
    assert res.fallback_reason is not None
