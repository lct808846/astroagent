"""No public UI link; every operation also enforces server-side administrator rights."""

import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from astroagent.api.auth import Input, actor, runtime, source
from astroagent.auth_access import administrator
from astroagent.auth_mail_quota import MailQuotaUsage, mail_quota_usage
from astroagent.auth_store import AUTH_LOCK, generate_invite_code, normalize_invite_code
from astroagent.errors import ServiceError
from astroagent.identity import purge_user_account
from astroagent.usage import AccountLimits, account_snapshot, limits_key

router = APIRouter(prefix="/api/v1/admin", tags=["administration"])


class UserAction(Input):
    action: Literal["enable", "disable", "grant_admin", "revoke_admin"]
    reason: Literal["user_request", "security_incident", "role_assignment", "account_review"]


class UserDeleteInput(Input):
    reason: Literal["user_request", "security_incident", "role_assignment", "account_review"] = (
        "account_review"
    )


class AccountUsage(Input):
    limits: AccountLimits
    model_requests: int
    astronomy_queries: int
    storage_bytes: int
    resets_at: datetime


class ComputeCapacity(Input):
    enabled: bool
    worker_ready: bool
    queued: int
    active: int


class InviteCreateInput(Input):
    code: str = Field(default="", max_length=64)
    max_uses: int | None = Field(default=1, ge=1, le=10000)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    note: str = Field(default="", max_length=120)


class InviteCodeItem(BaseModel):
    id: str
    code: str
    note: str
    max_uses: int | None
    used_count: int
    status: Literal["active", "exhausted", "expired"]
    expires_at: datetime | None
    created_at: datetime
    last_used_at: datetime | None


class RegistrationApplicationItem(BaseModel):
    id: str
    user_id: str
    email: str
    username: str
    invite_code: str
    applicant_note: str
    status: Literal["pending_email", "pending_review", "approved", "rejected"]
    created_at: datetime
    email_verified_at: datetime | None
    reviewed_by: str | None
    reviewer_email: str | None
    reviewed_at: datetime | None
    review_note: str


class RegistrationReviewInput(Input):
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=300)
    request_id: UUID


class RegistrationReviewResponse(BaseModel):
    message: str
    application: RegistrationApplicationItem
    already_processed: bool = False
    notification_queued: bool = False


def _clean_review_note(raw: str) -> str:
    cleaned = unicodedata.normalize("NFKC", raw or "").strip()
    if (
        any(
            unicodedata.category(c).startswith("C") and c not in ("\n", "\r", "\t") for c in cleaned
        )
        or len(cleaned) > 300
    ):
        raise ServiceError(
            400, "invalid_review_note", "审核备注不能包含控制字符，且不超过 300 个字符。"
        )
    return " ".join(cleaned.split())


def _serialize_application(row: dict) -> RegistrationApplicationItem:
    return RegistrationApplicationItem(
        id=row["id"],
        user_id=row["user_id"],
        email=row["email_display"],
        username=(row.get("username") or "").strip() or row["email_display"].split("@")[0],
        invite_code=row["invite_code"],
        applicant_note=row["applicant_note"],
        status=row["status"],
        created_at=row["created_at"],
        email_verified_at=row["email_verified_at"],
        reviewed_by=row["reviewed_by"],
        reviewer_email=row.get("reviewer_email"),
        reviewed_at=row["reviewed_at"],
        review_note=row["review_note"],
    )


def _clean_invite_note(raw: str) -> str:
    cleaned = unicodedata.normalize("NFKC", raw or "").strip()
    if any(unicodedata.category(c).startswith("C") for c in cleaned) or len(cleaned) > 120:
        raise ServiceError(
            400, "invalid_invite_note", "备注不能包含控制字符，且不超过 120 个字符。"
        )
    return cleaned


def _serialize_invite(row: dict, now: datetime) -> dict:
    if row["expires_at"] is not None and row["expires_at"] <= now:
        status = "expired"
    elif row["max_uses"] is not None and row["used_count"] >= row["max_uses"]:
        status = "exhausted"
    else:
        status = "active"
    return {
        "id": row["id"],
        "code": row["code_display"],
        "note": row["note"],
        "max_uses": row["max_uses"],
        "used_count": row["used_count"],
        "status": status,
        "expires_at": row["expires_at"],
        "created_at": row["created_at"],
        "last_used_at": row["last_used_at"],
    }


