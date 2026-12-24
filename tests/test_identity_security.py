"""V1.6 identity primitives; no legacy middleware bypass or private configuration."""

import asyncio
import base64
import hashlib
import hmac
import struct

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from astroagent.auth_config import AuthSettings
from astroagent.auth_security import email_address, hash_password, totp_step, verify_password
from astroagent.errors import ServiceError

pytestmark = pytest.mark.identity


def settings(**kwargs):
    return AuthSettings(
        _env_file=None,
        origin="http://127.0.0.1:5173",
        local_http=True,
        secret=Fernet.generate_key().decode(),
        **kwargs,
    )


@pytest.mark.parametrize(
    "origin",
    [
        "http://example.org",
        "https://user:pass@example.org",
        "https://example.org/path",
        "https://example.org?x=1",
        "https://example.org#token",
        "file:///tmp/site",
    ],
)
def test_untrusted_origin_is_rejected(origin):
    with pytest.raises(ValidationError):
        AuthSettings(_env_file=None, origin=origin)


def test_remote_origin_requires_secure_cookies_and_encrypted_smtp():
    assert AuthSettings(_env_file=None, origin="https://example.org").secure
    with pytest.raises(ValidationError):
        AuthSettings(_env_file=None, origin="http://127.0.0.1:5173")
    with pytest.raises(ValidationError):
        settings(smtp_mode="plain")


def test_additional_https_origins_are_exact_and_keep_primary():
    auth = AuthSettings(
        _env_file=None,
        origin="https://192.168.1.67",
        additional_origins=["https://dev.example.org:443/"],
    )
    assert auth.trusted_origins == ("https://192.168.1.67", "https://dev.example.org")
    assert auth.secure
    assert AuthSettings(_env_file=None, origin="https://example.org").trusted_origins == (
        "https://example.org",
    )


@pytest.mark.parametrize(
    "alias",
    [
        "http://example.org",
        "http://127.0.0.1:5173",
        "https://*.example.org",
        "https://example.org/path",
        "https://user:pass@example.org",
        "https://example.org?x=1",
        "https://example.org#token",
        "https://192.168.1.67/",
    ],
)
def test_unsafe_additional_origin_is_rejected(alias):
    with pytest.raises(ValidationError):
        AuthSettings(
            _env_file=None,
            origin="https://192.168.1.67",
            additional_origins=[alias],
        )


def test_local_http_cannot_add_remote_origin():
    with pytest.raises(ValidationError):
        settings(additional_origins=["https://example.org"])


def test_container_origin_allowlist_requires_explicit_identity_alias(monkeypatch):
    from astroagent.config import LocalSettings

    primary = "https://192.168.1.67"
    alias = "https://dev.example.org"
    monkeypatch.setenv("ASTROAGENT_AUTH_ORIGIN", primary)
    monkeypatch.setenv("ASTROAGENT_AUTH_LOCAL_HTTP", "false")
    monkeypatch.setenv("ASTROAGENT_AUTH_ADDITIONAL_ORIGINS", "[]")
    kwargs = dict(
        _env_file=None,
        deployment_mode="container",
        local_model_url="http://ollama:11434",
        proxy_token="a" * 64,
        allowed_hosts=["127.0.0.1", "localhost", "[::1]"],
        allowed_origins=[primary, alias],
    )
    with pytest.raises(ValidationError, match="Container mode only permits"):
        LocalSettings(**kwargs)
    monkeypatch.setenv("ASTROAGENT_AUTH_ADDITIONAL_ORIGINS", '["https://dev.example.org"]')
    assert LocalSettings(**kwargs).allowed_origins == [primary, alias]
    with pytest.raises(ValidationError, match="Container mode only permits"):
        LocalSettings(**{**kwargs, "allowed_origins": [primary, "https://untrusted.example.org"]})


@pytest.mark.parametrize(
    ("origin", "csrf", "fetch_site", "status"),
    [
        ("https://192.168.1.67", "valid", "same-origin", 200),
        ("https://dev.example.org", "valid", "same-origin", 200),
        ("https://untrusted.example.org", "valid", "same-origin", 403),
        ("https://dev.example.org", "invalid", "same-origin", 403),
        ("https://dev.example.org", "valid", "cross-site", 403),
    ],
)
def test_dual_origin_identity_keeps_csrf_checks(origin, csrf, fetch_site, status):
    from types import SimpleNamespace

    from astroagent.auth_access import IdentityAccess

    identity = SimpleNamespace(
        store=SimpleNamespace(authenticate=lambda *args: None),
        ensure_control_lock=lambda: None,
        csrf=lambda _: "valid",
        settings=AuthSettings(
            _env_file=None,
            origin="https://192.168.1.67",
            additional_origins=["https://dev.example.org"],
        ),
    )
    scope = {
        "type": "http",
        "path": "/api/v1/auth/continue",
        "method": "POST",
        "headers": [
            (b"origin", origin.encode()),
            (b"cookie", b"astroagent_preauth=fixture"),
            (b"x-csrf-token", csrf.encode()),
            (b"sec-fetch-site", fetch_site.encode()),
            (b"content-type", b"application/json"),
        ],
        "app": SimpleNamespace(state=SimpleNamespace(identity=identity)),
    }
    messages = []

    async def application(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"accepted"})

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def send(message):
        messages.append(message)

    asyncio.run(IdentityAccess(application)(scope, receive, send))
    assert messages[0]["status"] == status


