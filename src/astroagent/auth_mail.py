"""Durable encrypted outbox; SMTP submission is not proof of inbox delivery."""

import html
import json
import logging
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from astroagent.auth_mail_quota import MailQuotaReached, digest_mail_allowed, reserve_mail_slot
from astroagent.auth_security import digest

LOGO_PATH = Path(__file__).parent / "auth_data" / "siderfolio-logo.png"
LOGO_CID = "siderfolio-logo@siderfolio"

NOTICE_SUBJECTS = {
    "workspace_summary": "苍穹数智系统 · 科研动态汇总",
    "security": "Firmament 安全通知",
    "feedback_received": "Firmament 收到新反馈",
    "feedback_reply": "Firmament 反馈已回复",
    "registration_submitted": "Firmament 注册申请已提交",
    "registration_approved": "Firmament 注册申请已通过",
    "registration_rejected": "Firmament 注册申请未通过",
    "literature_digest": "Firmament 前沿科研简报",
}


@lru_cache(maxsize=1)
def _load_brand_logo() -> bytes | None:
    try:
        return LOGO_PATH.read_bytes()
    except OSError:
        return None


def _format_sender(raw_from: str) -> str:
    _, addr = parseaddr(raw_from)
    if addr:
        return formataddr(("Firmament", addr))
    return raw_from


def _safe_digest_link(url: str, origin: str = "") -> str | None:
    cleaned = (url or "").strip()
    if not cleaned:
        return None
    if cleaned.startswith(("https://ui.adsabs.harvard.edu/", "https://arxiv.org/")):
        return cleaned
    if origin and cleaned.startswith(origin.rstrip("/") + "/"):
        return cleaned
    return None


def _render_digest_html(payload: dict, origin: str = "") -> str:
    sections = payload.get("digest_sections")
    if not isinstance(sections, list) or not sections:
        return ""
    blocks: list[str] = []
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        sec_title = html.escape(str(sec.get("title") or "前沿追踪"))
        sec_meta = html.escape(str(sec.get("meta") or ""))
        blocks.append(
            f'<div style="margin:0 0 18px;padding:14px 16px;border:1px solid #dfe7e5;'
            f'border-radius:12px;background:#f8fafc;">'
            f'<div style="font-size:15px;font-weight:600;color:#10201c;">{sec_title}</div>'
            + (
                f'<div style="margin-top:4px;font-size:12px;color:#526560;">{sec_meta}</div>'
                if sec_meta
                else ""
            )
        )
        ai_summary = str(sec.get("summary_markdown") or "").strip()
        ai_model = str(sec.get("summary_model_label") or "").strip()
        if ai_summary:
            label = html.escape(
                f"模型导读（非原文摘要 · {ai_model}）" if ai_model else "模型导读（非原文摘要）"
            )
            esc_sum = html.escape(ai_summary).replace("\n", "<br />")
            blocks.append(
                f'<div style="margin:10px 0;padding:10px 12px;border-radius:8px;'
                f'background:#e6f2ed;border-left:3px solid #266450;">'
                f'<div style="font-size:11px;font-weight:600;color:#266450;margin-bottom:4px;">'
                f"{label}</div>"
                f'<div style="font-size:13px;line-height:1.65;color:#0f1b18;">{esc_sum}</div>'
                f"</div>"
            )
        items = sec.get("items") if isinstance(sec.get("items"), list) else []
        for item in items[:25]:
            if not isinstance(item, dict):
                continue
            title = html.escape(str(item.get("title") or "Untitled"))
            authors = html.escape(str(item.get("authors_line") or ""))
            meta = html.escape(str(item.get("meta_line") or ""))
            abstract = html.escape(str(item.get("abstract_excerpt") or ""))
            link = _safe_digest_link(str(item.get("url") or ""), origin)
            title_html = (
                f'<a href="{html.escape(link, quote=True)}" target="_blank" '
                f'rel="noopener noreferrer" style="color:#266450;text-decoration:none;'
                f'font-weight:600;">{title}</a>'
                if link
                else f'<span style="font-weight:600;color:#10201c;">{title}</span>'
            )
            blocks.append(
                f'<div style="margin:10px 0 0;padding-top:10px;border-top:1px solid #e5ebe9;">'
                f'<div style="font-size:13.5px;line-height:1.5;">{title_html}</div>'
                + (
                    f'<div style="margin-top:3px;font-size:12px;color:#435550;">{authors}</div>'
                    if authors
                    else ""
                )
                + (
                    f'<div style="margin-top:2px;font-size:11.5px;color:#526560;">{meta}</div>'
                    if meta
                    else ""
                )
                + (
                    f'<div style="margin-top:5px;font-size:12.5px;line-height:1.6;color:#435550;">'
                    f"{abstract}</div>"
                    if abstract
                    else ""
                )
                + "</div>"
            )
        blocks.append("</div>")
    app_link = _safe_digest_link(str(payload.get("app_url") or ""), origin)
    if app_link:
        esc_app = html.escape(app_link, quote=True)
        blocks.append(
            f'<table role="presentation" cellspacing="0" cellpadding="0" style="margin:8px 0 0;">'
            f'<tr><td style="border-radius:10px;background:#10201c;">'
            f'<a href="{esc_app}" target="_blank" rel="noopener noreferrer" '
            f'style="display:inline-block;padding:10px 20px;font-size:13.5px;font-weight:600;'
            f'color:#ffffff;text-decoration:none;border-radius:10px;">'
            "在 Firmament 文献工作台查看与收藏</a>"
            f"</td></tr></table>"
        )
    return "".join(blocks)


