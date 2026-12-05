"""v78E-1 自检：检索服务全部条件。数据库部分在事务内完成，结束时回滚。"""

import io
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import psycopg
from astropy.io import fits
from psycopg.rows import dict_row
from pydantic import ValidationError

from astroagent.image_blobstore import LocalBlobStore
from astroagent.image_db import SCHEMA
from astroagent.image_ingest import PreviewStore, ingest_bytes
from astroagent.image_service import (
    ImageSearch,
    footprint_hits,
    get_image,
    image_facets,
    search_images,
)

fails = []


def check(name, cond, info=""):
    print(
        ("  OK  " if cond else "  FAIL") + f"  {name}" + (f"  {info}" if info and not cond else "")
    )
    if not cond:
        fails.append(name)


def make_fits(ra, dec, obj, filt, tel, exp, date, seeing=None, n=128):
    rng = np.random.default_rng(42)
    data = rng.normal(100, 5, (n, n)).astype(np.float32)
    h = fits.Header()
    h["OBJECT"], h["FILTER"], h["TELESCOP"] = obj, filt, tel
    h["INSTRUME"], h["EXPTIME"], h["AIRMASS"] = "TestCam", exp, 1.2
    h["DATE-OBS"] = date
    if seeing is not None:
        h["SEEING"] = seeing
    h["CTYPE1"], h["CTYPE2"] = "RA---TAN", "DEC--TAN"
    h["CRVAL1"], h["CRVAL2"] = ra, dec
    h["CRPIX1"], h["CRPIX2"] = n / 2, n / 2
    h["CD1_1"], h["CD2_2"] = -0.000278, 0.000278
    h["CD1_2"], h["CD2_1"] = 0.0, 0.0
    buf = io.BytesIO()
    fits.PrimaryHDU(data=data, header=h).writeto(buf)
    return buf.getvalue()


print("== 1. 条件校验 ==")


def bad(**kw):
    try:
        ImageSearch(**kw)
        return False
    except ValidationError:
        return True


check("只给赤经被拒绝", bad(ra=10.0))
check("上下限颠倒被拒绝", bad(fov_min=2, fov_max=1))
check("页大小超限被拒绝", bad(page_size=1000))
check("未知排序被拒绝", bad(sort="bogus"))
check("未知字段被拒绝", bad(nonsense=1))
check("非法 FITS 关键字被拒绝", bad(header_key="a;drop"))
check("header_value 缺 key 被拒绝", bad(header_value="x"))
check("合法条件通过", not bad(ra=10, dec=20, radius=0.5, band=["Optical"], calib_level=[2]))

print("== 2. 足迹几何（不需要数据库） ==")
sq = [(9.468, 19.5), (10.532, 19.5), (10.532, 20.5), (9.468, 20.5)]
check("中心点被覆盖", footprint_hits(sq, 10.0, 20.0, 0.0, "covers"))
check("1 度外的点不被覆盖", not footprint_hits(sq, 10.0, 21.0, 0.0, "covers"))
check("半径 0.6 的圆与之重叠", footprint_hits(sq, 10.0, 21.0, 0.6, "overlaps"))
check("半径 0.4 的圆不重叠", not footprint_hits(sq, 10.0, 21.0, 0.4, "overlaps"))
check(
    "跨赤经 0 度的足迹",
    footprint_hits([(359.5, -0.5), (0.5, -0.5), (0.5, 0.5), (359.5, 0.5)], 0.0, 0.0, 0.0, "covers"),
)

url = os.environ.get("ASTROAGENT_DATABASE_URL")
if not url:
    print("== 数据库部分跳过（无连接） ==")
    sys.exit(1 if fails else 0)


COL = ["SelfTest78E"]


def S(**kw):
    return ImageSearch(collection=COL, **kw)


def names(res):
    return sorted(i["target_name"] for i in res["items"])


specs = {
    "A": dict(
        ra=132.83,
        dec=11.82,
        obj="M67",
        filt="r",
        tel="ScopeA",
        exp=120.0,
        date="2024-03-15T21:30:00",
        seeing=1.2,
    ),
    "B": dict(
        ra=132.83,
        dec=11.82,
        obj="M67",
        filt="J",
        tel="ScopeB",
        exp=60.0,
        date="2023-01-10T20:00:00",
        seeing=2.0,
    ),
    "C": dict(
        ra=10.0,
        dec=-30.0,
        obj="NGC 253",
        filt="g",
        tel="ScopeA",
        exp=300.0,
        date="2024-06-01T22:00:00",
        seeing=1.0,
    ),
    "D": dict(
        ra=359.995,
        dec=0.0,
        obj="WRAP-TEST",
        filt="r",
        tel="ScopeB",
        exp=120.0,
        date="2024-07-01T22:00:00",
        seeing=None,
    ),
    "E": dict(
        ra=10.0,
        dec=89.9,
        obj="POLE-TEST",
        filt="r",
        tel="ScopeA",
        exp=120.0,
        date="2024-08-01T22:00:00",
        seeing=3.0,
    ),
}

