"""Fetch bounded, read-only remote results and publish them to the shared catalog."""

import os
import re
from datetime import UTC, datetime

import requests
from defusedxml.ElementTree import fromstring

from astroagent.catalog_schemas import (
    MAX_CATALOG_UPLOAD_BYTES,
    CatalogPolicy,
    CatalogPublish,
)
from astroagent.catalog_service import prepare_version
from astroagent.errors import ServiceError
from astroagent.gaia import GAIA_AIP_MIRROR_ENDPOINT, GAIA_ENDPOINT
from astroagent.table_io import parse_table_bytes, sha256_hex
from astroagent.table_schemas import MAX_TABLE_COLUMNS, TableColumnMeta
from astroagent.vizier import VIZIER_ENDPOINT

SOURCE_ENDPOINTS = {
    "gaia": (GAIA_ENDPOINT, GAIA_AIP_MIRROR_ENDPOINT),
    "vizier": (VIZIER_ENDPOINT,),
    "sdss": ("https://skyserver.sdss.org/dr17/SkyServerWS/SearchTools/SqlSearch",),
}
SOURCE_LABELS = {"gaia": "Gaia Archive", "vizier": "CDS VizieR", "sdss": "SDSS DR17", "tap": "TAP"}


def lookup_category(db, name):
    if name is None:
        return None
    group = db.execute("SELECT id FROM astronomy_catalog.groups WHERE name=%s", (name,)).fetchone()
    if group is None:
        raise ServiceError(422, "catalog_category_missing", "指定的分类不存在，请选择已有分类。")
    return group["id"]


def _endpoints(options):
    if options.source != "tap":
        return SOURCE_ENDPOINTS[options.source]
    entry = str(options.endpoint)
    allowed = {
        value.strip() for value in os.getenv("ASTROAGENT_CATALOG_TAP_ENDPOINTS", "").split(",")
    }
    if (
        options.endpoint.scheme != "https"
        or options.endpoint.username
        or options.endpoint.password
        or entry not in allowed
    ):
        raise ServiceError(422, "catalog_tap_endpoint", "该 TAP 地址尚未获准。")
    return (entry,)


def _is_html_response(raw: bytes, content_type: str = "") -> bool:
    ctype = (content_type or "").lower()
    prefix = raw[:256].lstrip().lower()
    return "text/html" in ctype or prefix.startswith((b"<!doctype html", b"<html"))


def _download_http(options, endpoint):
    if options.source == "sdss":
        response = requests.get(
            endpoint,
            params={"cmd": options.query, "format": "csv"},
            timeout=(6, 45),
            stream=True,
            allow_redirects=False,
        )
    else:
        response = requests.post(
            endpoint,
            data={
                "REQUEST": "doQuery",
                "LANG": "ADQL",
                "QUERY": options.query,
                "FORMAT": "votable",
                "MAXREC": options.max_rows,
            },
            timeout=(6, 45),
            stream=True,
            allow_redirects=False,
        )
    with response:
        if response.status_code != 200:
            raise requests.HTTPError(f"Remote HTTP {response.status_code}")
        content_type = str(response.headers.get("Content-Type", "")).lower()
        if "text/html" in content_type:
            raise requests.HTTPError("Remote endpoint returned HTML")
        body = bytearray()
        for chunk in response.iter_content(65536):
            body.extend(chunk)
            if len(body) > MAX_CATALOG_UPLOAD_BYTES:
                raise ServiceError(422, "catalog_remote_size", "外部结果超过文件容量，请缩小范围。")
        return bytes(body)


