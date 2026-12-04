"""Email ownership is confirmed by POST; credentials never appear in URLs or logs."""

import base64
import hmac
import secrets
import unicodedata
from datetime import UTC, datetime, timedelta, timezone
from typing import Literal
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from astroagent.auth_device import (
    DeviceType,
    build_anomalous_login_email,
    detect_login_anomalies,
    extract_client_context,
    parse_anomaly_reasons,
)
from astroagent.auth_security import (
    PASSWORDS,
    digest,
    email_address,
    hash_password,
    keyed,
    opaque,
    totp_step,
    verify_password,
)
from astroagent.auth_store import (
    AUTH_LOCK,
    EMAIL_COOLDOWN_SECONDS,
    is_approved_user,
    normalize_invite_code,
)
from astroagent.errors import ServiceError
from astroagent.identity import purge_user_account

router = APIRouter(prefix="/api/v1/auth", tags=["identity"])
COOKIE = "astroagent_session"
PREAUTH = "astroagent_preauth"
GENERIC = {"message": "验证邮件已发送，请查收邮件并按提示继续操作。"}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class EmailInput(Input):
    email: str = Field(max_length=254)
    request_id: UUID


class RegisterInput(EmailInput):
    invite_code: str = Field(min_length=1, max_length=64)
    note: str = Field(default="", max_length=300)


class ApplicationStatusLookupInput(Input):
    email: str = Field(max_length=254)
    password: SecretStr


class ApplicationStatusResponse(BaseModel):
    application_id: str | None = None
    email: str
    username: str
    status: Literal["pending_email", "pending_review", "approved", "rejected"]
    invite_code: str = ""
    applicant_note: str = ""
    submitted_at: datetime
    email_verified_at: datetime | None = None
    reviewed_at: datetime | None = None
    review_note: str = ""


def _clean_applicant_note(raw: str) -> str:
    cleaned = unicodedata.normalize("NFKC", raw or "").strip()
    if (
        any(
            unicodedata.category(c).startswith("C") and c not in ("\n", "\r", "\t") for c in cleaned
        )
        or len(cleaned) > 300
    ):
        raise ServiceError(
            400, "invalid_application_note", "申请说明不能包含控制字符，且不超过 300 个字符。"
        )
    return " ".join(cleaned.split())


class TokenInput(Input):
    token: SecretStr


class PasswordInput(TokenInput):
    password: SecretStr
    username: str = Field(default="", max_length=64)


class ProfileInput(Input):
    username: str = Field(min_length=1, max_length=32)


def clean_username(value: str) -> str:
    cleaned = unicodedata.normalize("NFKC", value or "").strip()
    if not (1 <= len(cleaned) <= 32) or any(
        unicodedata.category(c).startswith("C") for c in cleaned
    ):
        raise ServiceError(400, "invalid_username", "用户名长度须为 1 至 32 个字符。")
    return cleaned


class LoginInput(Input):
    email: str = Field(max_length=254)
    password: SecretStr
    code: str = Field(default="", max_length=80)


class ProofInput(Input):
    password: SecretStr
    code: str = Field(default="", max_length=80)


class ChangePasswordInput(ProofInput):
    new_password: SecretStr


class DeleteAccountInput(Input):
    confirm_email: str = Field(min_length=1, max_length=254)


class SessionRevokeInput(Input):
    session_id: str = Field(pattern=r"^[0-9a-f]{64}$")


class CodeInput(Input):
    code: str = Field(min_length=6, max_length=6)


class SessionInfo(BaseModel):
    id: str
    current: bool
    created_at: datetime
    last_seen: datetime
    expires_at: datetime
    mfa_verified: bool = False
    device_type: DeviceType = "unknown"
    device_name: str = ""
    os: str = ""
    browser: str = ""
    user_agent: str = ""
    login_ip: str = ""
    last_ip: str = ""
    login_location: str = ""
    last_location: str = ""
    country_code: str = ""
    anomaly_reasons: list[str] = Field(default_factory=list)
    is_anomalous: bool = False


class RevokeOthersResponse(BaseModel):
    message: str
    revoked_count: int


BEIJING_TZ = timezone(timedelta(hours=8))


def runtime(request):
    value = getattr(request.app.state, "identity", None)
    if value is None:
        raise ServiceError(503, "identity_unavailable", "身份服务尚未就绪，请联系本机管理员。")
    return value


def actor(request):
    value = getattr(request.state, "principal", None)
    if not value:
        raise ServiceError(401, "login_required", "请先登录。")
    return value


def source(request):
    # Only LocalAccess, after verifying the private proxy credential, can set this.
    return getattr(request.state, "trusted_client_address", None) or (
        request.client.host if request.client else "unknown"
    )


def set_session(response, settings, token):
    response.set_cookie(
        COOKIE,
        token,
        max_age=settings.cookie_max_age,
        secure=settings.secure,
        httponly=True,
        samesite="lax",
        path="/",
    )
    response.delete_cookie(PREAUTH, secure=settings.secure, httponly=True, samesite="lax", path="/")


def invalid_link():
    return ServiceError(422, "email_link_invalid", "链接无效、已使用或已过期，请重新申请邮件。")


