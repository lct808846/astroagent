"""Zotero Web API v3 strict read-only client with Fernet key encryption and SSRF guards.

Never writes back to Zotero. Target host is hardcoded to https://api.zotero.org.
"""

from __future__ import annotations

import re
import time
from typing import Any

import requests

from astroagent import __version__
from astroagent.arxiv import validate_trusted_scientific_host
from astroagent.auth_security import cipher
from astroagent.errors import ServiceError
from astroagent.literature_io import expand_journal_macro
from astroagent.literature_schemas import (
    LiteratureImportCandidate,
    ZoteroCollectionInfo,
    normalize_arxiv_id,
    normalize_bibcode,
    validate_doi,
    verified_doi_urls,
)
from astroagent.usage import reserve_request

ZOTERO_API_HOST = "api.zotero.org"
ZOTERO_API_BASE = f"https://{ZOTERO_API_HOST}"
ZOTERO_TIMEOUT_SECONDS = 20.0
ZOTERO_MAX_ITEMS_PER_SYNC = 200
_ZOTERO_USER_ID_RE = re.compile(r"^\d{1,32}$")
_ZOTERO_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{4,32}$")
_YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2}|21\d{2})\b")
_ADS_ABS_RE = re.compile(r"https?://(?:ui\.)?adsabs\.harvard\.edu/abs/([^/?#\s]+)", re.IGNORECASE)
_BIBCODE_LINE_RE = re.compile(
    r"(?im)^\s*(?:bibcode|ads\s*bibcode)\s*:\s*([A-Za-z0-9.&+_-]{10,40})\s*$"
)
_ARXIV_LINE_RE = re.compile(
    r"(?:arxiv[:\s/]+)(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)",
    re.IGNORECASE,
)


def encrypt_zotero_key(auth_settings, api_key: str) -> tuple[str, str]:
    cleaned = api_key.strip()
    if len(cleaned) < 10:
        raise ServiceError(422, "zotero_key_invalid", "Zotero API Key 格式无效。")
    token = cipher(auth_settings).encrypt(cleaned.encode("utf-8")).decode("ascii")
    hint = f"****{cleaned[-4:]}"
    return token, hint


def decrypt_zotero_key(auth_settings, encrypted_key: str) -> str:
    try:
        return cipher(auth_settings).decrypt(encrypted_key.encode("ascii")).decode("utf-8")
    except Exception as exc:
        raise ServiceError(
            503,
            "zotero_key_decrypt_failed",
            "无法解密已保存的 Zotero 凭据，请重新绑定只读 API Key。",
        ) from exc


