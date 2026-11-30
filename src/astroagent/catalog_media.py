"""Multimodal FITS inspection, 1D spectrum extraction, and 2D FITS image preview rendering."""

from __future__ import annotations

import io
import math
import re
from datetime import UTC
from pathlib import PurePosixPath
from typing import Any

import numpy as np
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.time import Time
from astropy.visualization import (
    AsinhStretch,
    LinearStretch,
    LogStretch,
    MinMaxInterval,
    PercentileInterval,
    SqrtStretch,
    ZScaleInterval,
)
from astropy.wcs import WCS
from PIL import Image

from astroagent.catalog_schemas import MAX_CATALOG_ROWS, MAX_CATALOG_UPLOAD_BYTES
from astroagent.errors import ServiceError
from astroagent.table_io import (
    ParsedTable,
    inspect_table_bytes,
    parse_table_bytes,
    sha256_hex,
)
from astroagent.table_schemas import TableColumnMeta

MAX_SPECTRUM_PREVIEW_POINTS = 4000
MAX_IMAGE_PREVIEW_DIM = 1400
VALID_BANDS = ("", "optical", "nir", "mir", "fir", "uv", "xray", "radio", "multi", "other")

STANDARD_SPECTRAL_LINES: tuple[dict[str, Any], ...] = (
    {"name": "Lyα", "wavelength_angstrom": 1215.67, "kind": "emission"},
    {"name": "C IV", "wavelength_angstrom": 1549.06, "kind": "emission"},
    {"name": "Mg II", "wavelength_angstrom": 2798.75, "kind": "emission"},
    {"name": "[O II]", "wavelength_angstrom": 3727.09, "kind": "emission"},
    {"name": "Ca II K", "wavelength_angstrom": 3933.66, "kind": "absorption"},
    {"name": "Ca II H", "wavelength_angstrom": 3968.47, "kind": "absorption"},
    {"name": "Hδ", "wavelength_angstrom": 4101.73, "kind": "balmer"},
    {"name": "G-band", "wavelength_angstrom": 4304.40, "kind": "absorption"},
    {"name": "Hγ", "wavelength_angstrom": 4340.47, "kind": "balmer"},
    {"name": "Hβ", "wavelength_angstrom": 4861.33, "kind": "balmer"},
    {"name": "[O III] 4959", "wavelength_angstrom": 4958.91, "kind": "emission"},
    {"name": "[O III] 5007", "wavelength_angstrom": 5006.84, "kind": "emission"},
    {"name": "Mg b", "wavelength_angstrom": 5175.30, "kind": "absorption"},
    {"name": "Na D", "wavelength_angstrom": 5892.90, "kind": "absorption"},
    {"name": "[O I]", "wavelength_angstrom": 6300.30, "kind": "emission"},
    {"name": "[N II] 6548", "wavelength_angstrom": 6548.05, "kind": "emission"},
    {"name": "Hα", "wavelength_angstrom": 6562.80, "kind": "balmer"},
    {"name": "[N II] 6583", "wavelength_angstrom": 6583.45, "kind": "emission"},
    {"name": "[S II] 6716", "wavelength_angstrom": 6716.44, "kind": "emission"},
    {"name": "[S II] 6731", "wavelength_angstrom": 6730.82, "kind": "emission"},
    {"name": "Ca II 8542", "wavelength_angstrom": 8542.09, "kind": "absorption"},
)

_WAVE_COL_RE = re.compile(
    r"^(?:wave(?:length)?|wl|lam(?:bda)?|loglam(?:bda)?|angstrom|spec_wave)$", re.I
)
_FLUX_COL_RE = re.compile(
    r"^(?:flux|flam|f_lambda|fnu|f_nu|intensity|counts|spec|norm_flux|model)$", re.I
)
_ERR_COL_RE = re.compile(r"^(?:flux_?err(?:or)?|err(?:or)?|sigma|uncertainty|ivar|noise)$", re.I)
_RA_COL_RE = re.compile(r"^(?:ra|ra_deg|raj2000|ra_icrs)$", re.I)
_DEC_COL_RE = re.compile(r"^(?:dec|dec_deg|dej2000|dec_icrs)$", re.I)


def _build_lut(anchors: list[tuple[float, tuple[int, int, int]]]) -> np.ndarray:
    xs = np.array([point[0] for point in anchors], dtype=np.float64)
    grid = np.linspace(0.0, 1.0, 256)
    channels = [
        np.clip(
            np.round(np.interp(grid, xs, [point[1][c] for point in anchors])),
            0,
            255,
        ).astype(np.uint8)
        for c in range(3)
    ]
    return np.stack(channels, axis=1)


_COLORMAPS: dict[str, np.ndarray] = {
    "gray": _build_lut([(0.0, (0, 0, 0)), (1.0, (255, 255, 255))]),
    "viridis": _build_lut(
        [
            (0.0, (68, 1, 84)),
            (0.25, (59, 82, 139)),
            (0.5, (33, 145, 140)),
            (0.75, (94, 201, 98)),
            (1.0, (253, 231, 37)),
        ]
    ),
    "magma": _build_lut(
        [
            (0.0, (0, 0, 4)),
            (0.25, (81, 18, 124)),
            (0.5, (183, 55, 121)),
            (0.75, (252, 137, 97)),
            (1.0, (252, 253, 191)),
        ]
    ),
    "inferno": _build_lut(
        [
            (0.0, (0, 0, 4)),
            (0.25, (87, 16, 110)),
            (0.5, (188, 55, 84)),
            (0.75, (249, 142, 9)),
            (1.0, (252, 255, 164)),
        ]
    ),
}


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _clean_text(value: Any, limit: int = 128) -> str:
    if value is None:
        return ""
    text = str(value).replace("\x00", "").strip()
    return text[:limit]


def _extract_header_cards(header: fits.Header, limit: int = 180) -> list[dict[str, str]]:
    cards: list[dict[str, str]] = []
    for card in header.cards:
        key = _clean_text(card.keyword, 32)
        if not key or key in {"", "COMMENT", "HISTORY", "END"}:
            continue
        val_raw = card.value
        if isinstance(val_raw, float) and not math.isfinite(val_raw):
            val_str = "NaN"
        else:
            val_str = _clean_text(val_raw, 200)
        comment = _clean_text(card.comment, 160)
        cards.append({"key": key, "value": val_str, "comment": comment})
        if len(cards) >= limit:
            break
    return cards


