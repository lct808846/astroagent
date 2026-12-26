"""确定性项目数据表三维/二维科研探索、统一筛选、统计与可复现导出引擎。"""

from __future__ import annotations

import io
import math
import re
from collections import Counter
from zipfile import ZIP_DEFLATED, ZipFile

import matplotlib as mpl
import numpy as np
from matplotlib import font_manager
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from astroagent.conversations import encode, utc_now
from astroagent.errors import ServiceError
from astroagent.table_io import ParsedTable, sha256_hex, table_to_csv_bytes
from astroagent.table_ops import _col_index_map, _to_float_array, scientific_software_versions
from astroagent.table_schemas import (
    AnalysisDataset,
    ExploreCategoryFacet,
    ExploreChartMode,
    ExploreColumnStat,
    ExploreFilterSpec,
    ExploreGroupItem,
    ExploreGroupStat,
    ExploreNumericFacet,
    ExplorePlotPayload,
    ExploreProvenance,
    TableColumnMeta,
    TableExploreExportRequest,
    TableExploreRequest,
    TableExploreResponse,
)

MISSING_GROUP_LABEL = "（缺失）"
MAX_RENDER_POINTS = 5000
MAX_FACET_CATEGORIES = 40
MAX_GROUP_STATS = 12
_MAG_RE = re.compile(r"(?:^|_)mag$|g_mean_mag|jmag|hmag|kmag|w[1-4]mag", re.IGNORECASE)

_OKABE_ITO_HEX = (
    "#0072B2",
    "#D55E00",
    "#009E73",
    "#CC79A7",
    "#E69F00",
    "#56B4E9",
    "#8C564B",
    "#334155",
)

_3D_TRIPLETS = (
    ("x", "y", "z"),
    ("px", "py", "pz"),
    ("vx", "vy", "vz"),
    ("ra", "dec", "parallax"),
    ("ra", "dec", "distance"),
    ("ra", "dec", "radial_velocity"),
    ("ra", "dec", "phot_g_mean_mag"),
    ("l", "b", "parallax"),
    ("l", "b", "distance"),
)

_ORDER_NAMES = ("t", "time", "epoch", "step", "mjd", "jd", "bjd", "hjd", "phase", "seq", "index")


def _is_numeric_col(col: TableColumnMeta) -> bool:
    return col.kind in ("number", "integer")


def _is_magnitude_col(col: TableColumnMeta | None) -> bool:
    if col is None:
        return False
    return (col.unit or "").strip().lower() == "mag" or bool(_MAG_RE.search(col.name))


def _col_meta_map(table: ParsedTable) -> dict[str, TableColumnMeta]:
    return {c.name: c for c in table.columns}


def _find_col_ci(names: list[str], target: str) -> str | None:
    lowered = target.lower()
    for name in names:
        if name.lower() == lowered:
            return name
    return None


def _pick_default_axes(
    table: ParsedTable,
) -> tuple[str | None, str | None, str | None, str | None, bool]:
    num_cols = [c.name for c in table.columns if _is_numeric_col(c)]
    if not num_cols:
        return None, None, None, None, False

    x_col: str | None = None
    y_col: str | None = None
    z_col: str | None = None

    for tx, ty, tz in _3D_TRIPLETS:
        mx = _find_col_ci(num_cols, tx)
        my = _find_col_ci(num_cols, ty)
        mz = _find_col_ci(num_cols, tz)
        if mx and my and mz:
            x_col, y_col, z_col = mx, my, mz
            break

    if x_col is None:
        if _find_col_ci(num_cols, "bp_rp") and _find_col_ci(num_cols, "phot_g_mean_mag"):
            x_col = _find_col_ci(num_cols, "bp_rp")
            y_col = _find_col_ci(num_cols, "phot_g_mean_mag")
        elif _find_col_ci(num_cols, "pmra") and _find_col_ci(num_cols, "pmdec"):
            x_col = _find_col_ci(num_cols, "pmra")
            y_col = _find_col_ci(num_cols, "pmdec")
        elif _find_col_ci(num_cols, "ra") and _find_col_ci(num_cols, "dec"):
            x_col = _find_col_ci(num_cols, "ra")
            y_col = _find_col_ci(num_cols, "dec")
        else:
            x_col = num_cols[0]
            y_col = num_cols[1] if len(num_cols) > 1 else None
        if len(num_cols) >= 3:
            z_col = next((c for c in num_cols if c not in {x_col, y_col}), None)

    order_col: str | None = None
    for candidate in _ORDER_NAMES:
        found = _find_col_ci(num_cols, candidate)
        if found:
            order_col = found
            break

    meta_map = _col_meta_map(table)
    invert_y = _is_magnitude_col(meta_map.get(y_col or ""))
    return x_col, y_col, z_col, order_col, invert_y


def _resolve_axis_col(
    requested: str | None,
    fallback: str | None,
    valid_names: set[str],
    label: str,
) -> str | None:
    if requested is not None:
        if requested not in valid_names:
            raise ServiceError(
                422, "explore_column_invalid", f"{label}「{requested}」不存在或不可用。"
            )
        return requested
    return fallback if fallback in valid_names else None