class ZoteroReadOnlyClient:
    """Strictly read-only Zotero Web API v3 client."""

    def __init__(
        self,
        *,
        timeout: float = ZOTERO_TIMEOUT_SECONDS,
        session: requests.Session | None = None,
        validate_egress: bool = True,
    ):
        self.timeout = timeout
        self._session = session
        self._validate_egress = validate_egress

    def _headers(self, api_key: str) -> dict[str, str]:
        return {
            "Zotero-API-Version": "3",
            "Zotero-API-Key": api_key,
            "Accept": "application/json",
            "User-Agent": f"Siderfolio/{__version__} (astronomy research workbench)",
        }

    def _get(
        self,
        path: str,
        *,
        api_key: str,
        params: dict[str, Any] | None = None,
        count_quota: bool = True,
    ) -> tuple[Any, dict[str, str]]:
        if not path.startswith("/"):
            raise ValueError("Zotero path must start with '/'")
        if self._validate_egress:
            validate_trusted_scientific_host(ZOTERO_API_HOST, 443, service_label="Zotero")
        if count_quota:
            reserve_request("astronomy_queries")
        url = f"{ZOTERO_API_BASE}{path}"
        owned = self._session is None
        session = self._session or requests.Session()
        try:
            resp = session.get(
                url,
                headers=self._headers(api_key),
                params=params,
                timeout=(self.timeout, self.timeout),
                allow_redirects=False,
            )
            try:
                if resp.status_code in (401, 403):
                    raise ServiceError(
                        401,
                        "zotero_auth_failed",
                        "Zotero 认证失败，请检查 User ID 与 API Key 是否有效且已开启只读权限。",
                    )
                if resp.status_code == 404:
                    raise ServiceError(
                        404,
                        "zotero_resource_not_found",
                        "未在 Zotero 找到对应的用户库或收藏夹，请核对 User ID。",
                    )
                if resp.status_code == 429:
                    retry_after = resp.headers.get("Retry-After") or resp.headers.get("Backoff")
                    hint = f"（建议约 {retry_after} 秒后重试）" if retry_after else ""
                    raise ServiceError(
                        429,
                        "zotero_rate_limited",
                        f"Zotero 接口触发限流，请稍后重试{hint}。",
                        retryable=True,
                    )
                if 300 <= resp.status_code < 400:
                    raise ServiceError(
                        502,
                        "zotero_redirect_blocked",
                        "Zotero 返回了非预期重定向，已出于安全策略中止请求。",
                    )
                if resp.status_code != 200:
                    raise ServiceError(
                        502,
                        "zotero_upstream_error",
                        f"Zotero 服务返回 HTTP {resp.status_code}，请稍后重试。",
                        retryable=resp.status_code >= 500,
                    )
                backoff = resp.headers.get("Backoff")
                if backoff and backoff.isdigit():
                    delay = min(float(backoff), 3.0)
                    if delay > 0:
                        time.sleep(delay)
                headers = {k.lower(): v for k, v in resp.headers.items()}
                return resp.json(), headers
            finally:
                resp.close()
        except ServiceError:
            raise
        except requests.Timeout as exc:
            raise ServiceError(
                504, "zotero_timeout", "连接 Zotero 服务超时，请稍后重试。", retryable=True
            ) from exc
        except requests.RequestException as exc:
            raise ServiceError(
                502,
                "zotero_unreachable",
                "无法连接 Zotero 服务，请检查网络后重试。",
                retryable=True,
            ) from exc
        except ValueError as exc:
            raise ServiceError(502, "zotero_invalid_json", "Zotero 返回了无效的数据格式。") from exc
        finally:
            if owned:
                session.close()

    def verify_key(self, expected_user_id: str, api_key: str) -> tuple[bool, str | None]:
        """Verify the key via GET /keys/{key} and return its read-only status and warning."""
        if not _ZOTERO_USER_ID_RE.fullmatch(expected_user_id):
            raise ServiceError(422, "zotero_user_id_invalid", "Zotero User ID 必须为纯数字。")
        payload, _ = self._get(
            f"/keys/{api_key.strip()}", api_key=api_key.strip(), count_quota=False
        )
        if not isinstance(payload, dict):
            raise ServiceError(502, "zotero_invalid_json", "Zotero 密钥校验返回格式无效。")
        key_uid = str(payload.get("userID") or "")
        if key_uid and key_uid != expected_user_id:
            raise ServiceError(
                422,
                "zotero_user_mismatch",
                f"该 API Key 归属的 Zotero User ID（{key_uid}）与填写的 ID 不一致。",
            )
        access = payload.get("access") if isinstance(payload.get("access"), dict) else {}
        user_access = access.get("user") if isinstance(access.get("user"), dict) else {}
        if not user_access.get("library", False):
            raise ServiceError(
                403,
                "zotero_library_read_required",
                "该 Zotero API Key 未勾选 Allow library access 只读权限，无法同步文献库。",
            )
        has_write = bool(user_access.get("write", False))
        if not has_write and isinstance(access.get("groups"), dict):
            for grp in access["groups"].values():
                if isinstance(grp, dict) and grp.get("write"):
                    has_write = True
                    break
        write_warning = (
            "检测到该 Zotero API Key 拥有写入权限，建议在 Zotero 官网收窄为仅只读密钥"
            "（本平台始终只读，绝不回写）。"
            if has_write
            else None
        )
        return (not has_write), write_warning

    def list_collections(self, user_id: str, api_key: str) -> list[ZoteroCollectionInfo]:
        if not _ZOTERO_USER_ID_RE.fullmatch(user_id):
            raise ServiceError(422, "zotero_user_id_invalid", "Zotero User ID 无效。")
        payload, _ = self._get(
            f"/users/{user_id}/collections",
            api_key=api_key,
            params={"limit": 100},
        )
        if not isinstance(payload, list):
            return []
        collections: list[ZoteroCollectionInfo] = []
        for entry in payload:
            if not isinstance(entry, dict):
                continue
            data = entry.get("data") if isinstance(entry.get("data"), dict) else {}
            meta = entry.get("meta") if isinstance(entry.get("meta"), dict) else {}
            key = str(entry.get("key") or data.get("key") or "").strip()
            name = str(data.get("name") or "").strip()
            if not key or not name:
                continue
            parent = data.get("parentCollection")
            parent_key = str(parent).strip() if isinstance(parent, str) and parent.strip() else None
            collections.append(
                ZoteroCollectionInfo(
                    key=key,
                    name=name[:120],
                    parent_key=parent_key,
                    item_count=int(meta.get("numItems") or 0),
                )
            )
        collections.sort(key=lambda c: c.name.casefold())
        return collections

    def fetch_top_items(
        self,
        user_id: str,
        api_key: str,
        *,
        collection_key: str | None = None,
        limit: int = 100,
    ) -> tuple[list[dict[str, Any]], int | None]:
        if not _ZOTERO_USER_ID_RE.fullmatch(user_id):
            raise ServiceError(422, "zotero_user_id_invalid", "Zotero User ID 无效。")
        if collection_key and not _ZOTERO_KEY_RE.fullmatch(collection_key):
            raise ServiceError(422, "zotero_collection_invalid", "Zotero 收藏夹标识无效。")
        cap = max(1, min(ZOTERO_MAX_ITEMS_PER_SYNC, int(limit)))
        base_path = (
            f"/users/{user_id}/collections/{collection_key}/items/top"
            if collection_key
            else f"/users/{user_id}/items/top"
        )
        collected: list[dict[str, Any]] = []
        library_version: int | None = None
        start = 0
        page_size = min(100, cap)
        while len(collected) < cap:
            payload, headers = self._get(
                base_path,
                api_key=api_key,
                params={
                    "limit": min(page_size, cap - len(collected)),
                    "start": start,
                    "sort": "dateModified",
                    "direction": "desc",
                },
                count_quota=(start == 0),
            )
            ver_hdr = headers.get("last-modified-version")
            if ver_hdr and ver_hdr.isdigit():
                library_version = int(ver_hdr)
            if not isinstance(payload, list) or not payload:
                break
            for item in payload:
                if not isinstance(item, dict):
                    continue
                data = item.get("data") if isinstance(item.get("data"), dict) else {}
                item_type = str(data.get("itemType") or "").lower()
                if item_type in {"attachment", "note", "annotation"}:
                    continue
                collected.append(item)
            if len(payload) < page_size:
                break
            start += len(payload)
        return collected[:cap], library_version