@pytest.mark.parametrize("password", ["short", "x" * 129, "x" * 8, "passwordpassword"])
def test_password_length_common_and_repeated_rejected(password):
    with pytest.raises(ServiceError):
        hash_password(password, settings())


def test_unicode_password_normalization_and_bounds():
    value = "Stellar cafe\u0301 entropy 2048"
    encoded = hash_password(value, settings())
    assert encoded.startswith("$argon2id$")
    assert verify_password(encoded, "Stellar caf\u00e9 entropy 2048")
    assert not verify_password(encoded, "wrong unique password")
    assert verify_password(hash_password("A" + "z" * 127, settings()), "A" + "z" * 127)
    assert verify_password(hash_password("A" + "z" * 7, settings()), "A" + "z" * 7)


def test_blocklist_tamper_fails_closed(tmp_path):
    path = tmp_path / "blocklist.txt"
    path.write_text("not the distributed password list")
    with pytest.raises(ServiceError) as error:
        hash_password(
            "A unique stellar password",
            settings(
                password_blocklist=path,
                password_blocklist_sha256="0" * 64,
            ),
        )
    assert error.value.error.code == "password_policy_unavailable"


def test_email_domain_normalized_without_merging_local_parts():
    assert email_address("Observer@EXAMPLE.org")[0] == "Observer@example.org"
    assert email_address("observer@example.org")[0] != email_address("Observer@example.org")[0]
    assert email_address("astro@\u4f8b\u5b50.com")[0] == "astro@xn--fsqu00a.com"
    with pytest.raises(ServiceError):
        email_address("not-an-email")


def otp(secret, step):
    raw = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = raw[-1] & 15
    return f"{(struct.unpack('>I', raw[offset : offset + 4])[0] & 0x7FFFFFFF) % 1000000:06d}"


def test_totp_one_use_window_and_ascii(monkeypatch):
    monkeypatch.setattr("astroagent.auth_security.time.time", lambda: 3000)
    secret = base64.b32encode(b"fixed synthetic seed").decode()
    assert totp_step(secret, otp(secret, 100)) == 100
    assert totp_step(secret, otp(secret, 100), 100) is None
    assert totp_step(secret, otp(secret, 98)) is None
    assert totp_step(secret, "１２３４５６") is None


