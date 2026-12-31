"""Production identity middleware and real PostgreSQL, using disposable databases."""

import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from urllib.parse import parse_qs, urlsplit, urlunsplit
from uuid import uuid4

import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from psycopg import sql
from starlette.websockets import WebSocketDisconnect

from astroagent.auth_config import AuthSettings
from astroagent.auth_store import AuthStore, generate_invite_code, normalize_invite_code
from astroagent.config import LocalSettings
from astroagent.errors import ServiceError

pytestmark = [pytest.mark.identity, pytest.mark.postgres]
ORIGIN = "http://127.0.0.1:5173"
PASSWORD = "Synthetic nebula entropy 2048"


@pytest.fixture
def identity_client(monkeypatch, tmp_path):
    if os.getenv("ASTROAGENT_RUN_POSTGRES_TESTS") != "1":
        pytest.skip("Identity integration requires a disposable PostgreSQL environment")
    url = os.getenv("ASTROAGENT_TEST_DATABASE_URL", "")
    parsed = urlsplit(url)
    assert parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    assert parsed.path.startswith("/astroagent_test") and not parsed.query and not parsed.fragment
    name = "astroagent_test_identity_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as db:
        db.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
    target = urlunsplit(parsed._replace(path="/" + name))
    try:
        with psycopg.connect(target, autocommit=True) as db:
            db.execute("CREATE EXTENSION vector")
            db.execute("CREATE EXTENSION pg_trgm")
        monkeypatch.setenv("ASTROAGENT_DATABASE_URL", target)
        monkeypatch.setenv("ASTROAGENT_AUTH_ORIGIN", ORIGIN)
        monkeypatch.setenv("ASTROAGENT_AUTH_LOCAL_HTTP", "true")
        monkeypatch.setenv("ASTROAGENT_AUTH_SECRET", Fernet.generate_key().decode())
        monkeypatch.setenv("ASTROAGENT_RAG_MODEL_PATH", str(tmp_path / "synthetic-embedding"))
        monkeypatch.setenv("ASTROAGENT_RAG_MODEL_SHA256", "f" * 64)
        monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-key-not-valid")
        for key, value in {
            "HOST": "smtp.example.org",
            "USER": "fixture@example.org",
            "PASSWORD": "synthetic-not-a-credential",
            "FROM": "fixture@example.org",
        }.items():
            monkeypatch.setenv("ASTROAGENT_AUTH_SMTP_" + key, value)
        from astroagent.auth_mail import MailWorker
        from astroagent.main import app

        monkeypatch.setattr(MailWorker, "start", lambda self: None)
        monkeypatch.setattr(MailWorker, "close", lambda self: None)
        store = AuthStore(LocalSettings(), AuthSettings())
        store.install()
        with TestClient(app, base_url=ORIGIN) as client:
            assert app.state.identity is not None, app.state.storage_code
            client.identity = app.state.identity
            client.store = store
            client.fresh = lambda: TestClient(app, base_url=ORIGIN)
            yield client
    finally:
        with psycopg.connect(url, autocommit=True) as db:
            db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def post(client, path, body, method="POST"):
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200, response.text
    return client.request(
        method,
        "/api/v1/" + path,
        json=body,
        headers={
            "Origin": ORIGIN,
            "X-CSRF-Token": response.json()["csrf_token"],
        },
    )


def mail_token(client, email):
    with client.store.connect() as db:
        row = db.execute(
            "SELECT o.payload FROM public.auth_outbox o JOIN public.auth_users u "
            "ON u.id=o.user_id WHERE u.email_key=%s AND o.state='pending' "
            "ORDER BY o.created_at DESC LIMIT 1",
            (email,),
        ).fetchone()
    payload = json.loads(client.store.crypto.decrypt(row["payload"].encode()))
    return parse_qs(urlsplit(payload["url"]).fragment)["token"][0]


def seed_invite(client, code=None, *, max_uses=None, expires_at=None):
    display = normalize_invite_code(code) if code else generate_invite_code()
    with client.store.connect() as db:
        db.execute(
            "INSERT INTO public.auth_invites "
            "(id, code_key, code_display, note, max_uses, expires_at) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (str(uuid4()), display, display, "test", max_uses, expires_at),
        )
    return display


def account(client, email="observer@example.org", *, login=True, approved=True):
    invite = seed_invite(client, max_uses=1)
    response = post(
        client,
        "auth/register",
        {"email": email, "request_id": str(uuid4()), "invite_code": invite},
    )
    assert response.status_code == 200, response.text
    token = mail_token(client, email)
    response = post(client, "auth/activate/confirm", {"token": token})
    assert response.status_code == 200, response.text
    setup = response.json()["setup_token"]
    assert (
        post(client, "auth/activate/complete", {"token": setup, "password": PASSWORD}).status_code
        == 200
    )
    if approved:
        with client.store.connect() as db:
            row = db.execute(
                "UPDATE public.auth_users SET active=true, approval_status='approved' "
                "WHERE email_key=%s RETURNING id",
                (email,),
            ).fetchone()
            db.execute(
                "UPDATE public.auth_registration_applications SET status='approved', "
                "reviewed_at=now() WHERE user_id=%s",
                (row["id"],),
            )
    if login:
        response = post(client, "auth/login", {"email": email, "password": PASSWORD})
        assert response.status_code == 200, response.text
    return token, setup


def synthetic_admin(client):
    """Promote only this disposable database's synthetic account."""
    account(client)
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_users SET admin=true")


def test_retired_authenticator_routes_and_schema_are_absent(identity_client):
    client = identity_client
    account(client)
    for path in ("auth/totp/enroll", "auth/totp/confirm", "auth/totp/disable"):
        assert post(client, path, {}).status_code == 404
    user = client.get("/api/v1/auth/session").json()["user"]
    assert "totp_enabled" not in user and "mfa_verified" not in user
    with client.store.connect() as db:
        assert (
            db.execute("SELECT to_regclass('public.auth_recovery') AS relation").fetchone()[
                "relation"
            ]
            is None
        )
        columns = db.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name IN ('auth_users','auth_sessions')"
        ).fetchall()
        assert not {"totp_secret", "totp_pending", "totp_pending_until", "totp_step", "mfa_at"} & {
            row["column_name"] for row in columns
        }


def test_legacy_authenticator_retirement_refuses_bound_account_and_preserves_login(
    identity_client,
):
    from pathlib import Path

    client = identity_client
    account(client)
    cookie = client.cookies.get("astroagent_session")
    migration = (
        Path(__file__).resolve().parents[1] / "migrations/0004_retire_authenticator.sql"
    ).read_text(encoding="utf-8")
    with client.store.connect() as db:
        db.execute("ALTER TABLE public.auth_users ADD COLUMN totp_secret text")
        db.execute("ALTER TABLE public.auth_users ADD COLUMN totp_pending text")
        db.execute("ALTER TABLE public.auth_users ADD COLUMN totp_pending_until timestamptz")
        db.execute("ALTER TABLE public.auth_users ADD COLUMN totp_step bigint DEFAULT -1")
        db.execute("ALTER TABLE public.auth_sessions ADD COLUMN mfa_at timestamptz")
        db.execute("CREATE TABLE public.auth_recovery (hash text)")
        db.execute("UPDATE public.auth_users SET totp_secret='synthetic legacy marker'")
    with pytest.raises(ServiceError) as denied:
        client.store.check()
    assert denied.value.status_code == 503
    with pytest.raises(psycopg.Error):
        with client.store.connect() as db:
            db.execute(migration)
    with client.store.connect() as db:
        db.execute(
            "UPDATE public.auth_users SET totp_secret=NULL, totp_pending='synthetic pending'"
        )
    with client.store.connect() as db:
        db.execute(migration)
    client.store.check()
    assert client.store.authenticate(cookie) is not None
    assert client.get("/api/v1/auth/session").is_success
    assert post(client, "auth/logout", {}).is_success
    assert post(
        client, "auth/login", {"email": "observer@example.org", "password": PASSWORD}
    ).is_success