def _render_html_body(
    subject: str, purpose: str, payload: dict, *, has_logo: bool, origin: str = ""
) -> str:
    esc_subject = html.escape(subject)
    logo_cell = (
        f'<td style="width:44px;padding-right:12px;vertical-align:middle;">'
        f'<img src="cid:{LOGO_CID}" alt="Firmament" width="40" height="40" '
        f'style="display:block;width:40px;height:40px;border-radius:10px;border:0;" />'
        f"</td>"
        if has_logo
        else ""
    )
    if purpose == "literature_digest" and payload.get("digest_sections"):
        content_html = _render_digest_html(payload, origin=origin)
    elif purpose in NOTICE_SUBJECTS:
        paragraphs = [
            f'<p style="margin:0 0 12px;font-size:14px;line-height:1.7;color:#0f1b18;">'
            f"{html.escape(block).replace(chr(10), '<br />')}</p>"
            for block in str(payload.get("message") or "").split("\n\n")
            if block.strip()
        ]
        content_html = "".join(paragraphs) or (
            '<p style="margin:0;font-size:14px;line-height:1.7;color:#0f1b18;">'
            "您有一条新的 Firmament 通知。</p>"
        )
    else:
        action_label = "确认并激活邮箱" if purpose == "activate" else "前往重置密码"
        esc_url = html.escape(str(payload["url"]), quote=True)
        minutes = html.escape(str(payload["minutes"]))
        content_html = (
            f'<p style="margin:0 0 18px;font-size:14px;line-height:1.7;color:#0f1b18;">'
            f"请点击下方按钮并在页面中主动确认。链接有效期 <strong>{minutes} 分钟</strong>。</p>"
            f'<table role="presentation" cellspacing="0" cellpadding="0" style="margin:0 0 20px;">'
            f'<tr><td style="border-radius:10px;background:#10201c;">'
            f'<a href="{esc_url}" target="_blank" rel="noopener noreferrer" '
            f'style="display:inline-block;padding:11px 22px;font-size:14px;font-weight:600;'
            f'color:#ffffff;text-decoration:none;border-radius:10px;">{action_label}</a>'
            f"</td></tr></table>"
            f'<p style="margin:0 0 8px;font-size:12px;color:#526560;">'
            f"如果按钮无法打开，请复制以下链接到浏览器访问：</p>"
            f'<p style="margin:0 0 16px;padding:10px 12px;border-radius:8px;'
            f"background:#f4f6f9;border:1px solid #dfe7e5;font-size:12px;line-height:1.6;"
            f'color:#266450;word-break:break-all;">'
            f'<a href="{esc_url}" style="color:#266450;text-decoration:none;">{esc_url}</a></p>'
            f'<p style="margin:0;font-size:12px;line-height:1.6;color:#526560;">'
            f"如果不是您发起的操作，请直接忽略本邮件。</p>"
        )
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8" />'
        f"<title>{esc_subject}</title></head>"
        '<body style="margin:0;padding:24px 12px;background:#f6f8fa;'
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'PingFang SC',"
        "'Microsoft YaHei',sans-serif;\">"
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0">'
        '<tr><td align="center">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
        'style="max-width:560px;background:#ffffff;border:1px solid #dfe7e5;'
        'border-radius:16px;overflow:hidden;">'
        # Solid deep-space color remains as the fallback for email clients without gradients.
        '<tr><td style="padding:20px 24px;background-color:#0f171e;'
        "background-image:linear-gradient(110deg,#0f171e,#142d29 68%,#261c33);"
        'border-bottom:2px solid #52c397;">'
        '<table role="presentation" cellspacing="0" cellpadding="0"><tr>'
        f"{logo_cell}"
        '<td style="vertical-align:middle;">'
        '<div style="font-size:17px;font-weight:700;color:#eef5f3;letter-spacing:-0.01em;">'
        "Firmament</div>"
        '<div style="margin-top:2px;font-size:12px;color:#99dfc5;">'
        "天文观测与文献工作台</div>"
        "</td></tr></table></td></tr>"
        '<tr><td style="padding:24px;">'
        f'<h1 style="margin:0 0 14px;font-size:18px;font-weight:600;color:#0f1b18;">'
        f"{esc_subject}</h1>"
        f"{content_html}"
        "</td></tr>"
        '<tr><td style="padding:14px 24px;background:#f8fafc;border-top:1px solid #e5ebe9;'
        'font-size:12px;color:#526560;">'
        "此邮件由 Firmament 系统自动发送，请勿直接回复。"
        "</td></tr></table></td></tr></table></body></html>"
    )


