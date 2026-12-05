"""Offline account export coverage using only synthetic, tenant-isolated fixtures."""

import json
import sqlite3
import unittest
from contextlib import contextmanager
from io import BytesIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient

from astroagent.api.account import router
from astroagent.auth_access import IdentityAccess
from astroagent.conversations import ConversationRepository
from astroagent.errors import ServiceError
from astroagent.main import service_error_handler

# This test can also run via unittest in the already-built offline backend image.
try:
    import pytest
except ImportError:
    pass
else:
    pytestmark = pytest.mark.identity

PATH = "/api/v1/account/export"
TIME = "2026-12-05T00:00:00+00:00"


class SyntheticRepository:
    _has_archive_table = staticmethod(ConversationRepository._has_archive_table)

    def __init__(self, path, *, archived=True):
        self.path = path
        with self.connection() as db:
            db.executescript(
                "CREATE TABLE conversations(id TEXT PRIMARY KEY,title TEXT,created_at TEXT,"
                "updated_at TEXT);CREATE TABLE turns(id TEXT,conversation_id TEXT,"
                "ordinal INTEGER,state TEXT,record TEXT,PRIMARY KEY(conversation_id,ordinal));"
            )
            if archived:
                ConversationRepository._ensure_archive_table(db)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    def add(self, identifier, title, turns, *, archived=False):
        with self.connection() as db:
            db.execute(
                "INSERT INTO conversations VALUES (?,?,?,?)", (identifier, title, TIME, TIME)
            )
            if archived:
                db.execute("INSERT INTO conversation_archives VALUES (?,?)", (identifier, TIME))
            for pos, (message, answer, status) in enumerate(turns, start=1):
                record = {
                    "received_at": TIME,
                    "completed_at": TIME if answer else None,
                    "message": message,
                    "response": {"answer": answer, "provider_payload": "SECRET_PROVIDER"},
                    "run_trace": {"credentials": "SECRET_TRACE"},
                    "attachments": [{"path": "/SECRET_ATTACHMENTS"}],
                    "error": "SECRET_ERROR",
                }
                db.execute(
                    "INSERT INTO turns VALUES (?,?,?,?,?)",
                    (f"{identifier}-turn-{pos}", identifier, pos, status, json.dumps(record)),
                )
            db.commit()


def principal(name, **changes):
    return {
        "id": name,
        "namespace": f"fixture-{name}",
        "active": True,
        "approval_status": "approved",
        "username": name,
        "email_display": f"{name}@example.invalid",
        "session_hash": "SECRET_SESSION",
        "password_hash": "SECRET_PASSWORD",
        "totp_secret": "SECRET_MFA",
        **changes,
    }


class AccountExportTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.alice = SyntheticRepository(f"{tmp}/alice.sqlite")
        self.bob = SyntheticRepository(f"{tmp}/bob.sqlite", archived=False)
        self.alice.add(
            "alpha",
            "<img src=x onerror=alert(1)>",
            [
                ("准备双星", "<script>secret()</script>", "completed"),
                ("follow up", None, "failed"),
            ],
        )
        self.alice.add("archived", "archived title", [], archived=True)
        self.bob.add(
            "other", "isolated other account", [("other message", "other reply", "completed")]
        )
        tenants = {"alice": self.alice, "bob": self.bob}
        sessions = {
            "alice-session": principal("alice"),
            "bob-session": principal("bob"),
            "pending": principal("alice", active=False, approval_status="pending_review"),
        }
        app = FastAPI()
        app.include_router(router)
        app.add_exception_handler(ServiceError, service_error_handler)
        app.add_middleware(IdentityAccess)
        app.state.identity = SimpleNamespace(
            ensure_control_lock=lambda: None,
            store=SimpleNamespace(authenticate=lambda token, touch=True: sessions.get(token)),
            tenants=SimpleNamespace(
                for_user=lambda user: SimpleNamespace(repository=tenants[user["id"]])
            ),
        )
        self.client = self.enterContext(TestClient(app))

    def get(self, session=None, path=PATH, **headers):
        if session:
            headers["cookie"] = f"astroagent_session={session}"
        return self.client.get(path, headers=headers)

    def test_login_approval_and_same_site_required(self):
        self.assertEqual(self.get().status_code, 401)
        self.assertEqual(self.get("pending").status_code, 403)
        response = self.get("alice-session", **{"sec-fetch-site": "cross-site"})
        self.assertEqual(response.status_code, 403)

    def test_zip_contains_only_approved_export_fields_for_authenticated_account(self):
        response = self.get("alice-session", PATH + "?user_id=bob")
        self.assertEqual(
            response.status_code, 200, response.text if response.status_code != 200 else ""
        )
        self.assertEqual(response.headers["content-type"], "application/zip")
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertRegex(
            response.headers["content-disposition"],
            r'^attachment; filename="siderfolio-data-\d{4}-\d{2}-\d{2}\.zip"$',
        )
        with ZipFile(BytesIO(response.content)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(
                set(archive.namelist()),
                {"README.txt", "manifest.json", "account.json", "conversations.json", "chat.html"},
            )
            self.assertEqual(
                json.loads(archive.read("account.json")),
                {"id": "alice", "username": "alice", "email": "alice@example.invalid"},
            )
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["counts"], {"active": 1, "archived": 1, "turns": 2})
            alpha, archived = json.loads(archive.read("conversations.json"))
            self.assertIsNone(alpha["archived_at"])
            self.assertEqual(archived["archived_at"], TIME)
            self.assertEqual(alpha["turns"][0]["message"], "准备双星")
            self.assertEqual(alpha["turns"][0]["answer"], "<script>secret()</script>")
            self.assertEqual(alpha["turns"][1]["status"], "failed")
            self.assertIsNone(alpha["turns"][1]["answer"])
            page = archive.read("chat.html").decode()
            self.assertIn("&lt;script&gt;secret()&lt;/script&gt;", page)
            self.assertIn("&lt;img src=x onerror=alert(1)&gt;", page)
            self.assertNotIn("<script>", page)
            self.assertNotIn("<img", page)
            combined = b"".join(archive.read(name) for name in archive.namelist())
            self.assertNotIn(b"SECRET_", combined)
            self.assertNotIn(b"isolated other account", combined)
        with ZipFile(BytesIO(self.get("bob-session").content)) as archive:
            self.assertEqual(json.loads(archive.read("manifest.json"))["counts"]["active"], 1)
            self.assertNotIn("准备双星".encode(), archive.read("conversations.json"))

    def test_capacity_limits_error_instead_of_partial_zip(self):
        for key, value in (("MAX_CONVERSATIONS", 1), ("MAX_TURNS", 1), ("MAX_FIELD_CHARS", 4)):
            with self.subTest(key=key), patch(f"astroagent.account_export.{key}", value):
                response = self.get("alice-session")
                self.assertEqual(response.status_code, 413)
                self.assertEqual(response.json()["error"]["code"], "account_export_too_large")

    def test_export_handles_empty_account_and_multiple_turn_batches(self):
        with self.bob.connection() as db:
            db.execute("DELETE FROM turns")
            db.execute("DELETE FROM conversations")
            db.commit()
        with ZipFile(BytesIO(self.get("bob-session").content)) as archive:
            self.assertEqual(json.loads(archive.read("conversations.json")), [])
        with patch("astroagent.account_export.BATCH_SIZE", 1):
            with ZipFile(BytesIO(self.get("alice-session").content)) as archive:
                alpha = json.loads(archive.read("conversations.json"))[0]
                self.assertEqual([t["message"] for t in alpha["turns"]], ["准备双星", "follow up"])
