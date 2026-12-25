"""FastAPI 应用入口。"""

from contextlib import asynccontextmanager, nullcontext

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from astroagent import __version__
from astroagent.api import catalogs as catalog_api
from astroagent.api.account import router as account_router
from astroagent.api.admin import router as admin_router
from astroagent.api.artifacts import router as artifacts_router
from astroagent.api.attachments import router as attachments_router
from astroagent.api.auth import router as auth_router
from astroagent.api.catalogs import admin_router as admin_catalogs_router
from astroagent.api.catalogs import router as catalogs_router
from astroagent.api.chat import router as chat_router
from astroagent.api.compute import router as compute_router
from astroagent.api.compute import status_router as compute_status_router
from astroagent.api.conversations import router as conversations_router
from astroagent.api.domains import router as domains_router
from astroagent.api.exports import ExportBodyLimit
from astroagent.api.exports import router as exports_router
from astroagent.api.external_mcp import router as external_mcp_admin_router
from astroagent.api.feedback import admin_router as admin_feedback_router
from astroagent.api.feedback import router as feedback_router
from astroagent.api.health import router as health_router
from astroagent.api.images import router as images_router
from astroagent.api.knowledge import router as knowledge_router
from astroagent.api.library import router as library_router
from astroagent.api.literature import router as literature_router
from astroagent.api.local_titles import router as local_titles_router
from astroagent.api.memory import router as memory_router
from astroagent.api.model_providers import router as model_providers_router
from astroagent.api.model_providers import user_router as user_model_providers_router
from astroagent.api.models import router as models_router
from astroagent.api.papers import router as papers_router
from astroagent.api.plotting import router as plotting_router
from astroagent.api.profile import router as profile_router
from astroagent.api.projects import router as projects_router
from astroagent.api.runs import router as runs_router
from astroagent.api.sandbox import router as sandbox_router
from astroagent.api.schedules import router as schedules_router
from astroagent.api.setup import router as setup_router
from astroagent.api.skills import router as skills_router
from astroagent.api.tables import router as tables_router
from astroagent.api.workflows import router as workflows_router
from astroagent.api.workspace import router as workspace_router
from astroagent.api.workspace_preferences import router as preferences_router
from astroagent.auth_access import IdentityAccess
from astroagent.catalog_domain import mount_domain
from astroagent.config import LocalSettings, Settings
from astroagent.deployment_gate import DeploymentAdmission, configured_gate
from astroagent.domains import enabled_domains
from astroagent.errors import ServiceError
from astroagent.export_schemas import ExportRequest
from astroagent.knowledge_schemas import DocumentUpload
from astroagent.local_access import LocalAccess
from astroagent.mcp_client import (
    close_mcp_runtime,
    effective_astronomy_transport,
    initialize_mcp_runtime,
    load_persisted_astronomy_transport,
)


