"""仅用于离线验收的合成模型/工具服务；普通应用入口不导入本模块。"""

import json
import os
import re
import time
from uuid import uuid4

from fastapi.routing import APIRoute
from langchain_core.messages import AIMessage

import astroagent.main as main
import astroagent.services as services
from astroagent.agent import AstroAgent
from astroagent.api import conversations, models, projects
from astroagent.auth_access import IdentityAccess
from astroagent.compute_schemas import binary_template
from astroagent.config import Settings
from astroagent.conversations import ConversationRepository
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


def compose(repository, settings):
    service = legacy_compose(repository, settings)
    submitted = set()

    def submit_simulation(_project_id, turn_id, proposal):
        assert turn_id not in submitted
        assert proposal.engine == "petar" and proposal.samples == 129
        submitted.add(turn_id)
        return {"id": str(uuid4()), "name": proposal.name, "state": "queued"}

    service.submit_simulation = submit_simulation
    service.plotting = SyntheticPlot()
    return service


os.environ["ASTROAGENT_DATABASE_URL"] = ""
main.PostgresRepository = ConversationRepository
services.compose = compose
app.router.lifespan_context = lifespan
app.user_middleware = [m for m in app.user_middleware if m.cls is not IdentityAccess]
app.dependency_overrides[conversations.get_service] = get_service
conversations.get_service = get_service


def fixture_identity():
    """Synthetic business UI only; real authentication has separate acceptance."""
    return {
        "user": {
            "id": "00000000-0000-0000-0000-000000000001",
            "email": "fixture@example.org",
            "admin": True,
            "totp_enabled": True,
            "mfa_verified": True,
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
conversations.get_agent_for_model = lambda _model: fixture_agent()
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