def _build_facets(
    table: ParsedTable, float_cache: dict[str, np.ndarray]
) -> tuple[list[ExploreNumericFacet], list[ExploreCategoryFacet]]:
    numeric_facets: list[ExploreNumericFacet] = []
    category_facets: list[ExploreCategoryFacet] = []
    nrows = len(table.rows)
    for idx, col in enumerate(table.columns):
        if _is_numeric_col(col):
            arr = float_cache.setdefault(col.name, _to_float_array(table, col.name))
            finite = arr[np.isfinite(arr)]
            valid_n = int(len(finite))
            numeric_facets.append(
                ExploreNumericFacet(
                    name=col.name,
                    unit=col.unit,
                    min=float(np.min(finite)) if valid_n > 0 else None,
                    max=float(np.max(finite)) if valid_n > 0 else None,
                    valid=valid_n,
                    missing=nrows - valid_n,
                )
            )
        elif col.kind in ("text", "boolean", "identifier"):
            counter: Counter[str] = Counter()
            missing_n = 0
            for row in table.rows:
                raw = row[idx]
                if raw is None or not raw.strip():
                    missing_n += 1
                else:
                    counter[raw.strip()] += 1
            if not counter and missing_n == nrows:
                continue
            unique_count = len(counter)
            # Hide categorical facets for identifier columns with too many values.
            if col.kind == "identifier" and unique_count > MAX_FACET_CATEGORIES:
                continue
            top_items = counter.most_common(MAX_FACET_CATEGORIES)
            category_facets.append(
                ExploreCategoryFacet(
                    name=col.name,
                    kind=col.kind,
                    unit=col.unit,
                    values=[val for val, _ in top_items],
                    counts={val: cnt for val, cnt in top_items},
                    missing=missing_n,
                    truncated=unique_count > MAX_FACET_CATEGORIES,
                )
            )
    return numeric_facets, category_facets


def _cell_label(raw: str | None) -> str:
    if raw is None:
        return MISSING_GROUP_LABEL
    cleaned = raw.strip()
    return cleaned if cleaned else MISSING_GROUP_LABEL


def _apply_explore_filters(
    table: ParsedTable,
    filters: ExploreFilterSpec,
    axis_cols: list[str],
    float_cache: dict[str, np.ndarray],
) -> tuple[np.ndarray, list[str]]:
    nrows = len(table.rows)
    idx_map = _col_index_map(table)
    meta_map = _col_meta_map(table)
    mask = np.ones(nrows, dtype=bool)
    summary: list[str] = []

    for rule in filters.numeric_ranges:
        if rule.column not in idx_map:
            raise ServiceError(422, "explore_filter_invalid", f"筛选列「{rule.column}」不存在。")
        if rule.min_value is None and rule.max_value is None:
            continue
        arr = float_cache.setdefault(rule.column, _to_float_array(table, rule.column))
        cond = np.isfinite(arr)
        if rule.min_value is not None:
            cond = cond & (arr >= rule.min_value)
        if rule.max_value is not None:
            cond = cond & (arr <= rule.max_value)
        mask &= cond
        unit = meta_map[rule.column].unit
        unit_suffix = f" {unit}" if unit else ""
        lo = "-∞" if rule.min_value is None else f"{rule.min_value:g}"
        hi = "+∞" if rule.max_value is None else f"{rule.max_value:g}"
        summary.append(f"{rule.column} ∈ [{lo}, {hi}]{unit_suffix}")

    for rule in filters.category_filters:
        if rule.column not in idx_map:
            raise ServiceError(422, "explore_filter_invalid", f"分类列「{rule.column}」不存在。")
        cidx = idx_map[rule.column]
        allowed = set(rule.values)
        cond = np.array([_cell_label(row[cidx]) in allowed for row in table.rows], dtype=bool)
        mask &= cond
        preview_vals = ", ".join(rule.values[:4]) + ("…" if len(rule.values) > 4 else "")
        summary.append(f"{rule.column} ∈ {{{preview_vals}}}")

    for rule in filters.missing_rules:
        if rule.column not in idx_map:
            raise ServiceError(
                422, "explore_filter_invalid", f"缺失值筛选列「{rule.column}」不存在。"
            )
        cidx = idx_map[rule.column]
        if _is_numeric_col(meta_map[rule.column]):
            arr = float_cache.setdefault(rule.column, _to_float_array(table, rule.column))
            missing_mask = ~np.isfinite(arr)
        else:
            missing_mask = np.array(
                [row[cidx] is None or row[cidx].strip() == "" for row in table.rows], dtype=bool
            )
        mask &= (~missing_mask) if rule.mode == "not_null" else missing_mask
        action = "排除缺失" if rule.mode == "not_null" else "仅保留缺失"
        summary.append(f"{rule.column}: {action}")

    if filters.group_column:
        if filters.group_column not in idx_map:
            raise ServiceError(
                422, "explore_filter_invalid", f"分组列「{filters.group_column}」不存在。"
            )
        if filters.selected_groups is not None:
            gidx = idx_map[filters.group_column]
            allowed_groups = set(filters.selected_groups)
            cond = np.array(
                [_cell_label(row[gidx]) in allowed_groups for row in table.rows], dtype=bool
            )
            mask &= cond
            preview_g = ", ".join(filters.selected_groups[:4]) + (
                "…" if len(filters.selected_groups) > 4 else ""
            )
            summary.append(f"分组 {filters.group_column} ∈ {{{preview_g or '空'}}}")

    if filters.exclude_axis_missing and axis_cols:
        for col_name in axis_cols:
            arr = float_cache.setdefault(col_name, _to_float_array(table, col_name))
            mask &= np.isfinite(arr)
        summary.append(f"排除绘图轴缺失值 ({', '.join(axis_cols)})")

    if not summary:
        summary.append("无筛选（使用全部样本）")
    return mask, summary


