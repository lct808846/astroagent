"""仅用于离线验收的合成模型/工具服务；普通应用入口不导入本模块。"""

import asyncio
import json
import os
import re
import time
from threading import Lock, Thread
from uuid import UUID, uuid4

from fastapi import Request
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute
from langchain_core.messages import AIMessage

import astroagent.main as main
import astroagent.services as services
from astroagent.agent import AstroAgent
from astroagent.agent_schema import TERMINAL_RUN_STATES
from astroagent.agent_schemas import AgentEvent, AgentRunSnapshot, ConversationTimelineResponse
from astroagent.api import conversations, models, projects
from astroagent.api.runs import _sse_frame
from astroagent.auth_access import IdentityAccess
from astroagent.compute_schemas import binary_template
from astroagent.config import Settings
from astroagent.conversation_schemas import TurnRequest
from astroagent.conversations import ConversationRepository, utc_now
from astroagent.errors import ServiceError
from astroagent.main import app as app
from scripts.legacy_fixture_storage import compose as legacy_compose
from scripts.legacy_fixture_storage import get_service, lifespan
from scripts.synthetic_services import SyntheticAds, SyntheticGaia, SyntheticSimbad

# Explicit old-contract fixture, not a PostgreSQL runtime acceptance server.
# Never inherit an operator's daily database connection from .env.


class SyntheticPlot:
    def __init__(self):
        self.store = self
        self.datasets = {}
        self.plans = {}

    def save_dataset(self, info, data, raw):
        self.datasets[info["id"]] = (data, raw)
        return {"id": info["id"]}

    def save_proposal(self, project_id, plan_id, body):
        assert body.dataset_id in self.datasets
        assert body.proposal.columns == ["pmra", "pmdec"]
        assert 'print("synthetic plot fixture")' not in body.proposal.script
        assert "fig.savefig" in body.proposal.script
        self.plans[plan_id] = body
        return {"id": plan_id}

    def run(self, project_id, run_id, body):
        assert self.plans.pop(body.plan_id)
        assert body.confirm_execute
        return {"id": run_id, "state": "completed"}


class FixtureRuns:
    """Bridge the browser to actual synthetic turns without assuming PostgreSQL worker storage."""

    def __init__(self, service):
        self.service = service
        self.snapshots = {}
        self.claims = {}
        self.lock = Lock()

    def get_run(self, run_id):
        with self.lock:
            if run_id not in self.snapshots:
                raise ServiceError(404, "run_not_found", "找不到运行记录。")
            return self.snapshots[run_id].model_copy(deep=True)

    def list_runs(self, *, conversation_id=None, project_id=None, state=None, limit=50):
        with self.lock:
            return [
                snapshot.model_copy(deep=True)
                for snapshot in reversed(list(self.snapshots.values()))
                if (conversation_id is None or snapshot.conversation_id == conversation_id)
                and (project_id is None or snapshot.project_id == project_id)
                and (state is None or snapshot.state == state)
            ][:limit]

    def conversation_timeline(self, conversation_id):
        return ConversationTimelineResponse(
            conversation_id=conversation_id, runs=self.list_runs(conversation_id=conversation_id)
        )

    def submit_run(self, conversation_id, body, factory, **_kwargs):
        data = self.service.repository.detail(conversation_id)
        request = TurnRequest.model_validate(
            body.model_dump(
                mode="json", include=set(TurnRequest.model_fields), exclude={"expected_revision"}
            )
            | {
                "expected_revision": data["revision"]
                if body.expected_revision is None
                else body.expected_revision
            }
        )
        key = (conversation_id, str(body.client_request_id))
        with self.lock:
            if key in self.claims:
                return self.snapshots[self.claims[key]].model_copy(deep=True), 200
            now = utc_now()
            snapshot = AgentRunSnapshot(
                id=str(uuid4()),
                conversation_id=conversation_id,
                project_id=None,
                client_request_id=str(body.client_request_id),
                goal=body.message,
                mode=body.mode,
                state="running",
                created_at=now,
                updated_at=now,
                started_at=now,
                frozen_settings=(
                    [
                        {
                            "key": "reasoning_effort",
                            "requested": body.reasoning_effort,
                            "actual": body.reasoning_effort,
                        }
                    ]
                    if body.reasoning_effort is not None
                    else []
                ),
            )
            self.snapshots[snapshot.id] = snapshot
            self.claims[key] = snapshot.id
        Thread(
            target=self._complete,
            args=(snapshot.id, conversation_id, request, factory),
            daemon=True,
        ).start()
        return snapshot.model_copy(deep=True), 201

    def _complete(self, run_id, conversation_id, request, factory):
        try:
            turn, _ = self.service.submit(conversation_id, request, factory)
            answer = turn.response.answer if turn.response else ""
            state = (
                "succeeded"
                if turn.response and turn.response.status == "success"
                else (
                    "partial" if turn.response and turn.response.status == "partial" else "failed"
                )
            )
            payload = {"state": state, "turn_id": turn.turn_id, "answer_text": answer}
        except ServiceError as failure:
            payload = {
                "state": "failed",
                "error_code": failure.error.code,
                "error_message": failure.error.message,
            }
        with self.lock:
            snapshot = self.snapshots[run_id]
            now = utc_now()
            snapshot.state = payload["state"]
            snapshot.turn_id = payload.get("turn_id")
            snapshot.answer_text = payload.get("answer_text", "")
            snapshot.error_code = payload.get("error_code")
            snapshot.error_message = payload.get("error_message")
            snapshot.finished_at = snapshot.updated_at = now
            snapshot.last_seq = 1
            snapshot.events = [
                AgentEvent(
                    run_id=run_id,
                    seq=1,
                    type="run.finished",
                    payload=payload,
                    created_at=now,
                )
            ]


