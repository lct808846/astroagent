"""有界的固定 Gaia DR3/DR4 TAP 查询；外部 XML 先验证，再以 Astropy 解析。"""

import logging
import math
import socket
import ssl
import struct
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
from io import BytesIO

import numpy as np
import requests
from astropy import units as u
from astropy.io.votable import parse
from astropy.io.votable.exceptions import VOWarning
from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException
from urllib3.exceptions import NameResolutionError, ReadTimeoutError

from astroagent.analysis import analyze_sources
from astroagent.schemas import ErrorInfo, GaiaQuery, GaiaQueryResult, GaiaSourceData, Source
from astroagent.usage import reserve_request

GAIA_ENDPOINT = "https://gea.esac.esa.int/tap-server/tap/sync"
GAIA_ARCHIVE = "https://gea.esac.esa.int/archive/"
GAIA_AIP_MIRROR_ENDPOINT = "https://gaia.aip.de/tap/sync"
GAIA_AIP_MIRROR_ARCHIVE = "https://gaia.aip.de/metadata/gaiadr4/gaia_source/"
GAIA_TABLE = "gaiadr4.gaia_source"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MIRROR_PREFERENCE_SECONDS = 60
# Brief outage backoff prevents repeated Agent calls from immediately hammering both TAP hosts.
# This is service health only, never a cache of scientific query results.
OUTAGE_BACKOFF_SECONDS = 15
TRANSIENT_GAIA_ERRORS = {"gaia_unavailable", "gaia_timeout", "gaia_rate_limited"}
# A query timeout can be particular to its cone size/filter or server load. Do not
# suppress a different query based solely on timeouts.
ENDPOINT_OUTAGE_CATEGORIES = {
    "http_unavailable",
    "http_rate_limited",
    "html_response",
    "dns",
    "tls",
    "proxy",
    "connection",
    "tap_connection",
}
LOGGER = logging.getLogger(__name__)
GAIA_UNITS = {
    "source_id": "1",
    "ra": "deg",
    "dec": "deg",
    "ref_epoch": "yr",
    "ra_error": "mas",
    "dec_error": "mas",
    "parallax": "mas",
    "parallax_error": "mas",
    "pmra": "mas/yr",
    "pmra_error": "mas/yr",
    "pmdec": "mas/yr",
    "pmdec_error": "mas/yr",
    "phot_g_mean_mag": "mag",
    "phot_bp_mean_mag": "mag",
    "phot_rp_mean_mag": "mag",
    "bp_rp": "mag",
    "radial_velocity": "km/s",
    "radial_velocity_error": "km/s",
    "ruwe": "1",
    "astrometric_params": "1",
    "unreliable_astrometry": "1",
    "separation_arcsec": "arcsec",
}
GAIA_COLUMNS = tuple(name for name in GAIA_UNITS if name != "separation_arcsec")
GAIA_DR3_TABLE = "gaiadr3.gaia_source"
GAIA_DR3_UNITS = {
    **{
        k: v
        for k, v in GAIA_UNITS.items()
        if k not in ("astrometric_params", "unreliable_astrometry")
    },
    "astrometric_params_solved": "1",
    "duplicated_source": "1",
}
GAIA_DR3_COLUMNS = tuple(name for name in GAIA_DR3_UNITS if name != "separation_arcsec")


def _release_columns(query: GaiaQuery) -> tuple[str, ...]:
    return GAIA_DR3_COLUMNS if query.release == "DR3" else GAIA_COLUMNS


def _release_units(query: GaiaQuery) -> dict[str, str]:
    return GAIA_DR3_UNITS if query.release == "DR3" else GAIA_UNITS


INTEGER_TYPES = {"unsignedByte", "short", "int", "long"}
NUMBER_TYPES = INTEGER_TYPES | {"float", "double"}
POSITION_WARNING = (
    "圆锥结果仅为位置候选源；最近或唯一一行也不是确认匹配。输入历元未提供或未校正，"
    "未进行自行传播；ICRS 相同不代表历元相同，高自行源或拥挤视场可能漏配。"
)
SAMPLE_WARNING = (
    "统计仅描述本次实际交付行，不代表视场总体或星团成员；pmra 已含 cos(dec)。"
    "质量筛选会改变选择函数，阈值不能保证无污染；未额外计数，不能给出被排除数量。"
)
DISTANCE_WARNING = (
    "距离为程序计算的高信噪比视差倒数近似（SNR≥10），不是 Gaia 直接测量的距离。"
    "误差仅为一阶随机误差；未校正视差零点、系统误差、消光或选择偏差，未做贝叶斯估计。"
)


