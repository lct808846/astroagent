"""Global multimodal astronomy data archive storage, versioned assets, and preview cache."""

import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from psycopg.errors import QueryCanceled
from psycopg.types.json import Jsonb

from astroagent.catalog_media import compute_sky_footprint
from astroagent.catalog_schemas import (
    CatalogDetail,
    CatalogEntry,
    CatalogIndexResponse,
    CatalogPage,
    CatalogVersion,
)
from astroagent.errors import ServiceError
from astroagent.table_io import sha256_hex

DEFAULT_COLLECTION_NAME = "公共天文数据库"

SCHEMA = """
CREATE SCHEMA IF NOT EXISTS astronomy_catalog;
REVOKE ALL ON SCHEMA astronomy_catalog FROM PUBLIC;
CREATE TABLE IF NOT EXISTS astronomy_catalog.groups (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS astronomy_catalog.members (
    group_id uuid NOT NULL REFERENCES astronomy_catalog.groups(id),
    user_id text NOT NULL REFERENCES public.auth_users(id),
    role text NOT NULL CHECK (role IN ('member', 'maintainer')),
    PRIMARY KEY (group_id, user_id)
);
CREATE INDEX IF NOT EXISTS catalog_members_user ON astronomy_catalog.members(user_id);
CREATE TABLE IF NOT EXISTS astronomy_catalog.datasets (
    id uuid PRIMARY KEY,
    group_id uuid NOT NULL REFERENCES astronomy_catalog.groups(id),
    key text NOT NULL,
    name text NOT NULL,
    description text NOT NULL,
    tags text[] NOT NULL,
    latest_version integer NOT NULL DEFAULT 0,
    policy jsonb NOT NULL,
    archived boolean NOT NULL DEFAULT false,
    asset_type text NOT NULL DEFAULT 'catalog'
        CHECK (asset_type IN ('catalog', 'spectrum', 'image')),
    band text NOT NULL DEFAULT '',
    facility text NOT NULL DEFAULT '',
    target_name text NOT NULL DEFAULT '',
    icrs_ra double precision,
    icrs_dec double precision,
    radius_deg double precision,
    obs_mjd double precision,
    UNIQUE (group_id, key)
);
CREATE TABLE IF NOT EXISTS astronomy_catalog.versions (
    dataset_id uuid NOT NULL REFERENCES astronomy_catalog.datasets(id),
    version integer NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    metadata jsonb NOT NULL,
    published_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (dataset_id, version),
    UNIQUE (dataset_id, sha256)
);
CREATE TABLE IF NOT EXISTS astronomy_catalog.rows (
    dataset_id uuid NOT NULL,
    version integer NOT NULL,
    ordinal integer NOT NULL,
    cells jsonb NOT NULL,
    icrs_ra double precision,
    icrs_dec double precision,
    PRIMARY KEY (dataset_id, version, ordinal),
    FOREIGN KEY (dataset_id, version) REFERENCES astronomy_catalog.versions(dataset_id, version)
);
CREATE TABLE IF NOT EXISTS astronomy_catalog.audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor text NOT NULL,
    target uuid,
    version integer,
    action text NOT NULL,
    outcome text NOT NULL,
    at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS astronomy_catalog.metadata (
    revision integer PRIMARY KEY CHECK (revision = 1)
);
INSERT INTO astronomy_catalog.metadata VALUES (1) ON CONFLICT DO NOTHING;
"""

MIGRATION_DDL = (
    """
    CREATE TABLE IF NOT EXISTS astronomy_catalog.tasks (
        id uuid PRIMARY KEY,
        owner text NOT NULL,
        generation integer NOT NULL,
        kind text NOT NULL,
        payload jsonb NOT NULL,
        state text NOT NULL DEFAULT 'queued'
            CHECK (state IN ('queued','running','succeeded','failed')),
        message text NOT NULL DEFAULT '',
        result jsonb NOT NULL DEFAULT '{}'::jsonb,
        created timestamptz NOT NULL DEFAULT clock_timestamp(),
        finished timestamptz
    )
    """,
    "CREATE INDEX IF NOT EXISTS catalog_tasks_queue ON astronomy_catalog.tasks(state, created)",
    """
    CREATE TABLE IF NOT EXISTS astronomy_catalog.resources (
        id uuid PRIMARY KEY,
        title text NOT NULL,
        category text NOT NULL,
        version text NOT NULL,
        description text NOT NULL,
        filename text NOT NULL,
        sha256 text NOT NULL,
        size bigint NOT NULL,
        downloads integer NOT NULL DEFAULT 0,
        created timestamptz NOT NULL DEFAULT clock_timestamp()
    )
    """,
    (
        "ALTER TABLE astronomy_catalog.datasets "
        "ADD COLUMN IF NOT EXISTS asset_type text NOT NULL DEFAULT 'catalog' "
        "CHECK (asset_type IN ('catalog', 'spectrum', 'image'))"
    ),
    "ALTER TABLE astronomy_catalog.datasets ADD COLUMN IF NOT EXISTS band text NOT NULL DEFAULT ''",
    (
        "ALTER TABLE astronomy_catalog.datasets "
        "ADD COLUMN IF NOT EXISTS facility text NOT NULL DEFAULT ''"
    ),
    (
        "ALTER TABLE astronomy_catalog.datasets "
        "ADD COLUMN IF NOT EXISTS target_name text NOT NULL DEFAULT ''"
    ),
    "ALTER TABLE astronomy_catalog.datasets ADD COLUMN IF NOT EXISTS icrs_ra double precision",
    "ALTER TABLE astronomy_catalog.datasets ADD COLUMN IF NOT EXISTS icrs_dec double precision",
    "ALTER TABLE astronomy_catalog.datasets ADD COLUMN IF NOT EXISTS radius_deg double precision",
    "ALTER TABLE astronomy_catalog.datasets ADD COLUMN IF NOT EXISTS obs_mjd double precision",
    "ALTER TABLE astronomy_catalog.datasets ADD COLUMN IF NOT EXISTS display_order integer",
    (
        "CREATE INDEX IF NOT EXISTS catalog_rows_icrs "
        "ON astronomy_catalog.rows(dataset_id, version, icrs_dec, icrs_ra) "
        "WHERE icrs_ra IS NOT NULL"
    ),
    (
        "CREATE INDEX IF NOT EXISTS catalog_rows_sky_box "
        "ON astronomy_catalog.rows USING gist (point(icrs_ra,icrs_dec)) "
        "WHERE icrs_ra IS NOT NULL"
    ),
    (
        "CREATE INDEX IF NOT EXISTS catalog_datasets_facet "
        "ON astronomy_catalog.datasets(asset_type, band, group_id) "
        "WHERE NOT archived"
    ),
    (
        "CREATE INDEX IF NOT EXISTS catalog_datasets_sky "
        "ON astronomy_catalog.datasets(icrs_dec, icrs_ra) "
        "WHERE NOT archived AND icrs_ra IS NOT NULL"
    ),
    (
        "CREATE INDEX IF NOT EXISTS catalog_datasets_tags_gin "
        "ON astronomy_catalog.datasets USING gin (tags) "
        "WHERE NOT archived"
    ),
    (
        "CREATE INDEX IF NOT EXISTS catalog_datasets_facility "
        "ON astronomy_catalog.datasets(facility) "
        "WHERE NOT archived AND facility <> ''"
    ),
)