def _extract_obs_date_and_mjd(header: fits.Header) -> tuple[str | None, float | None]:
    mjd = _safe_float(header.get("MJD-OBS")) or _safe_float(header.get("MJD"))
    date_raw = _clean_text(header.get("DATE-OBS"), 64)
    collected_on: str | None = None
    if date_raw:
        try:
            parsed = Time(date_raw, format="isot" if "T" in date_raw else "iso")
            dt = parsed.to_datetime(timezone=UTC)
            collected_on = dt.date().isoformat()
            if mjd is None:
                mjd = float(parsed.mjd)
        except Exception:
            match = re.match(r"^(\d{4}-\d{2}-\d{2})", date_raw)
            if match:
                collected_on = match.group(1)
    if collected_on is None and mjd is not None:
        try:
            dt = Time(mjd, format="mjd").to_datetime(timezone=UTC)
            collected_on = dt.date().isoformat()
        except Exception:
            pass
    return collected_on, mjd


def _extract_header_sky(header: fits.Header) -> tuple[float | None, float | None]:
    # Try explicit sky coordinates first; fallback to WCS CRVAL if celestial.
    ra_raw = None
    dec_raw = None
    for key in ("RA", "OBJRA", "PLUG_RA", "RA_OBJ", "RA_TARG", "CRVAL1"):
        if key in header and header.get(key) not in (None, ""):
            ra_raw = header.get(key)
            break
    for key in ("DEC", "OBJDEC", "PLUG_DEC", "DEC_OBJ", "DEC_TARG", "CRVAL2"):
        if key in header and header.get(key) not in (None, ""):
            dec_raw = header.get(key)
            break
    ra_num = _safe_float(ra_raw)
    dec_num = _safe_float(dec_raw)
    if ra_num is not None and dec_num is not None:
        if 0.0 <= ra_num < 360.0 and -90.0 <= dec_num <= 90.0:
            return ra_num, dec_num
        if -360.0 <= ra_num < 0.0 and -90.0 <= dec_num <= 90.0:
            return ra_num % 360.0, dec_num
    if isinstance(ra_raw, str) and isinstance(dec_raw, str):
        try:
            coord = SkyCoord(ra_raw, dec_raw, unit=("hourangle", "deg"), frame="icrs")
            return float(coord.ra.deg) % 360.0, float(coord.dec.deg)
        except Exception:
            try:
                coord = SkyCoord(ra_raw, dec_raw, unit=("deg", "deg"), frame="icrs")
                return float(coord.ra.deg) % 360.0, float(coord.dec.deg)
            except Exception:
                pass
    try:
        wcs = WCS(header).celestial
        if wcs.naxis == 2 and wcs.has_celestial:
            n1 = _safe_float(header.get("NAXIS1")) or 2.0
            n2 = _safe_float(header.get("NAXIS2")) or 2.0
            sky = wcs.pixel_to_world((n1 - 1) / 2.0, (n2 - 1) / 2.0).icrs
            ra_deg = _safe_float(sky.ra.deg)
            dec_deg = _safe_float(sky.dec.deg)
            if ra_deg is not None and dec_deg is not None:
                return ra_deg % 360.0, dec_deg
    except Exception:
        pass
    return None, None


def _infer_band(
    header: fits.Header | None = None,
    wave_min_ang: float | None = None,
    wave_max_ang: float | None = None,
) -> str:
    if wave_min_ang is not None and wave_max_ang is not None and wave_max_ang > wave_min_ang:
        mid = (wave_min_ang + wave_max_ang) / 2.0
        if mid < 3200.0:
            return "uv"
        if mid <= 10500.0:
            return "optical"
        if mid <= 50000.0:
            return "nir"
        if mid <= 300000.0:
            return "mir"
        return "fir"
    if header is not None:
        text = " ".join(
            _clean_text(header.get(k), 64).lower()
            for k in ("FILTER", "FILTER1", "FILTER2", "BAND", "WAVEBAND", "INSTRUME", "TELESCOP")
        )
        if any(tok in text for tok in ("chandra", "xmm", "swift", "xray", "x-ray")):
            return "xray"
        if any(tok in text for tok in ("vla", "alma", "radio", "fast", "ghz", "mhz")):
            return "radio"
        if any(tok in text for tok in ("galex", "fuv", "nuv", "uv")):
            return "uv"
        if any(tok in text for tok in ("2mass", "nir", "j ", "h ", "ks", "nircam", "ir")):
            return "nir"
        if any(tok in text for tok in ("wise", "miri", "spitzer", "mips")):
            return "mir"
        if any(
            tok in text
            for tok in (
                "sdss",
                "lamost",
                "gaia",
                "u ",
                "g ",
                "r ",
                "i ",
                "z ",
                "v ",
                "b ",
                "halpha",
            )
        ):
            return "optical"
    return ""


def compute_sky_footprint(
    coordinates: list[tuple[float | None, float | None]],
) -> tuple[float | None, float | None, float | None]:
    """Compute circular-mean center (RA, Dec in deg) and bounding radius (deg)."""
    valid = [
        (float(ra), float(dec))
        for ra, dec in coordinates
        if ra is not None and dec is not None and math.isfinite(ra) and math.isfinite(dec)
    ]
    if not valid:
        return None, None, None
    ra_rad = np.radians(np.array([item[0] for item in valid], dtype=np.float64))
    dec_rad = np.radians(np.array([item[1] for item in valid], dtype=np.float64))
    mean_ra = math.degrees(
        math.atan2(float(np.mean(np.sin(ra_rad))), float(np.mean(np.cos(ra_rad))))
    )
    mean_ra = mean_ra % 360.0
    mean_dec = float(np.degrees(np.mean(dec_rad)))
    mean_dec = max(-90.0, min(90.0, mean_dec))
    center_ra_rad = math.radians(mean_ra)
    center_dec_rad = math.radians(mean_dec)
    sin_half_ddec = np.sin((dec_rad - center_dec_rad) / 2.0)
    sin_half_dra = np.sin((ra_rad - center_ra_rad) / 2.0)
    a = sin_half_ddec**2 + np.cos(dec_rad) * math.cos(center_dec_rad) * (sin_half_dra**2)
    ang = 2.0 * np.arcsin(np.minimum(1.0, np.sqrt(np.maximum(0.0, a))))
    radius_deg = max(0.01, round(float(np.degrees(np.max(ang))), 4))
    return round(mean_ra, 6), round(mean_dec, 6), min(180.0, radius_deg)


