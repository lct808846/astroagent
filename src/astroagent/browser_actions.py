"""Tenant-scoped, expiring browser actions carried by the resumable run stream."""

import json
import time
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from astroagent.errors import ServiceError


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Appearance(StrictInput):
    theme: Literal["obsidian", "emerald"] | None = Field(
        None, description="深色 obsidian，浅色 emerald"
    )
    locale: Literal["zh-CN", "en"] | None = None
    density: Literal["compact", "comfortable", "spacious"] | None = None
    fontScale: Literal["sm", "md", "lg", "xl"] | None = None
    cornerStyle: Literal["sharp", "rounded", "soft"] | None = None
    readingWidth: Literal["narrow", "standard", "wide"] | None = None
    readingFont: Literal["sans", "serif"] | None = None
    ambientBg: StrictBool | None = None
    astroBackdrop: StrictBool | None = None
    astroMotion: StrictBool | None = None
    glassBlur: StrictBool | None = None
    surfaceShadows: StrictBool | None = None
    reducedMotion: StrictBool | None = Field(None, description="关闭动画时为 true")

    @model_validator(mode="after")
    def nonempty(self):
        if not self.model_dump(exclude_none=True):
            raise ValueError("请选择要修改的外观或语言")
        return self


PreferenceKey = Literal[
    "home",
    "sidebar",
    "rememberModel",
    "dateFormat",
    "timeFormat",
    "zone",
    "rightPanel",
    "detail",
    "style",
    "language",
    "math",
    "trace",
    "raFormat",
    "decFormat",
    "distance",
    "motion",
    "velocity",
    "mass",
    "age",
    "epoch",
    "uncertainty",
    "source",
    "gaia",
    "estimate",
    "engine",
    "journal",
    "plotFont",
    "plotFontSize",
    "lineWidth",
    "legend",
    "plotExport",
    "embedFonts",
    "litSource",
    "litYears",
    "litSort",
    "peer",
    "citationStyle",
    "abstractLang",
    "quiet",
    "queryNotice",
    "starters",
    "follow",
    "sound",
    "frame",
    "angle",
    "digits",
    "notation",
    "cone",
    "match",
    "catalogLimit",
    "catalogExport",
    "journalName",
    "bibKey",
    "cadence",
    "citationExport",
    "zoteroLimit",
    "zoteroTag",
    "zoteroConflict",
    "crosshair",
    "rows",
    "dpi",
    "colorSafe",
    "palette",
    "grid",
    "ticks",
    "size",
    "literatureRows",
    "importMode",
    "wrapCode",
    "tasks",
    "autoTranslate",
]
Option = Annotated[str, Field(max_length=64)]


class Preference(StrictInput):
    key: PreferenceKey


class SetPreference(Preference):
    value: Option


class PersonalModel(StrictInput):
    model: str = Field(max_length=128, pattern=r"^(u:[a-zA-Z0-9_-]+:[a-f0-9]{24})?$")
    revision: int = Field(ge=0)


class BrowserReceipt(StrictInput):
    action_id: UUID
    seq: int = Field(ge=1)
    ok: StrictBool
    appearance: Appearance | None = None
    value: Option | None = None
    choices: list[Option] | None = Field(None, max_length=40)


def accept_receipt(service, run_id: str, body: BrowserReceipt):
    repo = service.repository
    with repo.connection() as db, repo.transaction(db):
        row = db.execute(
            "SELECT e.payload,r.state FROM agent_events e JOIN agent_runs r ON r.id=e.run_id "
            "WHERE e.run_id=? AND e.seq=? AND e.event_type='browser.request' FOR UPDATE",
            (run_id, body.seq),
        ).fetchone()
        if not row:
            raise ServiceError(404, "browser_action_missing", "未找到对应的浏览器操作")
        data = json.loads(row["payload"])
        if (
            data["action_id"] != str(body.action_id)
            or data["expires_at"] <= time.time()
            or row["state"] not in ("running", "planning")
            or "receipt" in data
        ):
            raise ServiceError(409, "browser_action_stale", "该浏览器操作已结束或过期")
        receipt = {"ok": body.ok}
        if body.ok and data["kind"] == "appearance_read":
            if not body.appearance:
                raise ServiceError(422, "browser_read_failed", "未收到外观设置")
            receipt.update(body.appearance.model_dump(exclude_none=True))
        if body.ok and data["kind"] == "preference_read":
            if not body.choices or body.value is None:
                raise ServiceError(422, "browser_read_failed", "未收到工作台偏好")
            receipt.update(value=body.value, choices=body.choices)
        data["receipt"] = receipt
        db.execute(
            "UPDATE agent_events SET payload=? WHERE run_id=? AND seq=?",
            (json.dumps(data, ensure_ascii=False), run_id, body.seq),
        )
    return {"accepted": True}


def request_action(context, kind, args):
    store = context.service.runs.store
    run_id = context.hooks.run_id
    data = {
        "kind": kind,
        "args": args.model_dump(mode="json", exclude_none=True),
        "action_id": str(uuid4()),
        "expires_at": time.time() + 25,
    }
    event = store.append_event(run_id, event_type="browser.request", payload=data)
    while time.time() < data["expires_at"]:
        if context.hooks.stop_event.wait(0.25):
            raise ServiceError(409, "generation_stopped", "已停止当前任务")
        with store.repository.connection() as db:
            row = db.execute(
                "SELECT payload FROM agent_events WHERE run_id=? AND seq=?", (run_id, event.seq)
            ).fetchone()
        receipt = json.loads(row[0]).get("receipt") if row else None
        if receipt is not None:
            if not receipt.pop("ok"):
                raise ServiceError(
                    409, "browser_failed", "浏览器未能完成或验证操作，请检查本机设置"
                )
            return {**data["args"], **receipt, "acknowledged": True}
    raise ServiceError(504, "browser_timeout", "未收到浏览器执行回执，无法确认修改结果")