def test_admin_password_login_keeps_admin_access(identity_client):
    client = identity_client
    synthetic_admin(client)
    assert client.get("/api/v1/admin/overview").status_code == 200
    assert post(client, "auth/logout", {}).status_code == 200
    assert client.get("/api/v1/auth/session").status_code == 401
    relogin = post(client, "auth/login", {"email": "observer@example.org", "password": PASSWORD})
    assert relogin.status_code == 200, relogin.text
    assert client.get("/api/v1/auth/session").json()["user"]["admin"] is True
    assert client.get("/api/v1/admin/overview").status_code == 200


def test_self_deletion_confirms_email_and_preserves_other_tenants(identity_client):
    client = identity_client
    email = "observer@example.org"
    account(client, email)
    other = client.fresh()
    other.store = client.store
    account(other, "second@example.org")
    conversation = post(client, "conversations", {"title": "Synthetic owner conversation"})
    assert conversation.status_code == 201
    wrong = post(client, "auth/delete-account", {"confirm_email": "second@example.org"})
    assert wrong.status_code == 400 and wrong.json()["error"]["code"] == "confirm_email_mismatch"
    assert client.get("/api/v1/conversations").status_code == 200

    deleted = post(client, "auth/delete-account", {"confirm_email": email})
    assert deleted.status_code == 200, deleted.text
    assert client.get("/api/v1/auth/session").status_code == 401
    assert other.get("/api/v1/auth/session").status_code == 200


def test_provider_admin_boundary_encryption_revision_and_secret_retention(identity_client):
    from astroagent.model_providers import KEY

    client = identity_client
    account(client)
    path = "admin/model-providers"
    assert client.get("/api/v1/" + path).status_code == 403
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_users SET admin=true")
    assert client.get("/api/v1/" + path).status_code == 200
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_sessions SET reauth_at=NULL")
    value = client.get("/api/v1/" + path).json()
    body = {
        "revision": value["revision"],
        "id": "synthetic",
        "name": "Synthetic provider",
        "base_url": "https://models.example.org/v1",
        "api_key": "synthetic-qa-private-key",
        "protocol": "gemini",
        "models": [{"id": "synthetic-model", "label": "Synthetic"}],
    }
    response = post(client, path, body, "PUT")
    assert response.status_code == 200, response.text
    assert "synthetic-qa-private-key" not in response.text
    saved = response.json()
    assert saved["revision"] == value["revision"] + 1
    with client.store.connect() as db:
        encrypted = db.execute(
            "SELECT value FROM public.auth_meta WHERE key=%s", (KEY,)
        ).fetchone()["value"]
        assert "synthetic-qa-private-key" not in encrypted
        assert (
            "synthetic-qa-private-key" in client.store.crypto.decrypt(encrypted.encode()).decode()
        )
    assert post(client, path, body, "PUT").status_code == 409
    body.pop("api_key")
    body["revision"] = saved["revision"]
    body["name"] = "Synthetic renamed"
    response = post(client, path, body, "PUT")
    assert response.status_code == 200, response.text
    body["revision"] = response.json()["revision"]
    body["base_url"] = "https://different.example.org/v1"
    assert post(client, path, body, "PUT").status_code == 422
    chosen = response.json()["providers"][-1]["models"][0]["selection_id"]
    response = post(client, path + "/default", {"model": chosen, "revision": body["revision"]})
    assert response.status_code == 200, response.text
    assert client.get("/api/v1/models").json()["default_model"] == chosen
    status = client.get("/api/v1/setup/status")
    assert status.status_code == 200, status.text
    assert status.json()["answering_model"] == chosen
    assert "synthetic-qa-private-key" not in status.text
    assert post(client, "setup/initialize", {"confirmed": True}).status_code == 404
    removed = post(client, path + "/synthetic", {"revision": response.json()["revision"]}, "DELETE")
    assert removed.status_code == 200, removed.text
    assert chosen not in {m["id"] for m in client.get("/api/v1/models").json()["models"]}
    assert post(client, "admin/mail/" + str(uuid4()) + "/retry", {}).status_code == 409


def test_provider_validation_redacts_key_and_blocks_internal_directory(
    identity_client, monkeypatch
):
    import socket

    client = identity_client
    synthetic_admin(client)
    body = {
        "revision": 0,
        "id": "synthetic",
        "name": "Synthetic",
        "base_url": "http://127.0.0.1",
        "api_key": "synthetic-qa-private-key",
    }
    response = post(client, "admin/model-providers", body, "PUT")
    assert response.status_code == 422 and "synthetic-qa-private-key" not in response.text
    body["base_url"] = "https://models.example.org/v1"
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))],
    )
    response = post(client, "admin/model-providers/discover", body)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "provider_address_invalid"
    assert client.put("/api/v1/admin/model-providers", json=body).status_code == 403