with tempfile.TemporaryDirectory() as td, psycopg.connect(url, row_factory=dict_row) as conn:
    store = LocalBlobStore(Path(td) / "blobs", quota=50 * 1024 * 1024)
    previews = PreviewStore(Path(td) / "pv")
    ids = {}
    for key, s in specs.items():
        raw = make_fits(
            s["ra"], s["dec"], s["obj"], s["filt"], s["tel"], s["exp"], s["date"], s["seeing"]
        )
        r = ingest_bytes(
            conn,
            raw,
            f"{key.lower()}_test.fits",
            store=store,
            previews=previews,
            collection="SelfTest78E",
            created_by="selftest",
        )
        ids[key] = r["id"]
    check("5 张测试图已入库（事务内）", all(ids.values()))

    print("== 3. 位置检索 ==")
    check(
        "center：M67 位置命中 2 张",
        names(search_images(conn, S(ra=132.83, dec=11.82, radius=0.1, match="center")))
        == ["M67", "M67"],
    )
    check(
        "center：另一天区只命中 NGC 253",
        names(search_images(conn, S(ra=10.0, dec=-30.0, radius=0.1, match="center")))
        == ["NGC 253"],
    )
    check(
        "covers：中心点被覆盖",
        search_images(conn, S(ra=132.83, dec=11.82, match="covers"))["total"] == 2,
    )
    check(
        "covers：图像外 0.03 度不被覆盖",
        search_images(conn, S(ra=132.83, dec=11.85, match="covers"))["total"] == 0,
    )
    check(
        "overlaps：半径 0.02 与图像边缘重叠",
        search_images(conn, S(ra=132.83, dec=11.85, radius=0.02, match="overlaps"))["total"] == 2,
    )
    check(
        "overlaps：半径 0.005 不重叠",
        search_images(conn, S(ra=132.83, dec=11.85, radius=0.005, match="overlaps"))["total"] == 0,
    )
    check(
        "赤经环绕：0.005 度处命中 359.995 的图像",
        names(search_images(conn, S(ra=0.005, dec=0.0, radius=0.05, match="center")))
        == ["WRAP-TEST"],
    )
    check(
        "近极点：半径 0.3 命中",
        names(search_images(conn, S(ra=200.0, dec=89.9, radius=0.3, match="center")))
        == ["POLE-TEST"],
    )
    check(
        "近极点：半径 0.1 不命中",
        search_images(conn, S(ra=200.0, dec=89.9, radius=0.1, match="center"))["total"] == 0,
    )
    res = search_images(conn, S(ra=132.83, dec=11.82, radius=90, match="center"))
    dists = [i["distance_deg"] for i in res["items"]]
    check("按距离排序且升序", dists == sorted(dists) and len(dists) == 3, str(dists))
    check("最近的是 M67", [i["target_name"] for i in res["items"][:2]] == ["M67", "M67"])

    print("== 4. 其他检索条件 ==")
    check("波段 Infrared", names(search_images(conn, S(band=["Infrared"]))) == ["M67"])
    check("波段 Optical 共 4 张", search_images(conn, S(band=["Optical"]))["total"] == 4)
    check("滤光片 r 共 3 张", search_images(conn, S(filters=["r"]))["total"] == 3)
    check("曝光 ≥200 只有 NGC 253", names(search_images(conn, S(exptime_min=200))) == ["NGC 253"])
    check(
        "曝光 50–100 只有 J 波段那张",
        names(search_images(conn, S(exptime_min=50, exptime_max=100))) == ["M67"],
    )
    check(
        "观测日期范围",
        names(search_images(conn, S(obs_from="2024-01-01T00:00:00", obs_to="2024-04-01T00:00:00")))
        == ["M67"],
    )
    check("MJD 范围", search_images(conn, S(mjd_min=60380, mjd_max=60390))["total"] == 1)
    check("设施 ScopeA 共 3 张", search_images(conn, S(facility=["ScopeA"]))["total"] == 3)
    check("视宁度 ≤1.5（空值不算）", search_images(conn, S(seeing_max=1.5))["total"] == 2)
    check("文本检索 ngc", names(search_images(conn, S(q="ngc"))) == ["NGC 253"])
    check("文本中的通配符被转义", search_images(conn, S(q="%"))["total"] == 0)
    check(
        "FITS 头：OBJECT=M67",
        search_images(conn, S(header_key="OBJECT", header_value="M67"))["total"] == 2,
    )
    check(
        "FITS 头：只给关键字（存在即可）",
        search_images(conn, S(header_key="AIRMASS"))["total"] == 5,
    )
    check(
        "FITS 头：数值比较 EXPTIME=300",
        search_images(conn, S(header_key="EXPTIME", header_value="300"))["total"] == 1,
    )
    check("像素尺度约 1 角秒", search_images(conn, S(scale_min=0.9, scale_max=1.1))["total"] == 5)
    check("视场上限过滤", search_images(conn, S(fov_max=0.01))["total"] == 0)

    print("== 5. 排序与分页 ==")
    p1 = search_images(conn, S(sort="target_name", order="asc", page_size=2, page=1))
    p2 = search_images(conn, S(sort="target_name", order="asc", page_size=2, page=2))
    p3 = search_images(conn, S(sort="target_name", order="asc", page_size=2, page=3))
    check("总数与页数", p1["total"] == 5 and p1["pages"] == 3)
    check("第 1 页", [i["target_name"] for i in p1["items"]] == ["M67", "M67"])
    check("第 2 页", [i["target_name"] for i in p2["items"]] == ["NGC 253", "POLE-TEST"])
    check("第 3 页", [i["target_name"] for i in p3["items"]] == ["WRAP-TEST"])
    d1 = search_images(conn, S(sort="target_name", order="desc", page_size=1))
    check("降序", d1["items"][0]["target_name"] == "WRAP-TEST")

    print("== 6. 分面统计 ==")
    fac = image_facets(conn, S())
    fmap = {x["value"]: x["count"] for x in fac["facets"]["facility"]}
    check("设施分面计数", fmap == {"ScopeA": 3, "ScopeB": 2}, str(fmap))
    fac2 = image_facets(conn, S(facility=["ScopeA"]))
    check(
        "分面不受自身条件限制",
        {x["value"] for x in fac2["facets"]["facility"]} == {"ScopeA", "ScopeB"},
    )
    check("其他分面受当前条件限制", sum(x["count"] for x in fac2["facets"]["band"]) == 3)
    check(
        "曝光范围",
        fac["ranges"]["t_exptime"]["min"] == 60.0 and fac["ranges"]["t_exptime"]["max"] == 300.0,
    )

    print("== 7. 详情 ==")
    d = get_image(conn, ids["A"], admin=False)
    check("详情含完整 FITS 头", d and d["fits_header"].get("OBJECT") == "M67")
    check("详情含 4 个足迹角点", d and len(d["corners"]) == 4)
    check("非管理员看不到文件位置", d and "locator" not in d)
    check("管理员能看到文件位置", "locator" in get_image(conn, ids["A"], admin=True))
    check("不存在的 id 返回空", get_image(conn, "00000000-0000-0000-0000-000000000000") is None)

    print("== 8. 数据权限与归档 ==")
    conn.execute(
        f"UPDATE {SCHEMA}.images SET data_rights='proprietary', "
        "release_date = now() + interval '1 year' WHERE id=%s",
        (ids["E"],),
    )
    r_user = search_images(conn, S(), admin=False)
    r_admin = search_images(conn, S(), admin=True)
    e_user = next(i for i in r_user["items"] if i["target_name"] == "POLE-TEST")
    e_admin = next(i for i in r_admin["items"] if i["target_name"] == "POLE-TEST")
    check("保护期内：普通用户不可下载", e_user["can_download"] is False)
    check("保护期内：管理员可下载", e_admin["can_download"] is True)
    check("只看可下载：普通用户 4 张", search_images(conn, S(downloadable_only=True))["total"] == 4)
    conn.execute(
        f"UPDATE {SCHEMA}.images SET release_date = now() - interval '1 day' WHERE id=%s",
        (ids["E"],),
    )
    e2 = next(i for i in search_images(conn, S())["items"] if i["target_name"] == "POLE-TEST")
    check("保护期结束后普通用户可下载", e2["can_download"] is True)
    conn.execute(f"UPDATE {SCHEMA}.images SET archived=true WHERE id=%s", (ids["D"],))
    check("归档后普通用户看不到", search_images(conn, S(), admin=False)["total"] == 4)
    check("管理员默认也不显示归档", search_images(conn, S(), admin=True)["total"] == 4)
    check(
        "管理员可选显示归档",
        search_images(conn, S(include_archived=True), admin=True)["total"] == 5,
    )
    check("归档图像详情对普通用户不可见", get_image(conn, ids["D"], admin=False) is None)
    check("归档图像详情对管理员可见", get_image(conn, ids["D"], admin=True) is not None)

    conn.rollback()
print("  （已回滚，数据库中未留下测试数据）")
print()
print("全部通过" if not fails else "未通过：" + "、".join(fails))
sys.exit(1 if fails else 0)
