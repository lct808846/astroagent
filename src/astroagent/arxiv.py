"""arXiv Atom API client (defusedxml) and controlled OA PDF fetcher.

Strictly hardcoded to https://export.arxiv.org and https://arxiv.org with SSRF egress validation,
process-wide >= 3.0s API throttle, streaming size caps, and %PDF- magic verification.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import defusedxml.ElementTree as ET
import requests

from astroagent import __version__
from astroagent.document_limits import MAX_DOCUMENT_BYTES
from astroagent.errors import ServiceError
from astroagent.literature_schemas import base_arxiv_id, normalize_arxiv_id, validate_doi
from astroagent.usage import reserve_request

_TUN_FAKE_IP_NETWORKS = (
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("2001:2::/48"),
)
_BLOCKED_METADATA_IPS = frozenset(
    {
        ipaddress.ip_address("169.254.169.254"),
        ipaddress.ip_address("169.254.170.2"),
        ipaddress.ip_address("100.100.100.200"),
        ipaddress.ip_address("fd00:ec2::254"),
    }
)


def _is_blocked_trusted_egress_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_blocked_trusted_egress_ip(ip_obj.ipv4_mapped)
    if any(ip_obj in net for net in _TUN_FAKE_IP_NETWORKS):
        return False
    return (
        ip_obj in _BLOCKED_METADATA_IPS
        or ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_trusted_scientific_host(
    host: str,
    port: int,
    *,
    service_label: str = "外部科研服务",
) -> list[str]:
    """Validate DNS resolution for hardcoded official HTTPS hosts.

    Blocks loopback, RFC1918 LAN, link-local, and cloud metadata IPs while allowing
    RFC 2544 (198.18.0.0/15) / RFC 5180 (2001:2::/48) transparent TUN fake-IP proxies.
    """
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ServiceError(
            502,
            "scientific_dns_failed",
            f"无法解析 {service_label} 域名（{host}），请检查网络连接。",
            retryable=True,
        ) from exc

    resolved: list[str] = []
    for info in infos:
        addr = info[4][0]
        ip_obj = ipaddress.ip_address(addr)
        if _is_blocked_trusted_egress_ip(ip_obj):
            raise ServiceError(
                403,
                "scientific_egress_blocked",
                f"{service_label} 域名解析到禁止访问的内网、环回或云元数据地址，已中止连接。",
            )
        if addr not in resolved:
            resolved.append(addr)
    if not resolved:
        raise ServiceError(
            502,
            "scientific_dns_failed",
            f"未能获取到 {service_label} 的可用网络地址。",
            retryable=True,
        )
    return resolved


ARXIV_API_HOST = "export.arxiv.org"
ARXIV_PDF_HOST = "arxiv.org"
ARXIV_ALLOWED_HOSTS = frozenset({ARXIV_API_HOST, ARXIV_PDF_HOST})
ARXIV_ATOM_ENDPOINT = f"https://{ARXIV_API_HOST}/api/query"
ARXIV_MIN_INTERVAL_SECONDS = 3.0
ARXIV_MAX_ATOM_BYTES = 2 * 1024 * 1024
ARXIV_MAX_PDF_BYTES = MAX_DOCUMENT_BYTES
ARXIV_MAX_RESULTS = 25

_ATOM_NS = "{http://www.w3.org/2005/Atom}"
_ARXIV_NS = "{http://arxiv.org/schemas/atom}"

_THROTTLE_LOCK = threading.Lock()
_LAST_REQUEST_MONO = 0.0
_KEYWORD_SAFE_RE = re.compile(r"[^A-Za-z0-9\s._+\-\"'()]")


@dataclass(slots=True)
class ArxivPaperEntry:
    arxiv_id: str
    base_id: str
    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    summary: str | None = None
    published_at: str | None = None
    updated_at: str | None = None
    categories: list[str] = field(default_factory=list)
    doi: list[str] = field(default_factory=list)
    url: str = ""


def _user_agent() -> str:
    return f"Siderfolio/{__version__} (astronomy research workbench)"


def _wait_arxiv_throttle() -> None:
    global _LAST_REQUEST_MONO
    with _THROTTLE_LOCK:
        now = time.monotonic()
        elapsed = now - _LAST_REQUEST_MONO
        if _LAST_REQUEST_MONO > 0 and elapsed < ARXIV_MIN_INTERVAL_SECONDS:
            time.sleep(ARXIV_MIN_INTERVAL_SECONDS - elapsed)
        _LAST_REQUEST_MONO = time.monotonic()


def _read_bounded_stream(
    response: requests.Response, max_bytes: int, err_code: str, err_msg: str
) -> bytes:
    buf = bytearray()
    for chunk in response.iter_content(chunk_size=65536):
        if not chunk:
            continue
        if len(buf) + len(chunk) > max_bytes:
            raise ServiceError(413, err_code, err_msg)
        buf.extend(chunk)
    return bytes(buf)


def build_arxiv_search_query(categories: list[str], keywords: str = "") -> str:
    cleaned_cats = [c.strip() for c in categories if c and c.strip()][:6]
    if not cleaned_cats:
        raise ServiceError(422, "arxiv_category_required", "请至少选择 1 个 arXiv 分类。")
    cat_expr = " OR ".join(f"cat:{c}" for c in cleaned_cats)
    if len(cleaned_cats) > 1:
        cat_expr = f"({cat_expr})"
    kw = _KEYWORD_SAFE_RE.sub(" ", (keywords or "").strip())
    kw = " ".join(kw.split())
    if not kw:
        return cat_expr
    # Split phrases or space-separated terms cleanly
    tokens = [tok for tok in re.findall(r'"[^"]+"|\S+', kw) if tok.strip('"')]
    if not tokens:
        return cat_expr
    kw_expr = " AND ".join(f"all:{tok}" for tok in tokens[:8])
    return f"{cat_expr} AND ({kw_expr})"


def parse_arxiv_atom(xml_bytes: bytes) -> list[ArxivPaperEntry]:
    """Safely parse arXiv Atom XML with defusedxml (blocks XXE & entity bombs)."""
    try:
        root = ET.fromstring(xml_bytes)
    except Exception as exc:
        raise ServiceError(
            502, "arxiv_invalid_xml", "arXiv 返回的 Atom XML 无效或包含受限实体。"
        ) from exc

    entries: list[ArxivPaperEntry] = []
    for elem in root.findall(f"{_ATOM_NS}entry"):
        raw_id = (elem.findtext(f"{_ATOM_NS}id") or "").strip()
        arxiv_id = normalize_arxiv_id(raw_id)
        if not arxiv_id:
            continue
        base_id = base_arxiv_id(arxiv_id) or arxiv_id
        raw_title = (elem.findtext(f"{_ATOM_NS}title") or "").strip()
        title = " ".join(raw_title.split())[:500]
        if not title:
            continue
        authors: list[str] = []
        for author_el in elem.findall(f"{_ATOM_NS}author"):
            name = " ".join((author_el.findtext(f"{_ATOM_NS}name") or "").split())
            if name:
                authors.append(name[:120])
        raw_summary = (elem.findtext(f"{_ATOM_NS}summary") or "").strip()
        summary = " ".join(raw_summary.split())[:20000] or None
        published = (elem.findtext(f"{_ATOM_NS}published") or "").strip() or None
        updated = (elem.findtext(f"{_ATOM_NS}updated") or "").strip() or None
        year: int | None = None
        if published and len(published) >= 4 and published[:4].isdigit():
            year = int(published[:4])
        categories: list[str] = []
        primary = elem.find(f"{_ARXIV_NS}primary_category")
        if primary is not None:
            term = (primary.attrib.get("term") or "").strip()
            if term:
                categories.append(term)
        for cat_el in elem.findall(f"{_ATOM_NS}category"):
            term = (cat_el.attrib.get("term") or "").strip()
            if term and term not in categories:
                categories.append(term)
        dois: list[str] = []
        doi_text = (elem.findtext(f"{_ARXIV_NS}doi") or "").strip()
        if doi_text:
            norm_doi = validate_doi(doi_text)
            if norm_doi:
                dois.append(norm_doi)
        entries.append(
            ArxivPaperEntry(
                arxiv_id=arxiv_id,
                base_id=base_id,
                title=title,
                authors=authors[:100],
                year=year,
                summary=summary,
                published_at=published,
                updated_at=updated,
                categories=categories[:10],
                doi=dois,
                url=f"https://arxiv.org/abs/{base_id}",
            )
        )
    return entries


def search_arxiv_atom(
    categories: list[str],
    *,
    keywords: str = "",
    max_results: int = ARXIV_MAX_RESULTS,
    timeout: float = 20.0,
    session: requests.Session | None = None,
    validate_egress: bool = True,
    throttle: bool = True,
    count_quota: bool = True,
) -> list[ArxivPaperEntry]:
    search_query = build_arxiv_search_query(categories, keywords)
    cap = max(1, min(ARXIV_MAX_RESULTS, int(max_results)))
    if validate_egress:
        validate_trusted_scientific_host(ARXIV_API_HOST, 443, service_label="arXiv")
    if count_quota:
        reserve_request("astronomy_queries")
    if throttle:
        _wait_arxiv_throttle()

    owned = session is None
    client = session or requests.Session()
    try:
        resp = client.get(
            ARXIV_ATOM_ENDPOINT,
            params={
                "search_query": search_query,
                "sortBy": "submittedDate",
                "sortOrder": "descending",
                "start": 0,
                "max_results": cap,
            },
            headers={"User-Agent": _user_agent(), "Accept": "application/atom+xml"},
            timeout=(timeout, timeout),
            allow_redirects=False,
            stream=True,
        )
        try:
            if resp.status_code == 429:
                raise ServiceError(
                    429,
                    "arxiv_rate_limited",
                    "arXiv API 请求频率受限，请稍后重试。",
                    retryable=True,
                )
            if 300 <= resp.status_code < 400:
                raise ServiceError(
                    502, "arxiv_redirect_blocked", "arXiv API 返回了非预期重定向，已中止请求。"
                )
            if resp.status_code != 200:
                raise ServiceError(
                    502,
                    "arxiv_upstream_error",
                    f"arXiv API 返回 HTTP {resp.status_code}，请稍后重试。",
                    retryable=resp.status_code >= 500,
                )
            xml_bytes = _read_bounded_stream(
                resp,
                ARXIV_MAX_ATOM_BYTES,
                "arxiv_response_too_large",
                "arXiv Atom 响应超过 2 MiB 上限，已中止读取。",
            )
            return parse_arxiv_atom(xml_bytes)
        finally:
            resp.close()
    except ServiceError:
        raise
    except requests.Timeout as exc:
        raise ServiceError(
            504, "arxiv_timeout", "连接 arXiv API 超时，请稍后重试。", retryable=True
        ) from exc
    except requests.RequestException as exc:
        raise ServiceError(
            502, "arxiv_unreachable", "无法连接 arXiv API，请稍后重试。", retryable=True
        ) from exc
    finally:
        if owned:
            client.close()


def fetch_arxiv_oa_pdf(
    arxiv_id: str,
    *,
    timeout: float = 30.0,
    session: requests.Session | None = None,
    validate_egress: bool = True,
    throttle: bool = True,
) -> tuple[bytes, str]:
    """Fetch an open-access arXiv preprint PDF after explicit user confirmation.

    Only allows https://arxiv.org and https://export.arxiv.org with at most 1 same-allowlist
    redirect, validates resolved IP against SSRF blocks, streams <= 100 MiB, and requires %PDF-.
    """
    norm_id = normalize_arxiv_id(arxiv_id)
    if not norm_id:
        raise ServiceError(422, "arxiv_id_invalid", "无效的 arXiv 编号，无法拉取预印本 PDF。")
    reserve_request("astronomy_queries")
    if throttle:
        _wait_arxiv_throttle()

    url = f"https://{ARXIV_PDF_HOST}/pdf/{norm_id}.pdf"
    safe_name = f"arxiv_{norm_id.replace('/', '_')}.pdf"
    owned = session is None
    client = session or requests.Session()
    try:
        current_url = url
        for hop in range(2):
            parsed = urlsplit(current_url)
            host = (parsed.hostname or "").lower()
            if parsed.scheme != "https" or host not in ARXIV_ALLOWED_HOSTS:
                raise ServiceError(
                    403,
                    "arxiv_egress_blocked",
                    "arXiv 预印本下载仅允许访问官方 arxiv.org HTTPS 地址，已拦截跨站跳转。",
                )
            if validate_egress:
                validate_trusted_scientific_host(host, 443, service_label="arXiv")
            resp = client.get(
                current_url,
                headers={"User-Agent": _user_agent(), "Accept": "application/pdf"},
                timeout=(timeout, timeout),
                allow_redirects=False,
                stream=True,
            )
            try:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = (resp.headers.get("Location") or "").strip()
                    if hop == 0 and location:
                        if location.startswith("/"):
                            current_url = f"https://{host}{location}"
                        else:
                            current_url = location
                        continue
                    raise ServiceError(
                        502,
                        "arxiv_redirect_blocked",
                        "arXiv PDF 重定向次数超限或目标非法，已中止下载。",
                    )
                if resp.status_code == 404:
                    raise ServiceError(
                        404,
                        "arxiv_pdf_not_found",
                        f"arXiv 未找到预印本 {norm_id} 的公开 PDF，请核对编号或改为本地上传。",
                    )
                if resp.status_code in (403, 429):
                    raise ServiceError(
                        429,
                        "arxiv_rate_limited",
                        "arXiv 暂时限流或拒绝了此次 PDF 拉取，请稍后重试或手动下载后本地上传。",
                        retryable=True,
                    )
                if resp.status_code != 200:
                    raise ServiceError(
                        502,
                        "arxiv_pdf_upstream_error",
                        f"arXiv 返回 HTTP {resp.status_code}，未能获取 PDF。",
                        retryable=resp.status_code >= 500,
                    )
                content = _read_bounded_stream(
                    resp,
                    ARXIV_MAX_PDF_BYTES,
                    "arxiv_pdf_too_large",
                    "arXiv 预印本 PDF 超过 100 MiB 上限，已中止下载。",
                )
                if not content.startswith(b"%PDF-"):
                    raise ServiceError(
                        415,
                        "arxiv_non_pdf_response",
                        "arXiv 返回的内容不是有效 PDF（可能触发限流提示页或尚无 PDF 版本），"
                        "请稍后重试或改为本地上传。",
                        retryable=True,
                    )
                return content, safe_name
            finally:
                resp.close()
        raise ServiceError(502, "arxiv_redirect_blocked", "arXiv PDF 重定向超限。")
    except ServiceError:
        raise
    except requests.Timeout as exc:
        raise ServiceError(
            504, "arxiv_timeout", "拉取 arXiv PDF 超时，请稍后重试。", retryable=True
        ) from exc
    except requests.RequestException as exc:
        raise ServiceError(
            502, "arxiv_unreachable", "无法连接 arXiv 获取预印本 PDF，请稍后重试。", retryable=True
        ) from exc
    finally:
        if owned:
            client.close()