def _wcs_image_summary(header: fits.Header, width: int, height: int) -> dict[str, Any]:
    out: dict[str, Any] = {
        "has_wcs": False,
        "icrs_ra": None,
        "icrs_dec": None,
        "pixel_scale_arcsec": None,
        "fov_width_deg": None,
        "fov_height_deg": None,
        "radius_deg": None,
        "coordinate_frame": None,
        "corners": [],
    }
    try:
        wcs = WCS(header).celestial
        if not wcs.has_celestial or wcs.naxis != 2:
            ra, dec = _extract_header_sky(header)
            out["icrs_ra"] = ra
            out["icrs_dec"] = dec
            return out
        center = wcs.pixel_to_world((width - 1) / 2.0, (height - 1) / 2.0).icrs
        corner_coords = [
            wcs.pixel_to_world(0.0, 0.0).icrs,
            wcs.pixel_to_world(float(width - 1), 0.0).icrs,
            wcs.pixel_to_world(float(width - 1), float(height - 1)).icrs,
            wcs.pixel_to_world(0.0, float(height - 1)).icrs,
        ]
        mid_left = wcs.pixel_to_world(0.0, (height - 1) / 2.0).icrs
        mid_right = wcs.pixel_to_world(float(width - 1), (height - 1) / 2.0).icrs
        mid_bottom = wcs.pixel_to_world((width - 1) / 2.0, 0.0).icrs
        mid_top = wcs.pixel_to_world((width - 1) / 2.0, float(height - 1)).icrs
        fov_w = float(mid_left.separation(mid_right).deg)
        fov_h = float(mid_bottom.separation(mid_top).deg)
        max_sep = max(float(center.separation(c).deg) for c in corner_coords)
        scale_arcsec = (fov_w * 3600.0 / width) if width > 0 and fov_w > 0 else None
        out.update(
            has_wcs=True,
            icrs_ra=_safe_float(center.ra.deg % 360.0),
            icrs_dec=_safe_float(center.dec.deg),
            pixel_scale_arcsec=round(scale_arcsec, 4) if scale_arcsec else None,
            fov_width_deg=round(fov_w, 5) if math.isfinite(fov_w) else None,
            fov_height_deg=round(fov_h, 5) if math.isfinite(fov_h) else None,
            radius_deg=max(0.005, round(max_sep, 5)) if math.isfinite(max_sep) else None,
            coordinate_frame=str(getattr(wcs.wcs, "radesys", "") or "ICRS").upper(),
            corners=[
                {"ra": round(float(c.ra.deg % 360.0), 6), "dec": round(float(c.dec.deg), 6)}
                for c in corner_coords
            ],
        )
    except Exception:
        ra, dec = _extract_header_sky(header)
        out["icrs_ra"] = ra
        out["icrs_dec"] = dec
    return out


def _suggest_spectrum_columns(
    columns: list[TableColumnMeta],
) -> tuple[str | None, str | None, str | None]:
    numeric = [c for c in columns if c.kind in {"number", "integer"}]
    wave_col = next((c.name for c in numeric if _WAVE_COL_RE.match(c.name)), None)
    flux_col = next(
        (c.name for c in numeric if _FLUX_COL_RE.match(c.name) and c.name != wave_col), None
    )
    err_col = next(
        (
            c.name
            for c in numeric
            if _ERR_COL_RE.match(c.name) and c.name not in {wave_col, flux_col}
        ),
        None,
    )
    return wave_col, flux_col, err_col


def _extract_1d_wcs_wavelength(header: fits.Header, n_pix: int) -> tuple[np.ndarray, str] | None:
    crval = _safe_float(header.get("CRVAL1"))
    cdelt = _safe_float(header.get("CDELT1")) or _safe_float(header.get("CD1_1"))
    if crval is None or cdelt is None or cdelt == 0:
        return None
    crpix = _safe_float(header.get("CRPIX1")) or 1.0
    pix = np.arange(n_pix, dtype=np.float64) + 1.0
    vals = crval + (pix - crpix) * cdelt
    dc_flag = header.get("DC-FLAG")
    cunit = _clean_text(header.get("CUNIT1"), 32)
    if dc_flag == 1 or "LOG" in _clean_text(header.get("CTYPE1"), 32).upper():
        vals = np.power(10.0, vals)
        return vals, "Angstrom"
    unit_lower = cunit.lower()
    if unit_lower in {"nm", "nanometer", "nanometers"}:
        vals = vals * 10.0
        return vals, "Angstrom"
    if unit_lower in {"um", "micron", "microns", "micrometer"}:
        vals = vals * 10000.0
        return vals, "Angstrom"
    if unit_lower in {"m", "meter", "meters"}:
        vals = vals * 1e10
        return vals, "Angstrom"
    return vals, (cunit or "Angstrom")