def _compute_column_stats(
    table: ParsedTable,
    col_names: list[str],
    float_cache: dict[str, np.ndarray] | None = None,
) -> list[ExploreColumnStat]:
    cache = float_cache if float_cache is not None else {}
    meta_map = _col_meta_map(table)
    nrows = len(table.rows)
    out: list[ExploreColumnStat] = []
    for col_name in col_names:
        meta = meta_map.get(col_name)
        if meta is None or not _is_numeric_col(meta):
            continue
        arr = cache.setdefault(col_name, _to_float_array(table, col_name))
        valid = arr[np.isfinite(arr)]
        valid_n = int(len(valid))
        missing_n = nrows - valid_n
        if valid_n == 0:
            out.append(
                ExploreColumnStat(
                    name=col_name,
                    unit=meta.unit,
                    total=nrows,
                    valid=0,
                    missing=missing_n,
                )
            )
            continue
        p25, median_v, p75 = np.percentile(valid, [25, 50, 75])
        min_v = float(np.min(valid))
        max_v = float(np.max(valid))
        mad_v = float(np.median(np.abs(valid - median_v)))
        out.append(
            ExploreColumnStat(
                name=col_name,
                unit=meta.unit,
                total=nrows,
                valid=valid_n,
                missing=missing_n,
                min=min_v,
                max=max_v,
                range_span=float(max_v - min_v),
                median=float(median_v),
                mean=float(np.mean(valid)),
                std=float(np.std(valid, ddof=1)) if valid_n > 1 else 0.0,
                p25=float(p25),
                p75=float(p75),
                iqr=float(p75 - p25),
                mad=mad_v,
                sigma_mad=float(1.4826 * mad_v),
            )
        )
    return out


def _dataset_has_valid_3d(
    table: ParsedTable,
    num_cols: list[str],
    x_col: str | None,
    y_col: str | None,
    z_col: str | None,
    float_cache: dict[str, np.ndarray],
) -> bool:
    if len(num_cols) < 3:
        return False
    triplet = [c for c in (x_col, y_col, z_col) if c]
    if len(triplet) == 3 and len(set(triplet)) == 3:
        ax = float_cache.setdefault(triplet[0], _to_float_array(table, triplet[0]))
        ay = float_cache.setdefault(triplet[1], _to_float_array(table, triplet[1]))
        az = float_cache.setdefault(triplet[2], _to_float_array(table, triplet[2]))
        if int(np.sum(np.isfinite(ax) & np.isfinite(ay) & np.isfinite(az))) > 0:
            return True
    # Check whether any 3 numeric columns have at least 1 jointly finite row.
    finite_cols = [
        float_cache.setdefault(name, _to_float_array(table, name)) for name in num_cols[:12]
    ]
    finite_count_per_row = np.sum([np.isfinite(col) for col in finite_cols], axis=0)
    return bool(np.any(finite_count_per_row >= 3))