def consume(db, token, purpose):
    if not 32 <= len(token) <= 256:
        raise invalid_link()
    row = db.execute(
        (
            "SELECT * FROM public.auth_tokens WHERE hash=%s AND purpose=%s AND "
            "consumed_at IS NULL AND expires_at>now() FOR UPDATE"
        ),
        (digest(token), purpose),
    ).fetchone()
    if not row:
        raise invalid_link()
    db.execute("UPDATE public.auth_tokens SET consumed_at=now() WHERE hash=%s", (row["hash"],))
    return row["user_id"]


def check_otp(store, db, user, code):
    if not user["totp_secret"]:
        return False
    secret = store.crypto.decrypt(user["totp_secret"].encode()).decode()
    step = totp_step(secret, code, user["totp_step"])
    if step is not None:
        db.execute("UPDATE public.auth_users SET totp_step=%s WHERE id=%s", (step, user["id"]))
        return True
    result = db.execute(
        (
            "UPDATE public.auth_recovery SET consumed_at=now() WHERE user_id=%s AND "
            "hash=%s AND consumed_at IS NULL RETURNING hash"
        ),
        (user["id"], digest(code)),
    ).fetchone()
    return bool(result)


@router.get("/csrf")
def csrf(request: Request, response: Response):
    service = runtime(request)
    principal = getattr(request.state, "principal", None)
    token = request.cookies.get(COOKIE) if principal else request.cookies.get(PREAUTH)
    if not token or len(token) > 256:
        token = opaque()
        response.set_cookie(
            PREAUTH,
            token,
            max_age=900,
            secure=service.settings.secure,
            httponly=True,
            samesite="lax",
            path="/",
        )
    return {"csrf_token": service.csrf(token), "registration_available": service.registration_ready}


@router.get("/session")
def session(request: Request, response: Response):
    service, user = runtime(request), actor(request)
    token = request.cookies.get(COOKIE, "")
    if token:
        set_session(response, service.settings, token)
    response.headers["X-AstroAgent-Approval-Status"] = user.get("approval_status", "approved")
    service.store.refresh_session_client(
        user["session_hash"],
        extract_client_context(request, source(request)),
        current_device_name=user.get("session_device_name", ""),
        current_last_ip=user.get("session_last_ip", ""),
        current_last_location=user.get("session_last_location", ""),
    )
    return {
        "user": service.store.public_user(user),
        "csrf_token": service.csrf(token),
        "idle_seconds": service.settings.idle_seconds,
        "absolute_seconds": service.settings.absolute_seconds,
    }


def _invite_rejection_reason(row: dict | None, now: datetime) -> str | None:
    if not row:
        return "not_found"
    if row["expires_at"] is not None and row["expires_at"] <= now:
        return "expired"
    if row["max_uses"] is not None and row["used_count"] >= row["max_uses"]:
        return "exhausted"
    return None


