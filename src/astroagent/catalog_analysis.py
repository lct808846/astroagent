"""Direct statistics, plotting and position-list matching in the catalog workspace."""

import csv
import io
import math
import re

import numpy as np
from scipy.spatial import cKDTree

from astroagent.catalog_schemas import (
    MAX_CATALOG_ROWS,
    CatalogColumnFilter,
    CatalogPlotResult,
    CatalogRows,
    PositionPreview,
)
from astroagent.catalog_service import read_selection
from astroagent.errors import ServiceError
from astroagent.table_schemas import TableColumnMeta


def _invalid(message):
    return ServiceError(422, "catalog_analysis_invalid", message)


def _finite(value):
    if value is not None:
        try:
            number = float(value)
            if math.isfinite(number):
                return number
        except ValueError:
            pass
    return np.nan


def catalog_plot(db, detail, options):
    available = [col.name for col in detail.data.columns if col.kind in {"number", "integer"}]
    if options.kind == "stats":
        names = list(
            dict.fromkeys(
                [options.x, options.y]
                if options.x and options.y
                else [options.x]
                if options.x
                else available[:30]
            )
        )
    elif options.kind == "sky":
        if not detail.data.coordinates:
            raise _invalid("该星表未登记坐标。")
        names = [detail.data.coordinates.longitude, detail.data.coordinates.latitude]
    else:
        names = [options.x] if options.kind == "hist" else [options.x, options.y]
    if not names or any(name not in available for name in names):
        raise _invalid("请选择可用的数值字段。")
    data = read_selection(
        db,
        detail,
        options.selection.model_copy(update={"columns": list(dict.fromkeys(names))}),
        all_rows=True,
    )
    cells = np.asarray([[_finite(cell) for cell in row] for row in data.rows], dtype=float)
    output = CatalogPlotResult(samples=len(data.rows), total_rows=data.total_rows)
    if cells.size == 0:
        return output
    if options.kind == "stats":
        for index, name in enumerate(names):
            vals = cells[:, index]
            vals = vals[np.isfinite(vals)]
            q = np.quantile(vals, [0, 0.25, 0.5, 0.75, 1]) if len(vals) else [None] * 5
            output.stats[name] = dict(zip(("min", "q1", "median", "q3", "max"), q, strict=True))
            output.stats[name].update(
                count=len(vals),
                missing=len(cells) - len(vals),
                mean=float(vals.mean()) if len(vals) else None,
                std=float(vals.std(ddof=1)) if len(vals) > 1 else None,
            )
        return output
    cells = cells[np.isfinite(cells).all(axis=1)]
    if len(cells) > 5000:
        cells = cells[np.linspace(0, len(cells) - 1, 5000, dtype=int)]
    output.samples = len(cells)
    output.x = cells[:, 0].tolist()
    if len(names) > 1:
        output.y = cells[:, -1].tolist()
    return output


def unit_vectors(ra, dec):
    ra, dec = np.radians(ra), np.radians(dec)
    return np.column_stack((np.cos(ra) * np.cos(dec), np.sin(ra) * np.cos(dec), np.sin(dec)))


def chord_length(radius_arcsec):
    return 2 * np.sin(np.deg2rad(radius_arcsec / 3600) / 2)


def arcsec(distance):
    return np.rad2deg(2 * np.arcsin(np.minimum(1, distance / 2))) * 3600


def parse_positions(source):
    positions = []
    for line in source.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        tokens = (
            next(csv.reader(io.StringIO(line))) if "," in line else re.split(r"\s+", line.strip())
        )
        tokens = [token.strip() for token in tokens]
        first, second = tokens[-2:] if len(tokens) >= 2 else ("", "")
        if (
            not positions
            and first.lower() in {"ra", "ra_deg"}
            and second.lower() in {"dec", "dec_deg"}
        ):
            continue
        ra, dec = _finite(first), _finite(second)
        if not 0 <= ra < 360 or not -90 <= dec <= 90:
            raise _invalid("坐标需为十进制度，请使用 RA、Dec 或编号、RA、Dec 格式。")
        positions.append((tokens[0] if len(tokens) == 3 else str(len(positions) + 1), ra, dec))
        if len(positions) > 2000:
            raise _invalid("一次最多匹配 2,000 个坐标。")
    if not positions:
        raise _invalid("请输入至少一个有效坐标。")
    return positions


