"""Identity runtime and per-account service graphs, including background workers."""

import re
import shutil
import threading
from uuid import UUID

from psycopg import sql
from psycopg.errors import UndefinedTable

from astroagent import compute_tasks
from astroagent.auth_config import AuthSettings
from astroagent.auth_mail import MailWorker
from astroagent.auth_security import PASSWORDS, blocklist, keyed, normalize_client_source, opaque
from astroagent.auth_store import AUTH_LOCK, AuthStore
from astroagent.catalog_agent import CatalogAgent
from astroagent.catalog_store import CatalogStore
from astroagent.catalog_tasks import CatalogTasks
from astroagent.compute_schemas import ComputeConfirm, ComputeDraft, SimulationParameters
from astroagent.errors import ServiceError
from astroagent.mcp_registry_store import ExternalMcpRegistryService
from astroagent.paper_agent import PaperAgent
from astroagent.paper_collab_hub import PaperCollabHub
from astroagent.paper_compiler import PaperCompileDispatcher
from astroagent.paper_store import PaperStore
from astroagent.postgres import PostgresRepository
from astroagent.usage import limits_key, translation_usage_key


class TenantServices:
    def __init__(
        self,
        store,
        local,
        control_guard,
        external_mcp=None,
        catalogs=None,
        papers=None,
        *,
        catalog_tasks=None,
    ):
        self.store, self.local = store, local
        self.control_guard = control_guard
        self.external_mcp = external_mcp
        self.catalogs = catalogs
        self.catalog_tasks = catalog_tasks
        self.papers = papers
        self.services = {}
        self.lock = threading.RLock()

    def for_user(self, user):
        self.control_guard()
        identifier = str(UUID(user["id"]))
        with self.lock:
            existing = self.services.get(identifier)
            if existing and existing.identity_generation != user["generation"]:
                self._close(identifier)
                existing = None
            if existing:
                if existing.repository.namespace != user["namespace"]:
                    raise ServiceError(503, "ownership_changed", "数据归属已改变，请重启服务。")
                return existing
            if len(self.services) >= self.store.settings.tenant_limit:
                raise ServiceError(503, "tenant_capacity", "本机活动用户容量已满，请联系管理员。")
            namespace = user["namespace"]
            if not re.fullmatch(r"aa_[0-9a-f]{32}", namespace):
                raise ServiceError(503, "ownership_invalid", "数据归属配置无效，业务访问已关闭。")
            settings = self.local.model_copy(
                update={"data_dir": self.local.data_dir / "accounts" / identifier}
            )
            with self.store.connect() as db:
                db.execute("SELECT pg_advisory_xact_lock(%s)", (AUTH_LOCK,))
                if not db.execute(
                    (
                        "SELECT 1 FROM public.auth_users WHERE id=%s AND active "
                        "AND NOT disabled AND approval_status='approved' AND namespace=%s"
                    ),
                    (identifier, namespace),
                ).fetchone():
                    raise ServiceError(403, "account_unavailable", "账号暂不可用。")
                db.execute(
                    sql.SQL("CREATE SCHEMA IF NOT EXISTS {} AUTHORIZATION CURRENT_USER").format(
                        sql.Identifier(namespace)
                    )
                )
                db.execute(
                    sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(sql.Identifier(namespace))
                )

            def authorized():
                self.control_guard()
                return self.store.active(identifier, user["generation"])

            repository = PostgresRepository(
                settings,
                namespace=namespace,
                identity_guard=authorized,
                identity=(identifier, user["generation"]),
            )
            try:
                repository.initialize(create=True)
                from astroagent.services import compose

                service = compose(repository, settings)
                service.identity_generation = user["generation"]
                # These are private tenant tables, not global operational settings.
                service.plotting.store.initialize()
                service.local_titles.store.initialize()
                service.literature.store.initialize()
                service.traces.initialize()
                service.skills.initialize()
                service.memory.initialize()
                service.runs.initialize()
                from astroagent.usage_ledger import initialize as initialize_usage_ledger

                initialize_usage_ledger(repository)
                service.external_mcp = self.external_mcp

                def submit_simulation(project_id, turn_id, proposal):
                    compute_tasks.availability()
                    if not authorized():
                        raise ServiceError(
                            403, "compute_identity_inactive", "当前账户无法提交计算。"
                        )
                    draft = ComputeDraft(
                        name=proposal.name,
                        source="conversation",
                        parameters=SimulationParameters.model_validate(
                            proposal.model_dump(
                                mode="json", include={"engine", "duration", "samples", "particles"}
                            )
                        ),
                    )
                    try:
                        with self.store.connect() as db:
                            compute_tasks.lock(db)
                            owner = (
                                identifier,
                                UUID(project_id) if project_id else None,
                                namespace,
                            )
                            current_account = db.execute(
                                "SELECT 1 FROM public.auth_users WHERE id=%s AND generation=%s "
                                "AND active AND NOT disabled AND approval_status='approved' FOR SHARE",  # noqa: E501
                                (identifier, user["generation"]),
                            ).fetchone()
                            if not current_account or not compute_tasks.available_project(
                                db, identifier, namespace, owner[1]
                            ):
                                raise ServiceError(404, "project_not_found", "找不到该项目。")
                            prior = db.execute(
                                "SELECT id FROM public.compute_tasks WHERE request_id=%s "
                                "AND account_id=%s "
                                "AND namespace=%s AND project_id IS NOT DISTINCT FROM %s",
                                (UUID(turn_id), identifier, namespace, owner[1]),
                            ).fetchone()
                            if prior:
                                return compute_tasks.task(db, owner, prior["id"])
                            row = compute_tasks.create(db, owner, draft)
                            return compute_tasks.confirm(
                                db,
                                row,
                                ComputeConfirm(
                                    request_id=UUID(turn_id),
                                    expected_revision=row["revision"],
                                    parameter_sha256=row["parameter_sha256"],
                                    confirmed=True,
                                ),
                            )
                    except UndefinedTable as exc:
                        raise ServiceError(
                            503, "compute_schema_missing", "计算任务数据表等待初始化。"
                        ) from exc

                service.submit_simulation = submit_simulation
                if self.catalogs is not None:
                    service.catalog_agent = CatalogAgent(
                        self.catalogs, user, tasks=self.catalog_tasks
                    )
                if self.papers is not None:
                    service.paper_agent = PaperAgent(self.papers, user)
            except BaseException:
                repository.close()
                raise
            self.services[identifier] = service
            return service

    def _close(self, identifier):
        service = self.services.pop(identifier, None)
        if service:
            service.local_titles.close()
            service.repository.close()

    def invalidate(self, identifier, generation):
        with self.lock:
            service = self.services.get(identifier)
            if service and service.identity_generation != generation:
                self._close(identifier)

    def evict(self, identifier: str) -> None:
        with self.lock:
            self._close(identifier)

    def close(self):
        with self.lock:
            for identifier in list(self.services):
                self._close(identifier)