def issue_email(
    body,
    request,
    purpose,
    *,
    allow_create: bool = False,
    invite_code: str | None = None,
    applicant_note: str = "",
):
    service = runtime(request)
    canonical, display = email_address(body.email)
    client = source(request)
    code_key: str | None = None
    if purpose == "activate" and allow_create:
        if not service.email_ready:
            raise ServiceError(
                503,
                "email_unavailable",
                "邮件注册或找回服务暂不可用，请联系管理员；已有账号可登录。",
            )
        try:
            code_key = normalize_invite_code(invite_code or "")
        except ValueError:
            code_key = None
        precheck_rejected = False
        with service.store.connect() as db:
            existing = db.execute(
                "SELECT id FROM public.auth_users WHERE email_key=%s", (canonical,)
            ).fetchone()
            if not existing:
                if not service.settings.registration_enabled:
                    raise ServiceError(403, "registration_closed", "站点暂未开放新账号注册。")
                if code_key is None:
                    reject_reason: str | None = "invalid_format"
                else:
                    row = db.execute(
                        "SELECT max_uses, used_count, expires_at FROM public.auth_invites "
                        "WHERE code_key=%s",
                        (code_key,),
                    ).fetchone()
                    reject_reason = _invite_rejection_reason(row, datetime.now(UTC))
                if reject_reason is not None:
                    service.store.audit(
                        db,
                        None,
                        "invite_rejected",
                        "denied",
                        source=service.source_hash(client),
                        reason=reject_reason,
                    )
                    precheck_rejected = True
        if precheck_rejected:
            raise ServiceError(
                422, "invalid_invite_code", "邀请码无效、已用完或已过期，请核对后重试。"
            )
    service.store.rate("email", client, canonical, limit=5, seconds=3600)
    service.store.rate(
        "email-daily",
        client,
        canonical,
        limit=service.settings.mail_request_ip_day_limit,
        account_limit=service.settings.mail_request_address_day_limit,
        seconds=86400,
    )
    if not service.email_ready:
        raise ServiceError(
            503, "email_unavailable", "邮件注册或找回服务暂不可用，请联系管理员；已有账号可登录。"
        )
    invite_rejected = False
    with service.store.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (AUTH_LOCK,))
        user = db.execute(
            "SELECT * FROM public.auth_users WHERE email_key=%s FOR UPDATE", (canonical,)
        ).fetchone()
        if purpose == "activate" and not user and allow_create:
            if not service.settings.registration_enabled:
                raise ServiceError(403, "registration_closed", "站点暂未开放新账号注册。")
            count = db.execute("SELECT count(*) AS n FROM public.auth_users").fetchone()["n"]
            if count >= service.settings.registration_limit:
                raise ServiceError(503, "registration_capacity", "注册名额已满，请联系管理员。")
            if code_key is None:
                invite_row = None
                reject_reason = "invalid_format"
            else:
                invite_row = db.execute(
                    "SELECT * FROM public.auth_invites WHERE code_key=%s FOR UPDATE",
                    (code_key,),
                ).fetchone()
                reject_reason = _invite_rejection_reason(invite_row, datetime.now(UTC))
            if reject_reason is not None:
                service.store.audit(
                    db,
                    None,
                    "invite_rejected",
                    "denied",
                    source=service.source_hash(client),
                    reason=reject_reason,
                )
                invite_rejected = True
            else:
                registrations = service.store.increment_rate(
                    db, "registration-daily", "source:" + client, 86400
                )
                if registrations > service.settings.registration_ip_day_limit:
                    raise ServiceError(
                        429, "registration_rate_limit", "今日注册请求已达上限，请稍后再试。"
                    )
                identifier = str(uuid4())
                user = db.execute(
                    (
                        "INSERT INTO public.auth_users"
                        "(id,email_key,email_display,approval_status,namespace) "
                        "VALUES (%s,%s,%s,'pending_email',%s) RETURNING *"
                    ),
                    (identifier, canonical, display, "aa_" + UUID(identifier).hex),
                ).fetchone()
                db.execute(
                    (
                        "INSERT INTO public.auth_registration_applications"
                        "(id,user_id,invite_id,invite_code,applicant_note,status) "
                        "VALUES (%s,%s,%s,%s,%s,'pending_email')"
                    ),
                    (
                        str(uuid4()),
                        identifier,
                        invite_row["id"],
                        invite_row["code_display"],
                        applicant_note,
                    ),
                )
                db.execute(
                    "UPDATE public.auth_invites SET used_count = used_count + 1, "
                    "last_used_at = now() WHERE id = %s",
                    (invite_row["id"],),
                )
                service.store.audit(
                    db,
                    None,
                    "invite_redeemed",
                    "ok",
                    target=invite_row["id"],
                    source=service.source_hash(client),
                )
        cooldown = EMAIL_COOLDOWN_SECONDS
        if not invite_rejected:
            approval_status = user.get("approval_status", "approved") if user else "approved"
            eligible = (
                user
                and not user["disabled"]
                and (
                    (
                        purpose == "activate"
                        and not user["active"]
                        and approval_status in ("pending_email", "approved")
                    )
                    or (purpose == "reset" and user["active"] and approval_status == "approved")
                )
            )
            if eligible:
                cooldown = db.execute(
                    """
                    SELECT COALESCE(GREATEST(0, ceil(extract(epoch FROM
                        (max(created_at) + (%s * interval '1 second') - now())))), 0) AS seconds
                    FROM public.auth_outbox WHERE user_id=%s AND purpose=%s
                    """,
                    (EMAIL_COOLDOWN_SECONDS, user["id"], purpose),
                ).fetchone()["seconds"]
                if not cooldown:
                    service.store.token(db, user, purpose, str(body.request_id))
                    cooldown = EMAIL_COOLDOWN_SECONDS
            service.store.audit(
                db, None, "email_" + purpose, "accepted", source=service.source_hash(client)
            )
    if invite_rejected:
        raise ServiceError(422, "invalid_invite_code", "邀请码无效、已用完或已过期，请核对后重试。")
    return int(cooldown)


@router.post("/continue")
def continue_auth(body: EmailInput, request: Request):
    service = runtime(request)
    canonical, _ = email_address(body.email)
    service.store.rate("continue", source(request), limit=30, seconds=600)
    with service.store.connect() as db:
        user = db.execute(
            "SELECT id, active, disabled, approval_status, totp_secret "
            "FROM public.auth_users WHERE email_key=%s",
            (canonical,),
        ).fetchone()
        if user:
            if user["disabled"]:
                raise ServiceError(403, "account_disabled", "该账号已被禁用，请联系管理员。")
            approval = user.get("approval_status", "approved")
            if user["active"] and approval == "approved":
                return {"action": "login", "totp_enabled": bool(user["totp_secret"])}
            if approval in ("pending_review", "rejected"):
                return {"action": "login", "totp_enabled": False}
        else:
            if not service.email_ready:
                raise ServiceError(
                    503,
                    "email_unavailable",
                    "邮件注册或找回服务暂不可用，请联系管理员；已有账号可登录。",
                )
            if not service.settings.registration_enabled:
                raise ServiceError(403, "registration_closed", "站点暂未开放新账号注册。")
            count = db.execute("SELECT count(*) AS n FROM public.auth_users").fetchone()["n"]
            if count >= service.settings.registration_limit:
                raise ServiceError(503, "registration_capacity", "注册名额已满，请联系管理员。")
            return {"action": "invite_required"}
    cooldown = issue_email(body, request, "activate", allow_create=False)
    return {**GENERIC, "action": "activate_sent", "cooldown": cooldown}


@router.post("/register")
def register(body: RegisterInput, request: Request):
    service = runtime(request)
    canonical, _ = email_address(body.email)
    cleaned_note = _clean_applicant_note(body.note)
    service.store.rate("invite", source(request), canonical, limit=10, seconds=600)
    cooldown = issue_email(
        body,
        request,
        "activate",
        allow_create=True,
        invite_code=body.invite_code,
        applicant_note=cleaned_note,
    )
    return {**GENERIC, "action": "activate_sent", "cooldown": cooldown}


