"""Bounded, tenant-local export of user-visible conversation text."""

import json
from datetime import UTC, datetime
from html import escape
from io import BytesIO
from time import monotonic
from zipfile import ZIP_DEFLATED, ZipFile

from astroagent.errors import ServiceError

MAX_CONVERSATIONS = 2_000
MAX_TURNS = 20_000
MAX_TEXT_BYTES = 16 * 1024 * 1024
MAX_FIELD_CHARS = 256 * 1024
BATCH_SIZE = 32
FILES = {
    "README.txt": "Guide and scope of this export",
    "manifest.json": "Export version, contents, and conversation counts",
    "account.json": "Account ID, username, and email address",
    "conversations.json": "Active and archived conversations, including user and assistant text",
    "chat.html": "Offline human-readable HTML transcript",
}
README = """Siderfolio account data export
==============================
Open chat.html in a browser to read your conversations offline.
See manifest.json for the export format and included files.

This ZIP includes your basic account information and conversation text, including archived chats.
It does not include deleted chats, attachments, generated files, tool results and debugging traces,
project files, account security details, or server configuration. A secret you typed into a chat
remains part of the chat text. Store this private export somewhere you trust.
"""


def too_large():
    return ServiceError(413, "account_export_too_large", "账号数据超过单次导出上限。")


def busy():
    return ServiceError(503, "account_export_busy", "暂时无法完成数据导出，请稍后再试。")


def _turn_projection(postgres):
    # Project only the transcript allowlist. No raw stored records cross the SQL boundary.
    def field(name):
        return f"(t.record::jsonb->>'{name}')" if postgres else f"json_extract(t.record,'$.{name}')"

    answer = (
        "(t.record::jsonb #>> '{response,answer}')"
        if postgres
        else "json_extract(t.record,'$.response.answer')"
    )
    message = field("message")
    max_chars = MAX_FIELD_CHARS
    return (
        f"{field('received_at')} AS received_at,{field('completed_at')} AS completed_at,"
        f"CASE WHEN length({message}) <= {max_chars} THEN {message} END AS message,"
        f"CASE WHEN length({answer}) <= {max_chars} THEN {answer} END AS answer,"
        f"(COALESCE(length({message}),0) > {max_chars} "
        f"OR COALESCE(length({answer}),0) > {max_chars}) AS too_large"
    )


def _snapshot(repository):
    text_size = 0
    turn_count = 0
    deadline = monotonic() + 15
    with repository.connection() as db:
        postgres = getattr(db, "dialect", None) == "postgresql"
        db.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY" if postgres else "BEGIN")
        try:
            if postgres:
                db.execute("SET LOCAL statement_timeout = '5s'")
            archive_column, archive_join = "NULL AS archived_at", ""
            if repository._has_archive_table(db):
                archive_column = "a.archived_at"
                archive_join = " LEFT JOIN conversation_archives a ON a.conversation_id=c.id"
            rows = db.execute(
                f"SELECT c.id,c.title,c.created_at,c.updated_at,{archive_column} "
                f"FROM conversations c{archive_join} ORDER BY c.created_at,c.id LIMIT ?",
                (MAX_CONVERSATIONS + 1,),
            ).fetchall()
            if len(rows) > MAX_CONVERSATIONS:
                raise too_large()
            conversations = {row["id"]: {**dict(row), "turns": []} for row in rows}
            projection = _turn_projection(postgres)
            after = ("", -1)
            while True:
                if monotonic() > deadline:
                    raise busy()
                batch = db.execute(
                    "SELECT t.id,t.conversation_id,t.ordinal,t.state AS status,"
                    f"{projection} FROM turns t "
                    "WHERE (t.conversation_id,t.ordinal)>(?,?) "
                    "ORDER BY t.conversation_id,t.ordinal LIMIT ?",
                    (*after, BATCH_SIZE),
                ).fetchall()
                if not batch:
                    break
                for row in batch:
                    turn_count += 1
                    if row["too_large"] or turn_count > MAX_TURNS:
                        raise too_large()
                    message, answer = row["message"] or "", row["answer"]
                    text_size += len(message.encode("utf-8")) + len((answer or "").encode("utf-8"))
                    if text_size > MAX_TEXT_BYTES:
                        raise too_large()
                    conversations[row["conversation_id"]]["turns"].append(
                        {
                            "id": row["id"],
                            "status": row["status"],
                            "received_at": row["received_at"],
                            "completed_at": row["completed_at"],
                            "message": message,
                            "answer": answer,
                        }
                    )
                after = (batch[-1]["conversation_id"], batch[-1]["ordinal"])
        finally:
            db.rollback()
    return list(conversations.values()), turn_count


def _html(conversations):
    yield (
        '<!doctype html>\n<html lang="en"><meta charset="utf-8">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'\"><title>Siderfolio chat export</title>"
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<style>body{font:16px/1.6 system-ui,sans-serif;max-width:56rem;margin:2rem auto;"
        "padding:0 1.2rem}section{margin-bottom:2rem;border-top:1px solid #aaa}"
        "article{margin:1.25rem 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;"
        "font:inherit;background:#f2f4f7;color:#15202b;padding:.75rem}</style>"
        "<h1>Siderfolio chat export</h1>\n"
    )
    if not conversations:
        yield "<p>No conversations to export.</p>\n"
    for conversation in conversations:
        status = "Archived" if conversation["archived_at"] else "Active"
        yield (
            f"<section><h2>{escape(conversation['title'])}</h2>"
            f"<p>{status} · {escape(conversation['created_at'])}</p>\n"
        )
        for turn in conversation["turns"]:
            yield f"<article><h3>You</h3><pre>{escape(turn['message'])}</pre>"
            if turn["answer"] is not None:
                yield f"<h3>Siderfolio</h3><pre>{escape(turn['answer'])}</pre>"
            elif turn["status"] != "completed":
                yield f"<p>Reply status: {escape(turn['status'])}</p>"
            yield "</article>\n"
        yield "</section>\n"
    yield "</html>\n"


def build_account_export(repository, user):
    now = datetime.now(UTC)
    conversations, turns = _snapshot(repository)
    archived = sum(bool(conversation["archived_at"]) for conversation in conversations)
    manifest = {
        "format": "siderfolio-account-export",
        "version": 1,
        "exported_at": now.isoformat(),
        "counts": {"active": len(conversations) - archived, "archived": archived, "turns": turns},
        "files": FILES,
    }
    email = user["email_display"]
    account = {
        "id": str(user["id"]),
        "username": (user.get("username") or "").strip() or email.split("@", 1)[0],
        "email": email,
    }
    encoder = json.JSONEncoder(ensure_ascii=False, indent=2)
    output = BytesIO()
    written = 0

    def write(archive, name, chunks):
        nonlocal written
        with archive.open(name, "w") as file:
            for chunk in chunks:
                data = chunk.encode("utf-8")
                written += len(data)
                if written > 3 * MAX_TEXT_BYTES:
                    raise too_large()
                file.write(data)

    with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=4) as archive:
        write(archive, "README.txt", (README,))
        write(archive, "manifest.json", encoder.iterencode(manifest))
        write(archive, "account.json", encoder.iterencode(account))
        write(archive, "conversations.json", encoder.iterencode(conversations))
        write(archive, "chat.html", _html(conversations))
    return f"siderfolio-data-{now.date().isoformat()}.zip", output.getvalue()
