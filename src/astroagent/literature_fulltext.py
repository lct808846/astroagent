"""Read-only downloads for existing account bibliography records."""

import json
import re
from urllib.parse import urljoin, urlsplit

import requests

from astroagent.arxiv import (
    _read_bounded_stream,
    fetch_arxiv_oa_pdf,
    validate_trusted_scientific_host,
)
from astroagent.document_limits import MAX_DOCUMENT_BYTES
from astroagent.errors import ServiceError
from astroagent.usage import reserve_request
from astroagent.zotero_client import ZoteroReadOnlyClient


def _download(url, *, zotero_key=None):
    for hop in range(4):
        parts = urlsplit(url)
        host = parts.hostname or ""
        trusted = (
            host in {"api.zotero.org", "storage.zotero.org", "zoterofilestorage.s3.amazonaws.com"}
            or bool(re.fullmatch(r"zoterofilestorage\.s3[.-][a-z0-9-]+\.amazonaws\.com", host))
            if zotero_key
            else host in {"europepmc.org", "www.ebi.ac.uk"}
        )
        if (
            not trusted
            or parts.scheme != "https"
            or parts.username
            or parts.password
            or parts.netloc != host
        ):
            raise ServiceError(403, "fulltext_redirect", "未能验证全文下载地址。")
        validate_trusted_scientific_host(host, 443)
        headers = {"Accept": "application/pdf"}
        if hop == 0 and zotero_key and host == "api.zotero.org":
            headers["Zotero-API-Key"] = zotero_key
        reserve_request("astronomy_queries")
        with requests.get(
            url, headers=headers, timeout=(8, 45), stream=True, allow_redirects=False
        ) as response:
            if response.is_redirect:
                location = response.headers.get("Location")
                if not location:
                    raise ServiceError(502, "fulltext_redirect", "全文服务返回了无效的跳转地址。")
                url = urljoin(url, location)
                continue
            if response.status_code == 429:
                raise ServiceError(429, "fulltext_rate_limited", "全文服务暂时限流，请稍后重试。")
            if response.status_code >= 500:
                raise ServiceError(502, "fulltext_network", "全文服务暂不可用，请稍后重试。")
            if response.status_code != 200:
                break
            data = _read_bounded_stream(
                response, MAX_DOCUMENT_BYTES, "fulltext_size", "全文超过 100 MiB。"
            )
            if data.startswith(b"%PDF-"):
                return data
            break
    return None


def _zotero(service, settings, key):
    user, token = service._require_zotero_credentials(settings)
    if not user.isdigit() or not re.fullmatch(r"[A-Za-z0-9_-]{4,32}", key):
        return None
    children, _ = ZoteroReadOnlyClient()._get(
        f"/users/{user}/items/{key}/children",
        api_key=token,
        params={"itemType": "attachment", "limit": 100},
    )
    for child in children:
        data = child.get("data") or {}
        attachment = str(child.get("key") or "")
        if (
            data.get("contentType") != "application/pdf"
            or data.get("linkMode") not in ("imported_file", "imported_url")
            or not re.fullmatch(r"[A-Za-z0-9_-]{4,32}", attachment)
        ):
            continue
        pdf = _download(
            f"https://api.zotero.org/users/{user}/items/{attachment}/file", zotero_key=token
        )
        if pdf:
            return pdf
    return None


def _doi_pdf(doi):
    if not re.fullmatch(r"10\.\d{4,9}/[-._;()/:a-zA-Z0-9]+", doi):
        return None
    validate_trusted_scientific_host("www.ebi.ac.uk", 443)
    reserve_request("astronomy_queries")
    with requests.get(
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        params={"query": f'DOI:"{doi}" AND OPEN_ACCESS:Y', "format": "json", "pageSize": 3},
        stream=True,
        allow_redirects=False,
        timeout=(8, 20),
    ) as response:
        if response.status_code != 200:
            return None
        raw = _read_bounded_stream(response, 1024**2, "metadata_size", "全文索引响应过大。")
    body = json.loads(raw)
    if not isinstance(body, dict):
        return None
    result_list = body.get("resultList")
    if not isinstance(result_list, dict):
        return None
    entries = result_list.get("result")
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        key = entry.get("pmcid") or ""
        if (
            str(entry.get("doi")).casefold() == doi.casefold()
            and entry.get("isOpenAccess") == "Y"
            and isinstance(key, str)
            and re.fullmatch(r"PMC\d+", key)
        ):
            return _download(f"https://europepmc.org/articles/{key}?pdf=render")
    return None


def download_available(service, settings, item, *, arxiv_only=False):
    """Resolve a stored reference without choosing a storage destination."""
    if arxiv_only:
        if not item.arxiv_id:
            raise ServiceError(422, "arxiv_id_missing", "该文献未记录 arXiv 编号。")
        data, filename = fetch_arxiv_oa_pdf(item.arxiv_id)
        return data, filename, "arxiv_oa"

    key = item.external_refs.get("zotero_item_key")
    attempts = []
    if key:
        attempts.append(
            ("manual_link", lambda: (_zotero(service, settings, key), f"Zotero-{key}.pdf"))
        )
    if item.arxiv_id:
        attempts.append(("arxiv_oa", lambda: fetch_arxiv_oa_pdf(item.arxiv_id)))
    for doi in dict.fromkeys(item.doi):
        attempts.append(
            ("manual_link", lambda doi=doi: (_doi_pdf(doi), f"EuropePMC-{item.id}.pdf"))
        )

    failure = None
    for candidate_source, fetch in attempts:
        try:
            data, filename = fetch()
            if data:
                return data, filename, candidate_source
        except ServiceError as exc:
            if exc.status_code in (403, 413, 429):
                raise
            failure = exc
        except (requests.RequestException, ValueError):
            failure = ServiceError(502, "fulltext_network", "全文服务暂不可用，请稍后重试。")
    if failure:
        raise failure
    raise ServiceError(404, "fulltext_unavailable", "暂无可获取的全文，已保留书目。")


def attach_available(service, settings, item_id, payload):
    if not payload.confirmed:
        raise ServiceError(422, "fulltext_confirmation", "请确认获取全文。")
    item = service.store.get_item(item_id)
    data, filename, source = download_available(service, settings, item)
    return service._submit_pdf_and_link(
        item,
        project_id=payload.project_id,
        filename=filename,
        content=data,
        client_request_id=payload.client_request_id,
        source_kind=source,
    )