class MailWorker:
    def __init__(self, store, control_guard):
        self.store, self.settings = store, store.settings
        self.control_guard = control_guard
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, name="identity-mail", daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=15)

    def take(self):
        with self.store.connect() as db:
            row = db.execute(
                "SELECT * FROM public.auth_outbox WHERE ((state IN ('pending','failed') AND "
                "available_at<=now()) OR (state='sending' AND lease_until<now())) AND "
                "attempts<5 AND payload<>'' "
                "ORDER BY (purpose NOT IN ('activate','reset','security',"
                "'registration_submitted','registration_approved','registration_rejected')), "
                "created_at FOR UPDATE SKIP LOCKED LIMIT 1"
            ).fetchone()
            if row:
                db.execute(
                    (
                        "UPDATE public.auth_outbox SET "
                        "state='sending',attempts=attempts+1,"
                        "lease_until=now()+interval '2 minutes' "
                        "WHERE id=%s"
                    ),
                    (row["id"],),
                )
            return row

    def deliver(self, row):
        payload = json.loads(self.store.crypto.decrypt(row["payload"].encode()).decode())
        purpose = payload["purpose"]
        with self.store.connect() as db:
            user = db.execute(
                "SELECT active,disabled FROM public.auth_users WHERE id=%s", (row["user_id"],)
            ).fetchone()
            valid = user and not user["disabled"]
            if purpose.startswith("feedback_"):
                valid = valid and user["active"] and self.settings.feedback_mail_ready
            elif purpose in {"literature_digest", "workspace_summary"}:
                valid = valid and user["active"] and self.settings.mail_ready
            elif purpose not in NOTICE_SUBJECTS:
                token = parse_qs(urlsplit(payload["url"]).fragment).get("token", [""])[0]
                valid = (
                    valid
                    and db.execute(
                        (
                            "SELECT 1 FROM public.auth_tokens WHERE hash=%s AND purpose=%s AND "
                            "consumed_at IS NULL AND expires_at>now()"
                        ),
                        (digest(token), purpose),
                    ).fetchone()
                )
            if not valid:
                db.execute(
                    (
                        "UPDATE public.auth_outbox SET "
                        "state='cancelled',payload='',error_class='expired_or_replaced' WHERE id=%s"
                    ),
                    (row["id"],),
                )
                return
        if purpose in {"literature_digest", "workspace_summary"} and not digest_mail_allowed(
            self.store
        ):
            with self.store.connect() as db:
                db.execute(
                    (
                        "UPDATE public.auth_outbox SET "
                        "state='cancelled',payload='',error_class='digest_quota_protected',"
                        "lease_until=NULL WHERE id=%s"
                    ),
                    (row["id"],),
                )
            return
        reserve_mail_slot(self.store)
        message = EmailMessage()
        message["From"], message["To"] = _format_sender(self.settings.smtp_from), payload["email"]
        domain = urlsplit(self.settings.origin).hostname
        message["Message-ID"] = f"<{row['id']}@{domain}>"
        if self.settings.smtp_host.lower() == "smtp.resend.com":
            message["Resend-Idempotency-Key"] = f"siderfolio/{row['id']}"
        subject = (
            payload.get("subject")
            or NOTICE_SUBJECTS.get(purpose)
            or ("Firmament 邮箱验证" if purpose == "activate" else "Firmament 重置密码")
        )
        message["Subject"] = subject
        message.set_content(
            "Firmament\n\n"
            + (
                payload["message"]
                if purpose in NOTICE_SUBJECTS
                else (
                    f"请打开以下链接并主动确认。有效期{payload['minutes']}分钟。\n\n"
                    f"{payload['url']}\n\n如果不是您发起的操作，请忽略。"
                )
            )
        )
        logo_bytes = _load_brand_logo()
        html_body = _render_html_body(
            subject, purpose, payload, has_logo=bool(logo_bytes), origin=self.settings.origin
        )
        message.add_alternative(html_body, subtype="html")
        if logo_bytes:
            html_part = message.get_body(preferencelist=("html",))
            if html_part is not None:
                html_part.add_related(
                    logo_bytes,
                    maintype="image",
                    subtype="png",
                    cid=f"<{LOGO_CID}>",
                    filename="siderfolio-logo.png",
                    disposition="inline",
                )
        context = ssl.create_default_context()
        factory = smtplib.SMTP_SSL if self.settings.smtp_mode == "tls" else smtplib.SMTP
        kwargs = {"context": context} if self.settings.smtp_mode == "tls" else {}
        with factory(
            self.settings.smtp_host, self.settings.smtp_port, timeout=10, **kwargs
        ) as smtp:
            if self.settings.smtp_mode == "starttls":
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            smtp.login(self.settings.smtp_user, self.settings.smtp_password.get_secret_value())
            smtp.send_message(message)
        with self.store.connect() as db:
            db.execute(
                (
                    "UPDATE public.auth_outbox SET state='submitted',submitted_at=now(),payload='"
                    "',lease_until=NULL,error_class=NULL WHERE id=%s"
                ),
                (row["id"],),
            )

    def run(self):
        from astroagent.workspace_alerts import dispatch_summaries

        next_summary = 0.0
        while not self.stop.is_set():
            row = None
            try:
                self.control_guard()
                if self.settings.mail_ready:
                    if time.monotonic() >= next_summary:
                        next_summary = time.monotonic() + 60
                        try:
                            dispatch_summaries(self.store)
                        except Exception:
                            logging.getLogger(__name__).warning("Workspace summary scan failed")
                    row = self.take()
                    if row:
                        self.deliver(row)
                with self.store.connect() as db:
                    db.execute(
                        "DELETE FROM public.auth_tokens WHERE expires_at<now()-interval '1 day'"
                    )
                    db.execute(
                        "DELETE FROM public.auth_sessions WHERE expires_at<now()-interval '1 day' "
                        "OR (revoked AND last_seen<now()-interval '1 day')"
                    )
                    db.execute(
                        "DELETE FROM public.auth_audit "
                        "WHERE created_at<now()-(%s*interval '1 day')",
                        (self.settings.audit_days,),
                    )
                    db.execute(
                        "UPDATE public.auth_outbox SET state='cancelled',payload='',"
                        "error_class='payload_expired',lease_until=NULL "
                        "WHERE payload<>'' AND created_at<now()-interval '1 day'"
                    )
                    db.execute(
                        "UPDATE public.auth_outbox SET "
                        "state='failed',error_class='retry_exhausted',lease_until=NULL WHERE "
                        "state='sending' AND lease_until<now() AND attempts>=5"
                    )
            except Exception as exc:
                # Never log SMTP responses, addresses, payloads, URLs or credentials.
                if row:
                    category = (
                        "smtp_authentication"
                        if isinstance(exc, smtplib.SMTPAuthenticationError)
                        else "smtp_rejected"
                        if isinstance(exc, smtplib.SMTPResponseException)
                        else "temporary_failure"
                    )
                    try:
                        with self.store.connect() as db:
                            if isinstance(exc, MailQuotaReached):
                                db.execute(
                                    "UPDATE public.auth_outbox SET state='pending',"
                                    "error_class='quota_deferred',lease_until=NULL,"
                                    "attempts=attempts-1,available_at=%s WHERE id=%s",
                                    (exc.resets_at, row["id"]),
                                )
                            else:
                                db.execute(
                                    "UPDATE public.auth_outbox SET "
                                    "state='failed',error_class=%s,lease_until=NULL,"
                                    "available_at=now()+interval '5 minutes' WHERE id=%s",
                                    (category, row["id"]),
                                )
                    except Exception:
                        pass
            self.stop.wait(5)