@router.post("/resend")
def resend(body: EmailInput, request: Request):
    issue_email(body, request, "activate", allow_create=False)
    return GENERIC


@router.post("/forgot-password")
def forgot(body: EmailInput, request: Request):
    issue_email(body, request, "reset")
    return GENERIC


@router.post("/activate/confirm")
def confirm(body: TokenInput, request: Request):
    service = runtime(request)
    service.store.rate("activate", source(request), limit=15)
    with service.store.connect() as db:
        user_id = consume(db, body.token.get_secret_value(), "activate")
        user = db.execute(
            "SELECT * FROM public.auth_users WHERE id=%s FOR UPDATE", (user_id,)
        ).fetchone()
        if (
            user["active"]
            or user["disabled"]
            or user.get("approval_status", "approved") not in ("pending_email", "approved")
        ):
            raise invalid_link()
        token = opaque()
        db.execute(
            "INSERT INTO public.auth_tokens VALUES (%s,%s,'activate_setup',%s,NULL)",
            (digest(token), user_id, datetime.now(UTC) + timedelta(minutes=5)),
        )
    return {"setup_token": token}


def finish_password(body, request, purpose):
    service = runtime(request)
    service.store.rate("password_token", source(request), limit=10)
    encoded = hash_password(body.password.get_secret_value(), service.settings)
    with service.store.connect() as db:
        user_id = consume(db, body.token.get_secret_value(), purpose)
        user = db.execute(
            "SELECT * FROM public.auth_users WHERE id=%s FOR UPDATE", (user_id,)
        ).fetchone()
        approval_status = user.get("approval_status", "approved")
        if (
            user["disabled"]
            or (
                purpose == "activate_setup"
                and (user["active"] or approval_status not in ("pending_email", "approved"))
            )
            or (purpose == "reset" and (not user["active"] or approval_status != "approved"))
        ):
            raise invalid_link()
        result_approval = approval_status
        if purpose == "activate_setup":
            uname = (
                clean_username(body.username)
                if body.username.strip()
                else (
                    (user.get("username") or "").strip() or user["email_display"].split("@")[0][:32]
                )
            )
            if approval_status == "pending_email":
                result_approval = "pending_review"
                db.execute(
                    (
                        "UPDATE public.auth_users SET "
                        "active=false,approval_status='pending_review',username=%s,"
                        "password_hash=%s,generation=generation+1 WHERE id=%s"
                    ),
                    (uname, encoded, user_id),
                )
                app_row = db.execute(
                    (
                        "UPDATE public.auth_registration_applications SET "
                        "status='pending_review',email_verified_at=now(),updated_at=now() "
                        "WHERE user_id=%s RETURNING id"
                    ),
                    (user_id,),
                ).fetchone()
                if not app_row:
                    app_id = str(uuid4())
                    db.execute(
                        (
                            "INSERT INTO public.auth_registration_applications"
                            "(id,user_id,status,email_verified_at) "
                            "VALUES (%s,%s,'pending_review',now())"
                        ),
                        (app_id, user_id),
                    )
                else:
                    app_id = app_row["id"]
                if service.settings.mail_ready:
                    status_url = f"{service.settings.origin}/application-status"
                    service.store.enqueue_mail_once(
                        db,
                        user_id,
                        f"reg-submitted:{app_id}",
                        {
                            "email": user["email_key"],
                            "purpose": "registration_submitted",
                            "message": (
                                f"您好，{uname}：\n\n"
                                "您的邮箱已完成验证，注册申请已进入管理员审核队列。\n\n"
                                "审核通过后系统将发送邮件通知并开放科研工作台访问；"
                                f"您也可以随时前往 {status_url} 登录查询最新审核进度。"
                            ),
                        },
                    )
            else:
                db.execute(
                    (
                        "UPDATE public.auth_users SET "
                        "active=true,username=%s,password_hash=%s,generation=generation+1 "
                        "WHERE id=%s"
                    ),
                    (uname, encoded, user_id),
                )
        else:
            db.execute(
                (
                    "UPDATE public.auth_users SET "
                    "active=true,password_hash=%s,generation=generation+1 WHERE id=%s"
                ),
                (encoded, user_id),
            )
        db.execute(
            (
                "UPDATE public.auth_tokens SET consumed_at=now() WHERE user_id=%s AND "
                "consumed_at IS NULL"
            ),
            (user_id,),
        )
        service.store.revoke(db, user_id)
        audit_event = (
            "registration_pending_review"
            if (purpose == "activate_setup" and result_approval == "pending_review")
            else "activated"
            if purpose == "activate_setup"
            else "password_reset"
        )
        service.store.audit(db, user_id, audit_event, "ok")
        if purpose == "reset":
            service.store.security_mail(db, user, "密码已重置；所有旧会话已退出。")
    return {
        "message": (
            "邮箱已验证，注册申请已提交，正在等待管理员审核。审核结果将通过邮件通知。"
            if (purpose == "activate_setup" and result_approval == "pending_review")
            else "密码已设置，请返回登录。"
        ),
        "email": user["email_display"],
        "totp_enabled": bool(user["totp_secret"]),
        "approval_status": result_approval,
    }


@router.post("/activate/complete")
def activate(body: PasswordInput, request: Request):
    return finish_password(body, request, "activate_setup")


@router.post("/reset-password")
def reset(body: PasswordInput, request: Request):
    return finish_password(body, request, "reset")