class IdentityRuntime:
    def __init__(self, local):
        self.settings = AuthSettings()
        self.store = AuthStore(local, self.settings)
        self.catalogs = CatalogStore(self.store, local.data_dir)
        self.papers = PaperStore(self.store, local.data_dir)
        self.paper_hub = PaperCollabHub(self.papers)
        self.paper_compiler = PaperCompileDispatcher(self.papers, hub=self.paper_hub)
        self.store.check()
        # This lifetime lock makes the offline ownership command refuse live migration.
        self.lock_connection = self.store.connect()
        self.guard = self.lock_connection.__enter__()
        if not self.guard.execute(
            "SELECT pg_try_advisory_lock(%s) AS ok", (AUTH_LOCK + 1,)
        ).fetchone()["ok"]:
            self.lock_connection.__exit__(None, None, None)
            raise ServiceError(503, "identity_in_use", "只允许一个身份服务进程。")
        self.guard.commit()
        self.control_mutex = threading.Lock()
        try:
            self.dummy_hash = PASSWORDS.hash(opaque())
            self.external_mcp = ExternalMcpRegistryService(self.store, local)
            self.catalog_tasks = CatalogTasks(self.catalogs)
            self.tenants = TenantServices(
                self.store,
                local,
                self.ensure_control_lock,
                external_mcp=self.external_mcp,
                catalogs=self.catalogs,
                papers=self.papers,
                catalog_tasks=self.catalog_tasks,
            )
            self.mail = MailWorker(self.store, self.ensure_control_lock)
            self.mail.start()
            self.catalog_tasks.start()
        except BaseException as exc:
            self.lock_connection.__exit__(type(exc), exc, exc.__traceback__)
            raise

    @property
    def registration_ready(self):
        return self.settings.registration_enabled and (self.email_ready or self.invite_only_ready)

    @property
    def invite_only_ready(self):
        # Absence of configuration, not an SMTP failure or partial configuration.
        settings = self.settings
        return (
            not any(
                (
                    settings.smtp_host,
                    settings.smtp_user,
                    settings.smtp_password.get_secret_value(),
                    settings.smtp_from,
                )
            )
            and self.password_ready
        )

    @property
    def email_ready(self):
        return self.settings.mail_ready and self.password_ready

    @property
    def password_ready(self):
        if not self.settings.password_blocklist or not self.settings.password_blocklist_sha256:
            return False
        try:
            return bool(
                blocklist(self.settings.password_blocklist, self.settings.password_blocklist_sha256)
            )
        except ServiceError:
            return False

    def csrf(self, value):
        return keyed(self.settings, "csrf", value)

    def ensure_control_lock(self):
        with self.control_mutex:
            try:
                if self.guard.closed:
                    raise RuntimeError("Identity lock connection was lost")
                self.guard.execute("SELECT 1")
                self.guard.commit()
            except Exception as exc:
                raise ServiceError(
                    503, "identity_lock_lost", "身份服务锁已失效，请重启服务；业务访问已关闭。"
                ) from exc

    def source_hash(self, value):
        return keyed(self.settings, "source", normalize_client_source(value))[:24]

    def finish_account_purge(self, user_id: str) -> None:
        """Close cached tenant services and remove per-account files after DB commit."""
        identifier = str(UUID(user_id))
        self.tenants.evict(identifier)
        accounts_root = (self.tenants.local.data_dir / "accounts").resolve()
        target_dir = (accounts_root / identifier).resolve()
        if target_dir.parent == accounts_root and target_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)

    def close(self):
        self.paper_compiler.close()
        self.catalog_tasks.close()
        self.mail.close()
        self.tenants.close()
        self.store.close()
        self.lock_connection.__exit__(None, None, None)


