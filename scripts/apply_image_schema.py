"""v78 建表脚本，可重复执行。用法：python3 scripts/apply_image_schema.py"""
import os
import sys

sys.path.insert(0, "/app/src")
import psycopg

from astroagent.image_db import SCHEMA, ensure_schema

url = os.environ.get("ASTROAGENT_DATABASE_URL")
if not url:
    raise SystemExit("未设置 ASTROAGENT_DATABASE_URL")
with psycopg.connect(url) as conn:
    with conn.cursor() as cur:
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        ensure_schema(cur)
    conn.commit()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_schema=%s AND table_name='images'", (SCHEMA,))
        cols = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM pg_indexes WHERE schemaname=%s AND tablename='images'",
                    (SCHEMA,))
        idx = cur.fetchone()[0]
print(f"OK images 表就绪：{cols} 个字段，{idx} 个索引")
