"""Opt-in workspace defaults in the authenticated user's PostgreSQL schema."""

import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StringConstraints

from astroagent.api.conversations import Service
from astroagent.errors import ServiceError
from astroagent.workspace_alerts import events

router = APIRouter(prefix="/api/v1/workspace-preferences", tags=["preferences"])
Key = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z][a-zA-Z0-9]{0,63}$")]
Value = Annotated[str, StringConstraints(max_length=128)]
RETIRED_PROJECT_PREF_KEYS = frozenset(
    {"projectPin", "projectColor", "projectIcon", "stage", "cover"}
)


class WorkspaceDefaults(BaseModel):
    values: dict[Key, Value] = Field(default_factory=dict, max_length=160)


def _strip_retired(values: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in values.items() if k not in RETIRED_PROJECT_PREF_KEYS}


@router.get("")
def load_defaults(service: Service) -> WorkspaceDefaults:
    with service.repository.connection() as db:
        if db.execute("SELECT to_regclass('workspace_defaults')").fetchone()[0] is None:
            return WorkspaceDefaults()
        row = db.execute("SELECT record FROM workspace_defaults WHERE id=1").fetchone()
        if not row:
            return WorkspaceDefaults()
        loaded = WorkspaceDefaults.model_validate_json(row[0])
        return WorkspaceDefaults(values=_strip_retired(loaded.values))


@router.patch("")
def patch_defaults(body: WorkspaceDefaults, service: Service) -> WorkspaceDefaults:
    repo = service.repository
    with repo.connection() as db, repo.transaction(db):
        db.execute(
            "CREATE TABLE IF NOT EXISTS workspace_defaults "
            "(id INTEGER PRIMARY KEY CHECK (id=1), record TEXT NOT NULL)"
        )
        db.execute(
            (
                "INSERT INTO workspace_defaults (id, record) VALUES (1, ?) ON "
                "CONFLICT (id) DO NOTHING"
            ),
            (json.dumps({"values": {}}),),
        )
        row = db.execute("SELECT record FROM workspace_defaults WHERE id=1 FOR UPDATE").fetchone()
        merged = _strip_retired(WorkspaceDefaults.model_validate_json(row[0]).values)
        for key, value in _strip_retired(body.values).items():
            if key.startswith("guide"):
                if value not in {"completed", "skipped"}:
                    raise ServiceError(422, "guide_progress_invalid", "无效的导览进度。")
                if merged.get(key) == "completed":
                    continue
            merged[key] = value
        result = WorkspaceDefaults(values=merged)
        db.execute(
            ("UPDATE workspace_defaults SET record=? WHERE id=1"), (result.model_dump_json(),)
        )
        return result


class MailPreferences(BaseModel):
    topics: list[
        Literal[
            "compute",
            "failure",
            "review",
            "invite",
            "agent_done",
            "agent_failed",
            "agent_approval",
        ]
    ] = Field(default_factory=list, max_length=7)
    minutes: Literal[60, 360, 1440] = 1440


@router.get("/alerts")
def read_alerts(request: Request, service: Service, since: datetime | None = None):
    identity = request.app.state.identity
    user = request.state.principal
    now = datetime.now(UTC)
    with identity.store.connect() as db:
        if since is not None:
            start = max(since.astimezone(UTC), now - timedelta(days=7))
            return {"until": now, "counts": events(db, user, start, now)}
        prefs = MailPreferences()
        if db.execute("SELECT to_regclass('public.workspace_alerts') AS t").fetchone()["t"]:
            row = db.execute(
                "SELECT topics,minutes FROM public.workspace_alerts WHERE account_id=%s",
                (user["id"],),
            ).fetchone()
            if row:
                prefs = MailPreferences(**row)
        return {"mail": prefs, "ready": identity.settings.mail_ready}


@router.put("/alerts")
def save_alerts(request: Request, service: Service, body: MailPreferences) -> MailPreferences:
    identity = request.app.state.identity
    if body.topics and not identity.settings.mail_ready:
        raise ServiceError(503, "mail_unavailable", "邮件服务未配置。")
    user_id = request.state.principal["id"]
    with identity.store.connect() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS public.workspace_alerts ("
            "account_id text PRIMARY KEY REFERENCES public.auth_users(id) ON DELETE CASCADE,"
            "topics text[] NOT NULL, minutes integer NOT NULL, checked_at timestamptz NOT NULL)"
        )
        if body.topics:
            db.execute(
                "INSERT INTO public.workspace_alerts VALUES (%s,%s,%s,now()) "
                "ON CONFLICT(account_id) DO UPDATE SET topics=excluded.topics,"
                "minutes=excluded.minutes,checked_at=now()",
                (user_id, body.topics, body.minutes),
            )
        else:
            db.execute("DELETE FROM public.workspace_alerts WHERE account_id=%s", (user_id,))
        db.execute(
            "UPDATE public.auth_outbox SET state='cancelled',payload='' "
            "WHERE user_id=%s AND purpose='workspace_summary' AND state IN ('pending','failed')",
            (user_id,),
        )
    return body