def masked(address):
    local, _, domain = address.partition("@")
    return f"{local[:1]}***@{domain}"


def admin(request):
    user = actor(request)
    administrator(user)
    return user


def writable(db, user):
    row = db.execute(
        (
            "SELECT u.* FROM public.auth_users u JOIN public.auth_sessions s ON "
            "s.user_id=u.id WHERE u.id=%s AND s.hash=%s AND NOT s.revoked AND "
            "s.expires_at>now() AND "
            "(u.totp_secret IS NULL OR s.mfa_at IS NOT NULL) AND u.admin AND u.active "
            "AND NOT u.disabled AND u.approval_status='approved' FOR UPDATE OF u"
        ),
        (user["id"], user["session_hash"]),
    ).fetchone()
    if not row:
        raise ServiceError(403, "access_denied", "当前登录无权执行管理操作，请重新登录。")


@router.get("/overview")
def overview(request: Request):
    service, _ = runtime(request), admin(request)
    with service.store.connect() as db:
        counts = db.execute(
            "SELECT count(*) AS total,count(*) FILTER(WHERE NOT active) AS "
            "pending,count(*) FILTER(WHERE disabled) AS disabled,count(*) FILTER(WHERE "
            "admin AND active AND NOT disabled) AS administrators FROM public.auth_users"
        ).fetchone()
        mail = db.execute(
            "SELECT state,count(*) AS count FROM public.auth_outbox GROUP BY state"
        ).fetchall()
        active_invites = db.execute(
            "SELECT count(*) AS n FROM public.auth_invites "
            "WHERE (expires_at IS NULL OR expires_at > now()) "
            "AND (max_uses IS NULL OR used_count < max_uses)"
        ).fetchone()["n"]
        applications = db.execute(
            "SELECT "
            "count(*) FILTER (WHERE status='pending_email') AS pending_email, "
            "count(*) FILTER (WHERE status='pending_review') AS pending_review, "
            "count(*) FILTER (WHERE status='approved') AS approved, "
            "count(*) FILTER (WHERE status='rejected') AS rejected "
            "FROM public.auth_registration_applications"
        ).fetchone()
    return {
        "users": counts,
        "applications": applications,
        "mail_configured": service.settings.mail_ready,
        "registration_available": service.registration_ready,
        "mail": mail,
        "mail_hour_limit": service.settings.mail_hour_limit,
        "registration_limit": service.settings.registration_limit,
        "active_invites": active_invites,
    }


@router.get("/users")
def users(request: Request, page: int = Query(default=1, ge=1, le=10000)):
    service, _ = runtime(request), admin(request)
    with service.store.connect() as db:
        rows = db.execute(
            (
                "SELECT id,email_display,active,disabled,admin,approval_status,"
                "created_at,last_login FROM "
                "public.auth_users ORDER BY created_at DESC,id LIMIT 30 OFFSET %s"
            ),
            ((page - 1) * 30,),
        ).fetchall()
    return [
        {
            **{k: v for k, v in row.items() if k != "email_display"},
            "email": masked(row["email_display"]),
        }
        for row in rows
    ]


def quota_target(db, user_id):
    target = db.execute(
        "SELECT id,namespace FROM public.auth_users WHERE id=%s", (str(user_id),)
    ).fetchone()
    if not target:
        raise ServiceError(404, "user_not_found", "目标账号不存在。")
    return target


@router.get("/users/{user_id}/quota", response_model=AccountUsage)
def user_quota(user_id: UUID, request: Request):
    service, _ = runtime(request), admin(request)
    with service.store.connect() as db:
        return account_snapshot(db, service.store, quota_target(db, user_id))


@router.put("/users/{user_id}/quota", response_model=AccountUsage)
def set_user_quota(user_id: UUID, body: AccountLimits, request: Request):
    service, user = runtime(request), admin(request)
    service.store.rate("admin_change", source(request), user["id"], limit=20)
    with service.store.connect() as db:
        writable(db, user)
        target = quota_target(db, user_id)
        db.execute(
            "INSERT INTO public.auth_meta(key,value) VALUES (%s,%s) "
            "ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value",
            (limits_key(target["id"]), body.model_dump_json()),
        )
        service.store.audit(db, user["id"], "quota_updated", "ok", target=target["id"])
        return account_snapshot(db, service.store, target)