@router.post("/profile")
def update_profile(body: ProfileInput, request: Request):
    service, user = runtime(request), actor(request)
    uname = clean_username(body.username)
    with service.store.connect() as db:
        db.execute("UPDATE public.auth_users SET username=%s WHERE id=%s", (uname, user["id"]))
    return {"message": "用户名已更新。", "username": uname}


@router.get("/avatar")
def read_avatar(request: Request):
    service, user = runtime(request), actor(request)
    with service.store.connect() as db:
        row = db.execute(
            "SELECT content_type, content FROM public.auth_avatars WHERE user_id=%s",
            (user["id"],),
        ).fetchone()
    if not row:
        raise ServiceError(404, "avatar_not_found", "尚未上传头像。")
    return Response(
        content=bytes(row["content"]),
        media_type=row["content_type"] or "image/png",
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/login")
def login(body: LoginInput, request: Request, response: Response):
    service = runtime(request)
    try:
        canonical, _ = email_address(body.email)
    except ServiceError:
        canonical = "invalid"
    service.store.rate("login", source(request), canonical, limit=10)
    service.store.login_backoff(canonical, source(request))
    password = body.password.get_secret_value()
    status_only_login = False
    status_only_state = "approved"
    with service.store.connect() as db:
        user = db.execute(
            "SELECT * FROM public.auth_users WHERE email_key=%s FOR UPDATE", (canonical,)
        ).fetchone()
        password_ok = verify_password(
            user["password_hash"] if user and user["password_hash"] else service.dummy_hash,
            password,
        )
        approval = user.get("approval_status", "approved") if user else "approved"
        current_ip = source(request)
        current_source = service.source_hash(current_ip)
        client_ctx = extract_client_context(request, current_ip)
        if (
            password_ok
            and user
            and not user["disabled"]
            and approval in ("pending_review", "rejected")
        ):
            status_only_login = True
            status_only_state = approval
            old = getattr(request.state, "principal", None)
            if old:
                db.execute(
                    "UPDATE public.auth_sessions SET revoked=true WHERE hash=%s",
                    (old["session_hash"],),
                )
            token = service.store.session(
                db,
                user["id"],
                False,
                source_hash=current_source,
                client=client_ctx,
                anomaly_reason="",
            )
            service.store.audit(
                db,
                user["id"],
                "login_status_only",
                "ok",
                source=current_source,
                reason=approval,
            )
            valid = True
        else:
            valid = bool(
                password_ok
                and user
                and user["active"]
                and not user["disabled"]
                and approval == "approved"
            )
            if valid and user["totp_secret"] and not body.code.strip():
                return {"action": "totp_required", "message": "请输入双因素验证码。"}
            mfa = (
                check_otp(service.store, db, user, body.code)
                if valid and user["totp_secret"]
                else False
            )
            if valid and user["totp_secret"] and not mfa:
                valid = False
            if not valid:
                service.store.audit(db, None, "login", "denied", source=current_source)
            else:
                recent_sessions = db.execute(
                    (
                        "SELECT source_hash,network_prefix,country_code,login_location,"
                        "last_location,device_type,device_name,os,browser "
                        "FROM public.auth_sessions WHERE user_id=%s "
                        "AND created_at>now()-interval '30 days' "
                        "ORDER BY created_at DESC LIMIT 50"
                    ),
                    (user["id"],),
                ).fetchall()
                # Rotate only the current browser's prior session; other devices stay logged in.
                old = getattr(request.state, "principal", None)
                if old:
                    db.execute(
                        "UPDATE public.auth_sessions SET revoked=true WHERE hash=%s",
                        (old["session_hash"],),
                    )
                anomalies = detect_login_anomalies(
                    current=client_ctx,
                    current_source_hash=current_source,
                    recent_sessions=recent_sessions,
                )
                anomaly_reason = ",".join(anomalies)
                if anomalies:
                    recently_notified = db.execute(
                        (
                            "SELECT 1 FROM public.auth_audit WHERE actor=%s "
                            "AND event='anomalous_login' AND source=%s AND reason=%s "
                            "AND created_at>now()-interval '10 minutes' LIMIT 1"
                        ),
                        (user["id"], current_source, anomaly_reason),
                    ).fetchone()
                    service.store.audit(
                        db,
                        user["id"],
                        "anomalous_login",
                        "observed",
                        source=current_source,
                        reason=anomaly_reason,
                    )
                    if not recently_notified:
                        when_beijing = datetime.now(BEIJING_TZ).strftime("%Y-%m-%d %H:%M:%S")
                        service.store.security_mail(
                            db,
                            user,
                            build_anomalous_login_email(
                                current=client_ctx,
                                reasons=anomalies,
                                mfa_used=mfa,
                                when_beijing=when_beijing,
                            ),
                            subject="Siderfolio 异常登录提醒",
                        )
                if PASSWORDS.check_needs_rehash(user["password_hash"]):
                    db.execute(
                        "UPDATE public.auth_users SET password_hash=%s WHERE id=%s",
                        (PASSWORDS.hash(unicodedata.normalize("NFC", password)), user["id"]),
                    )
                token = service.store.session(
                    db,
                    user["id"],
                    mfa,
                    source_hash=current_source,
                    client=client_ctx,
                    anomaly_reason=anomaly_reason,
                )
                db.execute(
                    "UPDATE public.auth_users SET last_login=now() WHERE id=%s", (user["id"],)
                )
                service.store.audit(db, user["id"], "login", "ok", source=current_source)
    if not valid:
        service.store.login_backoff(canonical, source(request), failed=True)
        raise ServiceError(401, "login_failed", "邮箱、密码或验证码不正确，或账号暂不可用。")
    service.store.clear_login_backoff(canonical)
    set_session(response, service.settings, token)
    if status_only_login:
        return {
            "message": "当前账号尚未开放业务访问，正在跳转至申请状态页。",
            "action": "application_status",
            "approval_status": status_only_state,
        }
    return {"message": "登录成功。"}


def _build_application_status(db, user: dict) -> ApplicationStatusResponse:
    app_row = db.execute(
        (
            "SELECT id, invite_code, applicant_note, status, email_verified_at, "
            "reviewed_at, review_note, created_at "
            "FROM public.auth_registration_applications WHERE user_id=%s"
        ),
        (user["id"],),
    ).fetchone()
    status = app_row["status"] if app_row else user.get("approval_status", "approved")
    return ApplicationStatusResponse(
        application_id=app_row["id"] if app_row else None,
        email=user["email_display"],
        username=(user.get("username") or "").strip() or user["email_display"].split("@")[0],
        status=status,
        invite_code=app_row["invite_code"] if app_row else "",
        applicant_note=app_row["applicant_note"] if app_row else "",
        submitted_at=app_row["created_at"] if app_row else user["created_at"],
        email_verified_at=app_row["email_verified_at"] if app_row else None,
        reviewed_at=app_row["reviewed_at"] if app_row else None,
        review_note=app_row["review_note"] if app_row else "",
    )


@router.get("/application-status", response_model=ApplicationStatusResponse)
def get_application_status(request: Request):
    service, user = runtime(request), actor(request)
    with service.store.connect() as db:
        fresh = db.execute("SELECT * FROM public.auth_users WHERE id=%s", (user["id"],)).fetchone()
        if not fresh:
            raise ServiceError(404, "user_not_found", "账号不存在。")
        return _build_application_status(db, fresh)


@router.post("/application-status", response_model=ApplicationStatusResponse)
def lookup_application_status(body: ApplicationStatusLookupInput, request: Request):
    service = runtime(request)
    try:
        canonical, _ = email_address(body.email)
    except ServiceError:
        canonical = "invalid"
    service.store.rate("application_status", source(request), canonical, limit=10)
    service.store.login_backoff(canonical, source(request))
    password = body.password.get_secret_value()
    with service.store.connect() as db:
        user = db.execute(
            "SELECT * FROM public.auth_users WHERE email_key=%s", (canonical,)
        ).fetchone()
        password_ok = verify_password(
            user["password_hash"] if user and user["password_hash"] else service.dummy_hash,
            password,
        )
        if not password_ok or not user or user["disabled"] or not user["password_hash"]:
            service.store.audit(
                db,
                None,
                "application_status_lookup",
                "denied",
                source=service.source_hash(source(request)),
            )
            valid = False
        else:
            valid = True
            result = _build_application_status(db, user)
    if not valid:
        service.store.login_backoff(canonical, source(request), failed=True)
        raise ServiceError(401, "login_failed", "邮箱或密码不正确，或账号暂不可用。")
    service.store.clear_login_backoff(canonical)
    return result


@router.post("/logout")
def logout(request: Request, response: Response):
    service, user = runtime(request), actor(request)
    with service.store.connect() as db:
        db.execute(
            "UPDATE public.auth_sessions SET revoked=true WHERE hash=%s", (user["session_hash"],)
        )
        service.store.audit(db, user["id"], "logout", "ok")
    response.delete_cookie(
        COOKIE, secure=service.settings.secure, httponly=True, samesite="lax", path="/"
    )
    return {"message": "已退出。"}


def authenticated_user(request, db):
    user = actor(request)
    current = db.execute(
        "SELECT * FROM public.auth_users WHERE id=%s FOR UPDATE", (user["id"],)
    ).fetchone()
    if not is_approved_user(current):
        raise ServiceError(403, "account_unavailable", "当前账号状态不可用，请重新登录。")
    return current


def proof(service, request, body, db):
    current = authenticated_user(request, db)
    if not verify_password(current["password_hash"], body.password.get_secret_value()):
        raise ServiceError(403, "reauth_failed", "当前密码不正确。")
    if current["totp_secret"] and not check_otp(service.store, db, current, body.code):
        raise ServiceError(403, "reauth_failed", "验证码或恢复码不正确。")
    return current


@router.post("/change-password")
def change_password(body: ChangePasswordInput, request: Request, response: Response):
    service, user = runtime(request), actor(request)
    service.store.rate("change_password", source(request), user["id"], limit=5)
    encoded = hash_password(body.new_password.get_secret_value(), service.settings)
    with service.store.connect() as db:
        current = proof(service, request, body, db)
        db.execute(
            ("UPDATE public.auth_users SET password_hash=%s,generation=generation+1 WHERE id=%s"),
            (encoded, user["id"]),
        )
        service.store.revoke(db, user["id"])
        service.store.security_mail(db, current, "密码已修改；所有会话已退出。")
        service.store.audit(db, user["id"], "password_changed", "ok")
    response.delete_cookie(
        COOKIE, secure=service.settings.secure, httponly=True, samesite="lax", path="/"
    )
    return {"message": "密码已修改，请重新登录。"}


@router.post("/delete-account")
def delete_account(body: DeleteAccountInput, request: Request, response: Response):
    service, user = runtime(request), actor(request)
    service.store.rate("delete_account", source(request), user["id"], limit=5)
    try:
        confirm_key, _ = email_address(body.confirm_email)
    except ServiceError as exc:
        raise ServiceError(
            400, "confirm_email_mismatch", "输入的确认邮箱与当前账号邮箱不一致。"
        ) from exc
    with service.store.connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (AUTH_LOCK,))
        current = authenticated_user(request, db)
        if confirm_key != current["email_key"]:
            raise ServiceError(
                400, "confirm_email_mismatch", "输入的确认邮箱与当前账号邮箱不一致。"
            )
        purged_id = purge_user_account(
            service,
            db,
            current,
            actor_id=current["id"],
            event="account_self_deleted",
            reason="user_self_delete",
            source_hash=service.source_hash(source(request)),
        )
    service.finish_account_purge(purged_id)
    response.delete_cookie(
        COOKIE, secure=service.settings.secure, httponly=True, samesite="lax", path="/"
    )
    response.delete_cookie(
        PREAUTH, secure=service.settings.secure, httponly=True, samesite="lax", path="/"
    )
    return {"message": "账号及全部关联数据已永久注销。"}