def evaluate_table_explore(
    ds: AnalysisDataset,
    parsed: ParsedTable,
    req: TableExploreRequest,
) -> tuple[TableExploreResponse, ParsedTable]:
    """Evaluate unified filters, 3D/2D plot arrays, and statistics on the same sample."""
    float_cache: dict[str, np.ndarray] = {}
    meta_map = _col_meta_map(parsed)
    idx_map = _col_index_map(parsed)
    num_cols = [c.name for c in parsed.columns if _is_numeric_col(c)]
    num_set = set(num_cols)
    all_col_names = set(idx_map.keys())

    def_x, def_y, def_z, def_order, def_invert_y = _pick_default_axes(parsed)
    x_col = _resolve_axis_col(req.x_col, def_x, num_set, "X 轴列")
    y_col = _resolve_axis_col(req.y_col, def_y, num_set, "Y 轴列")
    z_col = _resolve_axis_col(req.z_col, def_z, num_set, "Z 轴列")
    color_col = _resolve_axis_col(req.color_col, None, num_set, "着色列")
    order_col = _resolve_axis_col(req.order_col, def_order, num_set, "排序列")
    if req.filters.group_column and req.filters.group_column not in all_col_names:
        raise ServiceError(
            422, "explore_filter_invalid", f"分组列「{req.filters.group_column}」不存在。"
        )

    numeric_facets, category_facets = _build_facets(parsed, float_cache)
    has_valid_3d = _dataset_has_valid_3d(parsed, num_cols, x_col, y_col, z_col, float_cache)

    requested_mode = req.mode
    if requested_mode is None:
        if has_valid_3d:
            requested_mode = "3d_trajectory" if order_col else "3d_scatter"
        elif len(num_cols) >= 2:
            requested_mode = "2d_scatter"
        else:
            requested_mode = "2d_hist"

    effective_mode: ExploreChartMode = requested_mode
    fallback_reason: str | None = None
    if effective_mode in ("3d_scatter", "3d_trajectory") and not has_valid_3d:
        effective_mode = "2d_scatter" if len(num_cols) >= 2 else "2d_hist"
        fallback_reason = (
            "当前数据表缺少有效的三维数值坐标（需至少 3 个有效数值列），已自动切换至二维视图。"
        )
    if effective_mode in ("2d_scatter", "2d_line") and (not x_col or not y_col):
        effective_mode = "2d_hist"
        fallback_reason = fallback_reason or "有效数值列不足 2 列，已自动切换至直方图视图。"

    active_axes = [x_col] if x_col else []
    if effective_mode != "2d_hist" and y_col and y_col not in active_axes:
        active_axes.append(y_col)
    if effective_mode in ("3d_scatter", "3d_trajectory") and z_col and z_col not in active_axes:
        active_axes.append(z_col)

    filter_mask, filter_summary = _apply_explore_filters(
        parsed, req.filters, active_axes, float_cache
    )
    kept_indices = np.flatnonzero(filter_mask)
    filtered_rows_data = [parsed.rows[int(i)] for i in kept_indices]
    filtered_table = ParsedTable(
        columns=list(parsed.columns),
        rows=filtered_rows_data,
        format=parsed.format,
        coordinate_frame=parsed.coordinate_frame,
        ref_epoch=parsed.ref_epoch,
        header_meta=parsed.header_meta,
        warnings=list(parsed.warnings or []),
    )
    filtered_cache: dict[str, np.ndarray] = {
        name: arr[kept_indices] for name, arr in float_cache.items()
    }

    stat_cols = [c for c in (req.stat_columns or num_cols) if c in num_set][:32]
    statistics = _compute_column_stats(filtered_table, stat_cols, filtered_cache)

    group_col = req.filters.group_column
    group_labels_all: list[str] = []
    groups_summary: list[ExploreGroupItem] = []
    group_stats: list[ExploreGroupStat] = []
    label_to_gidx: dict[str, int] = {}
    if group_col:
        g_col_idx = idx_map[group_col]
        dataset_group_counts = Counter(_cell_label(row[g_col_idx]) for row in parsed.rows)
        for color_i, (label, _) in enumerate(dataset_group_counts.most_common()):
            label_to_gidx[label] = color_i
        group_labels_all = [_cell_label(row[g_col_idx]) for row in filtered_rows_data]
        counts = Counter(group_labels_all)
        for label, color_i in label_to_gidx.items():
            cnt = counts.get(label, 0)
            if cnt > 0:
                groups_summary.append(ExploreGroupItem(label=label, count=cnt, color_index=color_i))
        axis_stat_cols = active_axes or stat_cols[:3]
        for g_item in groups_summary[:MAX_GROUP_STATS]:
            g_rows = [
                row
                for row, glabel in zip(filtered_rows_data, group_labels_all, strict=True)
                if glabel == g_item.label
            ]
            g_table = ParsedTable(
                columns=list(parsed.columns),
                rows=g_rows,
                format=parsed.format,
            )
            group_stats.append(
                ExploreGroupStat(
                    group=g_item.label,
                    count=g_item.count,
                    columns=_compute_column_stats(g_table, axis_stat_cols),
                )
            )

    # Extract plot points from the exact filtered_table.
    plotted_positions: list[int] = []
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] | None = [] if effective_mode in ("3d_scatter", "3d_trajectory") else None
    color_vals: list[float | None] | None = [] if color_col else None
    g_indices: list[int] | None = [] if group_col else None
    order_vals: list[float] = []

    x_arr = (
        filtered_cache.setdefault(x_col, _to_float_array(filtered_table, x_col))
        if x_col
        else np.empty(0)
    )
    y_arr = (
        filtered_cache.setdefault(y_col, _to_float_array(filtered_table, y_col))
        if (y_col and effective_mode != "2d_hist")
        else np.empty(0)
    )
    z_arr = (
        filtered_cache.setdefault(z_col, _to_float_array(filtered_table, z_col))
        if (z_col and effective_mode in ("3d_scatter", "3d_trajectory"))
        else np.empty(0)
    )
    c_arr = (
        filtered_cache.setdefault(color_col, _to_float_array(filtered_table, color_col))
        if color_col
        else None
    )
    o_arr = (
        filtered_cache.setdefault(order_col, _to_float_array(filtered_table, order_col))
        if order_col
        else None
    )

    f_nrows = len(filtered_rows_data)
    for f_idx in range(f_nrows):
        if not x_col:
            continue
        xv = float(x_arr[f_idx])
        if not math.isfinite(xv):
            continue
        if effective_mode != "2d_hist":
            if not y_col:
                continue
            yv = float(y_arr[f_idx])
            if not math.isfinite(yv):
                continue
        else:
            yv = 0.0
        if effective_mode in ("3d_scatter", "3d_trajectory"):
            if not z_col:
                continue
            zv = float(z_arr[f_idx])
            if not math.isfinite(zv):
                continue
        else:
            zv = 0.0

        plotted_positions.append(f_idx)
        xs.append(xv)
        ys.append(yv)
        if zs is not None:
            zs.append(zv)
        if color_vals is not None and c_arr is not None:
            cv = float(c_arr[f_idx])
            color_vals.append(cv if math.isfinite(cv) else None)
        if g_indices is not None:
            g_indices.append(label_to_gidx[group_labels_all[f_idx]])
        if o_arr is not None and math.isfinite(float(o_arr[f_idx])):
            order_vals.append(float(o_arr[f_idx]))
        else:
            order_vals.append(float(kept_indices[f_idx]))

    plotted_rows = len(plotted_positions)
    axis_missing_rows = f_nrows - plotted_rows

    if effective_mode in ("3d_trajectory", "2d_line") and plotted_rows > 1:
        if g_indices is not None:
            sorted_idx = sorted(range(plotted_rows), key=lambda i: (g_indices[i], order_vals[i], i))
        else:
            sorted_idx = sorted(range(plotted_rows), key=lambda i: (order_vals[i], i))
        plotted_positions = [plotted_positions[i] for i in sorted_idx]
        xs = [xs[i] for i in sorted_idx]
        ys = [ys[i] for i in sorted_idx]
        if zs is not None:
            zs = [zs[i] for i in sorted_idx]
        if color_vals is not None:
            color_vals = [color_vals[i] for i in sorted_idx]
        if g_indices is not None:
            g_indices = [g_indices[i] for i in sorted_idx]

    downsampled = plotted_rows > MAX_RENDER_POINTS
    if downsampled:
        pick = np.linspace(0, plotted_rows - 1, MAX_RENDER_POINTS, dtype=int)
        # Deduplicate monotonic indices while keeping endpoints.
        pick_list = list(dict.fromkeys(int(i) for i in pick))
        plotted_positions = [plotted_positions[i] for i in pick_list]
        xs = [xs[i] for i in pick_list]
        ys = [ys[i] for i in pick_list]
        if zs is not None:
            zs = [zs[i] for i in pick_list]
        if color_vals is not None:
            color_vals = [color_vals[i] for i in pick_list]
        if g_indices is not None:
            g_indices = [g_indices[i] for i in pick_list]

    row_indices = [int(kept_indices[pos]) + 1 for pos in plotted_positions]
    invert_y = def_invert_y if req.invert_y is None else bool(req.invert_y)
    if effective_mode in ("3d_scatter", "3d_trajectory", "2d_hist"):
        invert_y = False if req.invert_y is None else bool(req.invert_y)

    stat_basis = (
        f"样本口径：原始 {len(parsed.rows)} 行，经筛选保留 {f_nrows} 行"
        f"（排除 {len(parsed.rows) - f_nrows} 行）；"
        "统计指标基于筛选后的全部有效有限值计算"
        "（样本标准差 ddof=1，IQR=P75−P25，MAD=median(|x−median|)）；"
        f"当前视图实际绘制 {plotted_rows} 条有效坐标样本"
        + (f"（前端抽样展示 {len(xs)} 点）" if downsampled else "")
        + "。"
    )

    plot_payload = ExplorePlotPayload(
        mode=effective_mode,
        has_valid_3d=has_valid_3d,
        x_col=x_col,
        y_col=y_col if effective_mode != "2d_hist" else None,
        z_col=z_col if effective_mode in ("3d_scatter", "3d_trajectory") else None,
        color_col=color_col,
        group_col=group_col,
        order_col=order_col if effective_mode in ("3d_trajectory", "2d_line") else None,
        x_unit=meta_map[x_col].unit if x_col in meta_map else None,
        y_unit=meta_map[y_col].unit
        if (y_col and y_col in meta_map and effective_mode != "2d_hist")
        else None,
        z_unit=meta_map[z_col].unit
        if (z_col and z_col in meta_map and effective_mode in ("3d_scatter", "3d_trajectory"))
        else None,
        color_unit=meta_map[color_col].unit if (color_col and color_col in meta_map) else None,
        invert_y=invert_y,
        bins=req.bins,
        plotted_rows=plotted_rows,
        rendered_points=len(xs),
        axis_missing_rows=axis_missing_rows,
        downsampled=downsampled,
        x=xs,
        y=ys,
        z=zs,
        group_indices=g_indices,
        color_values=color_vals,
        row_indices=row_indices,
        groups=groups_summary,
    )

    provenance = ExploreProvenance(
        dataset_id=ds.id,
        dataset_name=ds.name,
        source=ds.source,
        data_sha256=ds.data_sha256,
        coordinate_frame=ds.coordinate_frame,
        ref_epoch=ds.ref_epoch,
        filter_summary=filter_summary,
        statistical_basis=stat_basis,
        warnings=list(ds.warnings),
        software=scientific_software_versions(),
        generated_at=utc_now(),
    )

    response = TableExploreResponse(
        dataset_total_rows=len(parsed.rows),
        filtered_rows=f_nrows,
        excluded_rows=len(parsed.rows) - f_nrows,
        has_valid_3d=has_valid_3d,
        fallback_reason=fallback_reason,
        plot=plot_payload,
        statistics=statistics,
        group_statistics=group_stats,
        numeric_facets=numeric_facets,
        category_facets=category_facets,
        provenance=provenance,
    )
    return response, filtered_table


