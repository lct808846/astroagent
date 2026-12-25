"""V2.7 M5 Long-term research schedules: DST-safe trigger engine, CRUD, confirmation & execution."""

from __future__ import annotations

import calendar
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from astroagent.ads import AdsService
from astroagent.agent_reports import (
    build_and_save_delivery_report,
    dedupe_catalog_entries,
    dedupe_literature_entries,
)
from astroagent.agent_schedule_schemas import (
    AgentDeliveryItem,
    AgentScheduleCreateRequest,
    AgentScheduleItem,
    AgentSchedulePreviewRequest,
    AgentSchedulePreviewResponse,
    AgentScheduleUpdateRequest,
    ScheduleBudget,
    ScheduleCadence,
)
from astroagent.agent_schema import control_plane_ready, install_v27_tenant
from astroagent.config import Settings
from astroagent.errors import ServiceError
from astroagent.schemas import LiteratureQuery


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def validate_timezone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ServiceError(422, "invalid_timezone", f"不支持的 IANA 时区：{tz_name}") from exc


def _resolve_dst_local(
    year: int, month: int, day: int, hour: int, minute: int, tz: ZoneInfo
) -> datetime:
    "DST-safe local datetime resolution: fold=0 on fall-back repeat; post-gap on spring-forward."
    naive = datetime(year, month, day, hour, minute, 0, tzinfo=tz, fold=0)
    utc_dt = naive.astimezone(UTC)
    roundtrip = utc_dt.astimezone(tz)
    if (
        roundtrip.year != year
        or roundtrip.month != month
        or roundtrip.day != day
        or roundtrip.hour != hour
        or roundtrip.minute != minute
    ):
        # Non-existent spring-forward wall clock time: advance to exact valid post-gap local time.
        return roundtrip
    return naive


def compute_next_triggers(
    cadence: ScheduleCadence,
    tz_name: str,
    hour: int,
    minute: int,
    *,
    weekday: int | None = 0,
    day_of_month: int | None = 1,
    end_at: str | None = None,
    count: int = 3,
    after: datetime | None = None,
) -> list[tuple[datetime, datetime]]:
    """Return up to `count` future (utc_dt, local_dt) trigger pairs respecting IANA DST rules."""
    tz = validate_timezone(tz_name)
    now_utc = (after or _now_utc()).astimezone(UTC)
    end_utc: datetime | None = None
    if end_at:
        try:
            end_utc = datetime.fromisoformat(end_at.replace("Z", "+00:00")).astimezone(UTC)
        except ValueError as exc:
            raise ServiceError(422, "invalid_end_at", "结束时间格式无效。") from exc

    results: list[tuple[datetime, datetime]] = []
    cursor_local = now_utc.astimezone(tz)
    y, m, d = cursor_local.year, cursor_local.month, cursor_local.day

    target_count = 1 if cadence == "once" else max(1, min(count, 10))
    for _ in range(400):
        if len(results) >= target_count:
            break
        if cadence in ("once", "daily"):
            cand_local = _resolve_dst_local(y, m, d, hour, minute, tz)
            cand_utc = cand_local.astimezone(UTC)
            if cand_utc > now_utc:
                if end_utc is not None and cand_utc > end_utc:
                    break
                results.append((cand_utc, cand_local))
            nxt = datetime(y, m, d) + timedelta(days=1)
            y, m, d = nxt.year, nxt.month, nxt.day
        elif cadence == "weekly":
            target_wd = int(weekday if weekday is not None else 0) % 7
            curr_date = datetime(y, m, d)
            delta_days = (target_wd - curr_date.weekday()) % 7
            hit = curr_date + timedelta(days=delta_days)
            cand_local = _resolve_dst_local(hit.year, hit.month, hit.day, hour, minute, tz)
            cand_utc = cand_local.astimezone(UTC)
            if cand_utc <= now_utc:
                hit = hit + timedelta(days=7)
                cand_local = _resolve_dst_local(hit.year, hit.month, hit.day, hour, minute, tz)
                cand_utc = cand_local.astimezone(UTC)
            if end_utc is not None and cand_utc > end_utc:
                break
            results.append((cand_utc, cand_local))
            nxt = hit + timedelta(days=7)
            y, m, d = nxt.year, nxt.month, nxt.day
        else:  # monthly
            dom = max(1, min(int(day_of_month or 1), 28))
            last_day = calendar.monthrange(y, m)[1]
            cand_local = _resolve_dst_local(y, m, min(dom, last_day), hour, minute, tz)
            cand_utc = cand_local.astimezone(UTC)
            if cand_utc > now_utc:
                if end_utc is not None and cand_utc > end_utc:
                    break
                results.append((cand_utc, cand_local))
            if m == 12:
                y, m, d = y + 1, 1, 1
            else:
                y, m, d = y, m + 1, 1
    return results


