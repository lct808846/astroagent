"""统计与绘图（三维）数据接口 v75。"""

import numpy as np

from astroagent.catalog_schemas import MAX_CATALOG_ROWS
from astroagent.catalog_service import _frame_key, _frame_obj, _invalid, read_selection

R0_PC = 8122.0
Z0_PC = 20.8
KV = 4.74047
FRAME_AXES = {
    "icrs": ("赤经 RA", "赤纬 Dec"),
    "galactic": ("银经 l", "银纬 b"),
    "ecliptic": ("黄经 λ", "黄纬 β"),
}


def _pick(names, *cands):
    low = {n.lower(): n for n in names}
    for c in cands:
        if c and c.lower() in low:
            return low[c.lower()]
    return None


def _is_num(col):
    k = getattr(col, "kind", "")
    return str(getattr(k, "value", k)).lower() in ("number", "integer", "float", "int")


def _limit_of(field, default):
    for m in getattr(field, "metadata", None) or []:
        for key, shift in (("le", 0), ("lt", 1)):
            v = getattr(m, key, None)
            if v is not None:
                return int(v) - shift
    return default


def _fetch(db, detail, query, need, limit):
    fields = type(query).model_fields
    names = [c.name for c in detail.data.columns]
    cols = [c for c in dict.fromkeys(need) if c and c in names][:64]
    if not cols:
        raise _invalid("没有可绘制的列，请检查所选字段。")
    # A user-selected bounded sample remains bounded when plotted. The
    # rendering point budget is a ceiling, not permission to expand it.
    if "row_limit" in query.model_fields_set:
        limit = min(limit, query.row_limit)
    page = min(_limit_of(fields["page_size"], 1000), limit) if "page_size" in fields else None
    rows, total, names_out, off = [], None, cols, 0
    for _ in range(2000):
        upd = {"columns": cols, "row_limit": max(1, min(limit, MAX_CATALOG_ROWS))}
        if page:
            upd["page_size"] = max(1, min(page, limit - len(rows)))
        if "offset" in fields:
            upd["offset"] = off
        res = read_selection(db, detail, query.model_copy(update=upd))
        got = list(getattr(res, "rows", None) or [])
        total = getattr(res, "total_rows", total)
        names_out = [c.name for c in (getattr(res, "columns", None) or [])] or names_out
        rows.extend(got)
        off += len(got)
        if (
            not got
            or not page
            or "offset" not in fields
            or len(rows) >= limit
            or len(got) < upd["page_size"]
        ):
            break
    return names_out, rows[:limit], total


def _num(rows, i):
    out = np.full(len(rows), np.nan)
    if i is None:
        return out
    for k, r in enumerate(rows):
        try:
            v = r[i]
            if v is not None and v != "":
                out[k] = float(v)
        except (TypeError, ValueError, IndexError):
            pass
    return out


def _txt(rows, i):
    if i is None:
        return np.array([""] * len(rows), dtype=object)
    return np.array(["" if r[i] is None else str(r[i]) for r in rows], dtype=object)


def _f(v):
    if v is None:
        return None
    v = float(v)
    return round(v, 6) if np.isfinite(v) else None


def _out(a):
    return None if a is None else [_f(v) for v in a]


def _sky(lon, lat, src, dst):
    import astropy.units as u
    from astropy.coordinates import SkyCoord

    L = np.full(lon.shape, np.nan)
    B = np.full(lon.shape, np.nan)
    good = np.isfinite(lon) & np.isfinite(lat)
    if good.any():
        if src == dst:
            L[good], B[good] = lon[good] % 360.0, lat[good]
        else:
            c = SkyCoord(lon[good] * u.deg, lat[good] * u.deg, frame=_frame_obj(src)).transform_to(
                _frame_obj(dst)
            )
            s = c.spherical
            L[good], B[good] = s.lon.wrap_at(360 * u.deg).deg, s.lat.deg
    return L, B