class TapQueryError(ValueError):
    pass


class ResponseTooLarge(ValueError):
    pass


def build_adql(query: GaiaQuery) -> tuple[str, int]:
    columns = ", ".join(_release_columns(query))
    table = GAIA_DR3_TABLE if query.release == "DR3" else GAIA_TABLE
    if query.mode == "source_id":
        return f"SELECT TOP 2 {columns} FROM {table} WHERE source_id = {query.source_id}", 2
    ra, dec, radius = repr(query.ra_deg), repr(query.dec_deg), repr(query.radius_arcmin / 60)
    point = f"POINT('ICRS', {ra}, {dec})"
    adql = (
        f"SELECT TOP {query.limit + 1} {columns}, "
        f"DISTANCE(POINT('ICRS', ra, dec), {point}) AS separation_deg "
        f"FROM {table} WHERE 1 = CONTAINS(POINT('ICRS', ra, dec), "
        f"CIRCLE('ICRS', {ra}, {dec}, {radius}))"
    )
    if query.ruwe_max is not None:
        adql += f" AND ruwe <= {query.ruwe_max!r}"
    if query.parallax_snr_min is not None:
        adql += (
            " AND parallax > 0 AND parallax_error > 0"
            f" AND parallax / parallax_error >= {query.parallax_snr_min!r}"
        )
    if query.parallax_min is not None:
        adql += f" AND parallax >= {query.parallax_min!r}"
    if query.parallax_max is not None:
        adql += f" AND parallax <= {query.parallax_max!r}"
    if query.pmra_min is not None:
        adql += f" AND pmra >= {query.pmra_min!r}"
    if query.pmra_max is not None:
        adql += f" AND pmra <= {query.pmra_max!r}"
    if query.pmdec_min is not None:
        adql += f" AND pmdec >= {query.pmdec_min!r}"
    if query.pmdec_max is not None:
        adql += f" AND pmdec <= {query.pmdec_max!r}"
    if query.g_mag_max is not None:
        adql += f" AND phot_g_mean_mag <= {query.g_mag_max!r}"
    return adql + " ORDER BY separation_deg ASC, source_id ASC", query.limit + 1