def _sync_public_schedule_pointer(
    auth_store,
    *,
    schedule: AgentScheduleItem,
    user: dict | None,
) -> None:
    if auth_store is None or not user:
        return
    try:
        with auth_store.connect() as db:
            if not control_plane_ready(db):
                return
            if not schedule.enabled or not schedule.next_run_at:
                db.execute(
                    "UPDATE public.agent_schedule_index SET enabled=FALSE, lease_until=NULL, "
                    "updated_at=clock_timestamp() WHERE schedule_id=%s",
                    (schedule.id,),
                )
                return
            db.execute(
                """
                INSERT INTO public.agent_schedule_index (
                    schedule_id, user_id, user_namespace, project_id,
                    enabled, next_run_at, lease_until, consecutive_failures, updated_at
                ) VALUES (%s, %s, %s, %s, %s, %s::timestamptz, NULL, %s, clock_timestamp())
                ON CONFLICT (schedule_id) DO UPDATE SET
                    enabled = EXCLUDED.enabled,
                    next_run_at = EXCLUDED.next_run_at,
                    lease_until = NULL,
                    consecutive_failures = EXCLUDED.consecutive_failures,
                    updated_at = clock_timestamp()
                """,
                (
                    schedule.id,
                    user["id"],
                    user["namespace"],
                    schedule.project_id,
                    schedule.enabled,
                    schedule.next_run_at,
                    schedule.consecutive_failures,
                ),
            )
    except Exception:
        pass


def _delete_public_schedule_pointer(auth_store, schedule_id: str) -> None:
    if auth_store is None:
        return
    try:
        with auth_store.connect() as db:
            if not control_plane_ready(db):
                return
            db.execute(
                "DELETE FROM public.agent_schedule_index WHERE schedule_id=%s", (schedule_id,)
            )
    except Exception:
        pass


