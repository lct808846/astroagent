"""v78 图像入库命令行工具。

上传到本机存储：
    python3 scripts/ingest_image_v78.py /path/to/a.fits
登记已有文件（不复制，适合 TB 级）：
    ASTROAGENT_IMAGE_STORE=external \
    ASTROAGENT_IMAGE_EXTERNAL_ROOTS=/data/fits \
    python3 scripts/ingest_image_v78.py --register /data/fits/a.fits
"""

import argparse
import os
import sys
from pathlib import Path

import psycopg

from astroagent.image_blobstore import build_store
from astroagent.image_ingest import PreviewStore, ingest_bytes

ap = argparse.ArgumentParser()
ap.add_argument("files", nargs="+")
ap.add_argument("--register", action="store_true", help="登记模式，不复制文件")
ap.add_argument("--collection", default="", help="数据集合名称")
ap.add_argument("--calib", type=int, default=2, help="校准级别 0-3")
args = ap.parse_args()

url = os.environ.get("ASTROAGENT_DATABASE_URL")
if not url:
    raise SystemExit("未设置 ASTROAGENT_DATABASE_URL")
store, previews = build_store(), PreviewStore()
ok = fail = 0
with psycopg.connect(url) as conn:
    for f in args.files:
        p = Path(f)
        try:
            res = ingest_bytes(
                conn,
                p.read_bytes(),
                p.name,
                store=store,
                previews=previews,
                register_path=str(p.resolve()) if args.register else None,
                collection=args.collection,
                calib_level=args.calib,
                created_by="cli",
            )
            conn.commit()
            ok += 1
            flag = "已入库" if res["inserted"] else "已存在，跳过"
            print(
                f"  {flag}  {p.name}  {res['size_px'][0]}x{res['size_px'][1]}  "
                f"目标={res['target'] or '-'}  滤光片={res['filter'] or '-'}  "
                f"中心=({res['s_ra']}, {res['s_dec']})  头={res['header_cards']} 条  "
                f"存储={res['mode']}"
            )
        except Exception as exc:
            conn.rollback()
            fail += 1
            print(f"  失败  {p.name}  {type(exc).__name__}: {exc}")
print(f"完成：成功 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
