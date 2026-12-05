"""v78 天文图像元数据表（ObsCore 风格）。

设计要点：
  - 只存元数据，像素数据在 image_blobstore 管理的存储后端中
  - 检索、排序、分页全部只查数据库，不读取文件
  - 坐标检索：天区分块编号 + 边界框粗筛，再做球面距离精筛（不依赖 q3c / pgSphere）
"""

from __future__ import annotations

import math

SCHEMA = "astronomy_catalog"
TILE_DEG = 1.0  # 天区分块边长（度）


def sky_tile(ra_deg: float, dec_deg: float) -> int:
    """把坐标映射为整数分块编号，用于索引粗筛。"""
    ra = float(ra_deg) % 360.0
    dec = max(-90.0, min(90.0, float(dec_deg)))
    row = int((dec + 90.0) // TILE_DEG)
    col = int(ra // TILE_DEG)
    return row * 360 + col


def tiles_for_cone(ra_deg: float, dec_deg: float, radius_deg: float) -> list[int]:
    """返回与检索圆相交的全部分块编号。赤经环绕与高赤纬都已处理。"""
    dec = max(-90.0, min(90.0, float(dec_deg)))
    r = max(0.0, float(radius_deg))
    dec_lo, dec_hi = max(-90.0, dec - r), min(90.0, dec + r)
    cos_d = math.cos(math.radians(min(abs(dec_lo), abs(dec_hi))))
    if cos_d < 1e-6 or r >= 90.0:
        dra = 180.0
    else:
        dra = min(180.0, math.degrees(r / cos_d) + TILE_DEG)
    out: set[int] = set()
    row_lo = int((dec_lo + 90.0) // TILE_DEG)
    row_hi = int((dec_hi + 90.0) // TILE_DEG)
    for row in range(row_lo, row_hi + 1):
        if dra >= 180.0:
            cols = range(0, int(360 / TILE_DEG))
        else:
            c0 = int(((float(ra_deg) - dra) % 360.0) // TILE_DEG)
            n = int(2 * dra // TILE_DEG) + 2
            cols = (((c0 + i) % int(360 / TILE_DEG)) for i in range(n))
        for col in cols:
            out.add(row * 360 + col)
    return sorted(out)


def angular_sep_deg(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    """球面角距离（度），用 haversine 公式，小角度下数值稳定。"""
    p1, p2 = math.radians(dec1), math.radians(dec2)
    dp, dl = p2 - p1, math.radians(ra2 - ra1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return math.degrees(2 * math.asin(min(1.0, math.sqrt(max(0.0, a)))))


DDL = (
    f"""
    CREATE TABLE IF NOT EXISTS {SCHEMA}.images (
        id uuid PRIMARY KEY,
        dataset_id uuid REFERENCES {SCHEMA}.datasets(id) ON DELETE CASCADE,
        -- 文件位置（三种存储模式共用）
        store_mode text NOT NULL DEFAULT 'local'
            CHECK (store_mode IN ('local','s3','external')),
        locator text NOT NULL,
        sha256 text NOT NULL DEFAULT '' CHECK (sha256 = '' OR sha256 ~ '^[0-9a-f]{{64}}$'),
        file_size bigint NOT NULL DEFAULT 0,
        access_format text NOT NULL DEFAULT 'application/fits',
        filename text NOT NULL DEFAULT '',
        -- ObsCore：观测来源
        obs_collection text NOT NULL DEFAULT '',
        obs_id text NOT NULL DEFAULT '',
        facility_name text NOT NULL DEFAULT '',
        instrument_name text NOT NULL DEFAULT '',
        target_name text NOT NULL DEFAULT '',
        dataproduct_type text NOT NULL DEFAULT 'image'
            CHECK (dataproduct_type IN ('image','cube','preview','measurements')),
        calib_level smallint NOT NULL DEFAULT 2
            CHECK (calib_level BETWEEN 0 AND 3),
        -- ObsCore：位置与视场
        s_ra double precision,
        s_dec double precision,
        s_fov double precision,
        s_radius double precision,
        s_resolution double precision,
        s_pixel_scale double precision,
        s_xel1 integer,
        s_xel2 integer,
        s_region jsonb NOT NULL DEFAULT '{{}}'::jsonb,
        sky_tile integer,
        ra_min double precision, ra_max double precision,
        dec_min double precision, dec_max double precision,
        -- ObsCore：时间
        t_min double precision,
        t_max double precision,
        t_exptime double precision,
        obs_date timestamptz,
        -- ObsCore：波段
        em_band text NOT NULL DEFAULT '',
        em_filter text NOT NULL DEFAULT '',
        em_min double precision,
        em_max double precision,
        -- 观测质量
        airmass double precision,
        seeing double precision,
        sky_background double precision,
        -- 访问控制
        data_rights text NOT NULL DEFAULT 'public'
            CHECK (data_rights IN ('public','proprietary','restricted')),
        release_date timestamptz,
        downloadable boolean NOT NULL DEFAULT true,
        -- 预览与原始头
        thumb_digest text NOT NULL DEFAULT '',
        preview_digest text NOT NULL DEFAULT '',
        hdu_index integer NOT NULL DEFAULT 0,
        fits_header jsonb NOT NULL DEFAULT '{{}}'::jsonb,
        extra jsonb NOT NULL DEFAULT '{{}}'::jsonb,
        -- 关联与审计
        linked_catalog_id uuid,
        archived boolean NOT NULL DEFAULT false,
        created_by text NOT NULL DEFAULT '',
        created timestamptz NOT NULL DEFAULT clock_timestamp(),
        updated timestamptz NOT NULL DEFAULT clock_timestamp()
    )
    """,
    f"CREATE INDEX IF NOT EXISTS images_tile ON {SCHEMA}.images(sky_tile)",
    f"CREATE INDEX IF NOT EXISTS images_bbox ON {SCHEMA}.images(dec_min, dec_max, ra_min, ra_max)",
    f"CREATE INDEX IF NOT EXISTS images_time ON {SCHEMA}.images(t_min, t_max)",
    f"CREATE INDEX IF NOT EXISTS images_band ON {SCHEMA}.images(em_band, em_filter)",
    f"CREATE INDEX IF NOT EXISTS images_source "
    f"ON {SCHEMA}.images(obs_collection, facility_name, instrument_name)",
    f"CREATE INDEX IF NOT EXISTS images_product ON {SCHEMA}.images(dataproduct_type, calib_level)",
    f"CREATE INDEX IF NOT EXISTS images_target "
    f"ON {SCHEMA}.images USING gin (target_name public.gin_trgm_ops)",
    f"CREATE INDEX IF NOT EXISTS images_header "
    f"ON {SCHEMA}.images USING gin (fits_header jsonb_path_ops)",
    f"CREATE INDEX IF NOT EXISTS images_live ON {SCHEMA}.images(created DESC) WHERE NOT archived",
    f"CREATE UNIQUE INDEX IF NOT EXISTS images_locator ON {SCHEMA}.images(store_mode, locator)",
)


def ensure_schema(db) -> None:
    """建表与索引，可重复执行。db 为 psycopg 连接或游标。"""
    exec_ = db.execute
    for stmt in DDL:
        exec_(stmt)


def cone_where(ra: float, dec: float, radius: float) -> tuple[str, list]:
    """生成坐标检索的粗筛条件（SQL 片段与参数），精筛在 Python 中完成。"""
    tiles = tiles_for_cone(ra, dec, radius)
    dec_lo, dec_hi = max(-90.0, dec - radius), min(90.0, dec + radius)
    return (
        "sky_tile = ANY(%s) AND dec_max >= %s AND dec_min <= %s",
        [tiles, dec_lo, dec_hi],
    )