def inspect_asset_bytes(raw: bytes, filename: str) -> dict[str, Any]:
    """Inspect a FITS, ECSV, or CSV file for catalog tables, 1D spectra, or 2D images."""
    if not raw or len(raw) > MAX_CATALOG_UPLOAD_BYTES:
        raise ServiceError(413, "catalog_file_size", "文件须在 25 MiB 以内且不能为空。")
    digest = sha256_hex(raw)
    ext = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    if ext not in {".fits", ".fit", ".fts", ".csv", ".ecsv", ".tsv", ".vot", ".xml", ".votable"}:
        raise ServiceError(
            415, "catalog_format_invalid", "请选择 FITS、ECSV、CSV、TSV 或 VOTable 文件。"
        )

    if ext not in {".fits", ".fit", ".fts"}:
        report = inspect_table_bytes(
            raw, filename, max_rows=MAX_CATALOG_ROWS, max_bytes=MAX_CATALOG_UPLOAD_BYTES
        )
        hdu0 = report.hdus[0] if report.hdus else None
        cols = hdu0.columns if hdu0 else []
        wave_col, flux_col, err_col = _suggest_spectrum_columns(cols)
        has_sky = any(_RA_COL_RE.match(c.name) for c in cols) and any(
            _DEC_COL_RE.match(c.name) for c in cols
        )
        detected = "spectrum" if (wave_col and flux_col and not has_sky) else "catalog"
        return {
            "filename": filename,
            "format": report.format,
            "sha256": digest,
            "size_bytes": len(raw),
            "detected_type": detected,
            "default_hdu_index": report.default_hdu_index,
            "hdus": [h.model_dump(mode="json") for h in report.hdus],
            "image_hdus": [],
            "spectrum_hdus": (
                [
                    {
                        "index": 0,
                        "name": hdu0.name,
                        "kind": "table",
                        "points": hdu0.rows,
                        "wavelength_column": wave_col,
                        "flux_column": flux_col,
                        "error_column": err_col,
                        "wavelength_unit": next(
                            (c.unit or "Angstrom" for c in cols if c.name == wave_col), "Angstrom"
                        ),
                    }
                ]
                if hdu0 and wave_col and flux_col
                else []
            ),
            "warnings": list(report.warnings or []),
            "suggested": {
                "target_name": "",
                "facility": "",
                "band": "",
                "icrs_ra": None,
                "icrs_dec": None,
                "radius_deg": None,
                "obs_mjd": None,
                "collected_on": None,
                "wavelength_column": wave_col,
                "flux_column": flux_col,
                "error_column": err_col,
            },
        }

    # FITS multimodal inspection
    table_report = None
    table_warnings: list[str] = []
    try:
        table_report = inspect_table_bytes(
            raw, filename, max_rows=MAX_CATALOG_ROWS, max_bytes=MAX_CATALOG_UPLOAD_BYTES
        )
        table_warnings.extend(table_report.warnings or [])
    except ServiceError:
        table_report = None

    image_hdus: list[dict[str, Any]] = []
    spectrum_hdus: list[dict[str, Any]] = []
    primary_header: fits.Header | None = None

    try:
        with fits.open(io.BytesIO(raw), memmap=False) as hdul:
            if not hdul:
                raise ServiceError(422, "fits_empty", "FITS 文件不含有效数据单元。")
            primary_header = hdul[0].header
            for idx, hdu in enumerate(hdul):
                hdu_name = _clean_text(getattr(hdu, "name", ""), 64) or f"HDU_{idx}"
                header = hdu.header
                if isinstance(hdu, (fits.PrimaryHDU, fits.ImageHDU, fits.CompImageHDU)):
                    data = hdu.data
                    if data is None:
                        continue
                    shape = tuple(int(dim) for dim in data.shape)
                    # Squeeze trailing/leading length-1 axes logically to detect 1D vs 2D+
                    non_trivial = [dim for dim in shape if dim > 1]
                    if len(non_trivial) == 1 and non_trivial[0] >= 16:
                        wcs_wave = _extract_1d_wcs_wavelength(header, shape[-1])
                        ra, dec = _extract_header_sky(header)
                        spectrum_hdus.append(
                            {
                                "index": idx,
                                "name": hdu_name,
                                "kind": "image_1d",
                                "points": int(shape[-1]),
                                "wavelength_column": None,
                                "flux_column": None,
                                "error_column": None,
                                "wavelength_unit": wcs_wave[1] if wcs_wave else "pixel",
                                "icrs_ra": ra,
                                "icrs_dec": dec,
                            }
                        )
                    elif len(shape) == 2 and shape[0] <= 6 and shape[1] >= 64:
                        wcs_wave = _extract_1d_wcs_wavelength(header, shape[1])
                        if wcs_wave is not None:
                            ra, dec = _extract_header_sky(header)
                            spectrum_hdus.append(
                                {
                                    "index": idx,
                                    "name": hdu_name,
                                    "kind": "image_1d",
                                    "points": int(shape[1]),
                                    "wavelength_column": None,
                                    "flux_column": None,
                                    "error_column": None,
                                    "wavelength_unit": wcs_wave[1],
                                    "icrs_ra": ra,
                                    "icrs_dec": dec,
                                }
                            )
                    elif len(shape) >= 2 and shape[-1] >= 8 and shape[-2] >= 8:
                        height, width = shape[-2], shape[-1]
                        slices = shape[:-2]
                        wcs_info = _wcs_image_summary(header, width, height)
                        image_hdus.append(
                            {
                                "index": idx,
                                "name": hdu_name,
                                "width": width,
                                "height": height,
                                "slices": list(slices),
                                "filter_name": _clean_text(
                                    header.get("FILTER")
                                    or header.get("FILTER1")
                                    or header.get("BAND"),
                                    64,
                                ),
                                "exptime": _safe_float(
                                    header.get("EXPTIME") or header.get("EXPOSURE")
                                ),
                                **wcs_info,
                            }
                        )
                elif isinstance(hdu, (fits.BinTableHDU, fits.TableHDU)) and hdu.data is not None:
                    # Check if BinTable HDU carries a recognizable 1D spectrum
                    cols = []
                    for col in hdu.columns:
                        name = _clean_text(col.name, 64)
                        if name:
                            cols.append(
                                TableColumnMeta(
                                    name=name,
                                    kind="number",
                                    dtype=str(col.format),
                                    unit=_clean_text(col.unit, 32) or None,
                                )
                            )
                    wave_col, flux_col, err_col = _suggest_spectrum_columns(cols)
                    if wave_col and flux_col:
                        ra, dec = _extract_header_sky(header)
                        spectrum_hdus.append(
                            {
                                "index": idx,
                                "name": hdu_name,
                                "kind": "table",
                                "points": int(len(hdu.data)),
                                "wavelength_column": wave_col,
                                "flux_column": flux_col,
                                "error_column": err_col,
                                "wavelength_unit": next(
                                    (c.unit or "Angstrom" for c in cols if c.name == wave_col),
                                    "Angstrom",
                                ),
                                "icrs_ra": ra,
                                "icrs_dec": dec,
                            }
                        )
    except ServiceError:
        raise
    except Exception as exc:
        raise ServiceError(422, "fits_invalid", "无法解析该 FITS 文件，请确认格式完整。") from exc

    table_hdus = [h.model_dump(mode="json") for h in table_report.hdus] if table_report else []
    if not image_hdus and not spectrum_hdus and not any(h["selectable"] for h in table_hdus):
        raise ServiceError(422, "catalog_empty", "文件中未检测到有效的星表、光谱或图像 HDU。")

    # Detection priority: 1D spectrum > 2D image (if no catalog or only image) > catalog table
    has_selectable_table = any(h["selectable"] for h in table_hdus)
    if spectrum_hdus and (
        spectrum_hdus[0]["kind"] == "image_1d"
        or (
            not image_hdus
            and not any(
                _RA_COL_RE.match(c["name"]) for h in table_hdus for c in h.get("columns", [])
            )
        )
    ):
        detected_type = "spectrum"
        default_hdu = spectrum_hdus[0]["index"]
    elif image_hdus and not has_selectable_table:
        detected_type = "image"
        default_hdu = image_hdus[0]["index"]
    elif has_selectable_table:
        detected_type = "catalog"
        default_hdu = table_report.default_hdu_index if table_report else None
    elif image_hdus:
        detected_type = "image"
        default_hdu = image_hdus[0]["index"]
    else:
        detected_type = "spectrum"
        default_hdu = spectrum_hdus[0]["index"]

    ref_header = primary_header or fits.Header()
    if detected_type == "image" and image_hdus:
        with fits.open(io.BytesIO(raw), memmap=False) as hdul:
            ref_header = hdul[image_hdus[0]["index"]].header
    elif detected_type == "spectrum" and spectrum_hdus:
        with fits.open(io.BytesIO(raw), memmap=False) as hdul:
            ref_header = hdul[spectrum_hdus[0]["index"]].header

    collected_on, obs_mjd = _extract_obs_date_and_mjd(ref_header)
    if (collected_on is None or obs_mjd is None) and primary_header is not None:
        c2, m2 = _extract_obs_date_and_mjd(primary_header)
        collected_on = collected_on or c2
        obs_mjd = obs_mjd if obs_mjd is not None else m2

    ra_deg, dec_deg = _extract_header_sky(ref_header)
    if (ra_deg is None or dec_deg is None) and primary_header is not None:
        ra_deg, dec_deg = _extract_header_sky(primary_header)
    radius_deg = image_hdus[0]["radius_deg"] if (detected_type == "image" and image_hdus) else None
    if detected_type == "image" and image_hdus and image_hdus[0]["icrs_ra"] is not None:
        ra_deg = image_hdus[0]["icrs_ra"]
        dec_deg = image_hdus[0]["icrs_dec"]

    facility = _clean_text(
        ref_header.get("TELESCOP")
        or (primary_header.get("TELESCOP") if primary_header else None)
        or "",
        64,
    )
    instrume = _clean_text(
        ref_header.get("INSTRUME")
        or (primary_header.get("INSTRUME") if primary_header else None)
        or "",
        64,
    )
    if facility and instrume and instrume.lower() not in facility.lower():
        facility = f"{facility} / {instrume}"[:128]
    elif not facility:
        facility = instrume

    target_name = _clean_text(
        ref_header.get("OBJECT")
        or (primary_header.get("OBJECT") if primary_header else None)
        or "",
        128,
    )
    first_spec = spectrum_hdus[0] if spectrum_hdus else None

    return {
        "filename": filename,
        "format": "fits",
        "sha256": digest,
        "size_bytes": len(raw),
        "detected_type": detected_type,
        "default_hdu_index": default_hdu,
        "hdus": table_hdus,
        "image_hdus": image_hdus,
        "spectrum_hdus": spectrum_hdus,
        "warnings": table_warnings,
        "suggested": {
            "target_name": target_name,
            "facility": facility,
            "band": _infer_band(ref_header),
            "icrs_ra": ra_deg,
            "icrs_dec": dec_deg,
            "radius_deg": radius_deg,
            "obs_mjd": obs_mjd,
            "collected_on": collected_on,
            "wavelength_column": first_spec["wavelength_column"] if first_spec else None,
            "flux_column": first_spec["flux_column"] if first_spec else None,
            "error_column": first_spec["error_column"] if first_spec else None,
        },
    }