def _project(L, B, proj):
    lam = np.radians(-(((L + 180.0) % 360.0) - 180.0))
    phi = np.radians(B)
    if proj == "hammer":
        d = np.sqrt(1.0 + np.cos(phi) * np.cos(lam / 2))
        return 2 * np.sqrt(2) * np.cos(phi) * np.sin(lam / 2) / d, np.sqrt(2) * np.sin(phi) / d
    if proj == "mollweide":
        th = phi.copy()
        for _ in range(25):
            f = 2 * th + np.sin(2 * th) - np.pi * np.sin(phi)
            th = np.clip(th - f / (2 + 2 * np.cos(2 * th) + 1e-12), -np.pi / 2, np.pi / 2)
        return 2 * np.sqrt(2) / np.pi * lam * np.cos(th), np.sqrt(2) * np.sin(th)
    a = np.arccos(np.cos(phi) * np.cos(lam / 2))
    sinc = np.where(a < 1e-12, 1.0, np.sin(a) / np.where(a < 1e-12, 1.0, a))
    return 2 * np.cos(phi) * np.sin(lam / 2) / sinc, np.sin(phi) / sinc


def _outline(proj):
    b = np.linspace(-90.0, 90.0, 61)
    xl, yl = _project(np.full(b.size, 179.999), b, proj)
    xr, yr = _project(np.full(b.size, -179.999), b, proj)
    pts = list(zip(xl, yl, strict=True)) + list(zip(xr[::-1], yr[::-1], strict=True))
    return [[_f(a), _f(c)] for a, c in pts]


def _stats(A, names, mask, cat):
    summary = {}
    for c in names:
        v = A(c)[mask]
        f = v[np.isfinite(v)]
        q = np.percentile(f, [5, 25, 50, 75, 95]) if f.size else [None] * 5
        summary[c] = {
            "count": int(f.size),
            "missing": int(v.size - f.size),
            "missing_rate": _f((v.size - f.size) / v.size) if v.size else None,
            "mean": _f(f.mean()) if f.size else None,
            "std": _f(f.std(ddof=1)) if f.size > 1 else None,
            "min": _f(f.min()) if f.size else None,
            "p05": _f(q[0]),
            "p25": _f(q[1]),
            "median": _f(q[2]),
            "p75": _f(q[3]),
            "p95": _f(q[4]),
            "max": _f(f.max()) if f.size else None,
        }
    corr = []
    for a in names:
        row = []
        for b in names:
            va, vb = A(a)[mask], A(b)[mask]
            both = np.isfinite(va) & np.isfinite(vb)
            row.append(_f(np.corrcoef(va[both], vb[both])[0, 1]) if both.sum() > 2 else None)
        corr.append(row)
    groups = []
    if cat is not None and names:
        t, v0 = cat[mask], A(names[0])[mask]
        vals, cnts = np.unique(t[t != ""], return_counts=True)
        for i in np.argsort(-cnts)[:20]:
            g = v0[(t == vals[i]) & np.isfinite(v0)]
            groups.append(
                {
                    "value": str(vals[i]),
                    "count": int(cnts[i]),
                    "median": _f(np.median(g)) if g.size else None,
                    "mean": _f(g.mean()) if g.size else None,
                }
            )
    return {"columns": names, "summary": summary, "corr": corr, "groups": groups}


def catalog_plot_data(db, detail, req):
    with np.errstate(all="ignore"):
        return _build(db, detail, req)