def test_secure_session_cookie_flags():
    from fastapi import Response

    from astroagent.api.auth import set_session

    response = Response()
    set_session(response, AuthSettings(_env_file=None, origin="https://example.org"), "synthetic")
    cookie = response.headers["set-cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "Max-Age=" in cookie.split("astroagent_preauth")[0]


def test_device_parsing_and_anomaly_detection():
    from types import SimpleNamespace

    from astroagent.auth_device import (
        build_anomalous_login_email,
        detect_login_anomalies,
        extract_client_context,
    )

    desktop_req = SimpleNamespace(
        headers={
            "user-agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "sec-ch-ua-platform": '"Windows"',
            "sec-ch-ua-mobile": "?0",
        },
        state=SimpleNamespace(
            trusted_client_country="CN",
            trusted_client_region="Shanghai",
            trusted_client_city="",
        ),
    )
    desktop_ctx = extract_client_context(desktop_req, "198.51.100.10")
    assert desktop_ctx.device_type == "desktop"
    assert desktop_ctx.os == "Windows 10/11"
    assert desktop_ctx.browser == "Chrome 131"
    assert desktop_ctx.country_code == "CN"
    assert desktop_ctx.location == "中国 · Shanghai"
    assert desktop_ctx.network_prefix == "198.51.100.0/24"

    mobile_req = SimpleNamespace(
        headers={
            "user-agent": (
                "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
                "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
            ),
        },
        state=SimpleNamespace(
            trusted_client_country="JP",
            trusted_client_region="Tokyo",
            trusted_client_city="",
        ),
    )
    mobile_ctx = extract_client_context(mobile_req, "203.0.113.45")
    assert mobile_ctx.device_type == "mobile"
    assert "iPhone" in mobile_ctx.device_name
    assert "Safari" in mobile_ctx.browser
    assert mobile_ctx.location == "日本 · Tokyo"

    history = [
        {
            "source_hash": "hash-cn",
            "network_prefix": desktop_ctx.network_prefix,
            "country_code": desktop_ctx.country_code,
            "login_location": desktop_ctx.location,
            "last_location": desktop_ctx.location,
            "device_type": desktop_ctx.device_type,
            "device_name": desktop_ctx.device_name,
            "os": desktop_ctx.os,
            "browser": desktop_ctx.browser,
        }
    ]
    assert (
        detect_login_anomalies(
            current=desktop_ctx, current_source_hash="hash-cn", recent_sessions=history
        )
        == []
    )
    anomalies = detect_login_anomalies(
        current=mobile_ctx, current_source_hash="hash-jp", recent_sessions=history
    )
    assert "different_location" in anomalies and "new_device" in anomalies
    mail_body = build_anomalous_login_email(
        current=mobile_ctx,
        reasons=anomalies,
        mfa_used=True,
        when_beijing="2026-11-25 08:30:00",
    )
    assert "203.0.113.45" in mail_body
    assert "日本 · Tokyo" in mail_body
    assert "不会强制退出" in mail_body


def test_revocation_between_download_chunks_stops_delivery():
    from types import SimpleNamespace

    from astroagent.auth_access import IdentityAccess

    principal = {
        "id": "synthetic",
        "namespace": "aa_" + "0" * 32,
        "admin": False,
        "active": True,
        "disabled": False,
        "approval_status": "approved",
    }
    revoked = False
    store = SimpleNamespace(authenticate=lambda *args: None if revoked else principal)
    identity = SimpleNamespace(
        store=store,
        ensure_control_lock=lambda: None,
        settings=AuthSettings(_env_file=None, origin="https://example.org"),
    )
    scope = {
        "type": "http",
        "path": "/api/v1/artifacts/synthetic/download",
        "method": "GET",
        "headers": [(b"cookie", b"astroagent_session=synthetic")],
        "app": SimpleNamespace(state=SimpleNamespace(identity=identity)),
    }
    messages = []

    async def application(scope, receive, send):
        nonlocal revoked
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"authorized chunk", "more_body": True})
        revoked = True
        await send(
            {"type": "http.response.body", "body": b"must not be delivered", "more_body": False}
        )

    async def send(message):
        messages.append(message)

    asyncio.run(IdentityAccess(application)(scope, None, send))
    assert [m.get("body") for m in messages if m["type"] == "http.response.body"] == [
        b"authorized chunk",
        b"",
    ]


def test_unapproved_principals_blocked_from_business_and_allowed_status_only():
    import json
    from types import SimpleNamespace

    from astroagent.auth_access import IdentityAccess

    for status, expected_code in (
        ("pending_review", "registration_pending_review"),
        ("rejected", "registration_rejected"),
    ):
        principal = {
            "id": "pending-user",
            "namespace": "aa_" + "1" * 32,
            "admin": False,
            "active": False,
            "disabled": False,
            "approval_status": status,
        }
        store = SimpleNamespace(authenticate=lambda *args, p=principal: p)
        identity = SimpleNamespace(
            store=store,
            ensure_control_lock=lambda: None,
            settings=AuthSettings(_env_file=None, origin="https://example.org"),
            csrf=lambda s: "csrf-ok",
        )

        async def run_req(method, path, identity=identity):
            msgs = []
            scope = {
                "type": "http",
                "path": path,
                "method": method,
                "headers": [
                    (b"cookie", b"astroagent_session=tok"),
                    (b"origin", b"https://example.org"),
                    (b"x-csrf-token", b"csrf-ok"),
                    (b"content-type", b"application/json"),
                ],
                "app": SimpleNamespace(state=SimpleNamespace(identity=identity)),
            }

            async def app_ok(s, r, send):
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"{}", "more_body": False})

            async def send(m):
                msgs.append(m)

            async def receive():
                return {"type": "http.request", "body": b"{}", "more_body": False}

            await IdentityAccess(app_ok)(scope, receive, send)
            start = next(m for m in msgs if m["type"] == "http.response.start")
            body = b"".join(m.get("body", b"") for m in msgs if m["type"] == "http.response.body")
            return start["status"], json.loads(body or b"{}")

        for biz_method, biz_path in (
            ("GET", "/api/v1/conversations"),
            ("GET", "/api/v1/projects"),
            ("GET", "/api/v1/literature/items"),
            ("GET", "/api/v1/admin/overview"),
        ):
            code, payload = asyncio.run(run_req(biz_method, biz_path))
            assert code == 403
            assert payload["error"]["code"] == expected_code

        code_status, _ = asyncio.run(run_req("GET", "/api/v1/auth/application-status"))
        assert code_status == 200
        code_logout, _ = asyncio.run(run_req("POST", "/api/v1/auth/logout"))
        assert code_logout == 200
