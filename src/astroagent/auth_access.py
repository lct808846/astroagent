"""Deny-by-default identity boundary, before parsing business request bodies."""

import hmac
import re
from http.cookies import SimpleCookie

from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from astroagent.auth_store import is_approved_user
from astroagent.errors import ServiceError
from astroagent.usage import account_usage

PUBLIC = {
    ("GET", "/api/v1/auth/csrf"),
    ("GET", "/api/v1/auth/session"),
    *(
        ("POST", f"/api/v1/auth/{path}")
        for path in (
            "continue",
            "register",
            "resend",
            "forgot-password",
            "activate/confirm",
            "activate/complete",
            "reset-password",
            "login",
            "application-status",
        )
    ),
}

STATUS_ONLY_ALLOWED = {
    ("GET", "/api/v1/auth/csrf"),
    ("GET", "/api/v1/auth/session"),
    ("GET", "/api/v1/auth/application-status"),
    ("POST", "/api/v1/auth/logout"),
}


def administrator(user, recent=False):
    del recent
    if (
        not is_approved_user(user)
        or not user["admin"]
        or (user["totp_secret"] and not user.get("mfa_at"))
    ):
        raise ServiceError(403, "access_denied", "无权访问此功能。")


def model_settings_request(path, method):
    for root in ("/api/v1/admin/model-providers", "/api/v1/model-providers"):
        slashes = root.count("/") + 1
        if (
            (method == "PUT" and path == root)
            or (method == "POST" and path in {root + "/default", root + "/discover"})
            or (method == "DELETE" and path.startswith(root + "/") and path.count("/") == slashes)
        ):
            return True
    return False


PAPER_WS_PATH_RE = re.compile(r"^/api/v1/papers/[0-9a-fA-F-]{36}/ws$")