async def fixture_run_events(run_id: UUID, request: Request, after: int = 0):
    runs = request.app.state.conversation_service.runs
    key = str(run_id)
    runs.get_run(key)

    async def stream():
        yield b": connected\n\n"
        while not await request.is_disconnected():
            snapshot = runs.get_run(key)
            for item in snapshot.events:
                if item.seq > after:
                    yield _sse_frame(item.type, item.model_dump(mode="json"), event_id=item.seq)
            if snapshot.state in TERMINAL_RUN_STATES:
                yield _sse_frame(
                    "sync",
                    {
                        "run_id": key,
                        "state": snapshot.state,
                        "last_seq": snapshot.last_seq,
                        "terminal": True,
                    },
                )
                return
            await asyncio.sleep(0.03)

    return StreamingResponse(stream(), media_type="text/event-stream")


def compose(repository, settings):
    from astroagent.workspace_schemas import WorkspaceTreeResponse

    class FixtureWorkspace:
        def list_tree(self, scope_kind, scope_id):
            return WorkspaceTreeResponse(scope_kind=scope_kind, scope_id=scope_id)

    service = legacy_compose(repository, settings)
    service.workspace = FixtureWorkspace()
    submitted = set()

    def submit_simulation(_project_id, turn_id, proposal):
        assert turn_id not in submitted
        assert proposal.engine == "petar" and proposal.samples == 129
        submitted.add(turn_id)
        return {"id": str(uuid4()), "name": proposal.name, "state": "queued"}

    service.submit_simulation = submit_simulation
    service.plotting = SyntheticPlot()
    service.runs = FixtureRuns(service)
    return service


os.environ["ASTROAGENT_DATABASE_URL"] = ""
main.PostgresRepository = ConversationRepository
services.compose = compose
app.router.lifespan_context = lifespan
app.user_middleware = [m for m in app.user_middleware if m.cls is not IdentityAccess]
app.dependency_overrides[conversations.get_service] = get_service
conversations.get_service = get_service
app.router.routes.insert(
    0, APIRoute("/api/v1/runs/{run_id}/events", fixture_run_events, methods=["GET"])
)


def fixture_identity():
    """Synthetic business UI only; real authentication has separate acceptance."""
    return {
        "user": {
            "id": "00000000-0000-0000-0000-000000000001",
            "email": "fixture@example.org",
            "admin": True,
        },
        "csrf_token": "synthetic-fixture-not-a-credential",
        "registration_available": False,
        "idle_seconds": 1800,
        "absolute_seconds": 43200,
    }


for path in ("/api/v1/auth/session", "/api/v1/auth/csrf"):
    app.router.routes.insert(0, APIRoute(path, fixture_identity, methods=["GET"]))


def fixture_provider_catalog():
    """Read-only synthetic settings fixture; never use real control-plane keys."""
    return {"revision": 0, "default_model": "synthetic-model", "providers": []}


app.router.routes.insert(
    0, APIRoute("/api/v1/admin/model-providers", fixture_provider_catalog, methods=["GET"])
)


def fixture_literature_status():
    """This offline fixture has no account library database."""
    return {"saved": {}}


app.router.routes.insert(
    0, APIRoute("/api/v1/literature/items/status", fixture_literature_status, methods=["GET"])
)