def test_password_is_required_before_session(identity_client):
    client = identity_client
    synthetic_admin(client)
    email = "observer@example.org"
    assert post(client, "auth/logout", {}).status_code == 200
    wrong = post(client, "auth/login", {"email": email, "password": "wrong-password"})
    assert wrong.status_code == 401
    # Clear synthetic backoff to isolate credential checking.
    with client.store.connect() as db:
        db.execute("DELETE FROM public.auth_attempts")
    response = post(client, "auth/login", {"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    assert client.get("/api/v1/auth/session").status_code == 200


def test_session_revocation_is_owned_and_protects_current(identity_client):
    client = identity_client
    account(client)
    original = client.cookies.get("astroagent_session")
    assert (
        post(
            client, "auth/login", {"email": "observer@example.org", "password": PASSWORD}
        ).status_code
        == 200
    )
    # A new login explicitly revokes an authenticated previous browser, so use an
    # independent unauthenticated cookie jar for the second synthetic browser.
    other = client.fresh()
    assert (
        post(
            other, "auth/login", {"email": "observer@example.org", "password": PASSWORD}
        ).status_code
        == 200
    )
    sessions = client.get("/api/v1/auth/sessions").json()
    current = next(s for s in sessions if s["current"])
    target = next(s for s in sessions if not s["current"])
    body = {"session_id": target["id"]}
    assert (
        post(client, "auth/sessions/revoke", {**body, "session_id": current["id"]}).status_code
        == 409
    )
    assert post(client, "auth/sessions/revoke", {**body, "session_id": "0" * 64}).status_code == 404
    assert post(client, "auth/sessions/revoke", body).status_code == 200
    assert other.get("/api/v1/auth/session").status_code == 401
    assert client.get("/api/v1/auth/session").status_code == 200
    assert original != client.cookies.get("astroagent_session")
    foreign = client.fresh()
    foreign.store = client.store
    account(foreign, "second@example.org")
    foreign_id = foreign.get("/api/v1/auth/sessions").json()[0]["id"]
    assert (
        post(client, "auth/sessions/revoke", {**body, "session_id": foreign_id}).status_code == 404
    )
    assert foreign.get("/api/v1/auth/session").status_code == 200


def test_all_business_routes_deny_anonymous_before_body(identity_client):
    from astroagent.auth_access import PUBLIC
    from astroagent.main import app

    client = identity_client
    protected = 0
    for path, operations in app.openapi()["paths"].items():
        for verb in operations:
            method = verb.upper()
            if path == "/health" or (method, path) in PUBLIC:
                continue
            response = client.request(method, path)
            assert response.status_code == 401, (method, path, response.status_code)
            protected += 1
    assert protected > 75
    for path in ("/api/v1/missing", "/api/v1/%2e%2e/admin", "/openapi.json", "/docs"):
        assert client.get(path).status_code == 401
    with pytest.raises(WebSocketDisconnect) as error:
        with client.websocket_connect("/api/v1/events"):
            pytest.fail("Anonymous WebSocket must never be accepted")
    assert error.value.code == 4401


def test_registration_scanner_replay_and_cookie_policy(identity_client):
    client = identity_client
    email, request_id = "observer@example.org", str(uuid4())
    body = {"email": email, "request_id": request_id, "invite_code": seed_invite(client)}
    assert post(client, "auth/register", body).status_code == 200
    token = mail_token(client, email)
    assert client.get("/activate#token=" + token).status_code == 401
    with client.store.connect() as db:
        assert not db.execute("SELECT active FROM public.auth_users").fetchone()["active"]
        assert token not in str(db.execute("SELECT hash FROM public.auth_tokens").fetchall())
    assert post(client, "auth/register", body).status_code == 200
    assert mail_token(client, email) == token
    setup = post(client, "auth/activate/confirm", {"token": token}).json()["setup_token"]
    assert post(client, "auth/activate/confirm", {"token": token}).status_code == 422
    complete = post(client, "auth/activate/complete", {"token": setup, "password": PASSWORD})
    assert complete.status_code == 200
    assert complete.json()["approval_status"] == "pending_review"
    with client.store.connect() as db:
        row = db.execute(
            "SELECT active, approval_status FROM public.auth_users WHERE email_key=%s", (email,)
        ).fetchone()
        assert not row["active"] and row["approval_status"] == "pending_review"
        db.execute(
            "UPDATE public.auth_users SET active=true, approval_status='approved' "
            "WHERE email_key=%s",
            (email,),
        )
    assert (
        post(client, "auth/activate/complete", {"token": setup, "password": PASSWORD}).status_code
        == 422
    )
    response = post(client, "auth/login", {"email": email, "password": PASSWORD})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "Max-Age=" in cookie.split("astroagent_preauth")[0]
    assert client.get("/api/v1/auth/session").json()["user"]["email"] == email
    assert post(client, "auth/logout", {}).status_code == 200
    assert client.get("/api/v1/conversations").status_code == 401


def test_csrf_origin_body_limit_and_error_redaction(identity_client):
    client = identity_client
    csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    body = {
        "email": "observer@example.org",
        "request_id": str(uuid4()),
        "invite_code": "SF-CSRF-TEST",
    }
    assert client.post("/api/v1/auth/register", json=body).status_code == 403
    assert (
        client.post(
            "/api/v1/auth/register",
            json=body,
            headers={
                "Origin": "https://evil.example.org",
                "X-CSRF-Token": csrf,
            },
        ).status_code
        == 403
    )
    response = client.post(
        "/api/v1/auth/login",
        content='{"password":"' + "z" * 17000 + '"}',
        headers={
            "Origin": ORIGIN,
            "X-CSRF-Token": csrf,
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 413 and "z" * 100 not in response.text
    response = post(client, "auth/login", {"password": "synthetic-secret-marker"})
    assert response.status_code == 422 and "synthetic-secret-marker" not in response.text


def test_two_accounts_isolate_ids_and_missing_table_never_falls_back(identity_client):
    client = identity_client
    account(client)
    first = post(client, "conversations", {"title": "First account private data"})
    assert first.status_code == 201, first.text
    identifier = first.json()["id"]
    project = post(client, "projects", {"name": "First private project"}).json()
    first_cookie = client.cookies.get("astroagent_session")
    assert post(client, "auth/logout", {}).status_code == 200
    account(client, "second@example.org")
    assert client.get("/api/v1/conversations").json() == []
    assert client.get("/api/v1/conversations/" + identifier).status_code == 404
    assert client.get("/api/v1/projects/" + project["id"]).status_code == 404
    assert (
        post(client, "conversations/" + identifier, {"title": "stolen"}, "PATCH").status_code == 404
    )
    second = post(client, "conversations", {"title": "Second private data"})
    assert second.status_code == 201
    user = client.identity.store.authenticate(client.cookies.get("astroagent_session"))
    service = client.identity.tenants.for_user(user)
    with client.store.connect() as db:
        db.execute(
            sql.SQL("ALTER TABLE {}.conversations RENAME TO missing_conversations").format(
                sql.Identifier(user["namespace"])
            )
        )
        db.execute("CREATE TABLE public.conversations(id text, title text)")
        db.execute("INSERT INTO public.conversations VALUES ('public-private','must not leak')")
    with pytest.raises((psycopg.errors.UndefinedTable, ServiceError)):
        service.repository.list()
    assert not client.identity.store.authenticate(first_cookie)


@pytest.mark.parametrize("expiry", ["absolute", "revoked", "disabled"])
def test_session_expiry_and_disable_fail_closed(identity_client, expiry):
    client = identity_client
    account(client)
    with client.store.connect() as db:
        statement = {
            "absolute": "UPDATE public.auth_sessions SET expires_at=now()-interval '1 second'",
            "revoked": "UPDATE public.auth_sessions SET revoked=true",
            "disabled": "UPDATE public.auth_users SET disabled=true,generation=generation+1",
        }[expiry]
        db.execute(statement)
    assert client.get("/api/v1/conversations").status_code == 401


def test_reset_revokes_all_sessions_and_tokens(identity_client):
    client = identity_client
    account(client)
    cookie = client.cookies.get("astroagent_session")
    response = post(
        client,
        "auth/forgot-password",
        {"email": "observer@example.org", "request_id": str(uuid4())},
    )
    assert response.status_code == 200
    token = mail_token(client, "observer@example.org")
    new_password = "Another synthetic nebula password 4096"
    assert (
        post(client, "auth/reset-password", {"token": token, "password": new_password}).status_code
        == 200
    )
    assert not client.store.authenticate(cookie)
    assert (
        post(client, "auth/reset-password", {"token": token, "password": new_password}).status_code
        == 422
    )
    assert (
        post(
            client, "auth/login", {"email": "observer@example.org", "password": new_password}
        ).status_code
        == 200
    )


def test_wrong_key_and_lost_lock_fail_closed(identity_client):
    client = identity_client
    account(client)
    wrong = AuthStore(
        LocalSettings(),
        client.identity.settings.model_copy(
            update={
                "secret": AuthSettings(
                    _env_file=None,
                    origin=ORIGIN,
                    local_http=True,
                    secret=Fernet.generate_key().decode(),
                ).secret,
            }
        ),
    )
    with pytest.raises(ServiceError) as error:
        wrong.check()
    assert error.value.error.code == "identity_key_mismatch"
    client.identity.guard.close()
    assert client.get("/api/v1/conversations").status_code == 503


def test_encrypted_outbox_submission_and_expired_mail(identity_client, monkeypatch):
    client = identity_client
    post(
        client,
        "auth/register",
        {
            "email": "observer@example.org",
            "request_id": str(uuid4()),
            "invite_code": seed_invite(client),
        },
    )
    token = mail_token(client, "observer@example.org")
    worker = client.identity.mail
    row = worker.take()
    assert token not in row["payload"] and "observer@example.org" not in row["payload"]
    sent = []

    @contextmanager
    def smtp(*args, **kwargs):
        assert kwargs["context"].check_hostname and kwargs["timeout"] == 10

        class Connection:
            def login(self, *credentials):
                pass

            def send_message(self, message):
                sent.append(message)

        yield Connection()

    monkeypatch.setattr("astroagent.auth_mail.smtplib.SMTP_SSL", smtp)
    monkeypatch.setattr(worker.settings, "smtp_from", "Siderfolio <fixture@example.org>")
    worker.deliver(row)
    assert len(sent) == 1
    assert sent[0]["From"].addresses[0].display_name == "Firmament"
    assert sent[0]["From"].addresses[0].addr_spec == "fixture@example.org"
    assert sent[0]["Subject"] == "Firmament 邮箱验证"
    plain_part = sent[0].get_body(preferencelist=("plain",))
    html_part = sent[0].get_body(preferencelist=("html",))
    assert plain_part is not None and token in plain_part.get_content()
    assert html_part is not None and token in html_part.get_content()
    assert plain_part.get_content().startswith("Firmament\n\n")
    assert 'alt="Firmament"' in html_part.get_content()
    assert "#f6f8fa" in html_part.get_content()
    assert "#0f171e" in html_part.get_content()
    assert "#52c397" in html_part.get_content()
    assert "cid:siderfolio-logo@siderfolio" in html_part.get_content()
    assert any(
        part.get_content_type() == "image/png"
        and part.get("Content-ID") == "<siderfolio-logo@siderfolio>"
        for part in sent[0].walk()
    )
    with client.store.connect() as db:
        state = db.execute("SELECT state,payload FROM public.auth_outbox").fetchone()
        assert state == {"state": "submitted", "payload": ""}
        db.execute("UPDATE public.auth_outbox SET created_at=now()-interval '61 seconds'")
    post(client, "auth/resend", {"email": "observer@example.org", "request_id": str(uuid4())})
    row = worker.take()
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_tokens SET expires_at=now()-interval '1 second'")
    worker.deliver(row)
    assert len(sent) == 1
    with client.store.connect() as db:
        assert (
            db.execute("SELECT state FROM public.auth_outbox WHERE id=%s", (row["id"],)).fetchone()[
                "state"
            ]
            == "cancelled"
        )


def test_disabled_generation_blocks_existing_worker_repository(identity_client):
    client = identity_client
    account(client)
    post(client, "conversations", {"title": "Synthetic ongoing task"})
    user = client.store.authenticate(client.cookies.get("astroagent_session"))
    repository = client.identity.tenants.for_user(user).repository
    with client.store.connect() as db:
        db.execute(
            "UPDATE public.auth_users SET generation=generation+1 WHERE id=%s", (user["id"],)
        )
    with pytest.raises(ServiceError) as error:
        repository.create("must not commit")
    assert error.value.error.code == "account_unavailable"


def test_generation_change_during_transaction_rolls_back(identity_client):
    client = identity_client
    account(client)
    post(client, "conversations", {"title": "Before revocation"})
    user = client.store.authenticate(client.cookies.get("astroagent_session"))
    repository = client.identity.tenants.for_user(user).repository
    with repository.connection() as db:
        with pytest.raises(ServiceError):
            with repository.transaction(db):
                db.execute("UPDATE conversations SET title=?", ("must roll back",))
                with client.store.connect() as control:
                    control.execute("UPDATE public.auth_users SET generation=generation+1")
        assert db.execute("SELECT title FROM conversations").fetchone()[0] == "Before revocation"


def test_concurrent_email_confirmation_is_one_use(identity_client):
    client = identity_client
    post(
        client,
        "auth/register",
        {
            "email": "observer@example.org",
            "request_id": str(uuid4()),
            "invite_code": seed_invite(client),
        },
    )
    token = mail_token(client, "observer@example.org")
    from astroagent.main import app

    def confirm():
        # No second lifespan: both browser sessions use the one production runtime.
        other = TestClient(app, base_url=ORIGIN)
        try:
            return post(other, "auth/activate/confirm", {"token": token}).status_code
        finally:
            other.close()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: confirm(), range(2)))
    assert sorted(results) == [200, 422]


def test_admin_role_and_self_lockout_boundary(identity_client):
    client = identity_client
    account(client)
    assert client.get("/api/v1/admin/overview").status_code == 403
    user = client.store.authenticate(client.cookies.get("astroagent_session"))
    # Explicit fixture promotion, never a first-user production default.
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_users SET admin=true WHERE id=%s", (user["id"],))
    assert client.get("/api/v1/conversations").status_code == 200
    assert client.get("/api/v1/admin/overview").status_code == 200
    response = post(
        client,
        "admin/users/" + user["id"],
        {
            "action": "disable",
            "reason": "account_review",
        },
        "PATCH",
    )
    assert response.status_code == 409 and response.json()["error"]["code"] == "self_lockout"
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_sessions SET reauth_at=now()-interval '6 minutes'")
    assert post(client, "admin/mail/" + str(uuid4()) + "/retry", {}).status_code == 409


def test_offline_maintenance_refuses_running_backend(identity_client, monkeypatch):
    from astroagent.identity_cli import main

    account(identity_client)
    monkeypatch.setattr("sys.argv", ["identity", "initialize"])
    with pytest.raises(ValueError, match="Stop all"):
        main()


def test_email_rate_limit_idempotency_and_expiry(identity_client):
    client = identity_client
    request = {
        "email": "observer@example.org",
        "request_id": str(uuid4()),
        "invite_code": seed_invite(client),
    }
    assert post(client, "auth/register", request).status_code == 200
    token = mail_token(client, request["email"])
    resend_request = {key: value for key, value in request.items() if key != "invite_code"}
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_tokens SET expires_at=now()-interval '1 second'")
    assert post(client, "auth/activate/confirm", {"token": token}).status_code == 422
    for _ in range(4):
        assert post(client, "auth/resend", resend_request).status_code == 200
    assert post(client, "auth/resend", resend_request).status_code == 429
    with client.store.connect() as db:
        assert db.execute("SELECT count(*) AS n FROM public.auth_outbox").fetchone()["n"] == 1


def test_tenant_document_vector_and_archive_roundtrip(identity_client):
    from test_rag_postgres import project_with_document

    from astroagent.rag_schemas import IndexRequest, RagQuery

    client = identity_client
    account(client)
    csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    client.headers.update({"Origin": ORIGIN, "X-CSRF-Token": csrf})
    root, document = project_with_document(client)
    user = client.store.authenticate(client.cookies.get("astroagent_session"))
    service = client.identity.tenants.for_user(user)

    class Embedder:
        def identity(self):
            return "f" * 64

        def encode(self, texts):
            return [[1 / math.sqrt(384)] * 384 for _ in texts]

    service.rag.embedder = Embedder()
    project_id = root.rsplit("/", 1)[-1]
    revision = client.get(root).json()["revision"]
    result = service.rag.build(
        project_id,
        IndexRequest(client_request_id=str(uuid4()), expected_revision=revision, confirmed=True),
    )
    assert result.state == "ready"
    evidence = service.rag.preview(project_id, RagQuery(question="binary cluster"))
    assert evidence.semantic_status == "ready"
    document_path = root + "/documents/" + document["id"]
    content_path = document_path + "/versions/" + document["current_version_id"] + "/content"
    original = client.get(content_path)
    assert original.status_code == 200 and b"Binary cluster" in original.content
    revision = client.get(root).json()["revision"]
    exported = client.post(
        root + "/archive", json={"expected_revision": revision, "format_version": 6}
    )
    assert exported.status_code == 200, exported.text
    client.headers.clear()
    assert post(client, "auth/logout", {}).status_code == 200
    account(client, "second@example.org")
    assert client.get(document_path).status_code == 404
    assert client.get(content_path).status_code == 404


def test_smtp_rejection_does_not_activate_account(identity_client, monkeypatch):
    import smtplib

    client = identity_client
    post(
        client,
        "auth/register",
        {
            "email": "observer@example.org",
            "request_id": str(uuid4()),
            "invite_code": seed_invite(client),
        },
    )
    worker = client.identity.mail

    @contextmanager
    def rejected(*args, **kwargs):
        raise smtplib.SMTPAuthenticationError(535, b"synthetic credential failure")
        yield  # pragma: no cover

    monkeypatch.setattr("astroagent.auth_mail.smtplib.SMTP_SSL", rejected)
    monkeypatch.setattr(worker.stop, "wait", lambda _: worker.stop.set())
    worker.run()
    with client.store.connect() as db:
        row = db.execute("SELECT state,error_class FROM public.auth_outbox").fetchone()
        assert row == {"state": "failed", "error_class": "smtp_authentication"}
        assert not db.execute("SELECT active FROM public.auth_users").fetchone()["active"]


def test_login_denials_are_generic_and_backoff_is_enforced(identity_client):
    client = identity_client
    account(client, login=False)
    response = post(
        client, "auth/login", {"email": "observer@example.org", "password": "wrong password"}
    )
    assert response.status_code == 401
    public_error = response.json()
    assert (
        post(
            client, "auth/login", {"email": "observer@example.org", "password": PASSWORD}
        ).status_code
        == 429
    )
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_attempts SET blocked_until=now()-interval '1 second'")
    response = post(
        client, "auth/login", {"email": "unknown@example.org", "password": "wrong password"}
    )
    assert response.status_code == 401 and response.json() == public_error


def test_offline_admin_preview_confirmation_and_no_default_admin(identity_client, monkeypatch):
    from astroagent.identity_cli import main

    client = identity_client
    account(client)
    user = client.store.authenticate(client.cookies.get("astroagent_session"))
    assert not user["admin"]
    client.identity.close()
    argv = ["identity", "bootstrap-admin", "--email", "observer@example.org"]
    monkeypatch.setattr("sys.argv", argv)
    main()
    with client.store.connect() as db:
        assert not db.execute("SELECT admin FROM public.auth_users").fetchone()["admin"]
    monkeypatch.setattr("sys.argv", [*argv, "--apply"])
    monkeypatch.setattr("builtins.input", lambda _: "wrong-confirmation")
    with pytest.raises(ValueError, match="Confirmation"):
        main()
    monkeypatch.setattr("builtins.input", lambda _: user["id"])
    main()
    with client.store.connect() as db:
        assert db.execute("SELECT admin FROM public.auth_users").fetchone()["admin"]
    assert not client.store.authenticate(client.cookies.get("astroagent_session"))


def test_expired_mail_lease_recovers_and_exhaustion_stops_retry(identity_client, monkeypatch):
    client = identity_client
    post(
        client,
        "auth/register",
        {
            "email": "observer@example.org",
            "request_id": str(uuid4()),
            "invite_code": seed_invite(client),
        },
    )
    worker = client.identity.mail
    first = worker.take()
    assert first and worker.take() is None
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_outbox SET lease_until=now()-interval '1 second'")
    second = worker.take()
    assert second["id"] == first["id"] and second["attempts"] == 1
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_outbox SET attempts=5,lease_until=now()-interval '1 second'")
    assert worker.take() is None
    monkeypatch.setattr(worker.stop, "wait", lambda _: worker.stop.set())
    worker.run()
    with client.store.connect() as db:
        row = db.execute("SELECT state,error_class,attempts FROM public.auth_outbox").fetchone()
        assert row == {"state": "failed", "error_class": "retry_exhausted", "attempts": 5}


def test_starttls_precedes_authentication_and_submission(identity_client, monkeypatch):
    client = identity_client
    post(
        client,
        "auth/register",
        {
            "email": "observer@example.org",
            "request_id": str(uuid4()),
            "invite_code": seed_invite(client),
        },
    )
    worker = client.identity.mail
    worker.settings.smtp_mode = "starttls"
    operations = []

    @contextmanager
    def smtp(*args, **kwargs):
        assert "context" not in kwargs

        class Connection:
            def ehlo(self):
                operations.append("ehlo")

            def starttls(self, context):
                assert context.check_hostname
                operations.append("starttls")

            def login(self, *args):
                operations.append("login")

            def send_message(self, message):
                operations.append("submit")

        yield Connection()

    monkeypatch.setattr("astroagent.auth_mail.smtplib.SMTP", smtp)
    worker.deliver(worker.take())
    assert operations == ["ehlo", "starttls", "ehlo", "login", "submit"]


def test_profile_is_private_and_persists_in_session(identity_client):
    client = identity_client
    account(client)
    user = client.store.authenticate(client.cookies.get("astroagent_session"))
    response = post(client, "auth/profile", {"username": "Research Observer"})
    assert response.status_code == 200, response.text
    assert client.get("/api/v1/auth/session").json()["user"]["username"] == "Research Observer"
    for username in ("", "x" * 33, "bad\x00name"):
        assert post(client, "auth/profile", {"username": username}).status_code in (400, 422)
    post(client, "auth/logout", {})
    account(client, "second@example.org")
    assert post(client, "auth/profile", {"username": "Other Observer"}).status_code == 200
    with client.store.connect() as db:
        assert (
            db.execute(
                "SELECT username FROM public.auth_users WHERE id=%s", (user["id"],)
            ).fetchone()["username"]
            == "Research Observer"
        )


def test_existing_identity_schema_accepts_username_feature(identity_client):
    client = identity_client
    account(client)
    with client.store.connect() as db:
        db.execute("ALTER TABLE public.auth_users DROP COLUMN username")
    client.store.check()
    response = post(client, "auth/profile", {"username": "Upgraded Observer"})
    assert response.status_code == 200, response.text


def test_current_persistent_session_renewal_preserves_revocation(identity_client):
    client = identity_client
    account(client)
    cookie = client.cookies.get("astroagent_session")
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_sessions SET expires_at=now()+interval '20 minutes'")
        before = db.execute("SELECT expires_at FROM public.auth_sessions").fetchone()["expires_at"]
    client.store.authenticate(cookie)
    client.store.check()
    with client.store.connect() as db:
        after = db.execute("SELECT expires_at FROM public.auth_sessions").fetchone()["expires_at"]
    assert after > before, "Current persistent-login behavior renews a valid session"
    with client.store.connect() as db:
        db.execute("UPDATE public.auth_sessions SET revoked=true")
    client.store.check()
    assert client.store.authenticate(cookie) is None


def test_existing_browser_session_survives_network_change_and_new_login(identity_client):
    client = identity_client
    account(client)
    with client.store.connect() as db:
        db.execute(
            "UPDATE public.auth_sessions SET source_hash='synthetic-other-network', "
            "last_seen=now()-interval '1 day'"
        )
    assert client.get("/api/v1/auth/session").status_code == 200

    other = client.fresh()
    try:
        response = post(
            other, "auth/login", {"email": "observer@example.org", "password": PASSWORD}
        )
        assert response.status_code == 200, response.text
        assert other.get("/api/v1/auth/session").status_code == 200
        assert client.get("/api/v1/conversations").status_code == 200
    finally:
        other.close()


def test_current_email_continue_flow_and_resend_cooldown(identity_client):
    client = identity_client
    account(client, login=False)
    known = post(
        client, "auth/continue", {"email": "observer@example.org", "request_id": str(uuid4())}
    )
    assert known.status_code == 200
    assert known.json() == {"action": "login"}
    body = {"email": "new@example.org", "request_id": str(uuid4())}
    unregistered = post(client, "auth/continue", body)
    assert unregistered.status_code == 200
    assert unregistered.json() == {"action": "invite_required"}
    with client.store.connect() as db:
        assert (
            db.execute(
                "SELECT count(*) AS n FROM public.auth_users WHERE email_key='new@example.org'"
            ).fetchone()["n"]
            == 0
        )
    invalid = post(client, "auth/register", {**body, "invite_code": "INVALID-CODE"})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "invalid_invite_code"
    invite = seed_invite(client, max_uses=1)
    first = post(
        client,
        "auth/register",
        {"email": "new@example.org", "request_id": str(uuid4()), "invite_code": invite},
    )
    assert first.status_code == 200 and first.json()["action"] == "activate_sent"
    assert 0 < first.json()["cooldown"] <= 60
    second = post(client, "auth/continue", {**body, "request_id": str(uuid4())})
    assert second.status_code == 200
    assert second.json()["action"] == "activate_sent" and 0 < second.json()["cooldown"] <= 60
    with client.store.connect() as db:
        count = db.execute(
            "SELECT count(*) AS n FROM public.auth_outbox o JOIN public.auth_users u "
            "ON u.id=o.user_id WHERE u.email_key='new@example.org'"
        ).fetchone()["n"]
        assert count == 1


def test_multidevice_details_anomaly_email_non_revoking_and_revoke_others(identity_client):
    client = identity_client
    win_ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
    iphone_ua = (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
        "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
    )
    client.headers.update({"User-Agent": win_ua})
    account(client)

    # Simulate an active prior session from a different network/country and device.
    with client.store.connect() as db:
        db.execute(
            "UPDATE public.auth_sessions SET source_hash='known-cn-source', "
            "login_ip='198.51.100.10', last_ip='198.51.100.10', "
            "network_prefix='198.51.100.0/24', country_code='CN', "
            "login_location='中国 · Shanghai', last_location='中国 · Shanghai'"
        )

    other = client.fresh()
    third = client.fresh()
    try:
        other.headers.update({"User-Agent": iphone_ua})
        resp = post(other, "auth/login", {"email": "observer@example.org", "password": PASSWORD})
        assert resp.status_code == 200, resp.text
        # Both devices stay logged in simultaneously; anomaly does NOT force logout.
        assert client.get("/api/v1/auth/session").status_code == 200
        assert other.get("/api/v1/auth/session").status_code == 200

        with client.store.connect() as db:
            mail_row = db.execute(
                "SELECT payload FROM public.auth_outbox WHERE purpose='security' "
                "ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            assert mail_row is not None
            payload = json.loads(client.store.crypto.decrypt(mail_row["payload"].encode()))
            assert payload["subject"] == "Firmament 异常登录提醒"
            assert "iPhone" in payload["message"]
            assert "不会强制退出" in payload["message"]

        third.headers.update({"User-Agent": win_ua})
        assert (
            post(
                third, "auth/login", {"email": "observer@example.org", "password": PASSWORD}
            ).status_code
            == 200
        )

        device_list = client.get("/api/v1/auth/sessions").json()
        assert len(device_list) == 3
        assert device_list[0]["current"] is True
        assert device_list[0]["device_type"] == "desktop"
        assert "Chrome" in device_list[0]["browser"]
        mobile_item = next(item for item in device_list if item["device_type"] == "mobile")
        assert mobile_item["is_anomalous"] is True
        assert "new_device" in mobile_item["anomaly_reasons"]
        assert "iPhone" in mobile_item["user_agent"]

        revoked = post(client, "auth/sessions/revoke-others", {})
        assert revoked.status_code == 200, revoked.text
        assert revoked.json()["revoked_count"] == 2
        assert client.get("/api/v1/auth/session").status_code == 200
        assert other.get("/api/v1/auth/session").status_code == 401
        assert third.get("/api/v1/auth/session").status_code == 401
    finally:
        other.close()
        third.close()


def test_invite_code_registration_and_admin_management(identity_client):
    client = identity_client
    assert (
        post(
            client, "auth/resend", {"email": "ghost@example.org", "request_id": str(uuid4())}
        ).status_code
        == 200
    )
    with client.store.connect() as db:
        assert (
            db.execute(
                "SELECT count(*) AS n FROM public.auth_users WHERE email_key='ghost@example.org'"
            ).fetchone()["n"]
            == 0
        )
        assert db.execute("SELECT count(*) AS n FROM public.auth_outbox").fetchone()["n"] == 0

    account(client)
    assert client.get("/api/v1/admin/invites").status_code == 403
    assert post(client, "admin/invites", {"max_uses": 1}).status_code == 403

    with client.store.connect() as db:
        db.execute("UPDATE public.auth_users SET admin=true")
        db.execute("UPDATE public.auth_sessions SET reauth_at=now()-interval '6 minutes'")
    single_resp = post(client, "admin/invites", {"max_uses": 1, "note": "Single use batch"})
    assert single_resp.status_code == 200, single_resp.text
    single = single_resp.json()
    assert single["code"].startswith("SF-") and single["status"] == "active"

    custom_resp = post(
        client,
        "admin/invites",
        {"code": "team-2026", "max_uses": 2, "expires_in_days": 30, "note": "Lab invite"},
    )
    assert custom_resp.status_code == 200, custom_resp.text
    custom = custom_resp.json()
    assert custom["code"] == "TEAM-2026" and custom["status"] == "active"
    assert post(client, "admin/invites", {"code": "team-2026"}).status_code == 409

    listed = client.get("/api/v1/admin/invites")
    assert listed.status_code == 200 and len(listed.json()) >= 2

    reg = client.fresh()
    try:
        r1 = post(
            reg,
            "auth/register",
            {
                "email": "invitee1@example.org",
                "request_id": str(uuid4()),
                "invite_code": f"  {single['code'].lower()} ",
            },
        )
        assert r1.status_code == 200, r1.text
        r2 = post(
            reg,
            "auth/register",
            {
                "email": "invitee2@example.org",
                "request_id": str(uuid4()),
                "invite_code": single["code"],
            },
        )
        assert r2.status_code == 422 and r2.json()["error"]["code"] == "invalid_invite_code"

        after_use = client.get("/api/v1/admin/invites").json()
        single_after = next(item for item in after_use if item["id"] == single["id"])
        assert single_after["used_count"] == 1 and single_after["status"] == "exhausted"

        with client.store.connect() as db:
            db.execute(
                "UPDATE public.auth_invites SET expires_at=now()-interval '1 minute' WHERE id=%s",
                (custom["id"],),
            )
        expired_reg = post(
            reg,
            "auth/register",
            {
                "email": "invitee3@example.org",
                "request_id": str(uuid4()),
                "invite_code": "team-2026",
            },
        )
        assert expired_reg.status_code == 422

        live_resp = post(client, "admin/invites", {"code": "DELETE-ME", "max_uses": 5})
        assert live_resp.status_code == 200
        live_id = live_resp.json()["id"]
        assert post(client, f"admin/invites/{live_id}", {}, "DELETE").status_code == 200
        assert post(client, f"admin/invites/{live_id}", {}, "DELETE").status_code == 404
        deleted_reg = post(
            reg,
            "auth/register",
            {
                "email": "invitee4@example.org",
                "request_id": str(uuid4()),
                "invite_code": "DELETE-ME",
            },
        )
        assert deleted_reg.status_code == 422

        with client.store.connect() as db:
            events = {
                row["event"]
                for row in db.execute("SELECT DISTINCT event FROM public.auth_audit").fetchall()
            }
            assert {
                "invite_created",
                "invite_redeemed",
                "invite_rejected",
                "invite_deleted",
            } <= events
    finally:
        reg.close()


def test_registration_approval_workflow_permissions_and_idempotency(identity_client):
    client = identity_client
    synthetic_admin(client)

    # Existing approved admin keeps normal business access
    assert client.get("/api/v1/conversations").status_code == 200

    # Create a multi-use invite code
    inv = post(client, "admin/invites", {"code": "REVIEW-2026", "max_uses": 5}).json()

    # 1. Applicant A: invite -> email verification -> pending_review -> approved
    app_a = client.fresh()
    app_b = client.fresh()
    try:
        r_a = post(
            app_a,
            "auth/register",
            {
                "email": "pending.a@example.org",
                "request_id": str(uuid4()),
                "invite_code": inv["code"],
                "note": "Dali Observatory",
            },
        )
        assert r_a.status_code == 200
        tok_a = mail_token(client, "pending.a@example.org")
        setup_a = post(app_a, "auth/activate/confirm", {"token": tok_a}).json()["setup_token"]
        comp_a = post(
            app_a,
            "auth/activate/complete",
            {"token": setup_a, "password": PASSWORD, "username": "Alice"},
        )
        assert comp_a.status_code == 200
        assert comp_a.json()["approval_status"] == "pending_review"

        # Applicant A logs in -> restricted status-only session
        login_a = post(
            app_a, "auth/login", {"email": "pending.a@example.org", "password": PASSWORD}
        )
        assert login_a.status_code == 200
        assert login_a.json()["action"] == "application_status"
        assert login_a.json()["approval_status"] == "pending_review"

        sess_a = app_a.get("/api/v1/auth/session")
        assert sess_a.status_code == 200
        assert sess_a.headers["x-astroagent-approval-status"] == "pending_review"
        assert sess_a.json()["user"]["approval_status"] == "pending_review"

        # Status query succeeds while business APIs are denied
        st_a = app_a.get("/api/v1/auth/application-status")
        assert st_a.status_code == 200
        assert st_a.json()["status"] == "pending_review"
        assert st_a.json()["applicant_note"] == "Dali Observatory"
        for blocked_path in (
            "/api/v1/conversations",
            "/api/v1/projects",
            "/api/v1/literature/items",
        ):
            resp = app_a.get(blocked_path)
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "registration_pending_review"

        # Unauthenticated status lookup works with valid credentials
        lookup_a = post(
            client.fresh(),
            "auth/application-status",
            {"email": "pending.a@example.org", "password": PASSWORD},
        )
        assert lookup_a.status_code == 200 and lookup_a.json()["status"] == "pending_review"

        # 2. Applicant B: invite -> email verification -> rejected
        assert (
            post(
                app_b,
                "auth/register",
                {
                    "email": "reject.b@example.org",
                    "request_id": str(uuid4()),
                    "invite_code": inv["code"],
                    "note": "Guest",
                },
            ).status_code
            == 200
        )
        tok_b = mail_token(client, "reject.b@example.org")
        setup_b = post(app_b, "auth/activate/confirm", {"token": tok_b}).json()["setup_token"]
        assert (
            post(
                app_b,
                "auth/activate/complete",
                {"token": setup_b, "password": PASSWORD, "username": "Bob"},
            ).status_code
            == 200
        )

        # Admin lists pending_review applications
        apps_resp = client.get("/api/v1/admin/applications?status=pending_review")
        assert apps_resp.status_code == 200
        pending_list = apps_resp.json()
        app_a_id = next(
            item["id"] for item in pending_list if item["email"] == "pending.a@example.org"
        )
        app_b_id = next(
            item["id"] for item in pending_list if item["email"] == "reject.b@example.org"
        )

        # Approve A (with idempotent replay + duplicate check)
        req_approve = str(uuid4())
        rev_a1 = post(
            client,
            f"admin/applications/{app_a_id}/review",
            {"decision": "approve", "note": "Verified member", "request_id": req_approve},
        )
        assert rev_a1.status_code == 200
        assert rev_a1.json()["already_processed"] is False
        assert rev_a1.json()["notification_queued"] is True
        assert rev_a1.json()["application"]["status"] == "approved"
        assert rev_a1.json()["application"]["review_note"] == "Verified member"

        # Replay exact same request_id -> idempotent, no duplicate notification
        rev_a_replay = post(
            client,
            f"admin/applications/{app_a_id}/review",
            {"decision": "approve", "note": "Verified member", "request_id": req_approve},
        )
        assert rev_a_replay.status_code == 200
        assert rev_a_replay.json()["already_processed"] is True
        assert rev_a_replay.json()["notification_queued"] is False

        # Different request_id on already-reviewed application -> 409
        rev_a_dup = post(
            client,
            f"admin/applications/{app_a_id}/review",
            {"decision": "reject", "note": "Late change", "request_id": str(uuid4())},
        )
        assert rev_a_dup.status_code == 409

        # Applicant A can now access business APIs!
        assert (
            app_a.get("/api/v1/auth/session").headers["x-astroagent-approval-status"] == "approved"
        )
        assert app_a.get("/api/v1/conversations").status_code == 200

        # Reject B (requires note)
        assert (
            post(
                client,
                f"admin/applications/{app_b_id}/review",
                {"decision": "reject", "note": "", "request_id": str(uuid4())},
            ).status_code
            == 400
        )
        rev_b = post(
            client,
            f"admin/applications/{app_b_id}/review",
            {"decision": "reject", "note": "Incomplete affiliation", "request_id": str(uuid4())},
        )
        assert rev_b.status_code == 200 and rev_b.json()["application"]["status"] == "rejected"

        # Duplicate reject -> 409 and does not send another email
        assert (
            post(
                client,
                f"admin/applications/{app_b_id}/review",
                {"decision": "approve", "note": "Retry", "request_id": str(uuid4())},
            ).status_code
            == 409
        )

        # Rejected applicant B can check status but cannot access business APIs
        login_b = post(app_b, "auth/login", {"email": "reject.b@example.org", "password": PASSWORD})
        assert login_b.status_code == 200 and login_b.json()["approval_status"] == "rejected"
        assert (
            app_b.get("/api/v1/auth/application-status").json()["review_note"]
            == "Incomplete affiliation"
        )
        biz_b = app_b.get("/api/v1/conversations")
        assert biz_b.status_code == 403 and biz_b.json()["error"]["code"] == "registration_rejected"

        # Verify exactly 1 decision email queued per applicant
        with client.store.connect() as db:
            a_mails = db.execute(
                "SELECT o.purpose FROM public.auth_outbox o JOIN public.auth_users u "
                "ON u.id=o.user_id WHERE u.email_key='pending.a@example.org' "
                "AND o.purpose IN ('registration_approved','registration_rejected')"
            ).fetchall()
            b_mails = db.execute(
                "SELECT o.purpose FROM public.auth_outbox o JOIN public.auth_users u "
                "ON u.id=o.user_id WHERE u.email_key='reject.b@example.org' "
                "AND o.purpose IN ('registration_approved','registration_rejected')"
            ).fetchall()
            assert [r["purpose"] for r in a_mails] == ["registration_approved"]
            assert [r["purpose"] for r in b_mails] == ["registration_rejected"]
    finally:
        app_a.close()
        app_b.close()


def test_v27_worker_finishes_one_run_and_keeps_it_account_private(identity_client, monkeypatch):
    from langchain_core.messages import AIMessage, AIMessageChunk

    from astroagent.agent import AstroAgent
    from astroagent.agent_schema import install_v27_all_existing_tenants, install_v27_control_plane
    from astroagent.api import conversations
    from astroagent.config import Settings
    from scripts.synthetic_services import SyntheticAds, SyntheticGaia, SyntheticSimbad

    class SyntheticModel:
        def invoke(self, _messages):
            return AIMessage(content="Synthetic v2.7 answer.")

        def stream(self, _messages):
            for part in ("Synthetic ", "v2.7 ", "answer."):
                yield AIMessageChunk(content=part)
                time.sleep(0.12)

    def agent():
        return AstroAgent(
            SyntheticModel(),
            SyntheticSimbad(),
            Settings(_env_file=None, deepseek_api_key=""),
            SyntheticAds(),
            SyntheticGaia(),
        )

    monkeypatch.setattr(conversations, "get_agent", agent)
    monkeypatch.setattr("astroagent.agent_runs.get_agent", agent)
    client = identity_client
    account(client, email="owner@example.org")
    project = post(client, "projects", {"name": "Synthetic scope"})
    assert project.status_code == 201, project.text
    conversation = post(
        client, "conversations", {"title": "Synthetic v2.7", "project_id": project.json()["id"]}
    )
    assert conversation.status_code == 201, conversation.text
    key = conversation.json()["id"]
    body = {
        "client_request_id": str(uuid4()),
        "message": "请解释引力是什么，不使用外部数据。",
        "mode": "agent",
        "expected_revision": 0,
    }
    # Existing account and conversation precede the control-plane upgrade.
    with client.store.connect() as db:
        from astroagent.agent_schema import control_plane_ready

        assert not control_plane_ready(db)
    rejected = post(client, f"conversations/{key}/runs", body)
    assert rejected.status_code == 503, rejected.text
    assert "agent_control_plane_unavailable" in rejected.text
    assert client.get("/api/v1/runs").json() == []
    with client.store.connect() as db:
        install_v27_control_plane(db)
        install_v27_all_existing_tenants(db)
        assert control_plane_ready(db)
    assert client.get(f"/api/v1/conversations/{key}").json()["id"] == key
    submitted = post(client, f"conversations/{key}/runs", body)
    assert submitted.status_code == 201, submitted.text
    run_id = submitted.json()["id"]
    repeat = post(client, f"conversations/{key}/runs", body)
    assert repeat.status_code == 200 and repeat.json()["id"] == run_id
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        run = client.get(f"/api/v1/runs/{run_id}")
        assert run.status_code == 200, run.text
        if run.json()["finished_at"]:
            break
        time.sleep(0.1)
    final = run.json()
    assert final["state"] == "succeeded", (final["error_code"], final["error_message"])
    assert final["project_id"] == project.json()["id"]
    assert final["answer_text"] == "Synthetic v2.7 answer."
    assert sum(ev["type"] == "run.finished" for ev in final["events"]) == 1
    # Durably replay the exact streamed reply with no late, duplicate or missing text.
    replay = client.get(f"/api/v1/runs/{run_id}/events?after=0")
    assert replay.status_code == 200
    events = [
        json.loads(line[6:])
        for line in replay.text.splitlines()
        if line.startswith("data: ") and '"type"' in line
    ]
    assert (
        "".join(event["payload"]["text"] for event in events if event["type"] == "message.delta")
        == final["answer_text"]
    )
    seqs = [event["seq"] for event in events]
    assert seqs == sorted(set(seqs))
    assert events[-1]["type"] == "run.finished"
    assert len(client.get(f"/api/v1/conversations/{key}").json()["turns"]) == 1
    with closing(client.fresh()) as stranger:
        stranger.store = client.store
        account(stranger, email="stranger@example.org")
        assert stranger.get(f"/api/v1/runs/{run_id}").status_code == 404
        assert stranger.get("/api/v1/runs").json() == []


def test_invite_only_registration_without_email_configuration(identity_client, monkeypatch):
    from pydantic import SecretStr

    client = identity_client
    synthetic_admin(client)
    settings = client.identity.settings
    original_smtp = {
        name: getattr(settings, name)
        for name in ("smtp_host", "smtp_user", "smtp_from", "smtp_password")
    }
    for name in ("smtp_host", "smtp_user", "smtp_from"):
        monkeypatch.setattr(settings, name, "")
    monkeypatch.setattr(settings, "smtp_password", SecretStr(""))
    assert client.get("/api/v1/auth/csrf").json()["registration_available"]
    invite = seed_invite(client, max_uses=1)
    applicant = client.fresh()
    try:
        email = "invite-only@example.org"
        body = {"email": email, "request_id": str(uuid4())}
        response = post(applicant, "auth/continue", body)
        assert response.json() == {"action": "invite_required", "email_activation_required": False}
        # Neither missing credentials nor an invalid invite can reserve a user.
        assert post(applicant, "auth/register", {**body, "invite_code": invite}).status_code == 422
        payload = {**body, "username": "Astronomer", "password": PASSWORD}
        assert (
            post(applicant, "auth/register", {**payload, "invite_code": "INVALID-CODE"}).status_code
            == 422
        )
        result = post(applicant, "auth/register", {**payload, "invite_code": invite})
        assert result.status_code == 200, result.text
        assert result.json()["action"] == "pending_review"
        duplicate = post(applicant, "auth/register", {**payload, "invite_code": invite})
        assert duplicate.status_code == 409
        exhausted = post(
            applicant,
            "auth/register",
            {**payload, "email": "other@example.org", "invite_code": invite},
        )
        assert exhausted.status_code == 422
        with client.store.connect() as db:
            row = db.execute(
                "SELECT u.id,u.active,u.approval_status,a.email_verified_at,a.id AS application_id "
                "FROM public.auth_users u JOIN public.auth_registration_applications a "
                "ON u.id=a.user_id WHERE u.email_key=%s",
                (email,),
            ).fetchone()
            assert row["active"] is False and row["approval_status"] == "pending_review"
            assert row["email_verified_at"] is None
            for table in ("auth_tokens", "auth_outbox"):
                assert (
                    db.execute(
                        sql.SQL("SELECT count(*) AS n FROM public.{} WHERE user_id=%s").format(
                            sql.Identifier(table)
                        ),
                        (row["id"],),
                    ).fetchone()["n"]
                    == 0
                )
            assert (
                db.execute(
                    "SELECT used_count FROM public.auth_invites WHERE code_key=%s", (invite,)
                ).fetchone()["used_count"]
                == 1
            )
        login = post(applicant, "auth/login", {"email": email, "password": PASSWORD})
        assert login.status_code == 200 and login.json()["action"] == "application_status"
        assert applicant.get("/api/v1/conversations").status_code == 403
        review = post(
            client,
            f"admin/applications/{row['application_id']}/review",
            {"decision": "approve", "note": "Synthetic approval", "request_id": str(uuid4())},
        )
        assert review.status_code == 200 and review.json()["notification_queued"] is False
        assert applicant.get("/api/v1/conversations").status_code == 200
        assert post(applicant, "auth/forgot-password", body).status_code == 503

        # Configuring SMTP later does not prove ownership of the address.
        # Return the same generic result as an unknown email without creating a token.
        for name, value in original_smtp.items():
            monkeypatch.setattr(settings, name, value)
        assert client.identity.email_ready
        response = post(applicant, "auth/forgot-password", {**body, "request_id": str(uuid4())})
        unknown = post(
            applicant,
            "auth/forgot-password",
            {"email": "unknown@example.org", "request_id": str(uuid4())},
        )
        assert response.status_code == unknown.status_code == 200
        assert response.json() == unknown.json()
        with client.store.connect() as db:
            for table in ("auth_tokens", "auth_outbox"):
                assert (
                    db.execute(
                        sql.SQL("SELECT count(*) AS n FROM public.{} WHERE user_id=%s").format(
                            sql.Identifier(table)
                        ),
                        (row["id"],),
                    ).fetchone()["n"]
                    == 0
                )
            # Simulate a still-valid reset link issued by an earlier vulnerable version.
            from astroagent.auth_security import digest, opaque

            stale_token = opaque()
            db.execute(
                "INSERT INTO public.auth_tokens VALUES (%s,%s,'reset',"
                "now()+interval '5 minutes',NULL)",
                (digest(stale_token), row["id"]),
            )
        existing_cookie = applicant.cookies.get("astroagent_session")
        denied = post(
            applicant,
            "auth/reset-password",
            {"token": stale_token, "password": "Another synthetic nebula password 4096"},
        )
        assert denied.status_code == 422
        assert denied.json()["error"]["code"] == "email_link_invalid"
        assert client.store.authenticate(existing_cookie) is not None
        assert applicant.get("/api/v1/conversations").status_code == 200
    finally:
        applicant.close()


def test_invite_only_mode_cannot_bypass_configured_mail_or_closed_registration(
    identity_client, monkeypatch
):
    from pydantic import SecretStr

    client = identity_client
    settings = client.identity.settings
    invite = seed_invite(client, max_uses=1)
    body = {
        "email": "mode@example.org",
        "request_id": str(uuid4()),
        "invite_code": invite,
        "username": "Mode Test",
        "password": PASSWORD,
    }
    assert post(client, "auth/register", body).status_code == 409
    # Partial configuration is a configuration fault, never an invitation to bypass email.
    monkeypatch.setattr(settings, "smtp_password", SecretStr(""))
    assert not client.get("/api/v1/auth/csrf").json()["registration_available"]
    assert (
        post(
            client, "auth/continue", {"email": body["email"], "request_id": body["request_id"]}
        ).status_code
        == 503
    )
    for name in ("smtp_host", "smtp_user", "smtp_from"):
        monkeypatch.setattr(settings, name, "")
    monkeypatch.setattr(settings, "registration_enabled", False)
    assert not client.get("/api/v1/auth/csrf").json()["registration_available"]
    assert post(client, "auth/register", body).status_code == 403
    with client.store.connect() as db:
        assert (
            db.execute(
                "SELECT used_count FROM public.auth_invites WHERE code_key=%s", (invite,)
            ).fetchone()["used_count"]
            == 0
        )
        assert (
            db.execute(
                "SELECT count(*) AS n FROM public.auth_users WHERE email_key=%s", (body["email"],)
            ).fetchone()["n"]
            == 0
        )


@pytest.mark.parametrize("path", ["model-providers", "admin/model-providers"])
def test_provider_accepts_more_than_32_models_and_preserves_total_limit(identity_client, path):
    client = identity_client
    if path.startswith("admin/"):
        synthetic_admin(client)
    else:
        account(client)
    revision = client.get("/api/v1/" + path).json()["revision"]
    models = [{"id": f"synthetic-model-{i}", "label": f"Synthetic {i}"} for i in range(40)]
    body = {
        "revision": revision,
        "id": "synthetic-bulk",
        "name": "Synthetic bulk provider",
        "base_url": "https://models.example.org/v1",
        "api_key": "synthetic-qa-private-key",
        "models": models,
    }
    response = post(client, path, body, "PUT")
    assert response.status_code == 200, response.text
    saved = response.json()
    provider = next(p for p in saved["providers"] if p["id"] == body["id"])
    assert [model["id"] for model in provider["models"]] == [model["id"] for model in models]
    assert provider["models"][-1]["selection_id"] in {
        model["id"] for model in client.get("/api/v1/models").json()["models"]
    }
    assert "synthetic-qa-private-key" not in response.text
    body["revision"] = saved["revision"]
    body["models"] = [{"id": f"synthetic-model-{i}", "label": f"Synthetic {i}"} for i in range(257)]
    rejected = post(client, path, body, "PUT")
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "provider_model_limit"
    latest = client.get("/api/v1/" + path).json()
    assert latest["revision"] == saved["revision"]
    assert len(next(p for p in latest["providers"] if p["id"] == body["id"])["models"]) == 40
