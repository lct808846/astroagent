"""v78 自检：存储后端、容量保护、天区分块、球面距离、建表。"""
import io
import hashlib
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/app/src")
from astroagent.image_blobstore import (BlobError, ExternalBlobStore, LocalBlobStore,
                                        build_store, max_upload_bytes)
from astroagent.image_db import angular_sep_deg, sky_tile, tiles_for_cone

fails = []


def check(name, cond, info=""):
    print(("  OK  " if cond else "  FAIL") + f"  {name}" + (f"  {info}" if info and not cond else ""))
    if not cond:
        fails.append(name)


print("== 1. 本机存储 ==")
with tempfile.TemporaryDirectory() as td:
    st = LocalBlobStore(Path(td), quota=1024)
    raw = b"hello-fits" * 10
    dig = hashlib.sha256(raw).hexdigest()
    ref = st.put(io.BytesIO(raw), dig, len(raw))
    check("写入后可读回", st.read(ref) == raw)
    check("路径按摘要前两位分目录", (Path(td) / dig[:2] / dig).is_file())
    ref2 = st.put(io.BytesIO(raw), dig, len(raw))
    check("重复写入不报错且不重复占用", st.usage() == len(raw), f"usage={st.usage()}")
    big = b"x" * 2000
    try:
        st.put(io.BytesIO(big), hashlib.sha256(big).hexdigest(), len(big))
        check("超配额被拒绝", False)
    except BlobError as e:
        check("超配额被拒绝", e.code == "blob_quota_exceeded", e.code)
    st.delete(ref)
    check("删除生效", st.usage() == 0)

print("== 2. 登记模式（TB 级关键） ==")
with tempfile.TemporaryDirectory() as td:
    f = Path(td) / "big.fits"
    f.write_bytes(b"FITS" * 100)
    ext = ExternalBlobStore([Path(td)])
    ref = ext.register(str(f))
    check("登记后可读取", ext.read(ref).startswith(b"FITS"))
    check("不占本机配额", ext.usage() == 0)
    check("删除不动原始文件", (ext.delete(ref) or f.is_file()))
    try:
        ext.register("/etc/passwd")
        check("越界路径被拒绝", False)
    except BlobError as e:
        check("越界路径被拒绝", e.code == "blob_external_forbidden", e.code)

print("== 3. 天区分块与球面距离 ==")
check("同一坐标分块一致", sky_tile(10.0, 20.0) == sky_tile(10.4, 20.4))
check("赤经环绕", sky_tile(359.9, 0.0) != sky_tile(0.1, 0.0))
check("圆心所在分块被覆盖", sky_tile(132.83, 11.82) in tiles_for_cone(132.83, 11.82, 0.05))
near = tiles_for_cone(0.2, 0.0, 1.0)
check("跨赤经 0 度的圆覆盖两侧", sky_tile(359.5, 0.0) in near and sky_tile(0.9, 0.0) in near)
check("高赤纬不漏块", len(tiles_for_cone(10.0, 89.5, 1.0)) >= 360)
check("距离公式正确", abs(angular_sep_deg(0, 0, 0, 1) - 1.0) < 1e-9)
check("小角度稳定", abs(angular_sep_deg(10, 20, 10.001, 20) - 0.001 * 0.93969) < 1e-6)

print("== 4. 配置与默认值 ==")
st = build_store()
check("默认为本机模式", isinstance(st, LocalBlobStore), type(st).__name__)
check("单文件上限 2 GiB", max_upload_bytes() == 2 * 1024 * 1024 * 1024)
print(f"  当前图像目录：{getattr(st, 'root', '-')}")
print(f"  当前占用：{st.usage()} 字节")

print("== 5. 建表 ==")
if os.environ.get("ASTROAGENT_DATABASE_URL"):
    import psycopg
    from astroagent.image_db import SCHEMA, ensure_schema
    with psycopg.connect(os.environ["ASTROAGENT_DATABASE_URL"]) as conn:
        with conn.cursor() as cur:
            cur.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
            cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            ensure_schema(cur)
            ensure_schema(cur)  # 可重复执行
            cur.execute("SELECT count(*) FROM information_schema.columns "
                        f"WHERE table_schema='{SCHEMA}' AND table_name='images'")
            n = cur.fetchone()[0]
        conn.rollback()  # 自检不留痕迹
    check("建表可重复执行", n > 30, f"{n} 个字段")
else:
    print("  跳过（无数据库连接）")

print()
print("全部通过" if not fails else "未通过：" + "、".join(fails))
sys.exit(1 if fails else 0)