class AgentScheduleService:
    """Manages per-project research schedules, previews, explicit confirmation, and deliveries."""

    def __init__(self, conversation_service) -> None:
        self.service = conversation_service
        self.repository = conversation_service.repository

    def _ensure_tables(self, db) -> None:
        if db.execute("SELECT to_regclass('agent_schedules')").fetchone()[0] is None:
            install_v27_tenant(db)

    def _assert_active_project(self, project_id: str) -> dict[str, Any]:
        with self.repository.connection() as db:
            row = db.execute(
                "SELECT id, name, archived_at FROM projects WHERE id=?", (project_id,)
            ).fetchone()
            if not row:
                raise ServiceError(404, "project_not_found", "找不到对应的科研项目。")
            if row["archived_at"]:
                raise ServiceError(
                    409, "project_archived", "已归档项目不可启用或执行定时研究任务。"
                )
            return dict(row)

    def _row_to_item(self, row) -> AgentScheduleItem:
        rec = _loads(row["record"], {})
        return AgentScheduleItem(
            id=row["id"],
            project_id=row["project_id"],
            conversation_id=row["conversation_id"],
            name=row["name"],
            enabled=bool(row["enabled"]),
            confirmed=bool(rec.get("confirmed", True)),
            timezone=row["timezone"],
            cadence=row["cadence"],
            hour=int(rec.get("hour", 9)),
            minute=int(rec.get("minute", 0)),
            weekday=rec.get("weekday"),
            day_of_month=rec.get("day_of_month"),
            end_at=rec.get("end_at"),
            sources=list(rec.get("sources") or ["ads"]),
            query_spec=dict(rec.get("query_spec") or {}),
            constraints=list(rec.get("constraints") or []),
            output_template=rec.get("output_template") or "literature_digest",
            channels=list(rec.get("channels") or ["in_app"]),
            budget=ScheduleBudget.model_validate(rec.get("budget") or {}),
            next_run_at=row["next_run_at"],
            last_run_id=row["last_run_id"],
            last_report_version=int(rec.get("last_report_version") or 0),
            consecutive_failures=int(rec.get("consecutive_failures") or 0),
            last_error=str(rec.get("last_error") or ""),
            proposed_by_run_id=rec.get("proposed_by_run_id"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _row_to_delivery(self, row) -> AgentDeliveryItem:
        rec = _loads(row["record"], {})
        return AgentDeliveryItem(
            id=row["id"],
            schedule_id=row["schedule_id"],
            scheduled_for_utc=row["scheduled_for_utc"],
            run_id=row["run_id"],
            report_version=int(row["report_version"]),
            notification_key=row["notification_key"],
            status=row["status"],
            summary=str(rec.get("summary") or ""),
            new_items_count=int(rec.get("new_items_count") or 0),
            verified_sources=list(rec.get("verified_sources") or []),
            unavailable_sources=list(rec.get("unavailable_sources") or []),
            report_path=str(rec.get("report_path") or ""),
            provenance_path=str(rec.get("provenance_path") or ""),
            bibtex_path=str(rec.get("bibtex_path") or ""),
            diff_from_version=int(rec.get("diff_from_version") or 0),
            diff_text=str(rec.get("diff_text") or ""),
            coverage_start=str(rec.get("coverage_start") or ""),
            coverage_end=str(rec.get("coverage_end") or ""),
            created_at=row["created_at"],
        )

    def preview(self, req: AgentSchedulePreviewRequest) -> AgentSchedulePreviewResponse:
        pairs = compute_next_triggers(
            req.cadence,
            req.timezone,
            req.hour,
            req.minute,
            weekday=req.weekday,
            day_of_month=req.day_of_month,
            end_at=req.end_at,
            count=3,
        )
        actions = [
            f"按 {', '.join(req.sources or ['ads'])} 来源执行增量检索与去重",
            "将版本化报告写入项目工作区 results/report_vN.md 与 results/provenance.json",
            "仅在来源核验成功后推进游标，并记录 v(N) 与 v(N-1) 差异",
        ]
        if req.constraints:
            actions.append(f"强制继承约束：{'；'.join(req.constraints)}")
        return AgentSchedulePreviewResponse(
            timezone=req.timezone,
            next_runs_utc=[u.isoformat() for u, _ in pairs],
            next_runs_local=[loc.strftime("%Y-%m-%d %H:%M %Z") for _, loc in pairs],
            auto_actions=actions,
        )

    def list_schedules(self, project_id: str) -> list[AgentScheduleItem]:
        with self.repository.connection() as db:
            self._ensure_tables(db)
            rows = db.execute(
                "SELECT * FROM agent_schedules WHERE project_id=? ORDER BY updated_at DESC",
                (project_id,),
            ).fetchall()
            return [self._row_to_item(r) for r in rows]

    def get_schedule(self, project_id: str, schedule_id: str) -> AgentScheduleItem:
        with self.repository.connection() as db:
            self._ensure_tables(db)
            row = db.execute(
                "SELECT * FROM agent_schedules WHERE id=? AND project_id=?",
                (schedule_id, project_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "schedule_not_found", "找不到指定的定时研究任务。")
            return self._row_to_item(row)

    def create(
        self,
        project_id: str,
        req: AgentScheduleCreateRequest,
        *,
        user: dict | None = None,
        auth_store=None,
        confirmed: bool = True,
        proposed_by_run_id: str | None = None,
    ) -> AgentScheduleItem:
        self._assert_active_project(project_id)
        pairs = compute_next_triggers(
            req.cadence,
            req.timezone,
            req.hour,
            req.minute,
            weekday=req.weekday,
            day_of_month=req.day_of_month,
            end_at=req.end_at,
            count=1,
        )
        next_run_iso = pairs[0][0].isoformat() if pairs else None
        now = _now_utc().isoformat()
        sched_id = str(uuid4())
        enabled = bool(req.enabled and confirmed and next_run_iso is not None)
        rec = {
            "confirmed": confirmed,
            "hour": req.hour,
            "minute": req.minute,
            "weekday": req.weekday,
            "day_of_month": req.day_of_month,
            "end_at": req.end_at,
            "sources": list(req.sources or ["ads"]),
            "query_spec": dict(req.query_spec or {}),
            "constraints": list(req.constraints or []),
            "output_template": req.output_template,
            "channels": list(req.channels or ["in_app"]),
            "budget": req.budget.model_dump(mode="json"),
            "last_report_version": 0,
            "seen_keys": [],
            "last_verified_utc": "",
            "consecutive_failures": 0,
            "last_error": "",
            "proposed_by_run_id": proposed_by_run_id,
        }
        with self.repository.connection() as db, self.repository.transaction(db):
            self._ensure_tables(db)
            db.execute(
                """
                INSERT INTO agent_schedules (
                    id, project_id, conversation_id, name, enabled, timezone, cadence,
                    next_run_at, last_run_id, record, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
                """,
                (
                    sched_id,
                    project_id,
                    req.conversation_id,
                    req.name.strip(),
                    enabled,
                    req.timezone,
                    req.cadence,
                    next_run_iso,
                    _dumps(rec),
                    now,
                    now,
                ),
            )
            row = db.execute("SELECT * FROM agent_schedules WHERE id=?", (sched_id,)).fetchone()
            item = self._row_to_item(row)
        _sync_public_schedule_pointer(auth_store, schedule=item, user=user)
        return item

    def propose_from_agent(
        self,
        args: dict[str, Any],
        *,
        project_id: str | None,
        conversation_id: str,
        inherited_constraints: list[str],
        run_id: str,
    ) -> dict[str, Any]:
        """Create an UNCONFIRMED disabled draft schedule from an Agent tool call."""
        if not project_id:
            raise ServiceError(
                400,
                "project_required_for_schedule",
                "定时科研任务必须关联到科研项目，请先将当前会话绑定至项目后再创建。",
            )
        req = AgentScheduleCreateRequest(
            name=str(args.get("title") or "定时文献追踪")[:120],
            cadence=args.get("cadence") or "weekly",
            timezone=str(args.get("timezone") or "Asia/Shanghai"),
            hour=int(args.get("hour", 9)),
            minute=int(args.get("minute", 0)),
            weekday=args.get("weekday", 0),
            day_of_month=args.get("day_of_month", 1),
            sources=list(args.get("sources") or ["ads"]),
            query_spec=dict(args.get("query_spec") or {}),
            constraints=list(dict.fromkeys(inherited_constraints)),
            output_template=args.get("output_template") or "literature_digest",
            channels=list(args.get("channels") or ["in_app"]),
            enabled=False,
            conversation_id=conversation_id,
        )
        item = self.create(
            project_id,
            req,
            confirmed=False,
            proposed_by_run_id=run_id,
        )
        preview = self.preview(
            AgentSchedulePreviewRequest(
                cadence=item.cadence,
                timezone=item.timezone,
                hour=item.hour,
                minute=item.minute,
                weekday=item.weekday,
                day_of_month=item.day_of_month,
                sources=item.sources,
                output_template=item.output_template,
                constraints=item.constraints,
            )
        )
        return {
            "status": "draft_created",
            "requires_user_confirmation": True,
            "schedule_id": item.id,
            "name": item.name,
            "enabled": False,
            "next_runs_local": preview.next_runs_local,
            "inherited_constraints": item.constraints,
            "message": (
                "已生成定时研究任务草稿（默认未启用），请用户在项目定时任务面板中确认后开启。"
            ),
        }

    def update(
        self,
        project_id: str,
        schedule_id: str,
        req: AgentScheduleUpdateRequest,
        *,
        user: dict | None = None,
        auth_store=None,
    ) -> AgentScheduleItem:
        now = _now_utc().isoformat()
        with self.repository.connection() as db, self.repository.transaction(db):
            self._ensure_tables(db)
            row = db.execute(
                "SELECT * FROM agent_schedules WHERE id=? AND project_id=? FOR UPDATE",
                (schedule_id, project_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "schedule_not_found", "找不到指定的定时研究任务。")
            rec = _loads(row["record"], {})
            name = req.name.strip() if req.name else row["name"]
            cadence = req.cadence or row["cadence"]
            tz_name = req.timezone or row["timezone"]
            hour = req.hour if req.hour is not None else int(rec.get("hour", 9))
            minute = req.minute if req.minute is not None else int(rec.get("minute", 0))
            weekday = req.weekday if req.weekday is not None else rec.get("weekday")
            dom = req.day_of_month if req.day_of_month is not None else rec.get("day_of_month")
            end_at = req.end_at if req.end_at is not None else rec.get("end_at")
            rec.update(
                {
                    "hour": hour,
                    "minute": minute,
                    "weekday": weekday,
                    "day_of_month": dom,
                    "end_at": end_at,
                }
            )
            if req.sources is not None:
                rec["sources"] = list(req.sources)
            if req.query_spec is not None:
                rec["query_spec"] = dict(req.query_spec)
            if req.constraints is not None:
                rec["constraints"] = list(req.constraints)
            if req.output_template is not None:
                rec["output_template"] = req.output_template
            if req.channels is not None:
                rec["channels"] = list(req.channels)
            if req.budget is not None:
                rec["budget"] = req.budget.model_dump(mode="json")
            pairs = compute_next_triggers(
                cadence,
                tz_name,
                hour,
                minute,
                weekday=weekday,
                day_of_month=dom,
                end_at=end_at,
                count=1,
            )
            next_run = pairs[0][0].isoformat() if pairs else None
            db.execute(
                "UPDATE agent_schedules SET name=?, timezone=?, cadence=?, next_run_at=?, "
                "record=?, updated_at=? WHERE id=?",
                (name, tz_name, cadence, next_run, _dumps(rec), now, schedule_id),
            )
            updated = db.execute(
                "SELECT * FROM agent_schedules WHERE id=?", (schedule_id,)
            ).fetchone()
            item = self._row_to_item(updated)
        _sync_public_schedule_pointer(auth_store, schedule=item, user=user)
        return item

    def confirm(
        self, project_id: str, schedule_id: str, *, user: dict | None = None, auth_store=None
    ) -> AgentScheduleItem:
        self._assert_active_project(project_id)
        now = _now_utc().isoformat()
        with self.repository.connection() as db, self.repository.transaction(db):
            self._ensure_tables(db)
            row = db.execute(
                "SELECT * FROM agent_schedules WHERE id=? AND project_id=? FOR UPDATE",
                (schedule_id, project_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "schedule_not_found", "找不到指定的定时研究任务。")
            rec = _loads(row["record"], {})
            rec["confirmed"] = True
            rec["consecutive_failures"] = 0
            rec["last_error"] = ""
            pairs = compute_next_triggers(
                row["cadence"],
                row["timezone"],
                int(rec.get("hour", 9)),
                int(rec.get("minute", 0)),
                weekday=rec.get("weekday"),
                day_of_month=rec.get("day_of_month"),
                end_at=rec.get("end_at"),
                count=1,
            )
            next_run = pairs[0][0].isoformat() if pairs else None
            db.execute(
                (
                    "UPDATE agent_schedules SET enabled=?, next_run_at=?, record=?, "
                    "updated_at=? WHERE id=?"
                ),
                (next_run is not None, next_run, _dumps(rec), now, schedule_id),
            )
            updated = db.execute(
                "SELECT * FROM agent_schedules WHERE id=?", (schedule_id,)
            ).fetchone()
            item = self._row_to_item(updated)
        _sync_public_schedule_pointer(auth_store, schedule=item, user=user)
        return item

    def set_enabled(
        self,
        project_id: str,
        schedule_id: str,
        enabled: bool,
        *,
        user: dict | None = None,
        auth_store=None,
    ) -> AgentScheduleItem:
        if enabled:
            return self.confirm(project_id, schedule_id, user=user, auth_store=auth_store)
        now = _now_utc().isoformat()
        with self.repository.connection() as db, self.repository.transaction(db):
            self._ensure_tables(db)
            row = db.execute(
                "SELECT * FROM agent_schedules WHERE id=? AND project_id=? FOR UPDATE",
                (schedule_id, project_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "schedule_not_found", "找不到指定的定时研究任务。")
            db.execute(
                "UPDATE agent_schedules SET enabled=FALSE, updated_at=? WHERE id=?",
                (now, schedule_id),
            )
            updated = db.execute(
                "SELECT * FROM agent_schedules WHERE id=?", (schedule_id,)
            ).fetchone()
            item = self._row_to_item(updated)
        _sync_public_schedule_pointer(auth_store, schedule=item, user=user)
        return item

    def delete(self, project_id: str, schedule_id: str, *, auth_store=None) -> None:
        with self.repository.connection() as db, self.repository.transaction(db):
            self._ensure_tables(db)
            cur = db.execute(
                "DELETE FROM agent_schedules WHERE id=? AND project_id=?",
                (schedule_id, project_id),
            )
            if cur.rowcount == 0:
                raise ServiceError(404, "schedule_not_found", "找不到指定的定时研究任务。")
        _delete_public_schedule_pointer(auth_store, schedule_id)

    def list_deliveries(self, project_id: str, schedule_id: str) -> list[AgentDeliveryItem]:
        self.get_schedule(project_id, schedule_id)
        with self.repository.connection() as db:
            self._ensure_tables(db)
            rows = db.execute(
                (
                    "SELECT * FROM agent_deliveries WHERE schedule_id=? ORDER BY "
                    "created_at DESC LIMIT 50"
                ),
                (schedule_id,),
            ).fetchall()
            return [self._row_to_delivery(r) for r in rows]

    def execute_delivery(
        self,
        project_id: str,
        schedule_id: str,
        *,
        scheduled_for_utc: str | None = None,
        coverage_start_override: str | None = None,
        user: dict | None = None,
        auth_store=None,
    ) -> AgentDeliveryItem:
        "Run one deduplicated delivery, advancing only verified source cursors."
        self._assert_active_project(project_id)
        now_dt = _now_utc()
        now_iso = now_dt.isoformat()
        slot_key = scheduled_for_utc or f"manual:{now_iso}"

        with self.repository.connection() as db:
            self._ensure_tables(db)
            existing = db.execute(
                "SELECT * FROM agent_deliveries WHERE schedule_id=? AND scheduled_for_utc=?",
                (schedule_id, slot_key),
            ).fetchone()
            if existing:
                return self._row_to_delivery(existing)
            row = db.execute(
                "SELECT * FROM agent_schedules WHERE id=? AND project_id=?",
                (schedule_id, project_id),
            ).fetchone()
            if not row:
                raise ServiceError(404, "schedule_not_found", "找不到指定的定时研究任务。")
            item = self._row_to_item(row)
            rec = _loads(row["record"], {})

        seen_keys = set(rec.get("seen_keys") or [])
        coverage_start = coverage_start_override or str(rec.get("last_verified_utc") or "")
        next_version = int(rec.get("last_report_version") or 0) + 1

        # Read previous report text for v(N) vs v(N-1) diff.
        prev_report_text = ""
        ws = getattr(self.service, "workspace", None)
        if ws is not None and next_version > 1:
            try:
                tree = ws.list_tree("project", project_id)
                prev_file = next(
                    (f for f in tree.files if f.path == f"results/report_v{next_version - 1}.md"),
                    None,
                )
                if prev_file:
                    prev_report_text = ws.get_file("project", project_id, prev_file.id).content
            except Exception:
                prev_report_text = ""

        verified_sources: list[str] = []
        unavailable_sources: list[str] = []
        raw_papers: list[dict[str, Any]] = []
        raw_catalogs: list[dict[str, Any]] = []

        # 1. ADS literature source (real query only; never fake success if unconfigured/
        # unreachable)
        if "ads" in item.sources:
            query_str = str(item.query_spec.get("query") or item.name).strip()
            rows_limit = min(max(int(item.query_spec.get("rows") or 10), 1), 10)
            try:
                settings = Settings()
                if (
                    not settings.ads_api_token
                    or not settings.ads_api_token.get_secret_value().strip()
                ):
                    unavailable_sources.append("ads")
                else:
                    ads_svc = AdsService(settings.ads_api_token, settings.ads_timeout_seconds)
                    res = ads_svc.search(
                        LiteratureQuery(
                            query=query_str,
                            rows=rows_limit,
                            start=0,
                            sort="date_desc",
                        )
                    )
                    for paper in res.papers:
                        raw_papers.append(paper.model_dump(mode="json"))
                    verified_sources.append("ads")
            except Exception:
                unavailable_sources.append("ads")

        # 2. Project tables / catalog monitor source (real tenant DB check)
        if any(s in item.sources for s in ("catalogs", "tables", "gaia")):
            try:
                if getattr(self.service, "tables", None) is not None:
                    datasets = self.service.tables.list_datasets(project_id)
                    for ds in datasets:
                        raw_catalogs.append(
                            {
                                "id": ds.id,
                                "name": ds.name,
                                "version": getattr(ds, "version_label", None) or "1",
                                "row_count": ds.row_count,
                                "column_count": ds.column_count,
                                "sha256": getattr(ds, "sha256", "") or ds.id,
                            }
                        )
                    verified_sources.append("tables")
            except Exception:
                unavailable_sources.append("tables")

        new_papers, seen_after_lit = dedupe_literature_entries(raw_papers, seen_keys)
        new_catalogs, seen_after_all = dedupe_catalog_entries(raw_catalogs, seen_after_lit)

        report = build_and_save_delivery_report(
            ws,
            project_id=project_id,
            schedule_id=schedule_id,
            schedule_name=item.name,
            output_template=item.output_template,
            report_version=next_version,
            coverage_start=coverage_start,
            coverage_end=now_iso,
            constraints=item.constraints,
            new_papers=new_papers,
            new_catalogs=new_catalogs,
            verified_sources=verified_sources,
            unavailable_sources=unavailable_sources,
            previous_report_text=prev_report_text,
            query_spec=item.query_spec,
        )

        status = (
            "failed"
            if (not verified_sources and unavailable_sources)
            else "partial"
            if unavailable_sources
            else "succeeded"
        )
        delivery_id = str(uuid4())
        notif_key = f"schedule:{schedule_id}:{slot_key}"
        delivery_rec = {
            "summary": report.summary,
            "new_items_count": len(new_papers) + len(new_catalogs),
            "verified_sources": verified_sources,
            "unavailable_sources": unavailable_sources,
            "report_path": report.report_path,
            "provenance_path": report.provenance_path,
            "bibtex_path": report.bibtex_path,
            "diff_from_version": report.diff_from_version,
            "diff_text": report.diff_text[:32_000],
            "coverage_start": coverage_start,
            "coverage_end": now_iso,
            "output_sha256": report.output_sha256,
        }

        # Advance cursor ONLY if at least one source was verified; retain bounded seen_keys
        # (max 2000).
        if verified_sources:
            rec["seen_keys"] = list(seen_after_all)[-2000:]
            rec["last_verified_utc"] = now_iso
        rec["last_report_version"] = next_version
        if status == "failed":
            rec["consecutive_failures"] = int(rec.get("consecutive_failures") or 0) + 1
            rec["last_error"] = "所有配置的数据源均不可用，未推进游标。"
        else:
            rec["consecutive_failures"] = 0
            rec["last_error"] = (
                f"部分来源不可用：{', '.join(unavailable_sources)}" if unavailable_sources else ""
            )

        pairs = compute_next_triggers(
            item.cadence,
            item.timezone,
            item.hour,
            item.minute,
            weekday=item.weekday,
            day_of_month=item.day_of_month,
            end_at=item.end_at,
            count=1,
            after=now_dt,
        )
        next_run_iso = (
            None if item.cadence == "once" else (pairs[0][0].isoformat() if pairs else None)
        )
        next_enabled = bool(item.enabled and next_run_iso is not None)

        with self.repository.connection() as db, self.repository.transaction(db):
            db.execute(
                """
                INSERT INTO agent_deliveries (
                    id, schedule_id, scheduled_for_utc, run_id, report_version,
                    notification_key, status, record, created_at
                ) VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?)
                """,
                (
                    delivery_id,
                    schedule_id,
                    slot_key,
                    next_version,
                    notif_key,
                    status,
                    _dumps(delivery_rec),
                    now_iso,
                ),
            )
            db.execute(
                (
                    "UPDATE agent_schedules SET enabled=?, next_run_at=?, record=?, "
                    "updated_at=? WHERE id=?"
                ),
                (next_enabled, next_run_iso, _dumps(rec), now_iso, schedule_id),
            )
            drow = db.execute(
                "SELECT * FROM agent_deliveries WHERE id=?", (delivery_id,)
            ).fetchone()
            srow = db.execute(
                ("SELECT * FROM agent_schedules WHERE id=?"), (schedule_id,)
            ).fetchone()
            delivery_item = self._row_to_delivery(drow)
            updated_sched = self._row_to_item(srow)

        _sync_public_schedule_pointer(auth_store, schedule=updated_sched, user=user)

        # Single deduplicated email notification (zero research text in email body!).
        if (
            auth_store is not None
            and user is not None
            and "email" in item.channels
            and getattr(getattr(auth_store, "settings", None), "mail_ready", False)
        ):
            try:
                with auth_store.connect() as db:
                    auth_store.enqueue_mail_once(
                        db,
                        user["id"],
                        notif_key,
                        {
                            "purpose": "workspace_summary",
                            "email": user["email_display"],
                            "message": (
                                f"定时研究报告 v{next_version} 已生成"
                                f"（新增 {delivery_item.new_items_count} 项）。"
                                "请登录苍穹数智系统查看详情。"
                            ),
                        },
                    )
            except Exception:
                pass
        return delivery_item
