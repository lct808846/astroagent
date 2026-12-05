"""v78 入库自检：生成模拟 FITS，走完整流程，再验证检索。全程事务回滚。"""

import io
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
from astropy.io import fits
from astropy.io.fits import Header

from astroagent.image_blobstore import LocalBlobStore
from astroagent.image_db import SCHEMA, angular_sep_deg, cone_where
from astroagent.image_ingest import PreviewStore, infer_band, ingest_bytes, inspect_fits

fails = []


def check(name, cond, info=""):
    print(
        ("  OK  " if cond else "  FAIL") + f"  {name}" + (f"  {info}" if info and not cond else "")
    )
    if not cond:
        fails.append(name)


def make_fits(ra=132.83, dec=11.82, n=128, obj="M67", filt="r", wcs=True):
    rng = np.random.default_rng(42)
    data = rng.normal(100, 5, (n, n)).astype(np.float32)
    yy, xx = np.mgrid[0:n, 0:n]
    data += 500 * np.exp(-(((xx - n / 2) ** 2 + (yy - n / 2) ** 2) / (2 * 6.0**2)))
    h = fits.Header()
    h["OBJECT"], h["FILTER"] = obj, filt
    h["TELESCOP"], h["INSTRUME"] = "TestScope-1m", "TestCam"
    h["EXPTIME"], h["AIRMASS"] = 120.0, 1.23
    h["DATE-OBS"] = "2024-03-15T21:30:00"
    h["SURVEY"] = "DemoSurvey"
    if wcs:
        h["CTYPE1"], h["CTYPE2"] = "RA---TAN", "DEC--TAN"
        h["CRVAL1"], h["CRVAL2"] = ra, dec
        h["CRPIX1"], h["CRPIX2"] = n / 2, n / 2
        h["CD1_1"], h["CD2_2"] = -0.000278, 0.000278
        h["CD1_2"], h["CD2_1"] = 0.0, 0.0
    buf = io.BytesIO()
    fits.PrimaryHDU(data=data, header=h).writeto(buf)
    return buf.getvalue()


print("== 1. FITS 解析 ==")
raw = make_fits()
m = inspect_fits(raw)
check("识别目标名", m["target_name"] == "M67", m["target_name"])
check("识别望远镜", m["facility_name"] == "TestScope-1m")
check("识别滤光片", m["em_filter"] == "r")
check("推断波段", m["em_band"] == "Optical", m["em_band"])
check("曝光时间", m["t_exptime"] == 120.0)
check("气团", m["airmass"] == 1.23)
check("图像尺寸", (m["s_xel1"], m["s_xel2"]) == (128, 128))
check("解析观测时间", m["t_min"] is not None and 60380 < m["t_min"] < 60390, str(m["t_min"]))
check("头信息条数合理", 8 <= len(m["fits_header"]) <= 300, str(len(m["fits_header"])))

print("== 2. WCS 足迹 ==")
check("识别出 WCS", m["has_wcs"] is True)
check(
    "中心接近设定值",
    abs(m["s_ra"] - 132.83) < 0.01 and abs(m["s_dec"] - 11.82) < 0.01,
    f"{m['s_ra']},{m['s_dec']}",
)
check(
    "像素尺度约 1 角秒",
    m["s_pixel_scale"] and 0.8 < m["s_pixel_scale"] < 1.2,
    str(m["s_pixel_scale"]),
)
check("四角足迹完整", len(m["corners"]) == 4)
check("半径合理", 0.02 < m["s_radius"] < 0.05, str(m["s_radius"]))
m2 = inspect_fits(make_fits(wcs=False))
check("无 WCS 时不报错", m2["has_wcs"] is False and m2["s_ra"] is None)

print("== 3. 预览图 ==")
check("缩略图为 PNG", m["thumb_png"][:4] == b"\x89PNG")
check("预览图为 PNG", m["preview_png"][:4] == b"\x89PNG")
check("缩略图体积很小", len(m["thumb_png"]) < 120_000, str(len(m["thumb_png"])))

print("== 4. 波段推断 ==")

for f, want in (("J", "Infrared"), ("g", "Optical"), ("u", "UV"), ("W1", "Infrared")):
    check(f"滤光片 {f} -> {want}", infer_band(f, Header()) == want, infer_band(f, Header()))

print("== 5. 完整入库（事务回滚，不留数据） ==")
url = os.environ.get("ASTROAGENT_DATABASE_URL")
if url:
    import psycopg

    with tempfile.TemporaryDirectory() as td:
        store = LocalBlobStore(Path(td) / "blobs", quota=50 * 1024 * 1024)
        previews = PreviewStore(Path(td) / "pv")
        with psycopg.connect(url) as conn:
            r1 = ingest_bytes(
                conn,
                raw,
                "m67_r.fits",
                store=store,
                previews=previews,
                collection="SelfTest",
                created_by="selftest",
            )
            check("入库成功", r1["inserted"] is True)
            check("记录了坐标", r1["s_ra"] is not None)
            r2 = ingest_bytes(conn, raw, "m67_r.fits", store=store, previews=previews)
            check("同一文件不重复入库", r2["inserted"] is False)
            raw2 = make_fits(ra=10.0, dec=-30.0, obj="NGC 253", filt="J")
            ingest_bytes(conn, raw2, "ngc253_J.fits", store=store, previews=previews)
            w, p = cone_where(132.83, 11.82, 0.5)
            rows = conn.execute(
                f"SELECT target_name,s_ra,s_dec FROM {SCHEMA}.images WHERE {w}", p
            ).fetchall()
            hit = [r for r in rows if angular_sep_deg(132.83, 11.82, r[1], r[2]) <= 0.5]
            check("坐标检索命中目标", len(hit) == 1 and hit[0][0] == "M67", str(rows))
            far = conn.execute(
                f"SELECT count(*) FROM {SCHEMA}.images WHERE {cone_where(10.0, -30.0, 0.5)[0]}",
                cone_where(10.0, -30.0, 0.5)[1],
            ).fetchone()[0]
            check("另一天区各自独立", far == 1, str(far))
            n = conn.execute(
                f"SELECT count(*) FROM {SCHEMA}.images WHERE em_band='Infrared'"
            ).fetchone()[0]
            check("按波段筛选", n == 1, str(n))
            check(
                "缩略图可读回",
                previews.get(
                    r1["id"]
                    and conn.execute(
                        f"SELECT thumb_digest FROM {SCHEMA}.images WHERE id=%s", (r1["id"],)
                    ).fetchone()[0],
                    "thumb",
                )
                is not None,
            )
            conn.rollback()
        left = conn if False else None
    print("  （已回滚，数据库中未留下测试数据）")
else:
    print("  跳过（无数据库连接）")

print()
print("全部通过" if not fails else "未通过：" + "、".join(fails))
sys.exit(1 if fails else 0)