def _build(db, detail, req):
    cols = list(getattr(detail.data, "columns", None) or [])
    names = [c.name for c in cols]
    unit = {c.name: (getattr(c, "unit", None) or "") for c in cols}
    coords = getattr(detail.data, "coordinates", None)
    lon_c, lat_c = getattr(coords, "longitude", None), getattr(coords, "latitude", None)
    src = _frame_key(
        getattr(coords, "frame", None) or getattr(detail.data, "coordinate_frame", None)
    )
    plx_c = _pick(names, "parallax", "plx")
    plxe_c = _pick(names, "parallax_error", "e_plx", "plx_error")
    pmra_c, pmdec_c = _pick(names, "pmra"), _pick(names, "pmdec", "pmde")
    rv_c = _pick(names, "radial_velocity", "rv", "hrv")
    mag_c = _pick(names, "phot_g_mean_mag", "int_average_g", "gmag", "hpmag", "vmag", "mag")
    color_c = _pick(names, "bp_rp", "b_v", "bv", "j_k", "g_rp")
    per_c = _pick(names, "pf", "period", "p1", "per")
    amp_c = _pick(names, "peak_to_peak_g", "amplitude", "amp", "ampl")
    cls_c = _pick(names, "best_classification", "classification", "vartype", "class", "type")

    kind, warn = req.kind, []
    x, y, z = req.x, req.y, req.z
    if kind == "cmd":
        x, y = x or color_c, y or mag_c
        if not (x and y):
            raise _invalid("没有识别到颜色或星等列，请手动选择 X（颜色）和 Y（星等）。")
    elif kind == "variable":
        x, y, z = x or per_c, y or amp_c, z or mag_c
        if not (x and y):
            raise _invalid("没有识别到周期或振幅列，请手动选择。")
    elif kind in ("scatter", "density") and not (x and y):
        raise _invalid("请选择 X 轴和 Y 轴字段。")
    elif kind == "hist" and not x:
        raise _invalid("请选择要统计的字段。")
    needs_sky = kind in ("sky", "space") or req.abs_b_min is not None
    if needs_sky and not (lon_c and lat_c):
        raise _invalid("该星表没有登记坐标列，无法绘制该图。")
    use_plx = (
        kind == "space"
        or (req.absolute and kind in ("cmd", "variable", "kinematics"))
        or req.plx_snr_min is not None
        or req.max_dist_pc is not None
    )
    if use_plx and not plx_c:
        raise _invalid("该星表没有视差列，无法计算距离、绝对星等或速度。")
    if kind == "kinematics" and not (pmra_c and pmdec_c):
        raise _invalid("该星表没有自行列（pmra / pmdec）。")
    category = req.category or (cls_c if kind == "variable" else None)

    def err_of(c):
        return _pick(names, f"{c}_error", f"e_{c}", f"{c}_err") if c else None

    stat_cols = [c for c in (x, y, z, req.color) if c] or [c.name for c in cols if _is_num(c)][:8]
    need = [x, y, z, req.color, req.size, req.color_minus, req.extinction, category]
    need += [err_of(c) for c in (x, y, z)]
    if needs_sky:
        need += [lon_c, lat_c]
    if use_plx:
        need += [plx_c, plxe_c]
    if kind == "kinematics" or req.require_rv:
        need += [pmra_c, pmdec_c, rv_c]
    if kind == "stats":
        need += stat_cols
    rn, rows, total = _fetch(db, detail, req.selection, need, req.max_points)
    idx = {name: i for i, name in enumerate(rn)}
    cache = {}

    def A(c):
        if c not in cache:
            cache[c] = _num(rows, idx.get(c))
        return cache[c]

    n = len(rows)
    total = n if total is None else int(total)
    if total > n:
        warn.append(f"符合条件的共 {total} 行，按点数上限读取了 {n} 行；需要更多可调高点数上限。")
    mask = np.ones(n, dtype=bool)
    plx = None
    if plx_c:
        raw = A(plx_c) - float(req.plx_zero_point)
        plx = np.where(raw > 0, raw, np.nan)
    cat_txt = _txt(rows, idx.get(category)) if category else None
    if cat_txt is not None and req.categories:
        mask &= np.isin(cat_txt, list(req.categories))
    if req.plx_snr_min is not None:
        if plxe_c:
            mask &= (A(plx_c) / A(plxe_c)) >= float(req.plx_snr_min)
        else:
            warn.append("没有视差误差列，已忽略视差信噪比条件。")
    if req.max_dist_pc is not None:
        mask &= (1000.0 / plx) <= float(req.max_dist_pc)
    if req.abs_b_min is not None:
        gb = _sky(A(lon_c), A(lat_c), src, "galactic")[1]
        mask &= np.abs(gb) >= float(req.abs_b_min)
    if req.require_rv:
        if rv_c:
            mask &= np.isfinite(A(rv_c))
        else:
            warn.append("没有视向速度列，已忽略“必须有视向速度”。")
    if req.rel_err_max is not None:
        for c in (x, y, z):
            e = err_of(c)
            if c and e:
                v, ev = A(c), A(e)
                known = np.isfinite(v) & np.isfinite(ev) & (v != 0)
                mask &= ~known | (np.abs(ev / v) <= float(req.rel_err_max))

    out = {
        "kind": kind,
        "dim": req.dim,
        "total_rows": total,
        "read_rows": n,
        "plotted": 0,
        "axes": {"x": x, "y": y, "z": z},
        "labels": {},
        "invert_x": False,
        "invert_y": False,
        "outline": None,
        "x": None,
        "y": None,
        "z": None,
        "c": None,
        "s": None,
        "ex": None,
        "ey": None,
        "cat": None,
        "hist": None,
        "grid": None,
        "categories": None,
        "stats": None,
        "warnings": warn,
    }
    if cat_txt is not None:
        vals, cnts = np.unique(cat_txt[cat_txt != ""], return_counts=True)
        out["categories"] = {
            "column": category,
            "values": [[str(vals[i]), int(cnts[i])] for i in np.argsort(-cnts)[:50]],
        }
    if kind == "stats":
        out["stats"] = _stats(A, stat_cols, mask, cat_txt)
        out["plotted"] = int(mask.sum())
        return out

    def lab(c):
        return f"{c} ({unit[c]})" if c and unit.get(c) else (c or "")

    ch = {"x": None, "y": None, "z": None}
    labels = out["labels"]
    if kind == "sky":
        L, B = _sky(A(lon_c), A(lat_c), src, req.frame)
        ax = FRAME_AXES[req.frame]
        if req.dim == "3d":
            rl, rb = np.radians(L), np.radians(B)
            ch = {"x": np.cos(rb) * np.cos(rl), "y": np.cos(rb) * np.sin(rl), "z": np.sin(rb)}
            labels.update({"x": "X", "y": "Y", "z": "Z", "frame": f"{ax[0]} / {ax[1]}"})
        elif req.projection == "cartesian":
            ch = {"x": ((L + 180.0) % 360.0) - 180.0, "y": B, "z": None}
            labels.update({"x": ax[0] + " (°)", "y": ax[1] + " (°)"})
            out["invert_x"] = True
        else:
            px, py = _project(L, B, req.projection)
            ch = {"x": px, "y": py, "z": None}
            out["outline"] = _outline(req.projection)
            labels.update({"x": ax[0] + "（向左增大）", "y": ax[1]})
    elif kind == "space":
        L, B = _sky(A(lon_c), A(lat_c), src, "galactic")
        d = 1000.0 / plx
        rl, rb = np.radians(L), np.radians(B)
        X, Y, Z = d * np.cos(rb) * np.cos(rl), d * np.cos(rb) * np.sin(rl), d * np.sin(rb)
        if req.origin == "galaxy":
            X, Z = X - R0_PC, Z + Z0_PC
            labels.update({"x": "X_GC (pc)", "y": "Y_GC (pc)", "z": "Z_GC (pc)"})
        else:
            labels.update(
                {"x": "X 指向银心 (pc)", "y": "Y 银河旋转方向 (pc)", "z": "Z 银北极方向 (pc)"}
            )
        ch = {"x": X, "y": Y, "z": Z}
    elif kind == "cmd":
        X = A(x) - A(req.color_minus) if req.color_minus else A(x)
        Y = A(y).copy()
        if req.absolute:
            Y = Y + 5.0 * np.log10(plx) - 10.0
        if req.extinction:
            Y = Y - A(req.extinction)
        ch = {"x": X, "y": Y, "z": A(z) if z else None}
        out["invert_y"] = True
        labels.update(
            {
                "x": f"{x} − {req.color_minus}" if req.color_minus else lab(x),
                "y": ("M(" + y + ")" if req.absolute else lab(y))
                + ("，已消光改正" if req.extinction else ""),
                "z": lab(z),
            }
        )
    elif kind == "kinematics":
        pa, pd = A(pmra_c), A(pmdec_c)
        if req.absolute:
            ch = {"x": KV * pa / plx, "y": KV * pd / plx, "z": None}
            labels.update({"x": "v_α (km/s)", "y": "v_δ (km/s)"})
        else:
            ch = {"x": pa, "y": pd, "z": None}
            labels.update({"x": lab(pmra_c), "y": lab(pmdec_c)})
        if req.dim == "3d":
            if rv_c:
                ch["z"] = A(rv_c)
                labels["z"] = lab(rv_c)
            else:
                warn.append("没有视向速度列，三维图只显示自行两个分量。")
    elif kind == "variable":
        P = A(x)
        Z = A(z) if z else None
        if Z is not None and req.absolute:
            Z = Z + 5.0 * np.log10(plx) - 10.0
        ch = {"x": np.log10(np.where(P > 0, P, np.nan)), "y": A(y), "z": Z}
        labels.update(
            {
                "x": f"log {x}",
                "y": lab(y),
                "z": ("M(" + z + ")" if req.absolute else lab(z)) if z else "",
            }
        )
    else:
        ch = {"x": A(x), "y": A(y) if y else None, "z": A(z) if (z and kind == "scatter") else None}
        labels.update({"x": lab(x), "y": lab(y), "z": lab(z)})

    if kind != "sky":
        for flag, key in ((req.log_x, "x"), (req.log_y, "y"), (req.log_z, "z")):
            if flag and ch[key] is not None:
                ch[key] = np.where(ch[key] > 0, np.log10(ch[key]), np.nan)
                labels[key] = "log " + labels.get(key, "")
    for a in ch.values():
        if a is not None:
            mask &= np.isfinite(a)
    C = A(req.color) if req.color else None
    if C is not None and not req.keep_missing_color:
        mask &= np.isfinite(C)
    if req.sigma_clip:
        for a in ch.values():
            if a is None:
                continue
            v = a[mask]
            if v.size > 2:
                med = np.median(v)
                s = 1.4826 * np.median(np.abs(v - med))
                if s > 0:
                    mask &= np.abs(a - med) <= float(req.sigma_clip) * s
    out["plotted"] = int(mask.sum())

    if kind == "hist" and ch["y"] is None:
        v = ch["x"][mask]
        if v.size:
            counts, edges = np.histogram(v, bins=req.bins)
        else:
            counts, edges = np.zeros(req.bins), np.linspace(0, 1, req.bins + 1)
        counts = counts.astype(float)
        if req.cumulative:
            counts = np.cumsum(counts)
        if req.normalize and counts.size and counts.max() > 0:
            counts = counts / (counts[-1] if req.cumulative else counts.sum())
        out["hist"] = {"edges": _out(edges), "counts": _out(counts)}
        return out
    if kind in ("hist", "density") or (kind == "sky" and req.dim == "2d" and req.sky_density):
        xs, ys = ch["x"][mask], ch["y"][mask]
        if xs.size:
            H, xe, ye = np.histogram2d(xs, ys, bins=req.bins)
        else:
            H = np.zeros((req.bins, req.bins))
            xe = ye = np.linspace(0, 1, req.bins + 1)
        if req.normalize and H.sum() > 0:
            H = H / H.sum()
        out["grid"] = {"x_edges": _out(xe), "y_edges": _out(ye), "counts": [_out(r) for r in H]}
        return out
    for key, a in ch.items():
        out[key] = _out(a[mask]) if a is not None else None
    if C is not None:
        out["c"] = _out(C[mask])
        labels["c"] = lab(req.color)
    if req.size:
        out["s"] = _out(A(req.size)[mask])
        labels["s"] = lab(req.size)
    if cat_txt is not None and not req.color:
        out["cat"] = [str(v) for v in cat_txt[mask]]
    if kind == "scatter" and not (req.log_x or req.log_y):
        ex, ey = err_of(x), err_of(y)
        out["ex"] = _out(A(ex)[mask]) if ex else None
        out["ey"] = _out(A(ey)[mask]) if ey else None
    return out