ENTRY = """
SELECT d.id,d.group_id,g.name AS group_name,d.key,d.name,d.description,d.tags,
       d.latest_version,d.display_order,d.policy,d.asset_type,d.band,d.facility,d.target_name,
       d.icrs_ra,d.icrs_dec,d.radius_deg,d.obs_mjd
FROM astronomy_catalog.datasets d
JOIN astronomy_catalog.groups g ON g.id=d.group_id
"""

SEARCH_HAYSTACK = """
lower(concat_ws(' ', d.key, d.name, d.description, array_to_string(d.tags, ' '),
                d.facility, d.target_name, d.band, g.name,
                CASE d.band
                    WHEN 'optical' THEN '光学 optical visible'
                    WHEN 'nir' THEN '近红外 near-infrared near infrared nir'
                    WHEN 'mir' THEN '中红外 mid-infrared mid infrared mir'
                    WHEN 'fir' THEN '远红外 far-infrared far infrared fir'
                    WHEN 'uv' THEN '紫外 ultraviolet uv'
                    WHEN 'xray' THEN 'x射线 x-ray xray'
                    WHEN 'radio' THEN '射电 radio'
                    WHEN 'multi' THEN '多波段 multi-band multi'
                    ELSE ''
                END))
"""


def _infer_legacy_facets(row: dict) -> tuple[str, str]:
    blob = " ".join(
        str(row.get(k) or "") for k in ("key", "name", "institution", "source_table")
    ).lower()
    facility = str(row.get("institution") or "")[:128]
    band = ""
    if "2mass" in blob:
        facility = "2MASS"
        band = "nir"
    elif "gaia" in blob:
        match = re.search(r"gaia[\s._-]*(e?dr)[\s._-]*(\d+)", blob)
        facility = f"Gaia {match[1].upper()}{match[2]}" if match else "Gaia"
        band = "optical"
    elif "allwise" in blob or "wise" in blob:
        facility = "WISE"
        band = "mir"
    elif "lamost" in blob:
        facility = "LAMOST"
        band = "optical"
    return facility, band


def ensure_catalog_schema(db):
    """Apply idempotent schema extensions and backfill sky footprints for existing catalogs."""
    if not db.execute("SELECT to_regclass('astronomy_catalog.metadata') AS installed").fetchone()[
        "installed"
    ]:
        return
    for statement in MIGRATION_DDL:
        db.execute(statement)
    db.execute(
        "INSERT INTO astronomy_catalog.groups(id, name) VALUES (%s, %s) ON CONFLICT DO NOTHING",
        (uuid4(), DEFAULT_COLLECTION_NAME),
    )
    missing_sky = db.execute(
        "SELECT id, latest_version FROM astronomy_catalog.datasets "
        "WHERE asset_type='catalog' AND icrs_ra IS NULL AND latest_version > 0"
    ).fetchall()
    for dataset in missing_sky:
        coords = db.execute(
            "SELECT icrs_ra, icrs_dec FROM astronomy_catalog.rows "
            "WHERE dataset_id=%s AND version=%s AND icrs_ra IS NOT NULL AND icrs_dec IS NOT NULL",
            (dataset["id"], dataset["latest_version"]),
        ).fetchall()
        ra, dec, radius = compute_sky_footprint(
            [(item["icrs_ra"], item["icrs_dec"]) for item in coords]
        )
        if ra is not None and dec is not None:
            db.execute(
                "UPDATE astronomy_catalog.datasets "
                "SET icrs_ra=%s, icrs_dec=%s, radius_deg=%s WHERE id=%s",
                (ra, dec, radius, dataset["id"]),
            )
    missing_facets = db.execute(
        "SELECT d.id, d.key, d.name, v.metadata->>'institution' AS institution, "
        "v.metadata->>'source_table' AS source_table "
        "FROM astronomy_catalog.datasets d "
        "LEFT JOIN astronomy_catalog.versions v "
        "ON v.dataset_id=d.id AND v.version=d.latest_version "
        "WHERE d.facility='' AND d.latest_version > 0"
    ).fetchall()
    for row in missing_facets:
        facility, band = _infer_legacy_facets(row)
        if facility or band:
            db.execute(
                "UPDATE astronomy_catalog.datasets "
                "SET facility=%s, band=CASE WHEN band='' THEN %s ELSE band END WHERE id=%s",
                (facility, band, row["id"]),
            )