@asynccontextmanager
async def lifespan(app):
    import asyncio

    app.state.event_loop = asyncio.get_running_loop()
    app.state.conversation_service = None
    app.state.repository = None
    app.state.identity = None
    app.state.digest_scheduler = None
    app.state.agent_worker = None
    app.state.agent_scheduler = None
    dispatcher = None
    digest_scheduler = None
    agent_worker = None
    agent_scheduler = None
    local = None
    try:
        local = LocalSettings()
        from astroagent.identity import IdentityRuntime

        app.state.identity = IdentityRuntime(local)
    except Exception as exc:
        app.state.storage_code = (
            exc.error.code if isinstance(exc, ServiceError) else "database_configuration_invalid"
        )
    if app.state.identity is not None:
        try:
            load_persisted_astronomy_transport(app.state.identity.store)
        except Exception:
            pass
    if local is not None and effective_astronomy_transport(local) == "mcp":
        try:
            initialize_mcp_runtime(local, Settings())
        except Exception:
            pass
    try:
        from astroagent.agent_scheduler import AgentScheduler, agent_scheduler_enabled
        from astroagent.agent_worker import AgentWorker, agent_worker_enabled
        from astroagent.compute_tasks import Dispatcher, enabled
        from astroagent.digest_scheduler import (
            DigestScheduler,
            digest_scheduler_enabled,
        )

        if app.state.identity is not None and enabled():
            dispatcher = Dispatcher(app.state.identity.store)
            dispatcher.start()
        if app.state.identity is not None and digest_scheduler_enabled():
            digest_scheduler = DigestScheduler(app.state.identity)
            digest_scheduler.start()
            app.state.digest_scheduler = digest_scheduler
        if app.state.identity is not None and agent_worker_enabled():
            agent_worker = AgentWorker(app.state.identity, app=app)
            agent_worker.start()
            app.state.agent_worker = agent_worker
        if app.state.identity is not None and agent_scheduler_enabled():
            agent_scheduler = AgentScheduler(app.state.identity)
            agent_scheduler.start()
            app.state.agent_scheduler = agent_scheduler
        gate = configured_gate()
        with gate.runtime() if gate is not None else nullcontext():
            yield
    finally:
        close_mcp_runtime()
        if agent_scheduler is not None:
            agent_scheduler.close()
        app.state.agent_scheduler = None
        if agent_worker is not None:
            agent_worker.close()
        app.state.agent_worker = None
        if digest_scheduler is not None:
            digest_scheduler.close()
        app.state.digest_scheduler = None
        if dispatcher is not None:
            dispatcher.close()
        identity = app.state.identity
        if identity is not None:
            identity.close()
        app.state.identity = None


app = FastAPI(
    title="Siderfolio", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None
)
app.include_router(health_router)
app.include_router(auth_router)
app.include_router(account_router)
app.include_router(model_providers_router)
app.include_router(user_model_providers_router)
app.include_router(admin_router)
app.include_router(external_mcp_admin_router)
app.include_router(admin_feedback_router)
app.include_router(feedback_router)
app.include_router(chat_router)
app.include_router(attachments_router)
app.include_router(exports_router)
app.include_router(conversations_router)
app.include_router(runs_router)
app.include_router(workspace_router)
app.include_router(sandbox_router)
app.include_router(schedules_router)
app.include_router(artifacts_router)
app.include_router(projects_router)
app.include_router(compute_status_router)
app.include_router(compute_router)
app.include_router(workflows_router)
app.include_router(knowledge_router)
app.include_router(setup_router)
app.include_router(skills_router)
app.include_router(preferences_router)
app.include_router(memory_router)
app.include_router(models_router)
app.include_router(plotting_router)
app.include_router(local_titles_router)
app.include_router(library_router)
app.include_router(literature_router)
app.include_router(profile_router)
app.include_router(tables_router)
app.include_router(catalogs_router)
app.include_router(admin_catalogs_router)
app.include_router(papers_router)
app.include_router(domains_router)
app.include_router(images_router)
for domain in enabled_domains():
    if domain.key != "astronomy":
        mount_domain(app, catalog_api, domain)
app.add_middleware(DeploymentAdmission)
app.add_middleware(ExportBodyLimit)
app.add_middleware(LocalAccess)
app.add_middleware(IdentityAccess)


def export_openapi():
    if app.openapi_schema is None:
        schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
        request_schema = ExportRequest.model_json_schema(
            ref_template="#/components/schemas/{model}"
        )
        definitions = request_schema.pop("$defs", {})
        schema.setdefault("components", {}).setdefault("schemas", {}).update(definitions)
        schema["components"]["schemas"]["ExportRequest"] = request_schema
        schema["paths"]["/api/v1/exports"]["post"]["requestBody"] = {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/ExportRequest"},
                }
            },
        }
        upload_schema = DocumentUpload.model_json_schema(
            ref_template="#/components/schemas/{model}"
        )
        schema["components"]["schemas"].update(upload_schema.pop("$defs", {}))
        schema["components"]["schemas"]["DocumentUpload"] = upload_schema
        app.openapi_schema = schema
    return app.openapi_schema


app.openapi = export_openapi