def _downsample_spectrum(
    wave: np.ndarray, flux: np.ndarray, err: np.ndarray | None
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None, bool]:
    if len(wave) <= MAX_SPECTRUM_PREVIEW_POINTS:
        return wave, flux, err, False
    idx = np.linspace(0, len(wave) - 1, MAX_SPECTRUM_PREVIEW_POINTS, dtype=int)
    idx = np.unique(idx)
    return (
        wave[idx],
        flux[idx],
        err[idx] if err is not None else None,
        True,
    )


def prepare_spectrum_version(
    payload, filename: str, raw: bytes
) -> tuple[dict[str, Any], dict[str, Any], tuple[float | None, float | None, float | None]]:
    """Parse a 1D astronomical spectrum for storage and interactive preview."""
    if sha256_hex(raw) != payload.expected_sha256:
        raise ServiceError(409, "catalog_upload_changed", "文件与预检结果不同，请重新检查。")
    ext = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    wave_arr: np.ndarray | None = None
    flux_arr: np.ndarray | None = None
    err_arr: np.ndarray | None = None
    wave_unit = "Angstrom"
    flux_unit = ""
    header_cards: list[dict[str, str]] = []
    warnings: list[str] = []
    ra_deg: float | None = payload.icrs_ra
    dec_deg: float | None = payload.icrs_dec
    obs_mjd: float | None = payload.obs_mjd
    z_val = _safe_float(payload.redshift)
    wave_col_name = payload.wavelength_column or ""
    flux_col_name = payload.flux_column or ""
    hdu_index = payload.hdu_index if payload.hdu_index is not None else 0

    if ext in {".csv", ".ecsv"}:
        parsed = parse_table_bytes(raw, filename)
        file_format = parsed.format
        cols = {col.name: (idx, col) for idx, col in enumerate(parsed.columns)}
        w_auto, f_auto, e_auto = _suggest_spectrum_columns(parsed.columns)
        wave_col_name = payload.wavelength_column or w_auto or ""
        flux_col_name = payload.flux_column or f_auto or ""
        err_col_name = payload.error_column or e_auto
        if wave_col_name not in cols or flux_col_name not in cols:
            raise ServiceError(422, "catalog_spectrum_columns", "请指定光谱的波长列和流量列。")
        w_idx, w_meta = cols[wave_col_name]
        f_idx, f_meta = cols[flux_col_name]
        e_idx = cols[err_col_name][0] if err_col_name and err_col_name in cols else None
        wave_unit = w_meta.unit or (
            "log10(Angstrom)" if "log" in wave_col_name.lower() else "Angstrom"
        )
        flux_unit = f_meta.unit or ""
        w_list: list[float] = []
        f_list: list[float] = []
        e_list: list[float] = []
        for row in parsed.rows:
            w_num = _safe_float(row[w_idx])
            f_num = _safe_float(row[f_idx])
            if w_num is None or f_num is None:
                continue
            w_list.append(w_num)
            f_list.append(f_num)
            if e_idx is not None:
                e_num = _safe_float(row[e_idx])
                e_list.append(e_num if e_num is not None else math.nan)
        wave_arr = np.array(w_list, dtype=np.float64)
        flux_arr = np.array(f_list, dtype=np.float64)
        if "log" in wave_col_name.lower():
            wave_arr = np.power(10.0, wave_arr)
            wave_unit = "Angstrom"
        if e_idx is not None and len(e_list) == len(w_list):
            err_arr = np.array(e_list, dtype=np.float64)
            if err_col_name and "ivar" in err_col_name.lower():
                err_arr = np.where(err_arr > 0, 1.0 / np.sqrt(err_arr), np.nan)
    else:
        file_format = "fits"
        try:
            with fits.open(io.BytesIO(raw), memmap=False) as hdul:
                if hdu_index < 0 or hdu_index >= len(hdul):
                    raise ServiceError(422, "fits_hdu_invalid", "指定的光谱 HDU 索引无效。")
                hdu = hdul[hdu_index]
                header = hdu.header
                header_cards = _extract_header_cards(header)
                if ra_deg is None or dec_deg is None:
                    ra_h, dec_h = _extract_header_sky(header)
                    ra_deg = ra_deg if ra_deg is not None else ra_h
                    dec_deg = dec_deg if dec_deg is not None else dec_h
                if obs_mjd is None:
                    _, obs_mjd = _extract_obs_date_and_mjd(header)
                if z_val is None:
                    z_val = _safe_float(header.get("Z")) or _safe_float(header.get("REDSHIFT"))
                if (
                    isinstance(hdu, (fits.PrimaryHDU, fits.ImageHDU, fits.CompImageHDU))
                    and hdu.data is not None
                ):
                    arr = np.asarray(hdu.data, dtype=np.float64)
                    if arr.ndim == 2:
                        flux_arr = arr[0]
                        if arr.shape[0] >= 3:
                            # LAMOST/IRAF multispec convention often packs [flux, ..., err/ivar]
                            cand = arr[2]
                            if np.any(np.isfinite(cand)):
                                err_arr = np.where(cand > 0, 1.0 / np.sqrt(cand), np.nan)
                        warnings.append(
                            f"多行光谱阵列（{arr.shape[0]} 行），已提取第 1 通道主光谱。"
                        )
                    elif arr.ndim == 1:
                        flux_arr = arr
                    else:
                        flux_arr = np.squeeze(arr)
                        if flux_arr.ndim != 1:
                            raise ServiceError(
                                422, "catalog_spectrum_shape", "该 HDU 不是有效的一维光谱。"
                            )
                    disp = _extract_1d_wcs_wavelength(header, len(flux_arr))
                    if disp is None:
                        wave_arr = np.arange(1, len(flux_arr) + 1, dtype=np.float64)
                        wave_unit = "pixel"
                        warnings.append("FITS Header 缺少波长色散定标，当前横轴以像素序号展示。")
                    else:
                        wave_arr, wave_unit = disp
                    flux_unit = _clean_text(header.get("BUNIT"), 32)
                elif isinstance(hdu, (fits.BinTableHDU, fits.TableHDU)) and hdu.data is not None:
                    cols = [
                        TableColumnMeta(
                            name=_clean_text(c.name, 64),
                            kind="number",
                            dtype=str(c.format),
                            unit=_clean_text(c.unit, 32) or None,
                        )
                        for c in hdu.columns
                        if _clean_text(c.name, 64)
                    ]
                    w_auto, f_auto, e_auto = _suggest_spectrum_columns(cols)
                    wave_col_name = payload.wavelength_column or w_auto or ""
                    flux_col_name = payload.flux_column or f_auto or ""
                    err_col_name = payload.error_column or e_auto
                    names = {c.name for c in cols}
                    if wave_col_name not in names or flux_col_name not in names:
                        raise ServiceError(
                            422, "catalog_spectrum_columns", "未能在光谱表中找到波长列与流量列。"
                        )
                    wave_arr = np.asarray(hdu.data[wave_col_name], dtype=np.float64).ravel()
                    flux_arr = np.asarray(hdu.data[flux_col_name], dtype=np.float64).ravel()
                    if "log" in wave_col_name.lower():
                        wave_arr = np.power(10.0, wave_arr)
                        wave_unit = "Angstrom"
                    else:
                        wave_unit = next(
                            (c.unit or "Angstrom" for c in cols if c.name == wave_col_name),
                            "Angstrom",
                        )
                    flux_unit = next((c.unit or "" for c in cols if c.name == flux_col_name), "")
                    if err_col_name and err_col_name in names:
                        raw_err = np.asarray(hdu.data[err_col_name], dtype=np.float64).ravel()
                        if "ivar" in err_col_name.lower():
                            err_arr = np.where(raw_err > 0, 1.0 / np.sqrt(raw_err), np.nan)
                        else:
                            err_arr = np.abs(raw_err)
                else:
                    raise ServiceError(422, "catalog_spectrum_empty", "选定 HDU 不含光谱数据。")
        except ServiceError:
            raise
        except Exception as exc:
            raise ServiceError(
                422, "catalog_spectrum_parse_error", "无法读取一维光谱数据。"
            ) from exc

    if wave_arr is None or flux_arr is None or len(wave_arr) != len(flux_arr):
        raise ServiceError(422, "catalog_spectrum_invalid", "波长数组与流量数组长度不匹配。")

    mask = np.isfinite(wave_arr) & np.isfinite(flux_arr)
    wave_arr = wave_arr[mask]
    flux_arr = flux_arr[mask]
    if err_arr is not None:
        err_arr = err_arr[mask]
    if len(wave_arr) < 8:
        raise ServiceError(422, "catalog_spectrum_too_short", "有效光谱采样点不足 8 个。")

    order = np.argsort(wave_arr)
    wave_arr = wave_arr[order]
    flux_arr = flux_arr[order]
    if err_arr is not None:
        err_arr = err_arr[order]

    total_points = int(len(wave_arr))
    snr_median: float | None = None
    if err_arr is not None:
        valid_snr = (err_arr > 0) & np.isfinite(err_arr)
        if np.any(valid_snr):
            snr_vals = np.abs(flux_arr[valid_snr]) / err_arr[valid_snr]
            snr_median = round(float(np.median(snr_vals)), 2)

    wave_ds, flux_ds, err_ds, downsampled = _downsample_spectrum(wave_arr, flux_arr, err_arr)
    if downsampled:
        warnings.append(
            f"原光谱共 {total_points} 个采样点，"
            f"在线交互视图已等距降采样至 {len(wave_ds)} 点，原始文件保持完整。"
        )

    w_min = float(wave_arr[0])
    w_max = float(wave_arr[-1])
    spectrum_meta = {
        "point_count": total_points,
        "preview_points": int(len(wave_ds)),
        "downsampled": downsampled,
        "wavelength_min": round(w_min, 4),
        "wavelength_max": round(w_max, 4),
        "wavelength_unit": wave_unit,
        "flux_unit": flux_unit,
        "flux_min": float(np.min(flux_arr)),
        "flux_max": float(np.max(flux_arr)),
        "flux_median": float(np.median(flux_arr)),
        "redshift": round(z_val, 6) if z_val is not None else None,
        "snr_median": snr_median,
        "wavelength_column": wave_col_name or None,
        "flux_column": flux_col_name or None,
    }
    metadata: dict[str, Any] = {
        "institution": payload.institution,
        "source_table": payload.source_table,
        "citation": payload.citation,
        "source_url": str(payload.source_url) if payload.source_url else None,
        "collected_on": payload.collected_on.isoformat(),
        "coverage": payload.coverage,
        "source_id_column": payload.source_id_column or "",
        "coordinates": None,
        "filename": filename,
        "format": file_format,
        "row_count": total_points,
        "columns": [],
        "coordinate_frame": "ICRS" if ra_deg is not None and dec_deg is not None else None,
        "reference_epoch": None,
        "warnings": warnings,
        "hdu_index": hdu_index,
        "spectrum_meta": spectrum_meta,
        "header_cards": header_cards[:120],
    }
    preview_payload: dict[str, Any] = {
        "wavelength": [round(float(v), 5) for v in wave_ds],
        "flux": [float(v) for v in flux_ds],
        "error": (
            [None if not math.isfinite(float(v)) else float(v) for v in err_ds]
            if err_ds is not None
            else None
        ),
        "wavelength_unit": wave_unit,
        "flux_unit": flux_unit,
        "redshift": spectrum_meta["redshift"],
        "header_cards": header_cards,
    }
    return (
        metadata,
        preview_payload,
        (
            ra_deg,
            dec_deg,
            payload.radius_deg or 0.05 if ra_deg is not None and dec_deg is not None else None,
        ),
    )