def fetch_remote(options):
    if not re.match(
        r"^\s*SELECT\b", options.query, re.I
    ) or ";" in options.query.rstrip().removesuffix(";"):
        raise ServiceError(422, "catalog_remote_query", "外部导入需要一条 SELECT 查询。")
    if options.source == "gaia" and re.search(
        r"\b(?:gaiadr[12]|gaiaedr3)\s*[\x22]?\s*\.", options.query, re.I
    ):
        raise ServiceError(
            422,
            "catalog_gaia_release",
            "请使用 Gaia DR4 或明确指定 Gaia DR3 数据库并核对相应字段。",
        )
    endpoints = _endpoints(options)
    last_error: ServiceError | None = None
    for idx, endpoint in enumerate(endpoints):
        has_fallback = idx + 1 < len(endpoints)
        try:
            raw = _download_http(options, endpoint)
        except requests.RequestException as exc:
            if "HTML" in str(exc):
                last_error = ServiceError(
                    502,
                    "catalog_remote_format",
                    "外部数据源当前返回网页（可能处于维护），请稍后重试。",
                )
            continue
        if _is_html_response(raw):
            last_error = ServiceError(
                502,
                "catalog_remote_format",
                "外部数据源当前返回网页（可能处于维护），请稍后重试。",
            )
            if has_fallback:
                continue
            raise last_error
        suffix = "csv" if options.source == "sdss" else "vot"
        if suffix == "csv" and raw.startswith(b"#Table"):
            raw = raw.partition(b"\n")[2]
        if suffix == "vot":
            try:
                xml = fromstring(raw)
                if xml.tag.rsplit("}", 1)[-1] != "VOTABLE":
                    raise ValueError("Not a VOTable")
            except (ValueError, SyntaxError) as exc:
                last_error = ServiceError(
                    502, "catalog_remote_format", "外部数据源未返回有效 VOTable。"
                )
                if has_fallback:
                    continue
                raise last_error from exc
            statuses = [
                node.get("value", "").upper()
                for node in xml.iter()
                if node.tag.rsplit("}", 1)[-1] == "INFO" and node.get("name") == "QUERY_STATUS"
            ]
            if "OVERFLOW" in statuses:
                raise ServiceError(
                    422,
                    "catalog_remote_query",
                    "外部查询结果超过行数上限，请缩小查询范围或调整 max_rows。",
                )
            if "ERROR" in statuses:
                raise ServiceError(
                    422,
                    "catalog_remote_query",
                    "外部查询失败，请检查 ADQL 查询语句或范围。",
                )
        filename = f"{options.key}.{suffix}"
        table = parse_table_bytes(
            raw, filename, max_rows=options.max_rows, max_bytes=MAX_CATALOG_UPLOAD_BYTES
        )
        if idx > 0:
            table.warnings = [
                *(table.warnings or []),
                "主数据源当前不可用，已自动切换至镜像节点获取数据。",
            ]
        return endpoint, filename, raw, table
    raise last_error or ServiceError(
        502, "catalog_remote_unavailable", "无法取得外部星表，请检查数据源或稍后重试。"
    )


def publish_remote(store, user, options):
    with store.access(user, "catalog_remote_prepare") as db:
        store.require_admin(db, user)
        group = lookup_category(db, options.category)
    endpoint, filename, raw, table = fetch_remote(options)
    names = {column.name.casefold(): column.name for column in table.columns}
    identifier = options.id_column or next(
        (
            names[key]
            for key in ("source_id", "objid", "designation", "hip", "id", "c_2mass", "allwise")
            if key in names
        ),
        None,
    )
    if identifier is None:
        if len(table.columns) >= MAX_TABLE_COLUMNS:
            raise ServiceError(422, "catalog_source_id_required", "请在查询结果中指定源编号字段。")
        identifier = "import_row_id"
        while identifier in names:
            identifier = "_" + identifier
        table.columns.append(TableColumnMeta(name=identifier, kind="identifier"))
        for number, row in enumerate(table.rows, 1):
            row.append(str(number))
        table.warnings = [*(table.warnings or []), "原表缺少源编号，已附加导入行号。"]
    ra = options.ra_column or next(
        (names[key] for key in ("ra", "raj2000", "_raj2000", "ra_icrs") if key in names), None
    )
    dec = options.dec_column or next(
        (names[key] for key in ("dec", "dej2000", "_dej2000", "de_icrs") if key in names), None
    )
    label = SOURCE_LABELS[options.source]
    payload = CatalogPublish(
        group_id=group,
        key=options.key,
        name=options.name,
        description=f"{label} 查询结果",
        institution=label,
        source_table=options.source_table,
        citation=options.citation or f"{label} · {options.source_table}",
        source_url=endpoint,
        collected_on=datetime.now(UTC).date(),
        coverage=options.query[:2000],
        source_id_column=identifier,
        expected_sha256=sha256_hex(raw),
        coordinates={"longitude": ra, "latitude": dec, "frame": "icrs"} if ra and dec else None,
        policy=CatalogPolicy(),
    )
    if len(options.query) > 2000:
        table.warnings = [*(table.warnings or []), "查询语句在页面摘要中仅展示前 2,000 个字符。"]
    metadata, table, coordinates = prepare_version(payload, filename, raw, table=table)
    metadata["origin_query"] = options.query
    with store.access(user, "catalog_remote_publish", timeout="180s") as db:
        if lookup_category(db, options.category) != group:
            raise ServiceError(409, "catalog_category_changed", "分类已变化，请重新提交。")
        return store.publish(
            db, user, payload, metadata, table=table, coordinates=coordinates, raw=raw
        )