@router.get("/sessions", response_model=list[SessionInfo])
def sessions(request: Request):
    service, user = runtime(request), actor(request)
    service.store.refresh_session_client(
        user["session_hash"],
        extract_client_context(request, source(request)),
        current_device_name=user.get("session_device_name", ""),
        current_last_ip=user.get("session_last_ip", ""),
        current_last_location=user.get("session_last_location", ""),
    )
    with service.store.connect() as db:
        rows = db.execute(
            (
                "SELECT hash,created_at,last_seen,expires_at,mfa_at,"
                "device_type,device_name,os,browser,user_agent,"
                "login_ip,last_ip,login_location,last_location,country_code,anomaly_reason "
                "FROM public.auth_sessions WHERE "
                "user_id=%s AND NOT revoked AND expires_at>now() "
                "AND last_seen>now()-(%s*interval '1 second') "
                "ORDER BY last_seen DESC, created_at DESC LIMIT 100"
            ),
            (user["id"], service.settings.idle_seconds),
        ).fetchall()
    result = []
    for row in rows:
        session_hash = row.pop("hash")
        mfa_at = row.pop("mfa_at", None)
        reasons = parse_anomaly_reasons(row.pop("anomaly_reason", ""))
        raw_device_type = row.get("device_type") or "unknown"
        if raw_device_type not in {"desktop", "mobile", "tablet", "unknown"}:
            raw_device_type = "unknown"
        result.append(
            SessionInfo(
                id=keyed(service.settings, "session-management", f"{user['id']}:{session_hash}"),
                current=hmac.compare_digest(session_hash, user["session_hash"]),
                created_at=row["created_at"],
                last_seen=row["last_seen"],
                expires_at=row["expires_at"],
                mfa_verified=bool(mfa_at),
                device_type=raw_device_type,
                device_name=row.get("device_name") or "",
                os=row.get("os") or "",
                browser=row.get("browser") or "",
                user_agent=row.get("user_agent") or "",
                login_ip=row.get("login_ip") or "",
                last_ip=row.get("last_ip") or "",
                login_location=row.get("login_location") or "",
                last_location=row.get("last_location") or "",
                country_code=row.get("country_code") or "",
                anomaly_reasons=reasons,
                is_anomalous=bool(reasons),
            )
        )
    result.sort(key=lambda item: (not item.current,))
    return result