def _table_exists(db, relation: str) -> bool:
    row = db.execute("SELECT to_regclass(%s) AS relation", (relation,)).fetchone()
    return bool(row and row["relation"])


def purge_user_account(
    service: IdentityRuntime,
    db,
    target: dict,
    *,
    actor_id: str,
    event: str,
    reason: str | None = None,
    source_hash: str | None = None,
) -> str:
    """Atomically purge an account and all of its database data inside an open transaction.

    Caller must hold AUTH_LOCK and have locked the target auth_users row FOR UPDATE.
    Caller must invoke ``service.finish_account_purge(user_id)`` after the transaction commits.
    """
    from astroagent import compute_tasks

    user_id = str(UUID(target["id"]))
    namespace = str(target["namespace"])
    if not re.fullmatch(r"aa_[0-9a-f]{32}", namespace):
        raise ServiceError(503, "ownership_invalid", "数据归属配置无效，无法执行删除。")

    if target["admin"] and target["active"] and not target["disabled"]:
        count = db.execute(
            "SELECT count(*) AS n FROM public.auth_users WHERE admin AND active AND NOT disabled"
        ).fetchone()["n"]
        if count <= 1:
            raise ServiceError(
                409,
                "last_administrator",
                "不能删除或注销最后一位有效管理员，请先授予其他账号管理员权限。",
            )

    # Allow enough time to cascade-drop large tenant schemas with vector indexes.
    db.execute("SET LOCAL statement_timeout = '60000'")
    db.execute("SET LOCAL lock_timeout = '10000'")

    # Close any live tenant connection pool so DROP SCHEMA does not contend with idle sockets.
    service.tenants.evict(user_id)

    if _table_exists(db, "public.compute_tasks"):
        compute_tasks.lock(db)
        db.execute(
            "DELETE FROM public.compute_tasks WHERE account_id=%s OR namespace=%s",
            (user_id, namespace),
        )
    if _table_exists(db, "public.agent_run_queue"):
        db.execute(
            "DELETE FROM public.agent_run_queue WHERE user_id=%s OR user_namespace=%s",
            (user_id, namespace),
        )
    if _table_exists(db, "public.agent_schedule_index"):
        db.execute(
            "DELETE FROM public.agent_schedule_index WHERE user_id=%s OR user_namespace=%s",
            (user_id, namespace),
        )

    if _table_exists(db, "research_library.submissions"):
        # Private submissions must not become publishable orphan files after account deletion.
        db.execute(
            "DELETE FROM research_library.events WHERE target IN "
            "(SELECT id FROM research_library.submissions WHERE owner_id=%s "
            "AND status IN ('pending','withdrawn','returned'))",
            (user_id,),
        )
        db.execute(
            "DELETE FROM research_library.files WHERE id IN "
            "(SELECT id FROM research_library.submissions WHERE owner_id=%s "
            "AND status IN ('pending','withdrawn','returned'))",
            (user_id,),
        )
        db.execute(
            "DELETE FROM research_library.submissions WHERE owner_id=%s "
            "AND status IN ('pending','withdrawn','returned')",
            (user_id,),
        )

    db.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(namespace)))

    # Clean up control-plane and cross-module references before deleting auth_users.
    db.execute("DELETE FROM public.auth_tokens WHERE user_id=%s", (user_id,))
    db.execute("DELETE FROM public.auth_sessions WHERE user_id=%s", (user_id,))
    db.execute("DELETE FROM public.auth_outbox WHERE user_id=%s", (user_id,))
    db.execute("DELETE FROM public.auth_avatars WHERE user_id=%s", (user_id,))

    if _table_exists(db, "public.auth_feedback_replies"):
        db.execute("DELETE FROM public.auth_feedback_replies WHERE admin_id=%s", (user_id,))
    if _table_exists(db, "public.auth_feedback"):
        db.execute("DELETE FROM public.auth_feedback WHERE user_id=%s", (user_id,))
    if _table_exists(db, "astronomy_catalog.members"):
        db.execute("DELETE FROM astronomy_catalog.members WHERE user_id=%s", (user_id,))
    if _table_exists(db, "astronomy_catalog.tasks"):
        db.execute("DELETE FROM astronomy_catalog.tasks WHERE owner=%s", (user_id,))
    from astroagent.domains import all_domains

    for domain in all_domains():
        if domain.db_schema != "astronomy_catalog" and _table_exists(
            db, f"{domain.db_schema}.members"
        ):
            db.execute(
                sql.SQL("DELETE FROM {}.members WHERE user_id=%s").format(
                    sql.Identifier(domain.db_schema)
                ),
                (user_id,),
            )
    if _table_exists(db, "public.mcp_external_servers"):
        db.execute(
            "UPDATE public.mcp_external_servers SET updated_by=NULL WHERE updated_by=%s", (user_id,)
        )
    if _table_exists(db, "public.mcp_external_tool_approvals"):
        db.execute(
            "UPDATE public.mcp_external_tool_approvals SET approved_by=NULL WHERE approved_by=%s",
            (user_id,),
        )
        db.execute(
            "UPDATE public.mcp_external_tool_approvals SET revoked_by=NULL WHERE revoked_by=%s",
            (user_id,),
        )

    from astroagent.model_providers import user_providers_key

    db.execute(
        "DELETE FROM public.auth_meta WHERE key IN (%s, %s, %s)",
        (limits_key(user_id), user_providers_key(user_id), translation_usage_key(user_id)),
    )
    db.execute(
        "DELETE FROM public.auth_rates WHERE key IN (%s, %s, %s)",
        (
            keyed(service.settings, "usage-v2:model_requests", user_id),
            keyed(service.settings, "usage-v2:translation_requests", user_id),
            keyed(service.settings, "usage-v2:astronomy_queries", user_id),
        ),
    )
    email_key = target.get("email_key")
    if email_key:
        db.execute(
            "DELETE FROM public.auth_attempts WHERE key=%s",
            (keyed(service.settings, "login-backoff", "account:" + email_key),),
        )

    db.execute("DELETE FROM public.auth_users WHERE id=%s", (user_id,))
    service.store.audit(
        db,
        actor_id,
        event,
        "ok",
        target=user_id,
        source=source_hash,
        reason=reason,
    )
    return user_id