def spectrum_preview_to_parsed_table(detail, preview: dict[str, Any]) -> ParsedTable:
    """Convert stored spectrum preview arrays into a project-compatible ECSV ParsedTable."""
    wave = preview.get("wavelength") or []
    flux = preview.get("flux") or []
    err = preview.get("error")
    w_unit = preview.get("wavelength_unit") or "Angstrom"
    f_unit = preview.get("flux_unit") or None
    columns = [
        TableColumnMeta(name="wavelength", kind="number", dtype="float64", unit=w_unit),
        TableColumnMeta(name="flux", kind="number", dtype="float64", unit=f_unit),
    ]
    rows: list[list[str | None]] = []
    has_err = isinstance(err, list) and len(err) == len(wave)
    if has_err:
        columns.append(
            TableColumnMeta(name="flux_error", kind="number", dtype="float64", unit=f_unit)
        )
    for i, (w_val, f_val) in enumerate(zip(wave, flux, strict=True)):
        row = [str(w_val), str(f_val)]
        if has_err:
            ev = err[i]
            row.append(None if ev is None else str(ev))
        rows.append(row)
    return ParsedTable(
        columns=columns,
        rows=rows,
        format="ecsv",
        coordinate_frame=detail.data.coordinate_frame,
        warnings=list(detail.data.warnings or []),
    )