@router.get("/capacity", response_model=ComputeCapacity)
def capacity(request: Request):
    from astroagent import compute_tasks

    service, _ = runtime(request), admin(request)
    enabled = compute_tasks.enabled()
    with service.store.connect() as db:
        ready = db.execute("SELECT to_regclass('public.compute_tasks') AS relation").fetchone()
        counts = (
            db.execute(
                "SELECT count(*) FILTER (WHERE state='queued') AS queued, "
                "count(*) FILTER (WHERE state IN ('running','cancelling')) AS active "
                "FROM public.compute_tasks"
            ).fetchone()
            if ready["relation"]
            else {"queued": 0, "active": 0}
        )
    return {"enabled": enabled, "worker_ready": enabled and compute_tasks.worker_ready(), **counts}


@router.patch("/users/{user_id}")
def update_user(user_id: UUID, body: UserAction, request: Request):
    service, user = runtime(request), admin(request)
    service.store.rate("admin_change", source(request), user["id"], limit=20)
    with service.store.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (AUTH_LOCK,))
        writable(db, user)
        target = db.execute(
            "SELECT * FROM public.auth_users WHERE id=%s FOR UPDATE", (str(user_id),)
        ).fetchone()
        if not target:
            raise ServiceError(404, "user_not_found", "目标账号不存在。")
        if str(user_id) == user["id"] and body.action in {"disable", "revoke_admin"}:
            raise ServiceError(409, "self_lockout", "不能禁用或降权当前管理员。")
        if (
            body.action in {"disable", "revoke_admin"}
            and target["admin"]
            and target["active"]
            and not target["disabled"]
        ):
            count = db.execute(
                "SELECT count(*) AS n FROM public.auth_users "
                "WHERE admin AND active AND NOT disabled"
            ).fetchone()["n"]
            if count <= 1:
                raise ServiceError(409, "last_administrator", "不能禁用或降权最后一位有效管理员。")
        if (
            body.action in {"enable", "grant_admin"}
            and target.get("approval_status", "approved") != "approved"
        ):
            raise ServiceError(
                409,
                "user_not_approved",
                "未通过注册审核的账号请通过「注册审核」流程处理。",
            )
        if body.action == "grant_admin" and (not target["active"] or target["disabled"]):
            raise ServiceError(409, "user_not_active", "只能授权已激活且未禁用的账号。")
        field, value = {
            "enable": ("disabled", False),
            "disable": ("disabled", True),
            "grant_admin": ("admin", True),
            "revoke_admin": ("admin", False),
        }[body.action]
        # Field names come exclusively from this finite server-side mapping.
        updated = db.execute(
            f"UPDATE public.auth_users SET {field}=%s,generation=generation+1 "
            "WHERE id=%s RETURNING generation",
            (value, str(user_id)),
        ).fetchone()
        service.store.revoke(db, str(user_id))
        service.store.audit(
            db,
            user["id"],
            "user_" + body.action,
            "ok",
            str(user_id),
            service.source_hash(source(request)),
            body.reason,
        )
    service.tenants.invalidate(str(user_id), updated["generation"])
    return {"message": "账号已更新，其旧会话已撤销。"}


@router.delete("/users/{user_id}")
def delete_user(
    user_id: UUID,
    request: Request,
    body: UserDeleteInput | None = None,
):
    service, user = runtime(request), admin(request)
    service.store.rate("admin_change", source(request), user["id"], limit=20)
    reason = body.reason if body else "account_review"
    with service.store.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (AUTH_LOCK,))
        writable(db, user)
        if str(user_id) == user["id"]:
            raise ServiceError(
                409,
                "self_delete_use_account",
                "不能在此删除当前管理员账号；如需注销请前往「设置 → 账户」。",
            )
        target = db.execute(
            "SELECT * FROM public.auth_users WHERE id=%s FOR UPDATE", (str(user_id),)
        ).fetchone()
        if not target:
            raise ServiceError(404, "user_not_found", "目标账号不存在或已被删除。")
        purged_id = purge_user_account(
            service,
            db,
            target,
            actor_id=user["id"],
            event="account_deleted",
            reason=reason,
            source_hash=service.source_hash(source(request)),
        )
    service.finish_account_purge(purged_id)
    return {"message": "账号及全部关联科研数据已永久删除。"}


