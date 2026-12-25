"""Lightweight in-process scheduled digest worker using PostgreSQL lease locks."""

from __future__ import annotations

import logging
import os
import threading
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from astroagent.ads import AdsService
from astroagent.config import LocalSettings, Settings
from astroagent.deployment_gate import guarded_tick
from astroagent.digest_schedule_store import (
    claim_due_subscriptions,
    compute_next_run_at,
    finish_schedule_failure,
    finish_schedule_success,
)
from astroagent.digest_service import DigestService, deliver_digest_email_if_allowed
from astroagent.mcp_client import (
    McpAdsAdapter,
    effective_astronomy_transport,
    get_mcp_pool,
)
from astroagent.usage import account_usage

LOGGER = logging.getLogger(__name__)
DEFAULT_POLL_INTERVAL_SECONDS = 60.0


def digest_scheduler_enabled() -> bool:
    return os.getenv("ASTROAGENT_DIGEST_SCHEDULER_ENABLED", "1").strip() != "0"


def _build_ads_service():
    try:
        local = LocalSettings()
        settings = Settings()
        if effective_astronomy_transport(local) == "mcp":
            return McpAdsAdapter(get_mcp_pool(local), settings)
        return AdsService(settings.ads_api_token, settings.ads_timeout_seconds)
    except Exception:
        return None


class DigestScheduler:
    """Polls public.digest_schedule_index every 60s and runs due subscriptions per user."""

    def __init__(self, identity_runtime, *, poll_interval: float = DEFAULT_POLL_INTERVAL_SECONDS):
        self.identity = identity_runtime
        self.poll_interval = max(5.0, float(poll_interval))
        self.stop = threading.Event()
        self.thread = threading.Thread(
            target=self._run_loop, name="literature-digest-scheduler", daemon=True
        )
        self.last_tick_at: str | None = None
        self.last_processed_count: int = 0
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        if self._started:
            self.thread.join(timeout=15)

    def status(self) -> dict[str, Any]:
        return {
            "enabled": digest_scheduler_enabled(),
            "running": self._started and self.thread.is_alive(),
            "poll_interval_seconds": self.poll_interval,
            "last_tick_at": self.last_tick_at,
            "last_processed_count": self.last_processed_count,
        }

    @guarded_tick
    def run_once(self) -> int:
        """Execute one scheduled polling cycle; returns number of leased subscriptions handled."""
        self.last_tick_at = datetime.now(UTC).isoformat()
        self.identity.ensure_control_lock()
        claimed = claim_due_subscriptions(self.identity.store, limit=10, lease_minutes=10)
        if not claimed:
            self.last_processed_count = 0
            return 0

        by_user: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in claimed:
            by_user[str(row["user_id"])].append(row)

        ads_service = _build_ads_service()
        processed = 0

        for user_id, entries in by_user.items():
            try:
                user = self._load_active_user(user_id)
                if user is None:
                    for item in entries:
                        finish_schedule_failure(
                            self.identity.store, subscription_id=item["subscription_id"]
                        )
                    continue
                tenant = self.identity.tenants.for_user(user)
                digest_svc = DigestService(tenant.literature)
                email_pending_runs = []

                with account_usage(self.identity.store, user):
                    for item in entries:
                        sub_id = str(item["subscription_id"])
                        processed += 1
                        try:
                            sub = tenant.literature.store.get_subscription(sub_id)
                        except Exception:
                            # Subscription removed from tenant schema; drop pointer
                            from astroagent.digest_schedule_store import (
                                delete_schedule_pointer,
                            )

                            delete_schedule_pointer(self.identity.store, sub_id)
                            continue
                        try:
                            detail = digest_svc.run_subscription(
                                sub_id,
                                trigger_mode="scheduled",
                                ads_service=ads_service,
                                user=user,
                                auth_store=self.identity.store,
                                send_email_now=False,
                            )
                            next_dt = compute_next_run_at(
                                sub.cadence,
                                sub.schedule_hour_utc,
                                sub.schedule_weekday_utc,
                            )
                            finish_schedule_success(
                                self.identity.store,
                                subscription_id=sub_id,
                                next_run_at=next_dt,
                            )
                            if sub.email_enabled and detail.entries:
                                email_pending_runs.append(detail)
                        except Exception as exc:
                            failures, auto_paused, next_retry = finish_schedule_failure(
                                self.identity.store, subscription_id=sub_id, max_failures=5
                            )
                            try:
                                err_msg = (
                                    exc.error.message
                                    if hasattr(exc, "error")
                                    else "定时抓取失败，已按退避策略延后重试。"
                                )
                                if auto_paused:
                                    err_msg = (
                                        f"连续失败 {failures} 次，系统已自动暂停该订阅：{err_msg}"
                                    )
                                tenant.literature.store.update_subscription(
                                    sub_id,
                                    enabled=False if auto_paused else None,
                                    next_run_at=next_retry.isoformat(),
                                    consecutive_failures=failures,
                                    last_error=err_msg,
                                )
                            except Exception:
                                LOGGER.debug("Failed to sync tenant failure state", exc_info=True)

                    # Merge all email-enabled runs with new entries in this window into ONE email
                    if email_pending_runs:
                        email_status = deliver_digest_email_if_allowed(
                            self.identity.store, user, email_pending_runs
                        )
                        for detail in email_pending_runs:
                            tenant.literature.store.update_digest_run_email_status(
                                detail.run.id, email_status
                            )
            except Exception:
                LOGGER.warning("Digest scheduler batch failed for user %s", user_id, exc_info=True)
                for item in entries:
                    try:
                        finish_schedule_failure(
                            self.identity.store, subscription_id=item["subscription_id"]
                        )
                    except Exception:
                        pass

        self.last_processed_count = processed
        return processed

    def _load_active_user(self, user_id: str) -> dict[str, Any] | None:
        with self.identity.store.connect() as db:
            row = db.execute(
                "SELECT * FROM public.auth_users WHERE id=%s AND active "
                "AND NOT disabled AND approval_status='approved'",
                (user_id,),
            ).fetchone()
            return dict(row) if row else None

    def _run_loop(self) -> None:
        # Brief initial delay so startup completes cleanly before first poll
        if self.stop.wait(10.0):
            return
        while not self.stop.is_set():
            try:
                self.run_once()
            except Exception:
                LOGGER.debug("Digest scheduler tick failed", exc_info=True)
            if self.stop.wait(self.poll_interval):
                break