def install_catalog_schema(db):
    db.execute(SCHEMA)
    ensure_catalog_schema(db)


def _not_found(domain_label: str = "天文"):
    return ServiceError(404, "catalog_not_found", f"该{domain_label}数据或分类不存在，或已被归档。")


class CatalogStore:
    def __init__(self, auth_store, data_dir: Path):
        self.auth = auth_store
        self.original_dir = data_dir / "astronomy_catalog" / "originals"
        self.preview_dir = data_dir / "astronomy_catalog" / "previews"
        self.domain_key = "astronomy"
        self.domain_label = "天文"
        self.domain_nav_label = "天文数据库"

    @property
    def _is_astronomy(self) -> bool:
        return self.domain_key == "astronomy"

    @property
    def _table_word(self) -> str:
        return "星表" if self._is_astronomy else "数据表"

    def _not_installed_message(self) -> str:
        if self._is_astronomy:
            return "共享星表数据库等待本机管理员安装。"
        return f"{self.domain_nav_label}等待本机管理员安装。"

    @contextmanager
    def access(self, user, action, target=None, version=None, *, timeout="5s"):
        ready = False
        try:
            with self.auth.connect() as db:
                if not db.execute(
                    "SELECT to_regclass('astronomy_catalog.metadata') AS installed"
                ).fetchone()["installed"]:
                    raise ServiceError(503, "catalog_not_installed", self._not_installed_message())
                ready = True
                db.execute("SELECT set_config('statement_timeout', %s, true)", (timeout,))
                row = db.execute(
                    "SELECT admin FROM public.auth_users WHERE id=%s AND generation=%s "
                    "AND active AND NOT disabled",
                    (user["id"], user["generation"]),
                ).fetchone()
                if not row:
                    raise ServiceError(403, "account_unavailable", "账号暂不可用。")
                user["admin"] = bool(row["admin"])
                yield db
                self.audit(db, user, target, version, action, "ok")
        except (ServiceError, QueryCanceled) as exc:
            if isinstance(exc, QueryCanceled):
                timeout_msg = (
                    "星表操作超时，请缩小查询范围。"
                    if self._is_astronomy
                    else f"{self.domain_nav_label}查询超时，请缩小查询范围。"
                )
                exc = ServiceError(503, "catalog_timeout", timeout_msg, retryable=True)
            if ready:
                with self.auth.connect() as db:
                    self.audit(db, user, target, version, action, exc.error.code)
            raise exc

    @staticmethod
    def audit(db, user, target, version, action, outcome):
        db.execute(
            "INSERT INTO astronomy_catalog.audit(actor,target,version,action,outcome) "
            "VALUES (%s,%s,%s,%s,%s)",
            (user["id"], target, version, action, outcome),
        )

    @staticmethod
    def list(
        db,
        user,
        search,
        page,
        *,
        group_id=None,
        asset_type=None,
        band=None,
        ra_deg=None,
        dec_deg=None,
        radius_deg=None,
        tags=None,
        facility=None,
        target_name=None,
        obs_mjd_min=None,
        obs_mjd_max=None,
        allow_download=False,
        allow_copy=False,
        allow_model_summary=False,
        allow_model_rows=False,
        model_only=False,
        page_size=60,
    ):
        is_admin = bool(user.get("admin"))
        groups = (
            []
            if model_only
            else db.execute(
                "SELECT g.id,g.name,%s AS role "
                "FROM astronomy_catalog.groups g ORDER BY g.name,g.id",
                ("maintainer" if is_admin else "member",),
            ).fetchall()
        )
        type_rows = db.execute(
            "SELECT asset_type, count(*) AS count FROM astronomy_catalog.datasets "
            "WHERE NOT archived AND latest_version > 0 GROUP BY asset_type"
        ).fetchall()
        counts_by_type = {"catalog": 0, "spectrum": 0, "image": 0}
        for row in type_rows:
            counts_by_type[row["asset_type"]] = int(row["count"])

        base_clauses = ["NOT d.archived", "d.latest_version > 0"]
        base_params: list[object] = []
        if model_only:
            base_clauses.append("d.policy->>'allow_model_summary'='true'")
        if group_id is not None:
            base_clauses.append("d.group_id=%s")
            base_params.append(group_id)
        if asset_type:
            base_clauses.append("d.asset_type=%s")
            base_params.append(asset_type)
        if band:
            base_clauses.append("d.band=%s")
            base_params.append(band)
        if ra_deg is not None and dec_deg is not None and radius_deg is not None:
            base_clauses.append(
                "("
                "(d.asset_type='catalog' AND EXISTS ("
                "SELECT 1 FROM astronomy_catalog.rows r "
                "WHERE r.dataset_id=d.id AND r.version=d.latest_version AND r.icrs_ra IS NOT NULL "
                "AND r.icrs_dec BETWEEN %s AND %s "
                "AND power(sin(radians(r.icrs_dec-%s)/2),2) + "
                "cos(radians(r.icrs_dec))*cos(radians(%s))*power(sin(radians(r.icrs_ra-%s)/2),2) "
                "<= power(sin(radians(%s)/2),2))"
                ")"
                " OR ("
                "(d.asset_type<>'catalog' OR NOT EXISTS ("
                "SELECT 1 FROM astronomy_catalog.rows r0 "
                "WHERE r0.dataset_id=d.id AND r0.version=d.latest_version "
                "AND r0.icrs_ra IS NOT NULL"
                "))"
                " AND d.icrs_ra IS NOT NULL AND d.icrs_dec IS NOT NULL AND "
                "power(sin(radians(d.icrs_dec-%s)/2),2) + "
                "cos(radians(d.icrs_dec))*cos(radians(%s))*power(sin(radians(d.icrs_ra-%s)/2),2) "
                "<= power(sin(radians(LEAST(180.0, %s + COALESCE(d.radius_deg, 0.0)))/2),2)"
                ")"
                ")"
            )
            base_params.extend(
                [
                    max(-90.0, dec_deg - radius_deg),
                    min(90.0, dec_deg + radius_deg),
                    dec_deg,
                    dec_deg,
                    ra_deg,
                    radius_deg,
                    dec_deg,
                    dec_deg,
                    ra_deg,
                    radius_deg,
                ]
            )
        # filters-v2: 新增筛选条件
        if tags:
            base_clauses.append("d.tags && %s::text[]")
            base_params.append(list(tags))
        if facility:
            base_clauses.append("d.facility = ANY(%s)")
            base_params.append(list(facility))
        if target_name:
            base_clauses.append("d.target_name ILIKE %s")
            base_params.append(f"%{target_name}%")
        if obs_mjd_min is not None:
            base_clauses.append("d.obs_mjd >= %s")
            base_params.append(obs_mjd_min)
        if obs_mjd_max is not None:
            base_clauses.append("d.obs_mjd <= %s")
            base_params.append(obs_mjd_max)
        if allow_download:
            base_clauses.append("d.policy->>'allow_download'='true'")
        if allow_copy:
            base_clauses.append("d.policy->>'allow_copy'='true'")
        if allow_model_summary:
            base_clauses.append("d.policy->>'allow_model_summary'='true'")
        if allow_model_rows:
            base_clauses.append("d.policy->>'allow_model_rows'='true'")
        tokens = list(
            dict.fromkeys(
                part for part in re.split(r"[\s,，、/|()（）]+", (search or "").strip()) if part
            )
        )[:8]
        clauses = [
            *base_clauses,
            *(f"strpos({SEARCH_HAYSTACK}, lower(%s))>0" for _ in tokens),
        ]
        params: list[object] = [*base_params, *tokens]
        where_sql = " WHERE " + " AND ".join(clauses)
        total_items = db.execute(
            "SELECT count(*) AS count FROM astronomy_catalog.datasets d "
            "JOIN astronomy_catalog.groups g ON g.id=d.group_id" + where_sql,
            params,
        ).fetchone()["count"]
        order = "d.display_order NULLS LAST,d.name,d.id" if group_id else "d.name,d.id"
        order_params: list[object] = []
        if total_items == 0 and len(tokens) > 1:
            or_sql = (
                "(" + " OR ".join(f"strpos({SEARCH_HAYSTACK}, lower(%s))>0" for _ in tokens) + ")"
            )
            where_sql = " WHERE " + " AND ".join([*base_clauses, or_sql])
            params = [*base_params, *tokens]
            total_items = db.execute(
                "SELECT count(*) AS count FROM astronomy_catalog.datasets d "
                "JOIN astronomy_catalog.groups g ON g.id=d.group_id" + where_sql,
                params,
            ).fetchone()["count"]
            if total_items > 0:
                score_sql = (
                    "("
                    + " + ".join(f"(strpos({SEARCH_HAYSTACK}, lower(%s))>0)::int" for _ in tokens)
                    + ") DESC, "
                )
                order = score_sql + order
                order_params = list(tokens)
        rows = db.execute(
            ENTRY + where_sql + " ORDER BY " + order + " LIMIT %s OFFSET %s",
            [*params, *order_params, page_size + 1, (page - 1) * page_size],
        ).fetchall()
        items = [{**row, "can_manage": is_admin} for row in rows[:page_size]]
        return CatalogPage(
            items=items,
            groups=groups,
            has_more=len(rows) > page_size,
            counts_by_type=counts_by_type,
            total_items=int(total_items),
        )

    @staticmethod
    def lightweight_index(db, user, *, group_id=None, asset_type=None, model_only=False):
        """Lightweight catalog tree/tool index without multi-page pagination or
        full metadata (F01)."""
        is_admin = bool(user.get("admin"))
        groups = (
            []
            if model_only
            else db.execute(
                "SELECT g.id,g.name,%s AS role "
                "FROM astronomy_catalog.groups g ORDER BY g.name,g.id",
                ("maintainer" if is_admin else "member",),
            ).fetchall()
        )
        type_rows = db.execute(
            "SELECT asset_type, count(*) AS count FROM astronomy_catalog.datasets "
            "WHERE NOT archived AND latest_version > 0 GROUP BY asset_type"
        ).fetchall()
        counts_by_type = {"catalog": 0, "spectrum": 0, "image": 0}
        for row in type_rows:
            counts_by_type[row["asset_type"]] = int(row["count"])
        clauses = ["NOT d.archived", "d.latest_version > 0"]
        params: list[object] = []
        if model_only:
            clauses.append("d.policy->>'allow_model_summary'='true'")
        if group_id is not None:
            clauses.append("d.group_id=%s")
            params.append(group_id)
        if asset_type is not None:
            clauses.append("d.asset_type=%s")
            params.append(asset_type)
        where_sql = " WHERE " + " AND ".join(clauses)
        order = (
            "d.display_order NULLS LAST, d.name, d.id"
            if group_id
            else "g.name, d.display_order NULLS LAST, d.name, d.id"
        )
        rows = db.execute(
            "SELECT d.id, d.group_id, g.name AS group_name, d.key, d.name, d.asset_type, "
            "d.display_order, d.latest_version, d.band, d.facility, d.target_name, d.tags "
            "FROM astronomy_catalog.datasets d "
            "JOIN astronomy_catalog.groups g ON g.id=d.group_id" + where_sql + " ORDER BY " + order,
            params,
        ).fetchall()
        items = [{**row, "can_manage": is_admin} for row in rows]
        return CatalogIndexResponse(
            items=items,
            groups=groups,
            counts_by_type=counts_by_type,
            total_items=len(items),
        )

    @staticmethod
    def resources(db, *, category=None, limit=250):
        return db.execute(
            "SELECT * FROM astronomy_catalog.resources WHERE (%s::text IS NULL OR category=%s) "
            "ORDER BY category,created DESC LIMIT %s",
            (category, category, limit),
        ).fetchall()

    @staticmethod
    def facets(db):
        tag_rows = db.execute(
            "SELECT DISTINCT unnest(tags) AS tag FROM astronomy_catalog.datasets "
            "WHERE NOT archived AND latest_version > 0 ORDER BY tag"
        ).fetchall()
        facility_rows = db.execute(
            "SELECT DISTINCT facility FROM astronomy_catalog.datasets "
            "WHERE NOT archived AND latest_version > 0 AND facility <> '' "
            "ORDER BY facility"
        ).fetchall()
        return {
            "tags": [r["tag"] for r in tag_rows],
            "facilities": [r["facility"] for r in facility_rows],
        }

    def require_admin(self, db, user):
        row = db.execute(
            "SELECT admin FROM public.auth_users WHERE id=%s AND generation=%s "
            "AND active AND NOT disabled FOR SHARE",
            (user["id"], user["generation"]),
        ).fetchone()
        if not row or not row["admin"]:
            raise ServiceError(
                403, "catalog_admin_required", f"仅系统管理员可维护{self.domain_nav_label}。"
            )

    def ensure_default_group(self, db):
        existing = db.execute(
            "SELECT id FROM astronomy_catalog.groups WHERE name=%s",
            (DEFAULT_COLLECTION_NAME,),
        ).fetchone()
        if existing:
            return existing["id"]
        group_id = uuid4()
        created = db.execute(
            "INSERT INTO astronomy_catalog.groups(id, name) VALUES (%s,%s) "
            "ON CONFLICT (name) DO NOTHING RETURNING id",
            (group_id, DEFAULT_COLLECTION_NAME),
        ).fetchone()
        if created:
            return created["id"]
        return db.execute(
            "SELECT id FROM astronomy_catalog.groups WHERE name=%s",
            (DEFAULT_COLLECTION_NAME,),
        ).fetchone()["id"]

    def create_group(self, db, user, name):
        self.require_admin(db, user)
        group_id = uuid4()
        created = db.execute(
            "INSERT INTO astronomy_catalog.groups(id,name) VALUES (%s,%s) "
            "ON CONFLICT (name) DO NOTHING RETURNING id",
            (group_id, name),
        ).fetchone()
        if not created:
            raise ServiceError(409, "catalog_group_exists", "已存在同名数据专题。")
        self.audit(db, user, group_id, None, "group_created", "ok")
        return {"id": group_id, "name": name, "role": "maintainer"}

    def rename_group(self, db, user, group_id, name):
        self.require_admin(db, user)
        default = db.execute(
            "SELECT id FROM astronomy_catalog.groups WHERE name=%s", (DEFAULT_COLLECTION_NAME,)
        ).fetchone()
        if default and default["id"] == group_id:
            raise ServiceError(422, "catalog_default_category", "未分类为系统保留入口。")
        conflict = db.execute(
            "SELECT 1 FROM astronomy_catalog.groups WHERE name=%s AND id<>%s",
            (name, group_id),
        ).fetchone()
        if conflict:
            raise ServiceError(409, "catalog_group_exists", "已存在同名数据专题。")
        updated = db.execute(
            "UPDATE astronomy_catalog.groups SET name=%s WHERE id=%s RETURNING id,name",
            (name, group_id),
        ).fetchone()
        if not updated:
            raise _not_found(self.domain_label)
        self.audit(db, user, group_id, None, "group_renamed", "ok")
        return {"id": updated["id"], "name": updated["name"], "role": "maintainer"}

    def delete_group(self, db, user, group_id):
        self.require_admin(db, user)
        default = db.execute(
            "SELECT id FROM astronomy_catalog.groups WHERE name=%s", (DEFAULT_COLLECTION_NAME,)
        ).fetchone()
        if default and default["id"] == group_id:
            raise ServiceError(422, "catalog_default_category", "未分类为系统保留入口。")
        has_datasets = db.execute(
            "SELECT 1 FROM astronomy_catalog.datasets WHERE group_id=%s LIMIT 1",
            (group_id,),
        ).fetchone()
        if has_datasets:
            msg = (
                "该专题下仍有天文数据或归档版本记录，为保护科研溯源暂不允许删除非空专题。"
                if self._is_astronomy
                else f"该专题下仍有{self.domain_label}数据或归档版本记录，"
                "为保护数据溯源暂不允许删除非空专题。"
            )
            raise ServiceError(409, "catalog_group_not_empty", msg)
        db.execute("DELETE FROM astronomy_catalog.members WHERE group_id=%s", (group_id,))
        deleted = db.execute(
            "DELETE FROM astronomy_catalog.groups WHERE id=%s RETURNING id",
            (group_id,),
        ).fetchone()
        if not deleted:
            raise _not_found(self.domain_label)
        self.audit(db, user, group_id, None, "group_deleted", "ok")

    def entry(self, db, user, catalog_id, *, lock=True):
        row = db.execute(
            ENTRY + " WHERE d.id=%s AND NOT d.archived "
            "AND d.latest_version>0" + (" FOR SHARE OF d" if lock else ""),
            (catalog_id,),
        ).fetchone()
        if not row:
            raise _not_found(self.domain_label)
        return CatalogEntry.model_validate({**row, "can_manage": bool(user.get("admin"))})

    def detail(self, db, user, catalog_id, version=None):
        entry = self.entry(db, user, catalog_id)
        version = entry.latest_version if version is None else version
        row = db.execute(
            "SELECT version,sha256,metadata,published_at FROM astronomy_catalog.versions "
            "WHERE dataset_id=%s AND version=%s",
            (catalog_id, version),
        ).fetchone()
        if not row:
            raise _not_found(self.domain_label)
        versions = db.execute(
            "SELECT version FROM astronomy_catalog.versions "
            "WHERE dataset_id=%s ORDER BY version DESC",
            (catalog_id,),
        ).fetchall()
        data = CatalogVersion(**row.pop("metadata"), **row)
        return CatalogDetail(
            entry=entry, data=data, versions=[item["version"] for item in versions]
        )

    def change_policy(self, db, user, catalog_id, policy):
        self._maintain_dataset(db, user, catalog_id)
        db.execute(
            "UPDATE astronomy_catalog.datasets SET policy=%s WHERE id=%s",
            (Jsonb(policy.model_dump()), catalog_id),
        )
        return self.detail(db, user, catalog_id)

    def update_metadata(self, db, user, catalog_id, payload):
        self._maintain_dataset(db, user, catalog_id)
        fields = []
        values: list[object] = []
        if "group_id" in payload.model_fields_set:
            group_id = payload.group_id or self.ensure_default_group(db)
            if not db.execute(
                "SELECT 1 FROM astronomy_catalog.groups WHERE id=%s", (group_id,)
            ).fetchone():
                raise ServiceError(404, "catalog_group_not_found", "目标数据专题不存在。")
            if db.execute(
                "SELECT 1 FROM astronomy_catalog.datasets target "
                "JOIN astronomy_catalog.datasets source ON source.key=target.key "
                "WHERE source.id=%s AND target.group_id=%s AND target.id<>source.id",
                (catalog_id, group_id),
            ).fetchone():
                raise ServiceError(
                    409,
                    "catalog_category_key_conflict",
                    f"目标分类已有使用相同查询名称的{self._table_word}。",
                )
            fields.append("group_id=%s")
            values.append(group_id)
            fields.append(
                "display_order=CASE WHEN group_id IS DISTINCT FROM %s "
                "THEN NULL ELSE display_order END"
            )
            values.append(group_id)
        if payload.name is not None:
            fields.append("name=%s")
            values.append(payload.name)
        if payload.description is not None:
            fields.append("description=%s")
            values.append(payload.description)
        if payload.tags is not None:
            fields.append("tags=%s")
            values.append(list(dict.fromkeys(payload.tags)))
        if payload.band is not None:
            fields.append("band=%s")
            values.append(payload.band)
        if payload.facility is not None:
            fields.append("facility=%s")
            values.append(payload.facility)
        if payload.target_name is not None:
            fields.append("target_name=%s")
            values.append(payload.target_name)
        if payload.icrs_ra is not None and payload.icrs_dec is not None:
            fields.extend(["icrs_ra=%s", "icrs_dec=%s"])
            values.extend([payload.icrs_ra, payload.icrs_dec])
        if payload.radius_deg is not None:
            fields.append("radius_deg=%s")
            values.append(payload.radius_deg)
        if fields:
            values.append(catalog_id)
            db.execute(
                f"UPDATE astronomy_catalog.datasets SET {', '.join(fields)} WHERE id=%s",
                values,
            )
            self.audit(db, user, catalog_id, None, "metadata_updated", "ok")
        return self.detail(db, user, catalog_id)

    def reorder(self, db, user, catalog_id, payload):
        self.require_admin(db, user)
        catalog = self.entry(db, user, catalog_id, lock=False)
        anchor = self.entry(db, user, payload.anchor_id, lock=False) if payload.anchor_id else None
        group_id = anchor.group_id if anchor else payload.group_id
        if anchor and anchor.id == catalog_id:
            return
        if catalog.asset_type != "catalog" or (anchor and anchor.asset_type != "catalog"):
            raise ServiceError(
                422, "catalog_order_invalid", f"只支持调整{self._table_word}目录中的条目。"
            )
        for group in sorted({catalog.group_id, group_id}, key=str):
            locked = db.execute(
                "SELECT id FROM astronomy_catalog.groups WHERE id=%s FOR NO KEY UPDATE",
                (group,),
            ).fetchone()
            if not locked:
                raise _not_found(self.domain_label)
        current = self.entry(db, user, catalog_id, lock=False)
        if current.group_id != catalog.group_id:
            raise ServiceError(
                409, "catalog_order_changed", f"{self._table_word}分类已变化，请重新拖拽。"
            )
        items = db.execute(
            "SELECT id FROM astronomy_catalog.datasets WHERE group_id=%s AND id<>%s "
            "AND NOT archived AND latest_version>0 AND asset_type='catalog' "
            "ORDER BY display_order NULLS LAST,name,id",
            (group_id, catalog_id),
        ).fetchall()
        ordering = [row["id"] for row in items]
        position = len(ordering)
        if anchor:
            if anchor.id not in ordering:
                raise ServiceError(
                    409, "catalog_order_changed", f"目标{self._table_word}位置已变化，请重新拖拽。"
                )
            position = ordering.index(anchor.id) + (payload.placement == "after")
        if group_id != catalog.group_id:
            if db.execute(
                "SELECT 1 FROM astronomy_catalog.datasets WHERE group_id=%s AND key=%s",
                (group_id, catalog.key),
            ).fetchone():
                raise ServiceError(
                    409,
                    "catalog_category_key_conflict",
                    f"目标分类已有使用相同查询名称的{self._table_word}。",
                )
            db.execute(
                "UPDATE astronomy_catalog.datasets SET group_id=%s WHERE id=%s",
                (group_id, catalog_id),
            )
        ordering.insert(position, catalog_id)
        db.execute(
            "UPDATE astronomy_catalog.datasets d SET display_order=ordered.pos "
            "FROM unnest(%s::uuid[]) WITH ORDINALITY AS ordered(id,pos) "
            "WHERE d.group_id=%s AND d.id=ordered.id",
            (ordering, group_id),
        )

    def archive(self, db, user, catalog_id):
        self._maintain_dataset(db, user, catalog_id)
        db.execute("UPDATE astronomy_catalog.datasets SET archived=true WHERE id=%s", (catalog_id,))

    def _maintain_dataset(self, db, user, catalog_id):
        self.require_admin(db, user)
        self.entry(db, user, catalog_id)

    def put_preview_json(self, digest: str, payload: dict) -> None:
        directory = self.preview_dir / digest[:2]
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = directory / f"{digest}.spectrum.json"
        if target.exists():
            return
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        with NamedTemporaryFile(dir=directory, delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
            except BaseException:
                file.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def get_preview_json(self, digest: str) -> dict | None:
        target = self.preview_dir / digest[:2] / f"{digest}.spectrum.json"
        if not target.exists():
            return None
        try:
            return json.loads(target.read_text(encoding="utf-8"))
        except Exception:
            return None

    def cached_image_png(self, digest: str, cache_key: str, renderer) -> bytes:
        directory = self.preview_dir / digest[:2]
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        safe_key = "".join(ch if ch.isalnum() or ch in {"_", "-"} else "_" for ch in cache_key)
        target = directory / f"{digest}.{safe_key}.png"
        if target.exists():
            try:
                return target.read_bytes()
            except OSError:
                pass
        png_bytes = renderer()
        with NamedTemporaryFile(dir=directory, delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(png_bytes)
                file.flush()
                os.fsync(file.fileno())
            except BaseException:
                file.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return png_bytes

    def put_original(self, raw, digest):
        directory = self.original_dir / digest[:2]
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = directory / digest
        if target.exists() and sha256_hex(target.read_bytes()) == digest:
            return
        with NamedTemporaryFile(dir=directory, delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
            except BaseException:
                file.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            os.replace(temporary, target)
            if os.name == "posix":
                descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
        finally:
            temporary.unlink(missing_ok=True)

    def original(self, digest):
        try:
            raw = (self.original_dir / digest[:2] / digest).read_bytes()
        except OSError as exc:
            raise ServiceError(
                503, "catalog_original_unavailable", "暂时无法读取原始文件。"
            ) from exc
        if sha256_hex(raw) != digest:
            raise ServiceError(503, "catalog_original_invalid", "原始文件的内容校验失败。")
        return raw

    def backup_manifest(self, db):
        versions = db.execute(
            "SELECT v.dataset_id,v.version,v.sha256,d.asset_type,"
            "v.metadata->>'row_count' AS expected_rows,"
            "(SELECT count(*) FROM astronomy_catalog.rows r WHERE r.dataset_id=v.dataset_id "
            "AND r.version=v.version) AS row_count FROM astronomy_catalog.versions v "
            "JOIN astronomy_catalog.datasets d ON d.id=v.dataset_id "
            "ORDER BY v.dataset_id,v.version"
        ).fetchall()
        files = {}
        for version in versions:
            expected_rows = int(version.pop("expected_rows"))
            asset_type = version.pop("asset_type")
            if asset_type == "catalog" and expected_rows != version["row_count"]:
                raise ValueError("Catalog version row count verification failed")
            version["dataset_id"] = str(version["dataset_id"])
            digest = version["sha256"]
            if digest not in files:
                files[digest] = {
                    "bytes": len(self.original(digest)),
                    "path": f"originals/{digest[:2]}/{digest}",
                }
        resources = []
        if db.execute("SELECT to_regclass('astronomy_catalog.resources') AS installed").fetchone()[
            "installed"
        ]:
            resources = db.execute(
                "SELECT id,sha256,size FROM astronomy_catalog.resources ORDER BY id"
            ).fetchall()
            for resource in resources:
                resource["id"] = str(resource["id"])
                digest = resource["sha256"]
                if digest not in files:
                    files[digest] = {
                        "bytes": len(self.original(digest)),
                        "path": f"originals/{digest[:2]}/{digest}",
                    }
                if files[digest]["bytes"] != resource["size"]:
                    raise ValueError("Catalog resource size verification failed")
        return {
            "schema": "astronomy_catalog",
            "versions": versions,
            "originals": files,
            "resources": resources,
        }

    def publish(
        self,
        db,
        user,
        payload,
        metadata,
        *,
        table=None,
        coordinates=None,
        raw: bytes,
        sky_center: tuple[float | None, float | None, float | None] | None = None,
        preview_payload: dict | None = None,
    ):
        self.require_admin(db, user)
        group_id = (
            payload.group_id if payload.group_id is not None else self.ensure_default_group(db)
        )
        if not db.execute(
            "SELECT 1 FROM astronomy_catalog.groups WHERE id=%s FOR SHARE", (group_id,)
        ).fetchone():
            raise ServiceError(404, "catalog_group_not_found", "目标数据专题不存在。")

        ra_deg = payload.icrs_ra
        dec_deg = payload.icrs_dec
        radius_deg = payload.radius_deg
        if sky_center is not None:
            if ra_deg is None:
                ra_deg = sky_center[0]
            if dec_deg is None:
                dec_deg = sky_center[1]
            if radius_deg is None:
                radius_deg = sky_center[2]
        elif (
            payload.asset_type == "catalog"
            and coordinates is not None
            and (ra_deg is None or dec_deg is None)
        ):
            c_ra, c_dec, c_rad = compute_sky_footprint(coordinates)
            if ra_deg is None:
                ra_deg = c_ra
            if dec_deg is None:
                dec_deg = c_dec
            if radius_deg is None:
                radius_deg = c_rad

        row = db.execute(
            "SELECT id,latest_version,archived,asset_type FROM astronomy_catalog.datasets "
            "WHERE group_id=%s AND key=%s FOR UPDATE",
            (group_id, payload.key),
        ).fetchone()
        if row and row["archived"]:
            raise ServiceError(409, "catalog_archived", "此数据项已归档，请使用其他查询标识。")
        if row and row["asset_type"] != payload.asset_type:
            raise ServiceError(409, "catalog_type_mismatch", "同一查询标识不能变更数据类型。")
        if row:
            dataset_id = row["id"]
            existing = db.execute(
                "SELECT version FROM astronomy_catalog.versions WHERE dataset_id=%s AND sha256=%s",
                (dataset_id, payload.expected_sha256),
            ).fetchone()
            if existing:
                self.put_original(raw, payload.expected_sha256)
                if preview_payload is not None:
                    self.put_preview_json(payload.expected_sha256, preview_payload)
                return self.detail(db, user, dataset_id, existing["version"])
            version = row["latest_version"] + 1
        else:
            dataset_id, version = uuid4(), 1
            policy = payload.policy.model_dump()
            if (
                self.domain_key == "astronomy"
                and payload.asset_type == "catalog"
                and "policy" not in payload.model_fields_set
            ):
                policy.update(allow_model_summary=True, allow_model_rows=True)
            db.execute(
                "INSERT INTO astronomy_catalog.datasets"
                "(id,group_id,key,name,description,tags,policy,asset_type,band,facility,"
                "target_name,icrs_ra,icrs_dec,radius_deg,obs_mjd) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    dataset_id,
                    group_id,
                    payload.key,
                    payload.name,
                    payload.description,
                    list(dict.fromkeys(payload.tags)),
                    Jsonb(policy),
                    payload.asset_type,
                    payload.band,
                    payload.facility.strip(),
                    payload.target_name.strip(),
                    ra_deg,
                    dec_deg,
                    radius_deg,
                    payload.obs_mjd,
                ),
            )
        self.put_original(raw, payload.expected_sha256)
        if preview_payload is not None:
            self.put_preview_json(payload.expected_sha256, preview_payload)
        db.execute(
            "INSERT INTO astronomy_catalog.versions(dataset_id,version,sha256,metadata) "
            "VALUES (%s,%s,%s,%s)",
            (dataset_id, version, payload.expected_sha256, Jsonb(metadata)),
        )
        if payload.asset_type == "catalog" and table is not None and coordinates is not None:
            with db.cursor().copy(
                "COPY astronomy_catalog.rows"
                "(dataset_id,version,ordinal,cells,icrs_ra,icrs_dec) FROM STDIN"
            ) as copy:
                for ordinal, (cells, (ra, dec)) in enumerate(
                    zip(table.rows, coordinates, strict=True)
                ):
                    copy.write_row((dataset_id, version, ordinal, Jsonb(cells), ra, dec))
        db.execute(
            "UPDATE astronomy_catalog.datasets "
            "SET latest_version=%s,name=%s,description=%s,tags=%s,"
            "band=CASE WHEN %s<>'' THEN %s ELSE band END,"
            "facility=CASE WHEN %s<>'' THEN %s ELSE facility END,"
            "target_name=CASE WHEN %s<>'' THEN %s ELSE target_name END,"
            "icrs_ra=COALESCE(%s, icrs_ra),icrs_dec=COALESCE(%s, icrs_dec),"
            "radius_deg=COALESCE(%s, radius_deg),obs_mjd=COALESCE(%s, obs_mjd) "
            "WHERE id=%s",
            (
                version,
                payload.name,
                payload.description,
                list(dict.fromkeys(payload.tags)),
                payload.band,
                payload.band,
                payload.facility.strip(),
                payload.facility.strip(),
                payload.target_name.strip(),
                payload.target_name.strip(),
                ra_deg,
                dec_deg,
                radius_deg,
                payload.obs_mjd,
                dataset_id,
            ),
        )
        self.audit(db, user, dataset_id, version, "version_published", "ok")
        return self.detail(db, user, dataset_id, version)