@router.get("/mail")
def mail(request: Request, page: int = Query(default=1, ge=1, le=10000)):
    service, _ = runtime(request), admin(request)
    with service.store.connect() as db:
        return db.execute(
            (
                "SELECT id,purpose,state,attempts,created_at,submitted_at,error_class FROM "
                "public.auth_outbox ORDER BY created_at DESC,id LIMIT 30 OFFSET %s"
            ),
            ((page - 1) * 30,),
        ).fetchall()


@router.get("/mail/usage", response_model=list[MailQuotaUsage])
def mail_usage(request: Request):
    service, _ = runtime(request), admin(request)
    return mail_quota_usage(service.store)


@router.post("/mail/{mail_id}/retry")
def retry(mail_id: UUID, request: Request):
    service, user = runtime(request), admin(request)
    service.store.rate("admin_mail_retry", source(request), user["id"], limit=5, seconds=3600)
    with service.store.connect() as db:
        writable(db, user)
        row = db.execute(
            (
                "UPDATE public.auth_outbox SET "
                "state='pending',available_at=now(),attempts=0,error_class=NULL WHERE id=%s "
                "AND state='failed' AND payload<>'' AND created_at>now()-interval '1 day' "
                "RETURNING id"
            ),
            (str(mail_id),),
        ).fetchone()
        if not row:
            raise ServiceError(409, "mail_not_retryable", "该邮件不支持重试，请由用户重新申请。")
        service.store.audit(db, user["id"], "mail_retry", "queued", str(mail_id))
    return {"message": "已排入重试；不代表已送达。"}


@router.get("/invites", response_model=list[InviteCodeItem])
def list_invites(request: Request, page: int = Query(default=1, ge=1, le=10000)):
    service, _ = runtime(request), admin(request)
    with service.store.connect() as db:
        rows = db.execute(
            (
                "SELECT id, code_display, note, max_uses, used_count, expires_at, "
                "created_at, last_used_at "
                "FROM public.auth_invites ORDER BY created_at DESC, id LIMIT 50 OFFSET %s"
            ),
            ((page - 1) * 50,),
        ).fetchall()
    now = datetime.now(UTC)
    return [_serialize_invite(row, now) for row in rows]


@router.post("/invites", response_model=InviteCodeItem)
def create_invite(body: InviteCreateInput, request: Request):
    service, user = runtime(request), admin(request)
    service.store.rate("admin_change", source(request), user["id"], limit=20)
    note = _clean_invite_note(body.note)
    custom_raw = body.code.strip()
    custom_key: str | None = None
    if custom_raw:
        try:
            custom_key = normalize_invite_code(custom_raw)
        except ValueError as exc:
            raise ServiceError(
                400,
                "invalid_invite_code_format",
                "邀请码仅支持 4 至 64 位字母、数字、短横线或下划线。",
            ) from exc
    with service.store.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (AUTH_LOCK,))
        writable(db, user)
        if custom_key is not None:
            exists = db.execute(
                "SELECT 1 FROM public.auth_invites WHERE code_key=%s", (custom_key,)
            ).fetchone()
            if exists:
                raise ServiceError(409, "invite_code_exists", "该邀请码已存在，请更换后重试。")
            code_display = custom_key
            code_key = custom_key
        else:
            code_display = ""
            code_key = ""
            for _ in range(5):
                candidate = generate_invite_code()
                if not db.execute(
                    "SELECT 1 FROM public.auth_invites WHERE code_key=%s", (candidate,)
                ).fetchone():
                    code_display = candidate
                    code_key = candidate
                    break
            if not code_key:
                raise ServiceError(500, "invite_generation_failed", "生成邀请码失败，请重试。")
        now = datetime.now(UTC)
        expires_at = (
            now + timedelta(days=body.expires_in_days) if body.expires_in_days is not None else None
        )
        row = db.execute(
            (
                "INSERT INTO public.auth_invites "
                "(id, code_key, code_display, note, max_uses, expires_at, created_by) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "RETURNING id, code_display, note, max_uses, used_count, expires_at, "
                "created_at, last_used_at"
            ),
            (
                str(uuid4()),
                code_key,
                code_display,
                note,
                body.max_uses,
                expires_at,
                user["id"],
            ),
        ).fetchone()
        service.store.audit(
            db,
            user["id"],
            "invite_created",
            "ok",
            target=row["id"],
            source=service.source_hash(source(request)),
            reason=note[:64] or None,
        )
    return _serialize_invite(row, now)


