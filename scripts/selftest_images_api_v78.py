"""v78E-2a 自检：用只挂图像路由的临时应用测试接口，登录依赖被替换为固定用户。
数据库部分在事务内完成，结束时回滚。不经过 IdentityAccess，登录与审计留到真实环境验证。"""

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


def make_fits(ra, dec, obj, filt, seed, n=128):
    rng = np.random.default_rng(seed)
    data = rng.normal(100, 5, (n, n)).astype(np.float32)
    h = fits.Header()
    h["OBJECT"], h["FILTER"], h["TELESCOP"] = obj, filt, "ApiScope"
    h["EXPTIME"], h["DATE-OBS"] = 100.0 + seed, "2024-05-01T20:00:00"
    h["CTYPE1"], h["CTYPE2"] = "RA---TAN", "DEC--TAN"
    h["CRVAL1"], h["CRVAL2"] = ra, dec
    h["CRPIX1"], h["CRPIX2"] = n / 2, n / 2
    h["CD1_1"], h["CD2_2"] = -0.000278, 0.000278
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
Q = "collection=SelfTestAPI"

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
            "A": make_fits(132.83, 11.82, "M67", "r", 1),
            "B": make_fits(10.0, -30.0, "NGC 253", "g", 2),
            "C": make_fits(200.0, 45.0, "PROTECTED", "r", 3),
        }
        ids = {}
        for k, raw in raws.items():
            ids[k] = ingest_bytes(
                conn,
                raw,
                f"{k.lower()}_api.fits",
                store=blobs,
                previews=previews,
                collection="SelfTestAPI",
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

        print("== 1. 检索与参数解析 ==")
        r = c.get(f"{B}/search?{Q}")
        check(
            "检索返回 200 且共 3 张", r.status_code == 200 and r.json()["total"] == 3, r.text[:200]
        )
        check("条目带 can_download", all("can_download" in i for i in r.json()["items"]))
        check(
            "多个取值用逗号分隔",
            c.get(f"{B}/search?collection=SelfTestAPI,Nope").json()["total"] == 3,
        )
        check(
            "重复参数",
            c.get(f"{B}/search?collection=SelfTestAPI&filters=r&filters=g").json()["total"] == 3,
        )
        check("空值被忽略", c.get(f"{B}/search?{Q}&q=").json()["total"] == 3)
        r = c.get(f"{B}/search?{Q}&ra=132.83&dec=11.82&radius=0.1&match=center")
        check(
            "位置检索只命中 M67",
            r.json()["total"] == 1 and r.json()["items"][0]["target_name"] == "M67",
        )
        check("位置检索带距离", r.json()["items"][0]["distance_deg"] is not None)
        check(
            "calib_level 字符串转整数", c.get(f"{B}/search?{Q}&calib_level=2").json()["total"] == 3
        )
        for label, qs in (
            ("未知参数", "bogus=1"),
            ("只给 ra", "ra=10"),
            ("页大小超限", "page_size=1000"),
            ("非法数字", "fov_min=abc"),
        ):
            r = c.get(f"{B}/search?{qs}")
            check(f"{label}返回 422", r.status_code == 422, str(r.status_code))
        check("错误体含错误代码", "image_query_invalid" in c.get(f"{B}/search?bogus=1").text)

        print("== 2. 分面 ==")
        r = c.get(f"{B}/facets?{Q}")
        check("分面返回 200", r.status_code == 200 and r.json()["total"] == 3, r.text[:200])
        check("设施分面", r.json()["facets"]["facility"] == [{"value": "ApiScope", "count": 3}])

        print("== 3. 详情 ==")
        r = c.get(f"{B}/{ids['A']}")
        check(
            "详情 200 且含 FITS 头",
            r.status_code == 200 and r.json()["fits_header"]["OBJECT"] == "M67",
        )
        check("普通用户看不到 locator", "locator" not in r.json())
        CUR["user"] = ADMIN
        check("管理员看到 locator", "locator" in c.get(f"{B}/{ids['A']}").json())
        CUR["user"] = USER
        check("格式错误的 id 返回 404", c.get(f"{B}/not-a-uuid").status_code == 404)
        check(
            "不存在的 id 返回 404",
            c.get(f"{B}/00000000-0000-0000-0000-000000000000").status_code == 404,
        )

        print("== 4. 缩略图与预览 ==")
        for kind in ("thumb", "preview"):
            r = c.get(f"{B}/{ids['A']}/{kind}")
            check(
                f"{kind} 200 且是 PNG",
                r.status_code == 200
                and r.content[:4] == b"\x89PNG"
                and r.headers["content-type"] == "image/png",
            )
            etag = r.headers.get("etag", "")
            check(f"{kind} 带 ETag", etag.startswith('"'))
            r2 = c.get(f"{B}/{ids['A']}/{kind}", headers={"If-None-Match": etag})
            check(f"{kind} 命中缓存返回 304", r2.status_code == 304 and not r2.content)
        check(
            "缩略图不存在的 id 返回 404",
            c.get(f"{B}/00000000-0000-0000-0000-000000000000/thumb").status_code == 404,
        )

        print("== 5. 流式下载与 Range ==")
        raw = raws["A"]
        N = len(raw)
        r = c.get(f"{B}/{ids['A']}/download")
        check("完整下载内容一致", r.status_code == 200 and r.content == raw)
        check("Content-Length 正确", r.headers["content-length"] == str(N))
        check("声明支持 Range", r.headers["accept-ranges"] == "bytes")
        cd = r.headers["content-disposition"]
        check("下载文件名头", cd.startswith("attachment") and "filename*=UTF-8''" in cd, cd)
        r = c.get(f"{B}/{ids['A']}/download", headers={"Range": "bytes=0-99"})
        check(
            "Range 0-99",
            r.status_code == 206
            and r.content == raw[:100]
            and r.headers["content-range"] == f"bytes 0-99/{N}",
        )
        r = c.get(f"{B}/{ids['A']}/download", headers={"Range": "bytes=-50"})
        check("Range 末尾 50 字节", r.status_code == 206 and r.content == raw[-50:])
        r = c.get(f"{B}/{ids['A']}/download", headers={"Range": "bytes=100-"})
        check("Range 100- 到结尾", r.status_code == 206 and r.content == raw[100:])
        r = c.get(f"{B}/{ids['A']}/download", headers={"Range": f"bytes={N + 10}-"})
        check(
            "Range 越界返回 416",
            r.status_code == 416 and r.headers["content-range"] == f"bytes */{N}",
        )
        r = c.get(f"{B}/{ids['A']}/download", headers={"Range": "bytes=0-1,5-6"})
        check("多区间退化为完整文件", r.status_code == 200 and r.content == raw)

        print("== 6. 数据权限 ==")
        r = c.get(f"{B}/{ids['C']}/download")
        check("保护期内普通用户 403", r.status_code == 403 and "image_download_forbidden" in r.text)
        CUR["user"] = ADMIN
        r = c.get(f"{B}/{ids['C']}/download")
        check("保护期内管理员可下载", r.status_code == 200 and r.content == raws["C"])
        CUR["user"] = USER

        print("== 7. 存储方式与归档 ==")
        conn.execute(f"UPDATE {SCHEMA}.images SET store_mode='s3' WHERE id=%s", (ids["B"],))
        check("S3 返回 501", c.get(f"{B}/{ids['B']}/download").status_code == 501)
        conn.execute(f"UPDATE {SCHEMA}.images SET store_mode='external' WHERE id=%s", (ids["B"],))
        check(
            "存储方式与当前启用的不符返回 503", c.get(f"{B}/{ids['B']}/download").status_code == 503
        )
        conn.execute(f"UPDATE {SCHEMA}.images SET archived=true WHERE id=%s", (ids["A"],))
        check("归档后详情 404", c.get(f"{B}/{ids['A']}").status_code == 404)
        check("归档后下载 404", c.get(f"{B}/{ids['A']}/download").status_code == 404)
        check("归档后缩略图 404", c.get(f"{B}/{ids['A']}/thumb").status_code == 404)

        print("== 8. 审计调用 ==")
        acts = {a for a, _ in fake.calls}
        check(
            "检索、分面、详情、下载经过 access()（写审计）",
            {"image_search", "image_facets", "image_detail", "image_download"} <= acts,
            str(acts),
        )
        check(
            "缩略图和预览不写审计",
            not ({"image_thumb", "image_preview"} & acts) and ("quiet", None) in fake.calls,
            str(fake.calls[:3]),
        )
        check(
            "详情与下载记录了目标 id",
            ("image_detail", ids["A"]) in fake.calls and ("image_download", ids["C"]) in fake.calls,
        )
    finally:
        conn.rollback()
print("  （已回滚，数据库中未留下测试数据）")
print()
print("全部通过" if not fails else "未通过：" + "、".join(fails))
sys.exit(1 if fails else 0)
