"""v78E-2b 自检：图像裁切接口。沿用 v78E-2a 的挂载方式，事务内灌数据，结束回滚。"""

import io
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import get_args

import numpy as np
import psycopg
from astropy.io import fits
from astropy.wcs import WCS
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from astroagent.api import images as api
from astroagent.api.catalogs import Context
from astroagent.image_blobstore import LocalBlobStore
from astroagent.image_db import SCHEMA
from astroagent.image_ingest import PreviewStore, ingest_bytes
from astroagent.main import app as main_app

fails = []


def check(name, cond, info=""):
    print(
        ("  OK  " if cond else "  FAIL") + f"  {name}" + (f"  {info}" if info and not cond else "")
    )
    if not cond:
        fails.append(name)


url = os.environ.get("ASTROAGENT_DATABASE_URL")
if not url:
    raise SystemExit("未设置 ASTROAGENT_DATABASE_URL，该自检必须连接数据库")


dep = get_args(Context)[1].dependency

SCALE = 0.000278  # deg/px


def make_fits(ra, dec, obj, filt, seed, n=128, wcs=True):
    rng = np.random.default_rng(seed)
    data = rng.normal(100, 5, (n, n)).astype(np.float32)
    h = fits.Header()
    h["OBJECT"], h["FILTER"], h["TELESCOP"] = obj, filt, "ApiScope"
    h["EXPTIME"], h["DATE-OBS"] = 100.0 + seed, "2024-05-01T20:00:00"
    if wcs:
        h["CTYPE1"], h["CTYPE2"] = "RA---TAN", "DEC--TAN"
        h["CRVAL1"], h["CRVAL2"] = ra, dec
        h["CRPIX1"], h["CRPIX2"] = n / 2, n / 2
        h["CD1_1"], h["CD2_2"] = -SCALE, SCALE
        h["CD1_2"], h["CD2_1"] = 0.0, 0.0
    buf = io.BytesIO()
    fits.PrimaryHDU(data=data, header=h).writeto(buf)
    return buf.getvalue()


class FakeStore:
    def __init__(self, conn):
        self.conn, self.calls = conn, []

    @contextmanager
    def access(self, user, action, target=None, version=None, *, timeout="5s"):
        self.calls.append((action, target))
        yield self.conn


CUR = {"user": {"id": "u-normal", "admin": False}}
USER, ADMIN = {"id": "u-normal", "admin": False}, {"id": "u-admin", "admin": True}
RA, DEC = 132.83, 11.82