def _extract_2d_plane(data: np.ndarray) -> tuple[np.ndarray, list[int]]:
    arr = np.asarray(data, dtype=np.float64)
    extra = list(arr.shape[:-2])
    while arr.ndim > 2:
        arr = arr[0]
    return arr, extra


def prepare_image_version(
    payload, filename: str, raw: bytes
) -> tuple[dict[str, Any], tuple[float | None, float | None, float | None]]:
    """Inspect and extract metadata/WCS for a 2D FITS image asset."""
    if sha256_hex(raw) != payload.expected_sha256:
        raise ServiceError(409, "catalog_upload_changed", "文件与预检结果不同，请重新检查。")
    ext = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    if ext not in {".fits", ".fit", ".fts"}:
        raise ServiceError(
            415, "catalog_image_format", "图像数据请上传标准 FITS 文件（.fits / .fit）。"
        )
    hdu_index = payload.hdu_index if payload.hdu_index is not None else 0
    warnings: list[str] = []
    try:
        with fits.open(io.BytesIO(raw), memmap=False) as hdul:
            if hdu_index < 0 or hdu_index >= len(hdul):
                raise ServiceError(422, "fits_hdu_invalid", "指定的图像 HDU 索引无效。")
            hdu = hdul[hdu_index]
            if (
                not isinstance(hdu, (fits.PrimaryHDU, fits.ImageHDU, fits.CompImageHDU))
                or hdu.data is None
            ):
                # Fallback search if caller left default hdu_index=0 and PrimaryHDU is empty
                fallback = next(
                    (
                        (i, item)
                        for i, item in enumerate(hdul)
                        if isinstance(item, (fits.PrimaryHDU, fits.ImageHDU, fits.CompImageHDU))
                        and item.data is not None
                        and item.data.ndim >= 2
                        and item.data.shape[-1] >= 8
                        and item.data.shape[-2] >= 8
                    ),
                    None,
                )
                if fallback is None:
                    raise ServiceError(422, "fits_image_missing", "FITS 文件中未找到有效二维图像。")
                hdu_index, hdu = fallback
            plane, extra_axes = _extract_2d_plane(hdu.data)
            header = hdu.header
            primary_header = hdul[0].header
    except ServiceError:
        raise
    except Exception as exc:
        raise ServiceError(422, "fits_image_invalid", "无法解析该 FITS 图像。") from exc

    height, width = int(plane.shape[0]), int(plane.shape[1])
    if width < 8 or height < 8:
        raise ServiceError(422, "fits_image_too_small", "图像尺寸过小（需至少 8×8 像素）。")
    if extra_axes:
        warnings.append(f"多维数据立方体（附加维度 {extra_axes}），预览默认展示第 1 切片平面。")

    finite = plane[np.isfinite(plane)]
    if finite.size == 0:
        raise ServiceError(422, "fits_image_nan", "图像像素全部为无效值（NaN/Inf）。")
    stats = {
        "min": round(float(np.min(finite)), 6),
        "max": round(float(np.max(finite)), 6),
        "median": round(float(np.median(finite)), 6),
        "p1": round(float(np.percentile(finite, 1.0)), 6),
        "p99": round(float(np.percentile(finite, 99.0)), 6),
        "nan_fraction": round(1.0 - float(finite.size) / float(plane.size), 4),
    }
    wcs_summary = _wcs_image_summary(header, width, height)
    if not wcs_summary["has_wcs"]:
        warnings.append("图像 Header 未包含完整天球 WCS 投影信息。")

    collected_on, obs_mjd = _extract_obs_date_and_mjd(header)
    if obs_mjd is None:
        _, obs_mjd = _extract_obs_date_and_mjd(primary_header)
    ra_deg = payload.icrs_ra if payload.icrs_ra is not None else wcs_summary["icrs_ra"]
    dec_deg = payload.icrs_dec if payload.icrs_dec is not None else wcs_summary["icrs_dec"]
    radius_deg = payload.radius_deg if payload.radius_deg is not None else wcs_summary["radius_deg"]
    if ra_deg is not None and dec_deg is not None and radius_deg is None:
        radius_deg = 0.25

    filter_name = _clean_text(
        header.get("FILTER") or header.get("FILTER1") or header.get("BAND"), 64
    )
    exptime = _safe_float(header.get("EXPTIME") or header.get("EXPOSURE"))
    header_cards = _extract_header_cards(header)
    image_meta = {
        "width": width,
        "height": height,
        "slices": extra_axes,
        "has_wcs": wcs_summary["has_wcs"],
        "pixel_scale_arcsec": wcs_summary["pixel_scale_arcsec"],
        "fov_width_deg": wcs_summary["fov_width_deg"],
        "fov_height_deg": wcs_summary["fov_height_deg"],
        "corners": wcs_summary["corners"],
        "filter_name": filter_name,
        "exptime": exptime,
        "bunit": _clean_text(header.get("BUNIT"), 32),
        "obs_mjd": round(obs_mjd, 5) if obs_mjd is not None else None,
        "stats": stats,
    }
    metadata: dict[str, Any] = {
        "institution": payload.institution,
        "source_table": payload.source_table,
        "citation": payload.citation,
        "source_url": str(payload.source_url) if payload.source_url else None,
        "collected_on": payload.collected_on.isoformat(),
        "coverage": payload.coverage,
        "source_id_column": "",
        "coordinates": None,
        "filename": filename,
        "format": "fits",
        "row_count": width * height,
        "columns": [],
        "coordinate_frame": wcs_summary["coordinate_frame"],
        "reference_epoch": None,
        "warnings": warnings,
        "hdu_index": hdu_index,
        "image_meta": image_meta,
        "header_cards": header_cards[:120],
    }
    return metadata, (ra_deg, dec_deg, radius_deg)


