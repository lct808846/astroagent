"""单次聊天接口，同步工作在线程池执行，不阻塞健康检查。"""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import ValidationError

from astroagent.ads import AdsService
from astroagent.agent import AstroAgent
from astroagent.config import LocalSettings, Settings
from astroagent.errors import ServiceError
from astroagent.execution import MODEL_TASK_SLOTS
from astroagent.gaia import get_shared_gaia_service
from astroagent.mcp_client import (
    McpAdsAdapter,
    McpGaiaAdapter,
    McpSimbadAdapter,
    McpVizierAdapter,
    effective_astronomy_transport,
    get_mcp_pool,
)
from astroagent.schemas import ChatRequest, ChatResponse, ErrorResponse
from astroagent.simbad import SimbadService
from astroagent.vizier import VizierService

router = APIRouter(prefix="/api/v1", tags=["chat"])


def get_agent() -> AstroAgent:
    return get_agent_for_model()


def get_agent_for_model(model_id=None, *, reasoning_effort=None) -> AstroAgent:
    try:
        local = LocalSettings()
        settings = Settings().for_model(model_id).with_reasoning_effort(reasoning_effort)
    except ValidationError as exc:
        raise ServiceError(503, "invalid_configuration", "服务配置无效，请检查环境变量。") from exc
    if effective_astronomy_transport(local) == "mcp":
        pool = get_mcp_pool(local)
        return AstroAgent(
            None,
            McpSimbadAdapter(pool, settings),
            settings,
            McpAdsAdapter(pool, settings),
            McpGaiaAdapter(pool, settings),
            McpVizierAdapter(pool, settings),
        )
    simbad = SimbadService(settings.simbad_timeout_seconds)
    return AstroAgent(
        None,
        simbad,
        settings,
        AdsService(settings.ads_api_token, settings.ads_timeout_seconds),
        get_shared_gaia_service(settings.gaia_timeout_seconds),
        VizierService(settings.vizier_timeout_seconds, simbad=simbad),
    )


@router.post(
    "/chat",
    response_model=ChatResponse,
    responses={code: {"model": ErrorResponse} for code in (502, 503, 504)},
    summary="自然语言天文查询",
    description=(
        "单次无状态 SIMBAD、ADS 与 Gaia DR3/DR4 查询（默认 DR4）。天体结果在 results，"
        "文献结果在 literature_results，Gaia 数据与程序统计在 gaia_results；"
        "数据库失败也逐次保留，status 可为 partial 或 error。"
    ),
)
def chat(request: ChatRequest, agent: Annotated[AstroAgent, Depends(get_agent)]) -> ChatResponse:
    if request.model is not None:
        agent = get_agent_for_model(request.model)
    if not MODEL_TASK_SLOTS.acquire(blocking=False):
        raise ServiceError(
            503, "conversation_service_busy", "已有两个请求正在处理，请稍后重试。", retryable=True
        )
    try:
        return agent.chat(request.message)
    finally:
        MODEL_TASK_SLOTS.release()