@router.post("/sessions/revoke")
def revoke_session(body: SessionRevokeInput, request: Request):
    service, user = runtime(request), actor(request)
    service.store.rate("revoke_session", source(request), user["id"], limit=8)
    with service.store.connect() as db:
        authenticated_user(request, db)
        rows = db.execute(
            (
                "SELECT hash FROM public.auth_sessions WHERE user_id=%s AND NOT revoked "
                "AND expires_at>now() AND last_seen>now()-(%s*interval '1 second') "
                "ORDER BY created_at DESC LIMIT 100 FOR UPDATE"
            ),
            (user["id"], service.settings.idle_seconds),
        ).fetchall()
        target = next(
            (
                row["hash"]
                for row in rows
                if hmac.compare_digest(
                    keyed(service.settings, "session-management", f"{user['id']}:{row['hash']}"),
                    body.session_id,
                )
            ),
            None,
        )
        if target is None:
            raise ServiceError(404, "session_not_found", "该登录设备已退出或失效，请刷新列表。")
        if hmac.compare_digest(target, user["session_hash"]):
            raise ServiceError(
                409, "current_session_protected", "不能在登录设备列表中强制退出当前设备。"
            )
        db.execute(
            "UPDATE public.auth_sessions SET revoked=true WHERE user_id=%s AND hash=%s",
            (user["id"], target),
        )
        service.store.audit(db, user["id"], "session_revoked", "ok", target=user["id"])
    return {"message": "已强制退出所选登录设备。"}


