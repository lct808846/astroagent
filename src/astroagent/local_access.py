"""本机 Host / Origin 与会话接收边界；不依赖模型配置或数据库可用性。"""

import ipaddress
import os
import re
import secrets
import tempfile

from fastapi.responses import JSONResponse

from astroagent.attachment_schemas import MAX_FILE_BYTES as MAX_CHAT_FILE_BYTES
from astroagent.catalog_media import MAX_CATALOG_UPLOAD_BYTES
from astroagent.config import LocalSettings
from astroagent.paper_archive import MAX_SINGLE_BINARY_BYTES, MAX_ZIP_UPLOAD_BYTES
from astroagent.table_schemas import MAX_TABLE_UPLOAD_BYTES

CONVERSATION_BODY_LIMIT = 32 * 1024
LITERATURE_IMPORT_BODY_LIMIT = 32 * 1024**2
LITERATURE_PDF_UPLOAD_LIMIT = 64 * 1024**2


class LocalAccess:
    def __init__(self, app):
        self.app = app
        self._cached_key = None
        self._cached_settings = None

    def _settings(self):
        key = (
            os.getenv("ASTROAGENT_DEPLOYMENT_MODE"),
            os.getenv("ASTROAGENT_ALLOWED_HOSTS"),
            os.getenv("ASTROAGENT_ALLOWED_ORIGINS"),
            os.getenv("ASTROAGENT_AUTH_ORIGIN"),
            os.getenv("ASTROAGENT_AUTH_ADDITIONAL_ORIGINS"),
            os.getenv("ASTROAGENT_PROXY_TOKEN"),
        )
        if key == self._cached_key and self._cached_settings is not None:
            return self._cached_settings
        try:
            settings = LocalSettings()
        except Exception:
            settings = LocalSettings.model_construct(
                allowed_origins=[], allowed_hosts=["127.0.0.1", "localhost", "[::1]"]
            )
        self._cached_key = key
        self._cached_settings = settings
        return settings

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            settings = self._settings()
            headers = {k.lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
            host = headers.get(b"host", "")
            hostname = (
                host.split("]", 1)[0] + "]" if host.startswith("[") else host.split(":", 1)[0]
            )
            origin = headers.get(b"origin")
            if hostname.lower() not in settings.allowed_hosts:
                return await send({"type": "websocket.close", "code": 4400})
            if settings.deployment_mode == "container":
                token = settings.proxy_token.get_secret_value()
                if not token or not secrets.compare_digest(
                    headers.get(b"x-astroagent-proxy", ""), token
                ):
                    return await send({"type": "websocket.close", "code": 4403})
                try:
                    address = str(
                        ipaddress.ip_address(headers.get(b"x-astroagent-client-address", ""))
                    )
                    scope.setdefault("state", {})["trusted_client_address"] = address
                except ValueError:
                    pass
            if origin is not None and origin not in settings.allowed_origins:
                return await send({"type": "websocket.close", "code": 4403})
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        settings = self._settings()
        headers = {k.lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
        host = headers.get(b"host", "")
        hostname = host.split("]", 1)[0] + "]" if host.startswith("[") else host.split(":", 1)[0]
        origin = headers.get(b"origin")
        api = scope["path"].startswith("/api/")

        async def with_headers(message):
            if message["type"] == "http.response.start":
                values = list(message.get("headers", []))
                existing = {k.lower() for k, v in values}
                if b"x-content-type-options" not in existing:
                    values.append((b"x-content-type-options", b"nosniff"))
                if api and b"cache-control" not in existing:
                    values.append((b"cache-control", b"no-store"))
                if origin in settings.allowed_origins:
                    values.extend(
                        [
                            (b"access-control-allow-origin", origin.encode("latin1")),
                            (b"vary", b"Origin"),
                        ]
                    )
                message = {**message, "headers": values}
            await send(message)

        async def failure(code, name, text):
            return await JSONResponse(
                status_code=code,
                content={
                    "error": {
                        "code": name,
                        "message": text,
                        "retryable": False,
                    }
                },
            )(scope, receive, with_headers)

        if hostname.lower() not in settings.allowed_hosts:
            return await failure(400, "invalid_host", "仅接受已配置的本机主机。")
        if settings.deployment_mode == "container" and scope["path"] != "/health":
            token = settings.proxy_token.get_secret_value()
            if not token or not secrets.compare_digest(
                headers.get(b"x-astroagent-proxy", ""), token
            ):
                return await failure(403, "proxy_required", "请通过已配置的本机网页入口访问。")
            try:
                address = str(ipaddress.ip_address(headers.get(b"x-astroagent-client-address", "")))
                scope.setdefault("state", {})["trusted_client_address"] = address
            except ValueError:
                pass
            country = headers.get(b"x-astroagent-client-country", "").strip().upper()
            if re.fullmatch(r"[A-Z]{2}|T1", country) and country != "XX":
                scope.setdefault("state", {})["trusted_client_country"] = country
            region = headers.get(b"x-astroagent-client-region", "").strip()[:64]
            if region:
                scope.setdefault("state", {})["trusted_client_region"] = region
            city = headers.get(b"x-astroagent-client-city", "").strip()[:64]
            if city:
                scope.setdefault("state", {})["trusted_client_city"] = city
        if api and origin is not None and origin not in settings.allowed_origins:
            return await failure(403, "origin_not_allowed", "此网页来源未获允许。")
        if api and scope["method"] == "OPTIONS":
            method = headers.get(b"access-control-request-method", "")
            requested_headers = {
                h.strip().lower()
                for h in headers.get(b"access-control-request-headers", "").split(",")
                if h.strip()
            }
            if method not in {"GET", "POST", "PATCH", "PUT", "DELETE"} or not requested_headers <= {
                "content-type",
                "x-csrf-token",
            }:
                return await failure(403, "origin_not_allowed", "不支持此预检请求。")
            response = JSONResponse(
                content={},
                headers={
                    "Access-Control-Allow-Methods": "GET, POST, PATCH, PUT, DELETE, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type, X-CSRF-Token",
                },
            )
            return await response(scope, receive, with_headers)
        uploading = scope["method"] == "POST" and re.fullmatch(
            r"/api/v1/projects/[0-9a-f-]{36}/documents(?:/[0-9a-f-]{36}/versions)?", scope["path"]
        )
        chat_uploading = scope["method"] == "POST" and scope["path"] == "/api/v1/chat/attachments"
        avatar_uploading = scope["method"] == "POST" and scope["path"] == "/api/v1/profile/avatar"
        feedback_uploading = scope["method"] == "POST" and scope["path"] == "/api/v1/feedback"
        plot_uploading = scope["method"] == "PUT" and re.fullmatch(
            (
                "/api/v1/(?:projects/[0-9a-fA-F-]{36}|account)/plotting/datasets/"
                "[0-9a-fA-F-]{36}/upload"
            ),
            scope["path"],
        )
        catalog_uploading = scope["method"] == "POST" and re.fullmatch(
            r"/api/v1/catalogs/(?:publish|inspect|resources|groups/[0-9a-fA-F-]{36}/inspect)",
            scope["path"],
        )
        table_uploading = scope["method"] == "POST" and re.fullmatch(
            r"/api/v1/(?:projects/[0-9a-fA-F-]{36}|account)/tables/(?:inspect|upload)",
            scope["path"],
        )
        paper_zip_uploading = scope["method"] == "POST" and scope["path"] in {
            "/api/v1/papers/import",
            "/api/v1/papers/import/inspect",
        }
        paper_file_uploading = scope["method"] == "POST" and re.fullmatch(
            r"/api/v1/papers/[0-9a-fA-F-]{36}/files/upload",
            scope["path"],
        )
        literature_pdf_uploading = (
            scope["method"] == "POST" and scope["path"] == "/api/v1/literature/import/extract-file"
        )
        library_uploading = scope["method"] == "POST" and scope["path"] in {
            "/api/v1/library/inspect",
            "/api/v1/library/submissions",
            "/api/v1/literature/files",
        }
        uploading = (
            library_uploading
            or uploading
            or chat_uploading
            or avatar_uploading
            or plot_uploading
            or feedback_uploading
            or catalog_uploading
            or table_uploading
            or paper_zip_uploading
            or paper_file_uploading
            or literature_pdf_uploading
        )
        if uploading:
            if (
                headers.get(b"content-type", "").split(";", 1)[0].strip().lower()
                != "multipart/form-data"
                or headers.get(b"content-encoding", "identity").lower() != "identity"
            ):
                return await failure(
                    415, "knowledge_upload_media", "仅接受未压缩multipart单文件上传。"
                )
            limit_bytes = (
                32 * 1024**2
                if library_uploading
                else MAX_CATALOG_UPLOAD_BYTES
                if catalog_uploading
                else MAX_TABLE_UPLOAD_BYTES
                if table_uploading
                else MAX_ZIP_UPLOAD_BYTES
                if paper_zip_uploading
                else LITERATURE_PDF_UPLOAD_LIMIT
                if literature_pdf_uploading
                else MAX_SINGLE_BINARY_BYTES
                if paper_file_uploading
                else 5 * 1024**2
                if (plot_uploading or avatar_uploading or feedback_uploading)
                else MAX_CHAT_FILE_BYTES
                if chat_uploading
                else 20 * 1024**2
            )
            # Bound actual transport bytes, spool to disk above 1 MiB, and replay in chunks.
            with tempfile.SpooledTemporaryFile(max_size=1024**2) as spool:
                received = 0
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    chunk = message.get("body", b"")
                    received += len(chunk)
                    if received > limit_bytes + 64 * 1024:
                        if chat_uploading:
                            return await failure(
                                413, "attachment_size_limit", "单个附件最多 50 MiB。"
                            )
                        return await failure(
                            413, "knowledge_upload_too_large", "文件及multipart开销超过接收上限。"
                        )
                    spool.write(chunk)
                    if not message.get("more_body", False):
                        break
                spool.seek(0)
                remaining = received

                async def replay_upload():
                    nonlocal remaining
                    if remaining:
                        chunk = spool.read(min(65536, remaining))
                        remaining -= len(chunk)
                        return {"type": "http.request", "body": chunk, "more_body": remaining > 0}
                    return {"type": "http.request", "body": b"", "more_body": False}

                return await self.app(scope, replay_upload, with_headers)
        if scope["method"] == "POST" and scope["path"] == "/api/v1/literature/import/extract-file":
            if (
                headers.get(b"content-type", "").split(";", 1)[0].strip().lower()
                != "multipart/form-data"
                or headers.get(b"content-encoding", "identity").strip().lower() != "identity"
            ):
                return await failure(415, "literature_upload_media", "请选择 PDF 文件上传。")
            return await self.app(scope, receive, with_headers)
        if scope["path"].startswith(
            (
                "/api/v1/conversations",
                "/api/v1/runs",
                "/api/v1/projects",
                "/api/v1/account/",
                "/api/v1/setup",
                "/api/v1/local-titles",
                "/api/v1/literature",
                "/api/v1/library",
                "/api/v1/catalogs",
            )
        ) and scope["method"] in {
            "POST",
            "PATCH",
            "PUT",
            "DELETE",
        }:
            if scope["method"] == "DELETE" and scope["path"].startswith("/api/v1/conversations"):
                return await self.app(scope, receive, with_headers)
            bodyless_delete = scope["method"] == "DELETE" and (
                re.fullmatch(
                    (
                        "/api/v1/(?:projects/[0-9a-fA-F-]{36}|account)/(?:rag/"
                        "previews|compute-tasks|tables)/[0-9a-fA-F-]{36}"
                    ),
                    scope["path"],
                )
                is not None
                or re.fullmatch(
                    r"/api/v1/literature/(?:items|files|library-links)/[0-9a-fA-F-]{36}",
                    scope["path"],
                )
                is not None
                or re.fullmatch(
                    r"/api/v1/catalogs/(?:groups|resources|tasks)/[0-9a-fA-F-]{36}",
                    scope["path"],
                )
                is not None
                or re.fullmatch(
                    r"/api/v1/projects/[0-9a-fA-F-]{36}/schedules/[0-9a-fA-F-]{36}",
                    scope["path"],
                )
                is not None
            )
            bodyless_action = scope["method"] == "POST" and (
                re.fullmatch(r"/api/v1/catalogs/[0-9a-fA-F-]{36}/archive", scope["path"])
                or re.fullmatch(
                    r"/api/v1/conversations/[0-9a-fA-F-]{36}/archive",
                    scope["path"],
                )
                is not None
                or re.fullmatch(
                    (
                        "/api/v1/(?:projects/[0-9a-fA-F-]{36}|account)/compute-tasks/"
                        "[0-9a-fA-F-]{36}/(?:cancel|copy)"
                    ),
                    scope["path"],
                )
                is not None
                or re.fullmatch(
                    (
                        "/api/v1/(?:projects/[0-9a-fA-F-]{36}|account)/tables/"
                        "[0-9a-fA-F-]{36}/retain"
                    ),
                    scope["path"],
                )
                is not None
                or re.fullmatch(
                    (
                        "/api/v1/(?:projects/[0-9a-fA-F-]{36}|account)/plotting/datasets/"
                        "[0-9a-fA-F-]{36}/retain"
                    ),
                    scope["path"],
                )
                is not None
                or re.fullmatch(
                    (
                        "/api/v1/projects/[0-9a-fA-F-]{36}/schedules/[0-9a-fA-F-]{36}/"
                        "(?:pause|resume|run-now|confirm)"
                    ),
                    scope["path"],
                )
                is not None
            )
            bodyless_operation = (bodyless_delete or bodyless_action) and not headers.get(
                b"content-type", ""
            ).strip()
            if (
                not bodyless_operation
                and headers.get(b"content-type", "").split(";", 1)[0].strip().lower()
                != "application/json"
                or headers.get(b"content-encoding", "identity").strip().lower() != "identity"
            ):
                return await failure(
                    415, "unsupported_conversation_media_type", "仅支持未压缩JSON请求。"
                )
            body = bytearray()
            turn_upload = scope["method"] == "POST" and re.fullmatch(
                r"/api/v1/conversations/[0-9a-fA-F-]{36}/(?:turns(?:/stream)?|runs)", scope["path"]
            )
            run_mutation = scope["path"].startswith("/api/v1/runs")
            workspace_mutation = "/workspace/" in scope["path"]
            sandbox_mutation = "/sandbox/" in scope["path"]
            schedule_mutation = "/schedules" in scope["path"]
            literature_import = scope["method"] == "POST" and scope["path"] in {
                "/api/v1/literature/items",
                "/api/v1/literature/import/preview",
                "/api/v1/literature/import/confirm",
                "/api/v1/literature/import/batch/preview",
                "/api/v1/literature/import/batch/confirm",
                "/api/v1/literature/zotero/sync/confirm",
            }
            body_limit = (
                50 * 1024**2
                if turn_upload
                else LITERATURE_IMPORT_BODY_LIMIT
                if literature_import
                else 4 * 1024**2
                if workspace_mutation
                else 1024**2
                if sandbox_mutation
                else 512 * 1024
                if run_mutation
                else 256 * 1024
                if schedule_mutation
                else 1024**2
                if scope["path"]
                in {
                    "/api/v1/catalogs/tasks",
                    "/api/v1/catalogs/preview/position-match",
                    "/api/v1/catalogs/position-match",
                    "/api/v1/catalogs/position-match/export",
                }
                else CONVERSATION_BODY_LIMIT
            )
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > body_limit:
                    return await failure(
                        413,
                        "conversation_request_too_large",
                        "请求超过接收上限，请减少附件内容。"
                        if turn_upload
                        else f"请求超过{body_limit // 1024**2} MiB。"
                        if body_limit >= 1024**2
                        else "请求超过32 KiB。",
                    )
                body.extend(chunk)
                if not message.get("more_body", False):
                    break
            if bodyless_operation and body:
                return await failure(
                    415, "unsupported_conversation_media_type", "仅支持空请求或JSON。"
                )
            # Guard decoder recursion and non-finite / duplicated JSON keys before FastAPI.
            import json

            try:

                def pairs(values):
                    result = {}
                    for k, v in values:
                        if k in result:
                            raise ValueError("Duplicate key")
                        result[k] = v
                    return result

                def constant(value):
                    raise ValueError("Non-finite constant")

                parsed = (
                    {}
                    if bodyless_operation
                    else json.loads(
                        body.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant
                    )
                )

                def depth(value, level=0):
                    if level > 32:
                        raise ValueError("Nested JSON")
                    if isinstance(value, dict):
                        for child in value.values():
                            depth(child, level + 1)
                    if isinstance(value, list):
                        for child in value:
                            depth(child, level + 1)

                depth(parsed)
            except (ValueError, TypeError, RecursionError, UnicodeError):
                return await failure(422, "invalid_conversation_request", "会话请求无效。")
            delivered = False

            async def replay():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await receive()

            return await self.app(scope, replay, with_headers)
        return await self.app(scope, receive, with_headers)