def render_fits_image_png(
    raw: bytes,
    hdu_index: int | None = None,
    *,
    interval: str = "zscale",
    stretch: str = "asinh",
    cmap: str = "gray",
    invert: bool = False,
) -> bytes:
    """Render a 2D FITS image plane to a display-stretched RGB PNG."""
    with fits.open(io.BytesIO(raw), memmap=False) as hdul:
        idx = 0 if hdu_index is None else int(hdu_index)
        if idx < 0 or idx >= len(hdul) or hdul[idx].data is None:
            idx = next(
                (i for i, item in enumerate(hdul) if item.data is not None and item.data.ndim >= 2),
                0,
            )
        plane, _ = _extract_2d_plane(hdul[idx].data)

    h, w = plane.shape
    step = max(1, math.ceil(max(h, w) / MAX_IMAGE_PREVIEW_DIM))
    if step > 1:
        plane = plane[::step, ::step]

    # Flip vertically for standard astronomical North-up display
    plane = np.array(plane[::-1, :], dtype=np.float64, copy=True)
    finite_mask = np.isfinite(plane)
    if not np.any(finite_mask):
        raise ServiceError(422, "fits_image_nan", "图像不包含有效像素。")
    fill_val = float(np.median(plane[finite_mask]))
    plane[~finite_mask] = fill_val

    try:
        if interval == "minmax":
            vmin, vmax = MinMaxInterval().get_limits(plane)
        elif interval == "p99":
            vmin, vmax = PercentileInterval(99.0).get_limits(plane)
        elif interval == "p995":
            vmin, vmax = PercentileInterval(99.5).get_limits(plane)
        else:
            vmin, vmax = ZScaleInterval().get_limits(plane)
    except Exception:
        vmin, vmax = float(np.min(plane)), float(np.max(plane))

    if not (math.isfinite(vmin) and math.isfinite(vmax)) or vmax <= vmin:
        vmin, vmax = float(np.min(plane)), float(np.max(plane))
    if vmax <= vmin:
        norm = np.zeros_like(plane, dtype=np.float64)
    else:
        norm = np.clip((plane - vmin) / (vmax - vmin), 0.0, 1.0)
        if stretch == "log":
            norm = LogStretch()(norm)
        elif stretch == "sqrt":
            norm = SqrtStretch()(norm)
        elif stretch == "asinh":
            norm = AsinhStretch()(norm)
        else:
            norm = LinearStretch()(norm)
    norm = np.clip(norm, 0.0, 1.0)
    if invert:
        norm = 1.0 - norm

    lut = _COLORMAPS.get(cmap, _COLORMAPS["gray"])
    indices = np.clip(np.round(norm * 255.0), 0, 255).astype(np.uint8)
    rgb = lut[indices]
    img = Image.fromarray(rgb, mode="RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