def zotero_item_to_candidate(
    raw_item: dict[str, Any],
    *,
    collection_map: dict[str, str] | None = None,
) -> tuple[str, int | None, LiteratureImportCandidate, list[str]]:
    """Convert a single Zotero API v3 item dict to a LiteratureImportCandidate."""
    key = str(raw_item.get("key") or "").strip()
    version_val = raw_item.get("version")
    version = int(version_val) if isinstance(version_val, int) else None
    data = raw_item.get("data") if isinstance(raw_item.get("data"), dict) else {}

    title = str(data.get("title") or "").strip()[:500] or None
    authors: list[str] = []
    for creator in data.get("creators") or []:
        if not isinstance(creator, dict):
            continue
        last = str(creator.get("lastName") or "").strip()
        first = str(creator.get("firstName") or "").strip()
        name = str(creator.get("name") or "").strip()
        if last and first:
            authors.append(f"{last}, {first}"[:120])
        elif last:
            authors.append(last[:120])
        elif name:
            authors.append(name[:120])

    date_raw = str(data.get("date") or "")
    ym = _YEAR_RE.search(date_raw)
    year = int(ym.group(1)) if ym else None

    pub = (
        str(
            data.get("publicationTitle")
            or data.get("bookTitle")
            or data.get("proceedingsTitle")
            or data.get("journalAbbreviation")
            or ""
        ).strip()
        or None
    )
    if pub:
        pub = expand_journal_macro(pub)
        if pub and len(pub) > 300:
            pub = pub[:300]

    dois: list[str] = []
    raw_doi = str(data.get("DOI") or "").strip()
    if raw_doi:
        norm = validate_doi(raw_doi)
        if norm:
            dois.append(norm)

    extra = str(data.get("extra") or "")
    url = str(data.get("url") or "")
    bibcode: str | None = None
    arxiv_id: str | None = None

    for text in (url, extra):
        m = _ADS_ABS_RE.search(text)
        if m:
            bibcode = normalize_bibcode(m.group(1))
            if bibcode:
                break
    if bibcode is None:
        bm = _BIBCODE_LINE_RE.search(extra)
        if bm:
            bibcode = normalize_bibcode(bm.group(1))

    for text in (url, extra, str(data.get("archiveID") or "")):
        norm = normalize_arxiv_id(text)
        if norm:
            arxiv_id = norm
            break
        am = _ARXIV_LINE_RE.search(text)
        if am:
            norm = normalize_arxiv_id(am.group(1))
            if norm:
                arxiv_id = norm
                break

    abstract = str(data.get("abstractNote") or "").strip()[:20000] or None
    ext_refs: dict[str, str] = {}
    if key:
        ext_refs["zotero_item_key"] = key
    if version is not None:
        ext_refs["zotero_version"] = str(version)

    col_names: list[str] = []
    if collection_map:
        for ck in data.get("collections") or []:
            if isinstance(ck, str) and ck in collection_map:
                col_names.append(collection_map[ck])

    candidate = LiteratureImportCandidate(
        provider="manual",
        bibcode=bibcode,
        title=title,
        authors=authors[:100],
        year=year,
        publication=pub,
        doi=dois,
        doi_urls=verified_doi_urls(dois),
        arxiv_id=arxiv_id,
        abstract=abstract,
        citation_count=None,
        source=None,
        external_refs=ext_refs,
        import_source="zotero_sync",
        import_identifier=bibcode or (dois[0] if dois else f"zotero:{key}"),
    )
    return key, version, candidate, col_names