def _configure_matplotlib_fonts() -> None:
    preferred = [
        "WenQuanYi Zen Hei",
        "Noto Sans CJK SC",
        "Microsoft YaHei",
        "SimHei",
        "DejaVu Sans",
    ]
    installed = {f.name for f in font_manager.fontManager.ttflist}
    chosen = [name for name in preferred if name in installed]
    if "DejaVu Sans" not in chosen:
        chosen.append("DejaVu Sans")
    mpl.rcParams["font.sans-serif"] = chosen
    # Use actual font names as a fallback chain for mixed CJK/Latin scientific labels.
    # WenQuanYi covers Chinese; DejaVu also supplies symbols such as Unicode minus.
    mpl.rcParams["font.family"] = chosen
    mpl.rcParams["axes.unicode_minus"] = False


def _axis_title(name: str | None, unit: str | None) -> str:
    if not name:
        return ""
    return f"{name} ({unit})" if unit else name


def _fmt_num(val: float | None) -> str:
    if val is None or not math.isfinite(val):
        return "—"
    if abs(val) >= 1e5 or (val != 0 and abs(val) < 1e-3):
        return f"{val:.4e}"
    return f"{val:.4g}"


def render_explore_figure_png(
    response: TableExploreResponse,
    *,
    title: str | None = None,
    elev: float = 24.0,
    azim: float = -52.0,
) -> bytes:
    """Render deterministic 3D/2D Matplotlib PNG with embedded provenance & statistical footer."""
    _configure_matplotlib_fonts()
    plot = response.plot
    prov = response.provenance
    fig = Figure(figsize=(9.8, 7.6), dpi=180, facecolor="white")
    FigureCanvasAgg(fig)
    chart_title = title or f"{prov.dataset_name} · {plot.mode.upper()}"

    if plot.mode in ("3d_scatter", "3d_trajectory") and plot.z is not None:
        ax = fig.add_subplot(111, projection="3d")
        ax.set_facecolor("white")
        ax.view_init(elev=elev, azim=azim)
        if plot.x:
            xs = np.asarray(plot.x, dtype=float)
            ys = np.asarray(plot.y, dtype=float)
            zs = np.asarray(plot.z, dtype=float)
            if plot.group_col and plot.group_indices is not None and plot.groups:
                g_arr = np.asarray(plot.group_indices, dtype=int)
                for g in plot.groups[:12]:
                    sel = g_arr == g.color_index
                    if not np.any(sel):
                        continue
                    color = _OKABE_ITO_HEX[g.color_index % len(_OKABE_ITO_HEX)]
                    if plot.mode == "3d_trajectory":
                        ax.plot(
                            xs[sel],
                            ys[sel],
                            zs[sel],
                            "-o",
                            markersize=2.6,
                            linewidth=1.2,
                            color=color,
                            alpha=0.88,
                            label=f"{g.label} ({g.count})",
                        )
                    else:
                        ax.scatter(
                            xs[sel],
                            ys[sel],
                            zs[sel],
                            s=18,
                            color=color,
                            alpha=0.84,
                            label=f"{g.label} ({g.count})",
                        )
                ax.legend(loc="upper left", fontsize=8, frameon=True)
            elif plot.color_col and plot.color_values is not None:
                c_arr = np.array(
                    [np.nan if v is None else float(v) for v in plot.color_values], dtype=float
                )
                valid_c = np.isfinite(c_arr)
                if plot.mode == "3d_trajectory":
                    ax.plot(xs, ys, zs, "-", color="#94a3b8", linewidth=0.9, alpha=0.55)
                if np.any(valid_c):
                    sc = ax.scatter(
                        xs[valid_c],
                        ys[valid_c],
                        zs[valid_c],
                        c=c_arr[valid_c],
                        cmap="viridis",
                        s=18,
                        alpha=0.88,
                    )
                    cbar = fig.colorbar(sc, ax=ax, shrink=0.66, pad=0.08)
                    cbar.set_label(_axis_title(plot.color_col, plot.color_unit), fontsize=9.5)
                else:
                    ax.scatter(xs, ys, zs, s=18, color="#0072B2", alpha=0.84)
            else:
                if plot.mode == "3d_trajectory":
                    ax.plot(
                        xs, ys, zs, "-o", markersize=2.6, linewidth=1.3, color="#0072B2", alpha=0.88
                    )
                else:
                    ax.scatter(xs, ys, zs, s=18, color="#0072B2", alpha=0.84)
        else:
            ax.text2D(
                0.5,
                0.5,
                "当前筛选条件下无有效三维坐标点",
                ha="center",
                va="center",
                transform=ax.transAxes,
            )
        ax.set_xlabel(_axis_title(plot.x_col, plot.x_unit), fontsize=10, labelpad=8)
        ax.set_ylabel(_axis_title(plot.y_col, plot.y_unit), fontsize=10, labelpad=8)
        ax.set_zlabel(_axis_title(plot.z_col, plot.z_unit), fontsize=10, labelpad=8)
        ax.set_title(chart_title, fontsize=12.5, pad=12)
        fig.subplots_adjust(left=0.06, right=0.92, top=0.92, bottom=0.24)
    else:
        ax = fig.add_subplot(111)
        ax.set_facecolor("white")
        if plot.x:
            xs = np.asarray(plot.x, dtype=float)
            if plot.mode == "2d_hist":
                ax.hist(
                    xs,
                    bins=plot.bins,
                    color="#0072B2",
                    alpha=0.84,
                    edgecolor="white",
                    linewidth=0.7,
                )
                ax.set_ylabel("样本数 (Count)", fontsize=10.5)
            else:
                ys = np.asarray(plot.y, dtype=float)
                if plot.group_col and plot.group_indices is not None and plot.groups:
                    g_arr = np.asarray(plot.group_indices, dtype=int)
                    for g in plot.groups[:12]:
                        sel = g_arr == g.color_index
                        if not np.any(sel):
                            continue
                        color = _OKABE_ITO_HEX[g.color_index % len(_OKABE_ITO_HEX)]
                        if plot.mode == "2d_line":
                            ax.plot(
                                xs[sel],
                                ys[sel],
                                "-o",
                                markersize=3,
                                linewidth=1.3,
                                color=color,
                                alpha=0.88,
                                label=f"{g.label} ({g.count})",
                            )
                        else:
                            ax.scatter(
                                xs[sel],
                                ys[sel],
                                s=22,
                                color=color,
                                alpha=0.85,
                                label=f"{g.label} ({g.count})",
                            )
                    ax.legend(loc="best", fontsize=8.5, frameon=True)
                elif plot.color_col and plot.color_values is not None:
                    c_arr = np.array(
                        [np.nan if v is None else float(v) for v in plot.color_values], dtype=float
                    )
                    valid_c = np.isfinite(c_arr)
                    if plot.mode == "2d_line":
                        ax.plot(xs, ys, "-", color="#94a3b8", linewidth=1.0, alpha=0.55)
                    if np.any(valid_c):
                        sc = ax.scatter(
                            xs[valid_c],
                            ys[valid_c],
                            c=c_arr[valid_c],
                            cmap="viridis",
                            s=22,
                            alpha=0.88,
                        )
                        cbar = fig.colorbar(sc, ax=ax, pad=0.02)
                        cbar.set_label(_axis_title(plot.color_col, plot.color_unit), fontsize=9.5)
                    else:
                        ax.scatter(xs, ys, s=22, color="#0072B2", alpha=0.85)
                else:
                    if plot.mode == "2d_line":
                        ax.plot(
                            xs, ys, "-o", markersize=3, linewidth=1.3, color="#0072B2", alpha=0.88
                        )
                    else:
                        ax.scatter(xs, ys, s=22, color="#0072B2", alpha=0.85)
                if plot.invert_y:
                    ax.invert_yaxis()
                ax.set_ylabel(_axis_title(plot.y_col, plot.y_unit), fontsize=10.5)
        else:
            ax.text(
                0.5,
                0.5,
                "当前筛选条件下无有效数值样本",
                ha="center",
                va="center",
                transform=ax.transAxes,
            )
        ax.set_xlabel(_axis_title(plot.x_col, plot.x_unit), fontsize=10.5)
        ax.set_title(chart_title, fontsize=12.5, pad=10)
        ax.grid(True, linestyle="--", linewidth=0.6, alpha=0.35)
        fig.subplots_adjust(left=0.11, right=0.94, top=0.91, bottom=0.25)

    stat_map = {s.name: s for s in response.statistics}
    axis_stat_snippets: list[str] = []
    for axis_col in (plot.x_col, plot.y_col, plot.z_col):
        if axis_col and axis_col in stat_map:
            st = stat_map[axis_col]
            unit_txt = f" {st.unit}" if st.unit else ""
            axis_stat_snippets.append(
                f"{st.name}{f' ({st.unit})' if st.unit else ''}: "
                f"有效 {st.valid}/缺 {st.missing}, "
                f"范围 [{_fmt_num(st.min)}, {_fmt_num(st.max)}]{unit_txt}, "
                f"中位 {_fmt_num(st.median)}, IQR {_fmt_num(st.iqr)}, σ {_fmt_num(st.std)}"
            )

    filter_txt = "；".join(prov.filter_summary[:4])
    if len(prov.filter_summary) > 4:
        filter_txt += f" 等共 {len(prov.filter_summary)} 项"

    footer_lines = [
        f"数据来源: {prov.dataset_name} ({prov.source})"
        f" · 坐标系 {prov.coordinate_frame or '未标注'}"
        f" · 历元 {prov.ref_epoch or '未标注'} · SHA-256 {prov.data_sha256[:12]}",
        f"筛选条件: {filter_txt}",
        f"样本统计: 总行 {response.dataset_total_rows} → 筛选后 {response.filtered_rows}"
        f"（排除 {response.excluded_rows}）· 绘图有效点 {plot.plotted_rows}",
    ]
    if axis_stat_snippets:
        footer_lines.append("核心指标: " + " | ".join(axis_stat_snippets[:2]))
        if len(axis_stat_snippets) > 2:
            footer_lines.append("          " + axis_stat_snippets[2])
    footer_lines.append(f"统计口径: {prov.statistical_basis} · 导出时间 {prov.generated_at}")

    fig.text(
        0.04,
        0.018,
        "\n".join(footer_lines),
        ha="left",
        va="bottom",
        fontsize=7.6,
        color="#334155",
        linespacing=1.42,
    )
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=180)
    return buf.getvalue()