@router.delete("/invites/{invite_id}")
def delete_invite(invite_id: UUID, request: Request):
    service, user = runtime(request), admin(request)
    service.store.rate("admin_change", source(request), user["id"], limit=20)
    with service.store.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (AUTH_LOCK,))
        writable(db, user)
        deleted = db.execute(
            "DELETE FROM public.auth_invites WHERE id=%s RETURNING id, code_display",
            (str(invite_id),),
        ).fetchone()
        if not deleted:
            raise ServiceError(404, "invite_not_found", "邀请码不存在或已被删除。")
        service.store.audit(
            db,
            user["id"],
            "invite_deleted",
            "ok",
            target=str(invite_id),
            source=service.source_hash(source(request)),
            reason=deleted["code_display"],
        )
    return {"message": "邀请码已删除，无法继续用于注册。"}


@router.get("/audit")
def audit(request: Request, page: int = Query(default=1, ge=1, le=10000)):
    service, _ = runtime(request), admin(request)
    with service.store.connect() as db:
        return db.execute(
            (
                "SELECT id,actor,target,event,result,source,reason,created_at FROM "
                "public.auth_audit ORDER BY id DESC LIMIT 50 OFFSET %s"
            ),
            ((page - 1) * 50,),
        ).fetchall()


_APPLICATION_SELECT = (
    "SELECT a.id, a.user_id, u.email_display, u.username, a.invite_code, a.applicant_note, "
    "a.status, a.created_at, a.email_verified_at, a.reviewed_by, "
    "r.email_display AS reviewer_email, a.reviewed_at, a.review_note "
    "FROM public.auth_registration_applications a "
    "JOIN public.auth_users u ON u.id = a.user_id "
    "LEFT JOIN public.auth_users r ON r.id = a.reviewed_by "
)


@router.get("/applications", response_model=list[RegistrationApplicationItem])
def list_applications(
    request: Request,
    status: Literal["all", "pending_email", "pending_review", "approved", "rejected"] = "all",
    page: int = Query(default=1, ge=1, le=10000),
):
    service, _ = runtime(request), admin(request)
    with service.store.connect() as db:
        if status == "all":
            rows = db.execute(
                _APPLICATION_SELECT
                + "ORDER BY (a.status <> 'pending_review'), a.updated_at DESC, a.id "
                "LIMIT 30 OFFSET %s",
                ((page - 1) * 30,),
            ).fetchall()
        else:
            rows = db.execute(
                _APPLICATION_SELECT
                + "WHERE a.status=%s ORDER BY a.updated_at DESC, a.id LIMIT 30 OFFSET %s",
                (status, (page - 1) * 30),
            ).fetchall()
    return [_serialize_application(row) for row in rows]