@app.exception_handler(ServiceError)
async def service_error_handler(request: Request, exc: ServiceError):
    content = {"error": exc.error.model_dump()}
    for name in ("conversation_id", "turn_id", "conflict"):
        if hasattr(exc, name):
            content[name] = getattr(exc, name)
    return JSONResponse(status_code=exc.status_code, content=content)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    if request.url.path.startswith(("/api/v1/feedback", "/api/v1/admin/feedback")):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_feedback_request",
                    "message": "反馈参数无效，请核对输入内容和长度。",
                    "retryable": False,
                }
            },
        )
    if request.url.path.startswith("/api/v1/admin/model-providers"):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_provider_request",
                    "message": "模型服务参数无效，请核对地址、密钥格式及模型 ID。",
                    "retryable": False,
                }
            },
        )
    if request.url.path.startswith("/api/v1/skills"):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_skill_request",
                    "message": "技能配置参数无效，请核对输入。",
                    "retryable": False,
                }
            },
        )
    if request.url.path.startswith("/api/v1/memories"):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_memory_request",
                    "message": "记忆请求参数无效，请核对范围、内容长度或修订号。",
                    "retryable": False,
                }
            },
        )
    if request.url.path.startswith("/api/v1/admin/mcp"):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_mcp_admin_request",
                    "message": "外部 MCP 管理参数无效，请核对输入。",
                    "retryable": False,
                }
            },
        )
    if request.url.path.startswith(("/api/v1/auth/", "/api/v1/admin/")):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_identity_request",
                    "message": "身份请求参数无效，请核对输入。",
                    "retryable": False,
                }
            },
        )
    if request.url.path.startswith(("/api/v1/tables", "/api/v1/catalogs")):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_table_request",
                    "message": "天文数据表或 VizieR 查询参数无效，请核对输入。",
                    "retryable": False,
                }
            },
        )
    if any(
        request.url.path == domain.api_prefix
        or request.url.path.startswith(domain.api_prefix + "/")
        for domain in enabled_domains()
        if domain.key != "astronomy"
    ):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_table_request",
                    "message": "数据表查询参数无效，请核对输入。",
                    "retryable": False,
                }
            },
        )
    if request.url.path.startswith("/api/v1/papers"):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_paper_request",
                    "message": "论文协作请求参数无效，请核对路径、角色或输入内容。",
                    "retryable": False,
                }
            },
        )
    if request.url.path.startswith("/api/v1/runs"):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_run_request",
                    "message": "任务运行或控制参数无效，请核对输入。",
                    "retryable": False,
                }
            },
        )
    if "/workspace/" in request.url.path:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_workspace_request",
                    "message": "工作区文件路径、版本或内容参数无效，请核对输入。",
                    "retryable": False,
                }
            },
        )
    if request.url.path.startswith("/api/v1/sandbox") or "/sandbox/" in request.url.path:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_sandbox_request",
                    "message": "沙箱执行语言、代码或输入参数无效，请核对输入。",
                    "retryable": False,
                }
            },
        )
    if "/schedules" in request.url.path:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_schedule_request",
                    "message": "定时研究任务频率、时区或参数无效，请核对输入。",
                    "retryable": False,
                }
            },
        )
    if request.url.path.startswith(("/api/v1/literature", "/api/v1/library")):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_literature_request",
                    "message": "文献请求参数无效，请核对条目编号、标签或备注。",
                    "retryable": False,
                }
            },
        )
    if request.url.path.startswith(
        (
            "/api/v1/conversations",
            "/api/v1/artifacts",
            "/api/v1/projects",
            "/api/v1/account",
            "/api/v1/setup",
            "/api/v1/local-titles",
            "/api/v1/profile",
        )
    ):
        is_project_or_account = request.url.path.startswith(("/api/v1/projects", "/api/v1/account"))
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_project_request"
                    if is_project_or_account
                    else "invalid_conversation_request",
                    "message": "项目或资源请求参数无效。"
                    if is_project_or_account
                    else "会话请求参数无效。",
                    "retryable": False,
                }
            },
        )
    from fastapi.exception_handlers import request_validation_exception_handler

    return await request_validation_exception_handler(request, exc)
