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

_JOSS_DOI = re.compile(r"10\.21105/joss\.[0-9]{5,12}", re.ASCII | re.IGNORECASE)
_JOSS_HOST = "joss.theoj.org"


def _download(url, *, zotero_key=None, joss_oa=False):
    expected_path = urlsplit(url).path if joss_oa else None
    for hop in range(4):
        parts = urlsplit(url)
        host = parts.hostname or ""
        trusted = (
            host in {"api.zotero.org", "storage.zotero.org", "zoterofilestorage.s3.amazonaws.com"}
            or bool(re.fullmatch(r"zoterofilestorage\.s3[.-][a-z0-9-]+\.amazonaws\.com", host))
            if zotero_key
            else host == _JOSS_HOST
            if joss_oa
            else host in {"europepmc.org", "www.ebi.ac.uk"}
        )
        if (
            not trusted
            or parts.scheme != "https"
            or parts.username
            or parts.password
            or parts.netloc != host
            or (joss_oa and (parts.path != expected_path or parts.query or parts.fragment))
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
                raise ServiceError(
                    429, "fulltext_rate_limited", "全文服务暂时限流，请稍后重试。", retryable=True
                )
            if response.status_code >= 500:
                raise ServiceError(
                    502, "fulltext_network", "全文服务暂不可用，请稍后重试。", retryable=True
                )
            if response.status_code != 200:
                break
            data = _read_bounded_stream(
                response, MAX_DOCUMENT_BYTES, "fulltext_size", "全文超过 100 MiB。"
            )
            if data.startswith(b"%PDF-"):
                return data
            raise ServiceError(415, "fulltext_not_pdf", "全文服务返回的内容不是 PDF 文件。")
    return None


_UNREADABLE_PDF = {
    "fulltext_not_pdf",
    "library_invalid",
    "library_pdf_encrypted",
    "library_resource_limit",
    "invalid_pdf",
}


def _zotero_candidates(service, settings, key):
    user, token = service._require_zotero_credentials(settings)
    if not user.isdigit() or not re.fullmatch(r"[A-Za-z0-9_-]{4,32}", key):
        return user, token, []
    client = ZoteroReadOnlyClient()
    seen = set()
    candidates = []
    start = 0
    while True:
        params = {"itemType": "attachment", "limit": 100}
        if start:
            params["start"] = start
        children, headers = client._get(
            f"/users/{user}/items/{key}/children",
            api_key=token,
            params=params,
        )
        if not isinstance(children, list):
            raise ServiceError(502, "zotero_invalid_json", "Zotero 返回了无效的附件列表。")
        fresh = False
        for child in children:
            if not isinstance(child, dict) or not isinstance(child.get("data"), dict):
                continue
            data = child["data"]
            attachment = str(child.get("key") or "")
            if not re.fullmatch(r"[A-Za-z0-9_-]{4,32}", attachment) or attachment in seen:
                continue
            seen.add(attachment)
            fresh = True
            if (
                data.get("contentType") != "application/pdf"
                or data.get("linkMode") not in ("imported_file", "imported_url")
                or data.get("parentItem", key) != key
            ):
                continue
            # This is a display name, never a local path or download URL.
            filename = str(data.get("filename") or "").replace("\\", "/").rsplit("/", 1)[-1]
            filename = "".join(char for char in filename if char.isprintable()).strip()
            if not filename.lower().endswith(".pdf") or not filename[:-4].strip():
                filename = f"Zotero-{attachment}.pdf"
            filename = filename[:-4][:240] + ".pdf"
            candidates.append((attachment, filename))
        start += len(children)
        total = headers.get("total-results", "")
        if total.isdigit() and start >= int(total):
            break
        if not fresh:
            if (total.isdigit() and start < int(total)) or len(children) >= 100:
                raise ServiceError(
                    502,
                    "zotero_attachment_list_incomplete",
                    "Zotero 附件列表未完整返回，请稍后重试。",
                    retryable=True,
                )
            break
        if not total.isdigit() and len(children) < 100:
            break
    return user, token, candidates


def _zotero(service, settings, key, *, validate=None):
    """Single-file resolution for legacy project knowledge import."""
    user, token, candidates = _zotero_candidates(service, settings, key)
    failure = None
    for attachment, _ in candidates:
        try:
            pdf = _download(
                f"https://api.zotero.org/users/{user}/items/{attachment}/file", zotero_key=token
            )
            if pdf:
                if validate:
                    validate(pdf, f"Zotero-{key}.pdf")
                return pdf
        except ServiceError as exc:
            if exc.error.code not in _UNREADABLE_PDF:
                raise
            failure = exc
    if failure:
        raise failure
    return None


def fetch_zotero_attachments(service, settings, key, *, save):
    """Stream each eligible PDF to independent storage; never retain all bytes."""
    user, token, candidates = _zotero_candidates(service, settings, key)
    files = []
    failures = []
    first_error = None
    blocked = None
    for attachment, filename in candidates:
        try:
            if blocked:
                raise blocked
            pdf = _download(
                f"https://api.zotero.org/users/{user}/items/{attachment}/file", zotero_key=token
            )
            if not pdf:
                raise ServiceError(
                    404, "fulltext_file_unavailable", "Zotero 附件尚未同步或不可下载。"
                )
            receipt = save(pdf, filename, "manual_link")
            files.append({**receipt, "filename": filename, "attachment_key": attachment})
        except requests.Timeout:
            exc = ServiceError(
                504, "fulltext_timeout", "获取全文超时，请稍后重试。", retryable=True
            )
            first_error = first_error or exc
            failures.append(
                {"attachment_key": attachment, "filename": filename, **exc.error.model_dump()}
            )
        except requests.RequestException:
            exc = ServiceError(
                502, "fulltext_network", "全文服务暂不可用，请稍后重试。", retryable=True
            )
            first_error = first_error or exc
            failures.append(
                {"attachment_key": attachment, "filename": filename, **exc.error.model_dump()}
            )
        except ServiceError as exc:
            if (
                first_error is None
                or exc.status_code in (401, 403, 429)
                or exc.error.code in {"library_timeout", "library_parser_unavailable"}
            ):
                first_error = exc
            # Avoid retry storms when shared quota, service capacity or account
            # credentials are unavailable. Subsequent files can be retried.
            failures.append(
                {"attachment_key": attachment, "filename": filename, **exc.error.model_dump()}
            )
            if exc.status_code in (401, 429) or exc.error.code == "library_parser_unavailable":
                blocked = ServiceError(
                    exc.status_code,
                    exc.error.code,
                    "暂未尝试此附件：" + exc.error.message,
                    retryable=exc.error.retryable,
                )
    return files, failures, first_error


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
        if response.status_code == 429:
            raise ServiceError(
                429, "fulltext_rate_limited", "全文服务暂时限流，请稍后重试。", retryable=True
            )
        if response.status_code >= 500:
            raise ServiceError(
                502, "fulltext_network", "全文服务暂不可用，请稍后重试。", retryable=True
            )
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


def _joss_pdf(doi):
    """JOSS is fully open access; resolve only its canonical paper DOI path.

    Official journal: https://joss.theoj.org/about. Its published papers
    (including 10.21105/joss.00388) are served as CC-BY PDFs at /papers/{doi}.pdf.
    No DOI redirect resolver or arbitrary publisher URL is followed.
    """
    if not _JOSS_DOI.fullmatch(doi):
        return None
    return _download(f"https://{_JOSS_HOST}/papers/{doi.lower()}.pdf", joss_oa=True)


def download_available(
    service, settings, item, *, arxiv_only=False, validate=None, skip_zotero=False
):
    """Resolve a stored reference without choosing a storage destination."""
    if arxiv_only:
        if not item.arxiv_id:
            raise ServiceError(422, "arxiv_id_missing", "该文献未记录 arXiv 编号。")
        data, filename = fetch_arxiv_oa_pdf(item.arxiv_id)
        if validate:
            validate(data, filename)
        return data, filename, "arxiv_oa"

    key = item.external_refs.get("zotero_item_key")
    attempts = []
    if key and not skip_zotero:
        attempts.append(
            (
                "manual_link",
                lambda: (_zotero(service, settings, key, validate=validate), f"Zotero-{key}.pdf"),
                True,
            )
        )
    if item.arxiv_id:
        attempts.append(("arxiv_oa", lambda: fetch_arxiv_oa_pdf(item.arxiv_id), False))
    for doi in dict.fromkeys(item.doi):
        if _JOSS_DOI.fullmatch(doi):
            attempts.append(
                (
                    "manual_link",
                    lambda doi=doi: (_joss_pdf(doi), f"JOSS-{doi.rsplit('.', 1)[1]}.pdf"),
                    False,
                )
            )
        attempts.append(
            ("manual_link", lambda doi=doi: (_doi_pdf(doi), f"EuropePMC-{item.id}.pdf"), False)
        )

    failure = None
    for candidate_source, fetch, already_validated in attempts:
        try:
            data, filename = fetch()
            if data:
                if validate and not already_validated:
                    validate(data, filename)
                return data, filename, candidate_source
        except ServiceError as exc:
            if exc.status_code in (403, 413, 429) or exc.error.code in {
                "library_timeout",
                "library_parser_unavailable",
            }:
                raise
            # Preserve a concrete parse failure if a later optional source is
            # simply unavailable; do not disguise it as an upstream error.
            if not failure or exc.error.code in _UNREADABLE_PDF:
                failure = exc
        except requests.Timeout:
            if not failure:
                failure = ServiceError(
                    504, "fulltext_timeout", "获取全文超时，请稍后重试。", retryable=True
                )
        except (requests.RequestException, ValueError):
            if not failure:
                failure = ServiceError(
                    502, "fulltext_network", "全文服务暂不可用，请稍后重试。", retryable=True
                )
    if failure:
        raise failure
    raise ServiceError(404, "fulltext_unavailable", "暂无可获取的全文，已保留书目。")


def attach_available(service, settings, item_id, payload):
    if not payload.confirmed:
        raise ServiceError(422, "fulltext_confirmation", "请确认获取全文。")
    from astroagent.library import parse_document_bytes

    def validate_pdf(raw, filename):
        info, _, _ = parse_document_bytes(raw, filename, pdf_structure_only=True)
        if info.format != "pdf":
            raise ServiceError(422, "invalid_pdf", "未获取到有效的 PDF 文件。")

    item = service.store.get_item(item_id)
    data, filename, source = download_available(service, settings, item, validate=validate_pdf)
    return service._submit_pdf_and_link(
        item,
        project_id=payload.project_id,
        filename=filename,
        content=data,
        client_request_id=payload.client_request_id,
        source_kind=source,
    )