def _tag(element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _validate_xml(body: bytes):
    # Reject DTDs/entities even if unused. Astropy only receives inspected in-memory XML.
    root = SafeET.fromstring(body, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    if _tag(root) != "VOTABLE":
        raise ValueError("Not a VOTable")
    for element in root.iter():
        if _tag(element) == "FITS" or any(
            key.rsplit("}", 1)[-1] == "href" for key in element.attrib
        ):
            raise ValueError("External VOTable references are forbidden")
    resources = [e for e in root.iter() if _tag(e) == "RESOURCE" and e.get("type") == "results"]
    if len(resources) != 1:
        raise ValueError("Missing or ambiguous results resource")
    resource = resources[0]
    statuses = [
        e.get("value")
        for e in resource.iter()
        if _tag(e) == "INFO" and e.get("name") == "QUERY_STATUS"
    ]
    if "ERROR" in statuses:
        # Match only service-level reasons. Never expose an upstream XML body to the user.
        for node in resource.iter():
            if (
                _tag(node) != "INFO"
                or node.get("name") != "QUERY_STATUS"
                or node.get("value") != "ERROR"
            ):
                continue
            reason = (node.text or "").lower()
            if any(
                term in reason
                for term in ("service unavailable", "under maintenance", "temporarily unavailable")
            ):
                raise requests.ConnectionError("TAP unavailable")
            if "timed out" in reason or "timeout" in reason:
                raise requests.Timeout("TAP timeout")
        raise TapQueryError("TAP query failed")
    if not statuses or statuses[0] != "OK" or any(s not in {"OK", "OVERFLOW"} for s in statuses):
        raise ValueError("Invalid TAP status")
    tables = [e for e in root.iter() if _tag(e) == "TABLE"]
    if len(tables) != 1 or not any(e is tables[0] for e in resource.iter()):
        raise ValueError("Missing or ambiguous result table")
    if len([e for e in tables[0] if _tag(e) == "DATA"]) != 1:
        raise ValueError("Missing table data")
    return tables[0], "OVERFLOW" in statuses


def _validate_fields(table_xml, query: GaiaQuery, *, allow_integer_boolean: bool = False):
    fields = {}
    for field in table_xml:
        if _tag(field) != "FIELD":
            continue
        name = field.get("name")
        if name in fields:
            raise ValueError("Duplicate field name")
        fields[name] = field
    required = set(_release_columns(query))
    if query.mode == "cone":
        required.add("separation_deg")
    if not required <= fields.keys():
        raise ValueError("Missing result columns")
    for name in required:
        field = fields[name]
        datatype = field.get("datatype")
        if name == "source_id":
            allowed = INTEGER_TYPES | {"char", "unicodeChar"}
        elif name in ("astrometric_params", "astrometric_params_solved"):
            allowed = INTEGER_TYPES
        elif name in ("unreliable_astrometry", "duplicated_source"):
            allowed = {"boolean", "short"} if allow_integer_boolean else {"boolean"}
        else:
            allowed = NUMBER_TYPES
        if datatype not in allowed or (name != "source_id" and field.get("arraysize", "1") != "1"):
            raise ValueError("Invalid column type")
        unit = field.get("unit", "")
        if unit == "---":  # CDS dimensionless spelling used by Astropy's VOTable writer.
            unit = ""
        expected = "deg" if name == "separation_deg" else _release_units(query)[name]
        # ESA leaves computed ADQL DISTANCE aliases without a FIELD unit.
        # Its fixed POINT geometry returns degrees; catalogue columns still require units.
        if name == "separation_deg" and not unit:
            continue
        if u.Unit(unit) != u.Unit(expected):
            raise ValueError("Unexpected column unit")


def _validate_layout(table_xml, maxrec: int):
    # VOTable allocation hints must not turn a small response into a huge array.
    nrows = table_xml.get("nrows")
    if nrows is not None and (not nrows.isascii() or not nrows.isdigit() or int(nrows) > maxrec):
        raise ValueError("Invalid declared row count")
    fields = [e for e in table_xml if _tag(e) == "FIELD"]
    if len(fields) > 64:
        raise ValueError("Too many fields")
    tabledata = [e for e in table_xml.iter() if _tag(e) == "TABLEDATA"]
    if tabledata and len(tabledata[0]) > maxrec:
        raise ValueError("Too many table rows")
    for field in fields:
        size = field.get("arraysize", "1")
        if field.get("datatype") in {"char", "unicodeChar"}:
            if size == "*" and tabledata:
                continue  # XML text is already byte-bounded; no binary length prefixes.
            if not size.isascii() or not size.isdigit() or not 1 <= int(size) <= 4096:
                raise ValueError("Unbounded string array")
        elif size != "1":
            raise ValueError("Non-scalar field")


def _value(row, name):
    value = row[name]
    if np.ma.is_masked(value):
        return None
    return value.item() if isinstance(value, np.generic) else value


def _source(row, query: GaiaQuery, *, allow_integer_boolean: bool = False) -> GaiaSourceData:
    values = {}
    for name in _release_columns(query):
        value = _value(row, name)
        if name == "source_id":
            if type(value) is int:
                value = str(value)
            elif not isinstance(value, str):
                raise ValueError("Source ID must never pass through float")
        elif name in ("astrometric_params", "astrometric_params_solved"):
            if value is not None and type(value) is not int:
                raise ValueError("Expected integer")
        elif name in ("unreliable_astrometry", "duplicated_source"):
            if value is not None:
                if type(value) is bool:
                    pass
                elif allow_integer_boolean and type(value) is int and value in (0, 1):
                    value = bool(value)
                else:
                    raise ValueError("Expected boolean")
        elif value is not None:
            if type(value) not in (float, int):
                raise ValueError("Expected scalar number")
            value = float(value)
            if not math.isfinite(value):
                value = None
        values[name] = value
    if query.mode == "cone":
        separation = _value(row, "separation_deg")
        if type(separation) not in (int, float) or not math.isfinite(separation):
            raise ValueError("Invalid angular separation")
        values["separation_arcsec"] = separation * 3600
    return GaiaSourceData(**values)


def parse_result(
    body: bytes, query: GaiaQuery, maxrec: int, *, allow_integer_boolean: bool = False
):
    table_xml, overflow = _validate_xml(body)
    _validate_fields(table_xml, query, allow_integer_boolean=allow_integer_boolean)
    _validate_layout(table_xml, maxrec)
    parsed = parse(BytesIO(body), verify="exception").get_first_table()
    # Work directly on Astropy's masked records; no extra Table copy is needed.
    table = parsed.array
    if len(table) > maxrec or (query.mode == "source_id" and len(table) > 1):
        raise ValueError("Unexpected row count")
    sources = [
        _source(
            {field.name: row[field.ID] for field in parsed.fields},
            query,
            allow_integer_boolean=allow_integer_boolean,
        )
        for row in table
    ]
    if len({s.source_id for s in sources}) != len(sources):
        raise ValueError("Duplicate source IDs")
    if query.mode == "source_id" and sources and sources[0].source_id != query.source_id:
        raise ValueError("Wrong source ID")
    if overflow and not sources:
        raise ValueError("Overflow without data is not a complete empty result")
    if query.mode == "cone":
        order = [(s.separation_arcsec, int(s.source_id)) for s in sources]
        if order != sorted(order):
            raise ValueError("Unsorted cone result")
        for source in sources:
            if source.separation_arcsec > query.radius_arcmin * 60 + 1e-6:
                raise ValueError("Source outside cone")
            if query.ruwe_max is not None and (source.ruwe is None or source.ruwe > query.ruwe_max):
                raise ValueError("RUWE filter violated")
            if query.parallax_snr_min is not None and (
                source.parallax is None
                or source.parallax <= 0
                or source.parallax_error is None
                or source.parallax_error <= 0
                or source.parallax / source.parallax_error < query.parallax_snr_min
            ):
                raise ValueError("Parallax filter violated")
    has_more = overflow or (query.mode == "cone" and len(sources) > query.limit)
    return sources[: query.limit] if query.mode == "cone" else sources, has_more, overflow


def _transport_category(exc: requests.RequestException) -> str:
    # urllib3/requests may wrap DNS, TLS and streaming timeouts several layers deep.
    seen: set[int] = set()
    pending: list[BaseException] = [exc]
    causes: list[BaseException] = []
    while pending:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        causes.append(item)
        pending.extend(
            value
            for value in (
                item.__cause__,
                item.__context__,
                getattr(item, "reason", None),
                *item.args,
            )
            if isinstance(value, BaseException)
        )
    if any(isinstance(item, (requests.Timeout, ReadTimeoutError, TimeoutError)) for item in causes):
        return "timeout"
    if any(isinstance(item, (NameResolutionError, socket.gaierror)) for item in causes):
        return "dns"
    if any(isinstance(item, (requests.exceptions.SSLError, ssl.SSLError)) for item in causes):
        return "tls"
    if any(isinstance(item, requests.exceptions.ProxyError) for item in causes):
        return "proxy"
    return "connection"


def _is_html_maintenance(raw: bytes, headers) -> bool:
    ctype = str((headers or {}).get("Content-Type", "")).lower()
    prefix = raw[:256].lstrip().lower()
    return "text/html" in ctype or prefix.startswith((b"<!doctype html", b"<html"))


def _endpoint_label(endpoint: str) -> str:
    return "ESA" if endpoint == GAIA_ENDPOINT else "Gaia@AIP"


def _attempt_description(attempt: dict) -> str:
    labels = {
        "dns": "域名解析失败",
        "tls": "TLS 连接失败",
        "proxy": "代理连接失败",
        "timeout": "连接或读取超时",
        "connection": "连接失败",
        "http_access_denied": "访问受拒",
        "http_rate_limited": "请求受限",
        "http_query_failed": "查询被拒绝",
        "http_timeout": "请求超时",
        "http_unavailable": "服务不可用",
        "http_unexpected": "非预期响应",
        "html_response": "返回网页而非星表",
        "tap_query_failed": "TAP 查询失败",
        "tap_timeout": "TAP 查询超时",
        "tap_connection": "TAP 服务不可用",
        "invalid_votable": "星表响应无效",
        "response_too_large": "响应超过安全读取范围",
    }
    label = labels.get(attempt["category"], "服务响应异常")
    code = attempt["http_status"]
    if code is not None and code != 200:
        return f"HTTP {code} {label}"
    return label


class GaiaService:
    def __init__(self, timeout: float = 45, *, session=None, only_endpoint: str | None = None):
        self.timeout = timeout
        self._session = session  # Injected only by offline tests; construction never accesses TAP.
        if only_endpoint not in (None, GAIA_ENDPOINT, GAIA_AIP_MIRROR_ENDPOINT):
            raise ValueError("Only configured Gaia endpoints can be selected")
        self._only_endpoint = only_endpoint  # Independent read-only diagnostic probes.
        self._health_lock = threading.Lock()
        self._mirror_preferred_until: dict[str, float] = {}
        self._outages: dict[str, tuple[float, str, str, str, Source]] = {}

    def query(
        self,
        arguments: GaiaQuery,
        *,
        attempt_observer: Callable[[dict], None] | None = None,
    ) -> GaiaQueryResult:
        adql, maxrec = build_adql(arguments)
        reserve_request("astronomy_queries")
        warnings = [SAMPLE_WARNING]
        if arguments.mode == "cone":
            warnings.append(POSITION_WARNING)
        if arguments.estimate_distance:
            warnings.append(DISTANCE_WARNING)
        base = dict(
            query=arguments.effective_parameters(),
            release=f"Gaia {arguments.release}",
            table=GAIA_DR3_TABLE if arguments.release == "DR3" else GAIA_TABLE,
            adql=adql,
            maxrec=maxrec,
            units=_release_units(arguments),
        )

        def failure(code, message, retryable=False, *, status="error"):
            return GaiaQueryResult(
                **base,
                warnings=list(warnings),
                status=status,
                error=ErrorInfo(code=code, message=message, retryable=retryable),
                **(
                    {"has_more": False, "truncated": False, "archive_overflow": False}
                    if status == "not_found"
                    else {}
                ),
            )

        owned = self._session is None
        # Only a confirmed joint outage can trigger temporary backoff. Diagnostic probes
        # deliberately bypass it, and different releases have independent health state.
        if owned and not self._only_endpoint:
            with self._health_lock:
                recent = self._outages.get(arguments.release)
                if recent is not None and recent[0] <= time.monotonic():
                    self._outages.pop(arguments.release, None)
                    recent = None
            if recent is not None:
                until, code, message, endpoint, source = recent
                remaining = math.ceil(until - time.monotonic())
                if remaining > 0:
                    base.update(endpoint=endpoint, source=source.model_copy(deep=True))
                    note = (
                        f"依据近期两个 TAP 端点的实际故障，本次未重新发送查询；"
                        f"约 {remaining} 秒后可重新探测。"
                    )
                    warnings.append("未重新发送查询，也未缓存任何科学查询结果。")
                    return failure(code, note + message, True)
        session = self._session if self._session is not None else requests.Session()
        endpoints: list[tuple[str, str, bool]] = [
            (GAIA_ENDPOINT, GAIA_ARCHIVE, False),
            (
                GAIA_AIP_MIRROR_ENDPOINT,
                GAIA_AIP_MIRROR_ARCHIVE.replace("gaiadr4", "gaiadr3")
                if arguments.release == "DR3"
                else GAIA_AIP_MIRROR_ARCHIVE,
                True,
            ),
        ]
        if self._only_endpoint:
            endpoints = [entry for entry in endpoints if entry[0] == self._only_endpoint]
        elif not owned:
            endpoints = endpoints[:1]
        else:
            with self._health_lock:
                prefer_mirror = (
                    self._mirror_preferred_until.get(arguments.release, 0) > time.monotonic()
                )
            if prefer_mirror:
                endpoints.reverse()

        # Endpoint health preference is per data release and expires. A failed preferred
        # mirror must still give the primary a chance; successful empty results are terminal.
        attempts: list[dict] = []
        final_error: tuple[str, str, bool] | None = None
        try:
            for endpoint, archive_url, allow_int_bool in endpoints:
                base.update(
                    endpoint=endpoint,
                    source=Source(name="Gaia", url=archive_url, retrieved_at=datetime.now(UTC)),
                )
                started = time.monotonic()
                phase, category, status = "request", "connection", None
                outcome = "error"
                code: str | None = None
                sources = None
                try:
                    response = session.post(
                        endpoint,
                        data={
                            "REQUEST": "doQuery",
                            "LANG": "ADQL",
                            "FORMAT": "votable",
                            "QUERY": adql,
                            "MAXREC": maxrec,
                        },
                        timeout=(min(10, self.timeout), self.timeout),
                        allow_redirects=False,
                        stream=True,
                    )
                    try:
                        phase = "http"
                        status = response.status_code
                        resp_headers = getattr(response, "headers", None)
                        if status in (401, 403):
                            category = "http_access_denied"
                            final_error = ("gaia_access_denied", "Gaia 拒绝访问此查询。", False)
                        elif status == 429:
                            category = "http_rate_limited"
                            final_error = ("gaia_rate_limited", "Gaia 请求受限，请稍后重试。", True)
                        elif status == 400:
                            category = "http_query_failed"
                            final_error = (
                                "gaia_query_failed",
                                "Gaia 拒绝了固定查询，请检查服务兼容性。",
                                False,
                            )
                        elif status == 408:
                            category = "http_timeout"
                            final_error = ("gaia_timeout", "Gaia 查询超时，本次未取得数据。", True)
                        elif 500 <= status <= 599:
                            category = "http_unavailable"
                            final_error = ("gaia_unavailable", "Gaia 服务暂时不可用。", True)
                        elif status != 200:
                            category = "http_unexpected"
                            final_error = (
                                "gaia_unexpected_response",
                                "Gaia 返回了非预期 HTTP 响应。",
                                False,
                            )
                        else:
                            phase = "read"
                            body = bytearray()
                            for chunk in response.iter_content(chunk_size=64 * 1024):
                                body.extend(chunk)
                                if len(body) > MAX_RESPONSE_BYTES:
                                    raise ResponseTooLarge(
                                        "Response exceeds decompressed size limit"
                                    )
                    finally:
                        response.close()

                    if status == 200:
                        phase = "votable"
                        raw_bytes = bytes(body)
                        if owned and _is_html_maintenance(raw_bytes, resp_headers):
                            category = "html_response"
                            final_error = (
                                "gaia_unavailable",
                                "Gaia 返回网页而非星表数据，当前服务不可用。",
                                True,
                            )
                        else:
                            sources, has_more, overflow = parse_result(
                                raw_bytes,
                                arguments,
                                maxrec,
                                allow_integer_boolean=allow_int_bool,
                            )
                            analysis = (
                                analyze_sources(sources, arguments, truncated=has_more)
                                if sources
                                else None
                            )
                            outcome = "success" if sources else "not_found"
                            category = "votable_valid"
                except ResponseTooLarge:
                    category = "response_too_large"
                    final_error = (
                        "gaia_response_too_large",
                        "Gaia 响应超过 4 MiB 上限，已终止读取。",
                        False,
                    )
                except TapQueryError:
                    category = "tap_query_failed"
                    final_error = (
                        "gaia_query_failed",
                        "Gaia TAP 报告查询失败，请检查固定模板。",
                        False,
                    )
                except requests.RequestException as exc:
                    category = _transport_category(exc)
                    if phase == "votable":
                        category = f"tap_{category}"
                    if category in ("timeout", "tap_timeout"):
                        final_error = (
                            "gaia_timeout",
                            "Gaia 查询超时，本次未取得完整数据；请稍后重试。",
                            True,
                        )
                    else:
                        final_error = ("gaia_unavailable", "无法连接 Gaia 服务，请稍后重试。", True)
                except (
                    ValueError,
                    TypeError,
                    KeyError,
                    OverflowError,
                    OSError,
                    SafeET.ParseError,
                    DefusedXmlException,
                    VOWarning,
                    IndexError,
                    EOFError,
                    struct.error,
                ):
                    category = "invalid_votable"
                    final_error = (
                        "gaia_unexpected_response",
                        "Gaia 返回的数据、字段或表结构无效。",
                        False,
                    )

                if outcome == "error":
                    assert final_error is not None
                    code = final_error[0]
                attempt = dict(
                    endpoint=endpoint,
                    release=arguments.release,
                    phase=phase,
                    category=category,
                    http_status=status,
                    outcome=outcome,
                    error_code=code,
                    elapsed_ms=round((time.monotonic() - started) * 1000),
                )
                attempts.append(attempt)
                # No source IDs, private query coordinates, raw upstream bodies, URLs with
                # credentials, or underlying exception messages appear in diagnostic logs.
                LOGGER.log(
                    logging.WARNING if outcome == "error" else logging.INFO,
                    "Gaia TAP attempt %s",
                    attempt,
                )
                if attempt_observer is not None:
                    attempt_observer(attempt.copy())

                if outcome == "error":
                    # A byte-bounded unsafe/oversized response is terminal. Other endpoint
                    # failures may be recovered using the same fixed ADQL at the other
                    # official host, never by changing its data release or query parameters.
                    if code == "gaia_response_too_large":
                        break
                    continue

                if owned and not self._only_endpoint:
                    with self._health_lock:
                        self._outages.pop(arguments.release, None)
                        if endpoint == GAIA_ENDPOINT:
                            self._mirror_preferred_until.pop(arguments.release, None)
                        elif len(attempts) > 1:
                            self._mirror_preferred_until[arguments.release] = (
                                time.monotonic() + MIRROR_PREFERENCE_SECONDS
                            )
                        else:
                            warnings.append(
                                f"使用近期可用的同版本 Gaia@AIP {arguments.release} TAP。"
                            )
                if len(attempts) > 1:
                    previous = attempts[0]
                    warnings.append(
                        f"{_endpoint_label(previous['endpoint'])} 查询失败"
                        f"（{_attempt_description(previous)}），已使用同版本 "
                        f"{_endpoint_label(endpoint)} {arguments.release} TAP。"
                    )
                if not sources:
                    return failure(
                        "gaia_not_found",
                        f"本次查询条件下无匹配的 Gaia {arguments.release} 源。",
                        status="not_found",
                    )
                if has_more:
                    warnings.append("结果已截断，统计仅限交付行；未执行总数查询或自动翻页。")
                if overflow:
                    warnings.append("Gaia Archive 报告 OVERFLOW：服务器截断了结果。")
                return GaiaQueryResult(
                    **base,
                    warnings=list(warnings),
                    status="success",
                    returned_count=len(sources),
                    data=sources,
                    has_more=has_more,
                    truncated=has_more,
                    archive_overflow=overflow,
                    analysis=analysis,
                )

            assert final_error is not None
            code, message, retryable = final_error
            if len(attempts) > 1:
                summary = "、".join(
                    f"{_endpoint_label(item['endpoint'])}：{_attempt_description(item)}"
                    for item in attempts
                )
                message = (
                    f"Gaia {arguments.release} 同版本查询失败（{summary}），"
                    "本次未取得数据，不能视为零匹配，不应自动替换发布版本。"
                )
                # One unreachable endpoint means the combined result can be retried later,
                # even if the last endpoint failed for a non-retryable compatibility error.
                transient = [
                    item for item in attempts if item["error_code"] in TRANSIENT_GAIA_ERRORS
                ]
                if transient and code != "gaia_response_too_large":
                    # A transient failure on one endpoint means the whole query can be
                    # retried, even if the other endpoint rejected the template. A terminal
                    # byte-limit safety stop must never be masked by the other endpoint.
                    retryable = True
                    code = transient[-1]["error_code"]
                if (
                    owned
                    and not self._only_endpoint
                    and len(attempts) == len(endpoints) == 2
                    and all(item["category"] in ENDPOINT_OUTAGE_CATEGORIES for item in attempts)
                ):
                    with self._health_lock:
                        self._outages[arguments.release] = (
                            time.monotonic() + OUTAGE_BACKOFF_SECONDS,
                            code,
                            message,
                            base["endpoint"],
                            base["source"].model_copy(deep=True),
                        )
            return failure(code, message, retryable)
        finally:
            if owned:
                session.close()


@lru_cache(maxsize=8)
def get_shared_gaia_service(timeout: float = 45) -> GaiaService:
    """Reuse public TAP endpoint health across direct requests; query data are never cached."""
    return GaiaService(timeout)