@router.post("/applications/{application_id}/review", response_model=RegistrationReviewResponse)
def review_application(
    application_id: UUID,
    body: RegistrationReviewInput,
    request: Request,
):
    service, user = runtime(request), admin(request)
    service.store.rate("admin_change", source(request), user["id"], limit=20)
    clean_note = _clean_review_note(body.note)
    if body.decision == "reject" and not clean_note:
        raise ServiceError(400, "review_note_required", "拒绝注册申请时请填写审核备注说明原因。")

    target_status = "approved" if body.decision == "approve" else "rejected"
    req_id_str = str(body.request_id)
    app_id_str = str(application_id)
    notification_queued = False
    new_generation: int | None = None
    target_user_id: str | None = None

    with service.store.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (AUTH_LOCK,))
        writable(db, user)
        app_row = db.execute(
            "SELECT * FROM public.auth_registration_applications WHERE id=%s FOR UPDATE",
            (app_id_str,),
        ).fetchone()
        if not app_row:
            raise ServiceError(404, "application_not_found", "注册申请不存在。")
        target_user = db.execute(
            "SELECT * FROM public.auth_users WHERE id=%s FOR UPDATE",
            (app_row["user_id"],),
        ).fetchone()
        if not target_user:
            raise ServiceError(404, "user_not_found", "申请人账号不存在。")

        # Idempotent replay for the exact same decision request_id.
        if app_row.get("decision_request_id") == req_id_str and app_row["status"] == target_status:
            full = db.execute(_APPLICATION_SELECT + "WHERE a.id=%s", (app_id_str,)).fetchone()
            return RegistrationReviewResponse(
                message="该审批请求已处理，未重复操作。",
                application=_serialize_application(full),
                already_processed=True,
                notification_queued=False,
            )

        if app_row["status"] == "pending_email":
            raise ServiceError(
                409, "application_email_unverified", "申请人尚未完成邮箱验证，暂不可审核。"
            )
        if app_row["status"] != "pending_review":
            service.store.audit(
                db,
                user["id"],
                "registration_review_duplicate",
                "denied",
                target=target_user["id"],
                source=service.source_hash(source(request)),
                reason=f"already_{app_row['status']}",
            )
            raise ServiceError(
                409,
                "application_already_reviewed",
                "该注册申请已完成审核，不会重复启用账号或发送通知。",
            )

        updated_app = db.execute(
            (
                "UPDATE public.auth_registration_applications SET "
                "status=%s, reviewed_by=%s, reviewed_at=now(), review_note=%s, "
                "decision_request_id=%s, updated_at=now() "
                "WHERE id=%s AND status='pending_review' RETURNING id"
            ),
            (target_status, user["id"], clean_note, req_id_str, app_id_str),
        ).fetchone()
        if not updated_app:
            raise ServiceError(
                409,
                "application_already_reviewed",
                "该注册申请已完成审核，不会重复启用账号或发送通知。",
            )

        if body.decision == "approve":
            u_upd = db.execute(
                (
                    "UPDATE public.auth_users SET "
                    "active=true, approval_status='approved', generation=generation+1 "
                    "WHERE id=%s AND approval_status='pending_review' RETURNING generation"
                ),
                (target_user["id"],),
            ).fetchone()
            if not u_upd:
                raise ServiceError(
                    409, "application_already_reviewed", "账号状态已变更，请刷新后核对。"
                )
        else:
            u_upd = db.execute(
                (
                    "UPDATE public.auth_users SET "
                    "active=false, approval_status='rejected', generation=generation+1 "
                    "WHERE id=%s AND approval_status='pending_review' RETURNING generation"
                ),
                (target_user["id"],),
            ).fetchone()
            if not u_upd:
                raise ServiceError(
                    409, "application_already_reviewed", "账号状态已变更，请刷新后核对。"
                )
            service.store.revoke(db, target_user["id"])

        new_generation = u_upd["generation"]
        target_user_id = target_user["id"]
        audit_event = (
            "registration_approved" if body.decision == "approve" else "registration_rejected"
        )
        service.store.audit(
            db,
            user["id"],
            audit_event,
            "ok",
            target=target_user["id"],
            source=service.source_hash(source(request)),
            reason=clean_note[:64] or None,
        )

        if service.settings.mail_ready and not target_user["disabled"]:
            uname = (target_user.get("username") or "").strip() or target_user[
                "email_display"
            ].split("@")[0]
            if body.decision == "approve":
                login_url = f"{service.settings.origin}/login"
                note_block = f"\n\n管理员备注：{clean_note}" if clean_note else ""
                notice_msg = (
                    f"您好，{uname}：\n\n"
                    "您的 Siderfolio 注册申请已通过管理员审核，账号现已正式启用并开放业务访问。\n\n"
                    f"请前往 {login_url} 登录开始使用天文工作台。{note_block}"
                )
                purpose = "registration_approved"
            else:
                status_url = f"{service.settings.origin}/application-status"
                notice_msg = (
                    f"您好，{uname}：\n\n"
                    "很抱歉，您的 Siderfolio 注册申请未通过管理员审核，"
                    "当前账号不会开放业务访问。\n\n"
                    f"审核备注：{clean_note}\n\n"
                    f"如需核对申请记录，可前往 {status_url} 查看详情或联系管理员。"
                )
                purpose = "registration_rejected"
            notification_queued = service.store.enqueue_mail_once(
                db,
                target_user["id"],
                f"reg-decision:{app_id_str}",
                {
                    "email": target_user["email_key"],
                    "purpose": purpose,
                    "message": notice_msg,
                },
            )

        full = db.execute(_APPLICATION_SELECT + "WHERE a.id=%s", (app_id_str,)).fetchone()

    if target_user_id and new_generation is not None:
        service.tenants.invalidate(target_user_id, new_generation)

    return RegistrationReviewResponse(
        message=(
            "已批准该注册申请并开放账号访问。"
            if body.decision == "approve"
            else "已拒绝该注册申请，未开放业务访问。"
        ),
        application=_serialize_application(full),
        already_processed=False,
        notification_queued=notification_queued,
    )