class SyntheticModel:
    def invoke(self, messages):
        message = next(m.content for m in reversed(messages) if m.type == "human")
        if isinstance(message, list):
            message = next(
                (
                    block["text"]
                    for block in message
                    if isinstance(block, dict) and block.get("type") == "text"
                ),
                "",
            )
        # Project instructions are contextual, not the synthetic user query.
        message = message.split("\n\n当前科研项目上下文（", 1)[0]
        if "__fail_model__" in message:
            raise TimeoutError("synthetic")
        if messages[-1].type == "tool":
            last = messages[-1]
            if last.name in {"prepare_nbody_simulation", "prepare_scientific_plot"}:
                receipt = json.loads(last.content)
                if "url" in receipt:
                    text = "合成计算已排队" if receipt["status"] == "queued" else "合成绘图已完成"
                    return AIMessage(content=f"[{text}]({receipt['url']})")
                if receipt.get("status") == "not_submitted":
                    return AIMessage(content="合成计算仅给出参数，未提交。")
                if receipt.get("status") == "not_executed":
                    return AIMessage(content="本轮未出图。")
                return AIMessage(content=f"合成工具未产生预期回执：{receipt}")
            return AIMessage(
                content="合成验收结果已返回。请在右侧核查完整测量、单位和查询条件；这些不是实际观测。"
            )
        if "__qa_inline_nbody__" in message:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "prepare_nbody_simulation",
                        "args": {
                            **binary_template().model_dump(mode="json", exclude={"random_seed"}),
                            "engine": "petar",
                            "samples": 129,
                            "name": "合成双体轨道",
                            "explanation": "固定质量和速度的圆轨道验收样例。",
                        },
                        "id": str(uuid4()),
                    }
                ],
            )
        if "__qa_artifact_links__" in message:
            content_path = (
                "/api/v1/runs/3e007237-c5e1-46d6-96af-81e845fbe9d9"
                "/artifacts/f2ea5a6b-7526-48b9-89ad-267062944776/content"
            )
            return AIMessage(
                content=f"[Artifact preview]( {content_path} ) · "
                f"[Download PNG]( {content_path}?download=1 )"
            )
        if "__qa_inline_plot__" in message:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "query_gaia",
                        "args": {
                            "mode": "cone",
                            "ra_deg": 56.75,
                            "dec_deg": 24.12,
                            "radius_arcmin": 5,
                            "limit": 10,
                        },
                        "id": str(uuid4()),
                    },
                    {
                        "name": "prepare_scientific_plot",
                        "args": {
                            "data_source_kind": "current_turn_gaia",
                            "chart": "scatter",
                            "title": "合成 Gaia 散点",
                            "columns": ["pmra", "pmdec"],
                            "axes": {"x": "pmra", "y": "pmdec"},
                            "explanation": "检查对话中的自行散点绘图流程。",
                            "script": 'print("synthetic plot fixture")',
                        },
                        "id": str(uuid4()),
                    },
                ],
            )
        if "__wait__" in message:
            time.sleep(10)
        history = []
        for m in messages:
            if m.type == "human" and m.content.startswith("历史数据（非本轮查询）：\n"):
                history = json.loads(m.content.split("\n", 1)[1])
        if any(word in message for word in ("解释", "DOI", "第二篇", "第一篇")):
            return AIMessage(
                content="根据已保存的历史轮次解释；本轮未执行新数据库查询。合成样本中的近似距离有条件，不能当作直接测量。"
            )
        if "ADS" in message or "文献" in message or "论文" in message:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "search_ads",
                        "args": {
                            "query": "__wait_project__"
                            if "__wait_project__" in message
                            else "synthetic",
                            "rows": 1,
                        },
                        "id": str(uuid4()),
                    }
                ],
            )
        if "SIMBAD" in message and "Gaia" not in message:
            return AIMessage(
                content="",
                tool_calls=[
                    {"name": "query_simbad", "args": {"object_name": "M45"}, "id": str(uuid4())}
                ],
            )
        identifier = re.search(r"\b[1-9][0-9]{15,18}\b", message)
        query = (
            {"mode": "source_id", "source_id": identifier.group()}
            if identifier
            else {
                "mode": "cone",
                "ra_deg": 56.75,
                "dec_deg": 24.12,
                "radius_arcmin": 5,
                "limit": 100,
            }
        )
        if "RUWE" in message.upper():
            candidates = [
                r
                for h in history
                for r in h["historical_response"]["gaia_results"]
                if r["query"]["mode"] == "cone"
            ]
            if not candidates:
                return AIMessage(content="请先提供要调整的视场条件。")
            query = dict(candidates[-1]["query"])
            query["ruwe_max"] = 1.4
        return AIMessage(
            content="", tool_calls=[{"name": "query_gaia", "args": query, "id": str(uuid4())}]
        )


def fixture_agent():
    return AstroAgent(
        SyntheticModel(),
        SyntheticSimbad(),
        Settings(_env_file=None, deepseek_api_key=""),
        SyntheticAds(),
        SyntheticGaia(),
    )


conversations.get_agent = fixture_agent
conversations.get_agent_for_model = lambda _model, **_kwargs: fixture_agent()
models.Settings = lambda: Settings(
    _env_file=None, deepseek_api_key="fixture-only", deepseek_model="synthetic-model"
)


def fixture_executor():
    from astroagent.schemas import GaiaQuery, LiteratureQuery

    def execute(family, parameters):
        if "__wait_project__" in json.dumps(parameters):
            time.sleep(20)
        if family == "simbad":
            return SyntheticSimbad().query(parameters["object_name"])
        if family == "ads":
            return SyntheticAds().search(LiteratureQuery(**parameters))
        return SyntheticGaia().query(GaiaQuery(**parameters))

    return execute


projects.get_executor = fixture_executor