def build_explore_export(
    ds: AnalysisDataset,
    parsed: ParsedTable,
    req: TableExploreExportRequest,
) -> tuple[bytes, str, str]:
    """Export filtered figure/data/stats/provenance using the exact same sample."""
    response, filtered_table = evaluate_table_explore(ds, parsed, req)
    safe_stem = (
        "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in ds.name)[:42].strip("_")
        or "project_explore"
    )
    if req.format == "csv":
        return (
            table_to_csv_bytes(filtered_table),
            "text/csv; charset=utf-8",
            f"{safe_stem}_filtered.csv",
        )

    if req.format == "json":
        payload = {
            "provenance": response.provenance.model_dump(mode="json"),
            "sample_counts": {
                "dataset_total_rows": response.dataset_total_rows,
                "filtered_rows": response.filtered_rows,
                "excluded_rows": response.excluded_rows,
                "plotted_rows": response.plot.plotted_rows,
                "axis_missing_rows": response.plot.axis_missing_rows,
            },
            "plot_config": {
                "mode": response.plot.mode,
                "x_col": response.plot.x_col,
                "x_unit": response.plot.x_unit,
                "y_col": response.plot.y_col,
                "y_unit": response.plot.y_unit,
                "z_col": response.plot.z_col,
                "z_unit": response.plot.z_unit,
                "color_col": response.plot.color_col,
                "group_col": response.plot.group_col,
                "order_col": response.plot.order_col,
            },
            "statistics": [s.model_dump(mode="json") for s in response.statistics],
            "group_statistics": [g.model_dump(mode="json") for g in response.group_statistics],
        }
        return (
            encode(payload).encode("utf-8"),
            "application/json; charset=utf-8",
            f"{safe_stem}_stats.json",
        )

    png_bytes = render_explore_figure_png(
        response,
        title=req.title,
        elev=req.camera_elev,
        azim=req.camera_azim,
    )
    if req.format == "png":
        return png_bytes, "image/png", f"{safe_stem}_{response.plot.mode}.png"

    # format == "bundle"
    files: dict[str, bytes] = {}
    files["figure.png"] = png_bytes
    files["filtered_data.csv"] = table_to_csv_bytes(filtered_table)
    stats_obj = {
        "dataset_total_rows": response.dataset_total_rows,
        "filtered_rows": response.filtered_rows,
        "excluded_rows": response.excluded_rows,
        "plotted_rows": response.plot.plotted_rows,
        "axis_missing_rows": response.plot.axis_missing_rows,
        "statistics": [s.model_dump(mode="json") for s in response.statistics],
        "group_statistics": [g.model_dump(mode="json") for g in response.group_statistics],
    }
    files["statistics.json"] = encode(stats_obj).encode("utf-8")

    prov = response.provenance
    readme_lines = [
        f"# {prov.dataset_name} — 项目科研绘图与统计导出包",
        "",
        "## 数据来源",
        f"- 数据表名称：{prov.dataset_name}",
        f"- 数据表 ID：{prov.dataset_id}",
        f"- 来源类型：{prov.source}",
        f"- 参考坐标系：{prov.coordinate_frame or '未标注'}",
        f"- 参考历元：{prov.ref_epoch or '未标注'}",
        f"- 原始数据 SHA-256：{prov.data_sha256}",
        "",
        "## 筛选条件与样本口径",
        *[f"- {item}" for item in prov.filter_summary],
        f"- {prov.statistical_basis}",
        "",
        "## 科学警告与边界",
        *([f"- {w}" for w in prov.warnings] or ["- 无额外警告"]),
        "",
        f"生成时间（UTC）：{prov.generated_at}",
        "",
    ]
    files["README.md"] = "\n".join(readme_lines).encode("utf-8")
    metadata = {
        "format": "siderfolio-project-explore",
        "version": 1,
        "provenance": prov.model_dump(mode="json"),
        "plot_config": {
            "mode": response.plot.mode,
            "x_col": response.plot.x_col,
            "x_unit": response.plot.x_unit,
            "y_col": response.plot.y_col,
            "y_unit": response.plot.y_unit,
            "z_col": response.plot.z_col,
            "z_unit": response.plot.z_unit,
            "color_col": response.plot.color_col,
            "group_col": response.plot.group_col,
            "order_col": response.plot.order_col,
            "invert_y": response.plot.invert_y,
        },
        "sample_counts": {
            "dataset_total_rows": response.dataset_total_rows,
            "filtered_rows": response.filtered_rows,
            "excluded_rows": response.excluded_rows,
            "plotted_rows": response.plot.plotted_rows,
        },
        "files": {
            fname: {"bytes": len(content), "sha256": sha256_hex(content)}
            for fname, content in files.items()
        },
    }
    files["metadata.json"] = encode(metadata).encode("utf-8")

    buf = io.BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED) as zf:
        for fname, content in files.items():
            zf.writestr(fname, content)
    return buf.getvalue(), "application/zip", f"{safe_stem}_explore_bundle.zip"