class IdentityAccess:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            path = scope.get("path", "")
            if not PAPER_WS_PATH_RE.fullmatch(path):
                return await send({"type": "websocket.close", "code": 4401})
            headers = {k.decode().lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
            identity = getattr(scope["app"].state, "identity", None)
            if identity is None:
                return await send({"type": "websocket.close", "code": 4503})
            if (
                headers.get("origin") not in identity.settings.trusted_origins
                or headers.get("sec-fetch-site") == "cross-site"
            ):
                return await send({"type": "websocket.close", "code": 4403})
            cookie = SimpleCookie()
            try:
                await run_in_threadpool(identity.ensure_control_lock)
                cookie.load(headers.get("cookie", ""))
                session = (
                    cookie["astroagent_session"].value if "astroagent_session" in cookie else ""
                )
                user = await run_in_threadpool(identity.store.authenticate, session)
            except Exception:
                return await send({"type": "websocket.close", "code": 4503})
            if not user:
                return await send({"type": "websocket.close", "code": 4401})
            if not is_approved_user(user):
                return await send({"type": "websocket.close", "code": 4403})
            state = scope.setdefault("state", {})
            state["principal"] = user
            state["session_token"] = session
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return
        path, method = scope["path"], scope["method"]
        headers = {k.decode().lower(): v.decode("latin1") for k, v in scope.get("headers", [])}

        async def fail(status, code, message):
            response = JSONResponse(
                {"error": {"code": code, "message": message, "retryable": False}},
                status_code=status,
                headers={
                    "Cache-Control": "no-store",
                    "Referrer-Policy": "no-referrer",
                    "X-Content-Type-Options": "nosniff",
                },
            )
            return await response(scope, receive, send)

        # The frontend/ingress never forward a public /health. Direct backend probes only.
        if path == "/health" and "x-astroagent-proxy" not in headers:
            return await self.app(scope, receive, send)
        if method == "OPTIONS":
            return await self.app(scope, receive, send)
        identity = getattr(scope["app"].state, "identity", None)
        if identity is None:
            return await fail(503, "identity_unavailable", "身份服务尚未就绪，业务访问已关闭。")
        cookie = SimpleCookie()
        try:
            await run_in_threadpool(identity.ensure_control_lock)
            cookie.load(headers.get("cookie", ""))
            session = cookie["astroagent_session"].value if "astroagent_session" in cookie else ""
            anonymous = cookie["astroagent_preauth"].value if "astroagent_preauth" in cookie else ""
            if method == "GET" and path == "/api/v1/workspace-preferences/alerts":
                user = await run_in_threadpool(identity.store.authenticate, session, False)
            else:
                user = await run_in_threadpool(identity.store.authenticate, session)
            if (method, path) not in PUBLIC and not user:
                return await fail(401, "login_required", "请先登录。")
            if (
                user
                and not is_approved_user(user)
                and (method, path) not in PUBLIC
                and (method, path) not in STATUS_ONLY_ALLOWED
            ):
                status = user.get("approval_status")
                if status == "pending_review":
                    return await fail(
                        403,
                        "registration_pending_review",
                        "您的注册申请正在等待管理员审核，批准后将开放业务访问。",
                    )
                if status == "rejected":
                    return await fail(
                        403,
                        "registration_rejected",
                        "您的注册申请未通过审核，无法访问业务功能。",
                    )
                return await fail(
                    403,
                    "account_unapproved",
                    "账号尚未完成审核启用，无法访问业务功能。",
                )
            if method not in {"GET", "HEAD"}:
                if (
                    headers.get("origin") not in identity.settings.trusted_origins
                    or headers.get("sec-fetch-site") == "cross-site"
                ):
                    return await fail(403, "csrf_origin", "请从本站页面提交操作。")
                secret = session if user else anonymous
                if (
                    not secret
                    or len(secret) > 256
                    or not hmac.compare_digest(
                        headers.get("x-csrf-token", ""), identity.csrf(secret)
                    )
                ):
                    return await fail(403, "csrf_invalid", "页面验证已失效，请刷新后重试。")
            if path in {
                "/docs",
                "/redoc",
                "/openapi.json",
                "/docs/oauth2-redirect",
                "/api/v1/setup/status",
                "/api/v1/setup/astronomy-transport",
            } or path.startswith("/api/v1/admin/"):
                administrator(user)
            scope.setdefault("state", {})["principal"] = user
            # Bound all authentication inputs before pydantic or password hashing.
            if (
                path.startswith("/api/v1/auth/")
                or path.startswith("/api/v1/admin/")
                or path == "/api/v1/model-providers"
                or path.startswith("/api/v1/model-providers/")
            ):
                if method not in {"GET", "HEAD"}:
                    if headers.get("content-type", "").split(";", 1)[0] != "application/json":
                        return await fail(415, "identity_json_required", "请使用JSON提交身份请求。")
                    body = bytearray()
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        body.extend(message.get("body", b""))
                        if len(body) > (65536 if model_settings_request(path, method) else 16384):
                            return await fail(413, "identity_input_too_large", "身份请求过大。")
                        if not message.get("more_body"):
                            break
                    original_receive, delivered = receive, False

                    async def replay():
                        nonlocal delivered
                        if not delivered:
                            delivered = True
                            return {"type": "http.request", "body": bytes(body), "more_body": False}
                        return await original_receive()

                    receive = replay
        except ServiceError as exc:
            return await fail(exc.status_code, exc.error.code, exc.error.message)
        except Exception:
            return await fail(503, "identity_unavailable", "身份验证暂不可用，业务访问已关闭。")

        started = False
        terminated = False

        async def secured_send(message):
            nonlocal started, terminated
            if terminated:
                return
            if (
                user
                and not path.startswith("/api/v1/auth/")
                and (
                    message["type"] == "http.response.start"
                    or (message["type"] == "http.response.body" and message.get("body"))
                )
            ):
                # Revocation is checked again before reading results and each file chunk.
                try:
                    valid = await run_in_threadpool(identity.store.authenticate, session, False)
                except Exception:
                    valid = None
                if not valid or not is_approved_user(valid):
                    terminated = True
                    if not started:
                        started = True
                        await fail(401, "session_expired", "会话已失效，请重新登录。")
                    elif message["type"] == "http.response.body":
                        await send({"type": "http.response.body", "body": b"", "more_body": False})
                    return
            if message["type"] == "http.response.start":
                started = True
                message = {
                    **message,
                    "headers": [
                        *message.get("headers", []),
                        (b"cache-control", b"no-store"),
                        (b"referrer-policy", b"no-referrer"),
                    ],
                }
            await send(message)

        with account_usage(identity.store, user):
            await self.app(scope, receive, secured_send)