def match_positions(db, detail, options, *, export=False, preview=False):
    positions = parse_positions(options.positions)
    if not detail.data.coordinates:
        raise _invalid("该星表未登记坐标。")
    points = db.execute(
        "SELECT cells,icrs_ra,icrs_dec FROM astronomy_catalog.rows WHERE dataset_id=%s "
        "AND version=%s AND icrs_ra IS NOT NULL ORDER BY ordinal",
        (detail.entry.id, detail.data.version),
    ).fetchall()
    left = unit_vectors([line[1] for line in positions], [line[2] for line in positions])
    right = unit_vectors(
        [point["icrs_ra"] for point in points], [point["icrs_dec"] for point in points]
    )
    tree = cKDTree(right)
    radius = chord_length(options.radius_arcsec)
    counts = tree.query_ball_point(left, radius, return_length=True)
    if options.mode == "all":
        if int(sum(counts)) > MAX_CATALOG_ROWS:
            raise _invalid("匹配结果过多，请缩小半径。")
        candidate_lists = tree.query_ball_point(left, radius)
    else:
        _, nearest = tree.query(left, distance_upper_bound=radius)
        candidate_lists = [[int(best)] if best < len(right) else [] for best in nearest]
    columns = [
        TableColumnMeta(name=name, kind=kind, unit=unit)
        for name, kind, unit in (
            ("input_id", "identifier", None),
            ("input_ra", "number", "deg"),
            ("input_dec", "number", "deg"),
            ("separation_arcsec", "number", "arcsec"),
        )
    ]
    columns += [
        column.model_copy(update={"name": ("catalog_" + column.name)[:128]})
        for column in detail.data.columns
    ]

    filter_indexes: list[tuple[int, CatalogColumnFilter]] = []
    column_names = {col.name: i for i, col in enumerate(detail.data.columns)}
    for spec in options.column_filters:
        idx = column_names.get(spec.column)
        if idx is None:
            raise _invalid(f"筛选列不存在：{spec.column}")
        filter_indexes.append((idx, spec))

    def _passes_filters(cells: list) -> bool:
        for idx, spec in filter_indexes:
            raw = cells[idx] if idx < len(cells) else None
            if raw is None:
                return False
            if spec.min_value is not None or spec.max_value is not None:
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    return False
                if spec.min_value is not None and value < spec.min_value:
                    return False
                if spec.max_value is not None and value > spec.max_value:
                    return False
            if spec.text_contains and spec.text_contains.lower() not in str(raw).lower():
                return False
        return True

    rows = []
    for index, candidates in enumerate(candidate_lists):
        identifier, ra, dec = positions[index]
        prefix = [identifier, str(ra), str(dec)]
        distances = [(float(np.linalg.norm(left[index] - right[i])), i) for i in candidates]
        kept = [(d, i) for d, i in sorted(distances) if _passes_filters(points[i]["cells"])]
        if not kept and options.keep_unmatched:
            rows.append([*prefix, None, *([None] * len(detail.data.columns))])
        for distance, i in kept:
            rows.append([*prefix, str(float(arcsec(distance))), *points[i]["cells"]])
    selected = rows if export else rows[options.offset : options.offset + 50]
    if preview:
        return PositionPreview(
            columns=columns,
            rows=selected,
            has_more=len(rows) > 50,
            preview_limit=50,
            returned_rows=len(selected),
            total_rows=len(rows),
        )
    return CatalogRows(
        columns=columns, rows=selected, has_more=not export and len(rows) > options.offset + 50
    )