with tempfile.TemporaryDirectory() as td, psycopg.connect(url, row_factory=dict_row) as conn:
    try:
        blobs = LocalBlobStore(Path(td) / "blobs", quota=50 * 1024 * 1024)
        previews = PreviewStore(Path(td) / "pv")
        api._blobs, api._previews = (lambda: blobs), (lambda: previews)

        @contextmanager
        def fake_quiet(store_, user_):
            store_.calls.append(("quiet", None))
            yield store_.conn

        api._quiet = fake_quiet

        raws = {
            "A": make_fits(RA, DEC, "M67", "r", 1),
            "C": make_fits(200.0, 45.0, "PROTECTED", "r", 3),
            "D": make_fits(0, 0, "NOWCS", "r", 4, wcs=False),
        }
        ids = {}
        for k, raw in raws.items():
            ids[k] = ingest_bytes(
                conn,
                raw,
                f"{k.lower()}_cut.fits",
                store=blobs,
                previews=previews,
                collection="SelfTestCut",
                created_by="selftest",
            )["id"]
        conn.execute(
            f"UPDATE {SCHEMA}.images SET data_rights='proprietary', "
            "release_date = now() + interval '1 year' WHERE id=%s",
            (ids["C"],),
        )
        check("3 张测试图已入库（事务内）", all(ids.values()))

        fake = FakeStore(conn)
        mini = FastAPI()
        mini.exception_handlers.update(main_app.exception_handlers)
        mini.include_router(api.router)
        mini.dependency_overrides[dep] = lambda: (fake, CUR["user"])
        c = TestClient(mini)
        B = "/api/v1/images"
        A = ids["A"]

        print("== 1. 像素框裁切 ==")
        r = c.get(f"{B}/{A}/cutout?x_min=10&y_min=20&x_max=50&y_max=80&format=fits")
        check("像素裁切返回 200", r.status_code == 200, r.text[:200])
        check("内容类型为 fits", r.headers["content-type"] == "application/fits")
        check("带下载文件名", "_cutout.fits" in r.headers.get("content-disposition", ""))
        if r.status_code == 200:
            with fits.open(io.BytesIO(r.content)) as hl:
                cut, ch = hl[0].data, hl[0].header
            check("裁切尺寸正确 (60,40)", cut.shape == (60, 40), str(cut.shape))
            src = WCS(fits.Header.fromstring(fits.open(io.BytesIO(raws["A"]))[0].header.tostring()))
            got = WCS(ch).pixel_to_world(20.0, 30.0)
            want = src.pixel_to_world(30.0, 50.0)
            check(
                "裁切后 WCS 已重算",
                got.separation(want).arcsec < 1.0,
                f'偏差 {got.separation(want).arcsec:.3f}"',
            )

        print("== 2. 天球框裁切 ==")
        r = c.get(f"{B}/{A}/cutout?ra={RA}&dec={DEC}&fov_deg=0.01")
        check("天球裁切返回 200", r.status_code == 200, r.text[:200])
        if r.status_code == 200:
            with fits.open(io.BytesIO(r.content)) as hl:
                shape = hl[0].data.shape
            exp = round(0.01 / SCALE)
            check("尺寸接近 fov/像素比例", abs(shape[0] - exp) <= 2, f"{shape} vs ~{exp}")

        print("== 3. PNG 输出 ==")
        r = c.get(f"{B}/{A}/cutout?x_min=0&y_min=0&x_max=64&y_max=64&format=png")
        check("PNG 返回 200", r.status_code == 200, r.text[:200])
        check("内容类型为 png", r.headers.get("content-type") == "image/png")
        check("PNG magic 正确", r.content[:8] == b"\x89PNG\r\n\x1a\n")
        check("不缓存", "no-store" in r.headers.get("cache-control", ""))

        print("== 4. 参数校验 ==")
        for label, qs in (
            ("两种参数都给", f"x_min=1&y_min=1&x_max=9&y_max=9&ra={RA}&dec={DEC}&fov_deg=0.01"),
            ("两种都不给", ""),
            ("像素框反向", "x_min=50&y_min=50&x_max=10&y_max=10"),
            ("像素框退化", "x_min=10&y_min=10&x_max=10&y_max=50"),
            ("fov 为 0", f"ra={RA}&dec={DEC}&fov_deg=0"),
            ("fov 过大", f"ra={RA}&dec={DEC}&fov_deg=99"),
            ("像素框只给一半", "x_min=1&x_max=9"),
            ("format 非法", "x_min=1&y_min=1&x_max=9&y_max=9&format=jpg"),
        ):
            rr = c.get(f"{B}/{A}/cutout?{qs}")
            check(f"{label} 返回 422", rr.status_code == 422, str(rr.status_code))
        check("错误体含错误代码", "cutout_params_invalid" in c.get(f"{B}/{A}/cutout").text)

        print("== 5. 越界与无 WCS ==")
        r = c.get(f"{B}/{A}/cutout?ra=200&dec=-80&fov_deg=0.01")
        check(
            "完全越界返回 422",
            r.status_code == 422 and "cutout_out_of_bounds" in r.text,
            r.text[:160],
        )
        r = c.get(f"{B}/{A}/cutout?x_min=5000&y_min=5000&x_max=5100&y_max=5100")
        check("像素框越界返回 422", r.status_code == 422, r.text[:160])
        r = c.get(f"{B}/{A}/cutout?x_min=-50&y_min=-50&x_max=20&y_max=20")
        check("负坐标部分重叠可裁出", r.status_code == 200, r.text[:160])
        r = c.get(f"{B}/{ids['D']}/cutout?ra=0&dec=0&fov_deg=0.01")
        check(
            "无 WCS 图天球裁切 422",
            r.status_code == 422 and "wcs_unavailable" in r.text,
            r.text[:160],
        )
        r = c.get(f"{B}/{ids['D']}/cutout?x_min=0&y_min=0&x_max=40&y_max=40")
        check("无 WCS 图像素裁切仍可用", r.status_code == 200, r.text[:160])

        print("== 6. 权限 ==")
        r = c.get(f"{B}/{ids['C']}/cutout?x_min=0&y_min=0&x_max=40&y_max=40")
        check(
            "保护期内普通用户 403",
            r.status_code == 403 and "image_download_forbidden" in r.text,
            r.text[:160],
        )
        CUR["user"] = ADMIN
        r = c.get(f"{B}/{ids['C']}/cutout?x_min=0&y_min=0&x_max=40&y_max=40")
        check("保护期内管理员可裁切", r.status_code == 200, r.text[:160])
        CUR["user"] = USER
        check("走的是 image_download 权限", ("image_download", str(ids["C"])) in fake.calls)
        check(
            "不存在的图 404",
            c.get(
                f"{B}/00000000-0000-0000-0000-000000000000/cutout?x_min=0&y_min=0&x_max=9&y_max=9"
            ).status_code
            == 404,
        )
        # 全站惯例：非法 UUID 与不存在一律 404 image_not_found
        rr = c.get(f"{B}/not-a-uuid/cutout?x_min=0&y_min=0&x_max=9&y_max=9")
        check(
            "非法 UUID 404 且与详情接口一致",
            rr.status_code == 404 and "image_not_found" in rr.text,
            rr.text[:120],
        )

        print("== 7. 归档 ==")
        conn.execute(f"UPDATE {SCHEMA}.images SET archived=true WHERE id=%s", (ids["A"],))
        check(
            "归档后裁切 404",
            c.get(f"{B}/{A}/cutout?x_min=0&y_min=0&x_max=40&y_max=40").status_code == 404,
        )
    finally:
        conn.rollback()

print()
print(f"失败 {len(fails)} 项：{fails}" if fails else "全部通过")
sys.exit(1 if fails else 0)