@router.post("/sessions/revoke-others", response_model=RevokeOthersResponse)
def revoke_other_sessions(request: Request):
    service, user = runtime(request), actor(request)
    service.store.rate("revoke_other_sessions", source(request), user["id"], limit=8)
    with service.store.connect() as db:
        authenticated_user(request, db)
        revoked_count = service.store.revoke_others(db, user["id"], user["session_hash"])
        service.store.audit(
            db,
            user["id"],
            "other_sessions_revoked",
            "ok",
            reason=f"count={revoked_count}",
        )
    message = (
        f"已强制退出其他 {revoked_count} 台登录设备，当前设备保持登录。"
        if revoked_count > 0
        else "当前没有其他已登录设备。"
    )
    return RevokeOthersResponse(message=message, revoked_count=revoked_count)


@router.post("/sessions/revoke-all")
def revoke_all(request: Request, response: Response):
    service, user = runtime(request), actor(request)
    service.store.rate("revoke_sessions", source(request), user["id"], limit=5)
    with service.store.connect() as db:
        authenticated_user(request, db)
        service.store.revoke(db, user["id"])
        service.store.audit(db, user["id"], "sessions_revoked", "ok")
    response.delete_cookie(
        COOKIE, secure=service.settings.secure, httponly=True, samesite="lax", path="/"
    )
    return {"message": "所有会话已退出。"}


@router.post("/totp/enroll")
def enroll(request: Request):
    service, user = runtime(request), actor(request)
    service.store.rate("totp_enroll", source(request), user["id"], limit=5)
    with service.store.connect() as db:
        authenticated_user(request, db)
        secret = base64.b32encode(secrets.token_bytes(20)).decode()
        db.execute(
            (
                "UPDATE public.auth_users SET "
                "totp_pending=%s,totp_pending_until=now()+interval '10 minutes' WHERE id=%s"
            ),
            (service.store.crypto.encrypt(secret.encode()).decode(), user["id"]),
        )
    account_label = quote(user.get("email_display") or user.get("email_key") or "user", safe="@.")
    icon_url = f"{service.settings.origin}/siderfolio-logo.png"
    otpauth_uri = (
        f"otpauth://totp/Siderfolio:{account_label}"
        f"?secret={secret}&issuer=Siderfolio&algorithm=SHA1&digits=6&period=30"
        f"&image={quote(icon_url, safe='')}"
    )
    return {
        "secret": secret,
        "otpauth_uri": otpauth_uri,
        "image_url": icon_url,
        "issuer": "Siderfolio",
        "period": 30,
        "digits": 6,
        "message": "请使用身份验证器扫描二维码，并输入 6 位动态验证码完成绑定。",
    }


@router.post("/totp/disable")
def disable_totp(request: Request, response: Response):
    service, user = runtime(request), actor(request)
    service.store.rate("totp_disable", source(request), user["id"], limit=5)
    with service.store.connect() as db:
        current = authenticated_user(request, db)
        if not current["totp_secret"]:
            raise ServiceError(409, "totp_not_enabled", "身份验证器尚未启用，请刷新账号状态。")
        db.execute(
            (
                "UPDATE public.auth_users SET totp_secret=NULL,totp_pending=NULL,"
                "totp_pending_until=NULL,totp_step=-1,generation=generation+1 WHERE id=%s"
            ),
            (user["id"],),
        )
        db.execute("DELETE FROM public.auth_recovery WHERE user_id=%s", (user["id"],))
        service.store.revoke(db, user["id"])
        service.store.security_mail(db, current, "多因素身份验证已关闭；所有旧会话已退出。")
        service.store.audit(db, user["id"], "totp_disabled", "ok")
    response.delete_cookie(
        COOKIE, secure=service.settings.secure, httponly=True, samesite="lax", path="/"
    )
    return {"message": "多因素身份验证已关闭，请重新登录。"}


@router.post("/totp/confirm")
def confirm_totp(body: CodeInput, request: Request, response: Response):
    service, user = runtime(request), actor(request)
    service.store.rate("totp_confirm", source(request), user["id"], limit=10)
    with service.store.connect() as db:
        current = db.execute(
            "SELECT * FROM public.auth_users WHERE id=%s FOR UPDATE", (user["id"],)
        ).fetchone()
        if not current["totp_pending"] or current["totp_pending_until"] < datetime.now(UTC):
            raise ServiceError(422, "totp_expired", "绑定已过期，请重新开始。")
        secret = service.store.crypto.decrypt(current["totp_pending"].encode()).decode()
        step = totp_step(secret, body.code)
        if step is None:
            raise ServiceError(422, "totp_invalid", "验证码不正确，请核对验证器时间。")
        db.execute(
            (
                "UPDATE public.auth_users SET totp_secret=totp_pending,totp_pending=NULL,totp"
                "_pending_until=NULL,totp_step=%s,generation=generation+1 WHERE id=%s"
            ),
            (step, user["id"]),
        )
        db.execute("DELETE FROM public.auth_recovery WHERE user_id=%s", (user["id"],))
        codes = [secrets.token_hex(10) for _ in range(10)]
        for code in codes:
            db.execute(
                "INSERT INTO public.auth_recovery VALUES (%s,%s,NULL)", (digest(code), user["id"])
            )
        service.store.revoke(db, user["id"])
        current_ip = source(request)
        token = service.store.session(
            db,
            user["id"],
            True,
            source_hash=service.source_hash(current_ip),
            client=extract_client_context(request, current_ip),
        )
        service.store.audit(db, user["id"], "totp_bound", "ok")
    set_session(response, service.settings, token)
    return {"recovery_codes": codes, "message": "恢复码仅显示一次，请离线保存。"}
