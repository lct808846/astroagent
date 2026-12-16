"""Regression for the public chat → approval → N-body submission path."""

import json
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from astroagent import agent as agent_module
from astroagent.agent import AstroAgent
from astroagent.agent_policy import extract_constraints
from astroagent.agent_runtime_hooks import AgentRunHooks, active_run_hooks
from astroagent.config import LocalSettings, Settings
from astroagent.conversation_schemas import TurnRequest
from astroagent.conversation_service import ConversationService, _requests_simulation
from astroagent.conversations import ConversationRepository
from astroagent.simbad import SimbadService

REQUEST = (
    "【公网 QA】不要联网。请准备并执行一个最小的双星圆轨道 N 体测试，"
    "两个等质量点质体，相距 1 AU，时长 0.1 年、仅 32 个采样点，不需要绘图；"
    "报告是否运行成功。"
)

ARGS = {
    "name": "Equal mass QA binary",
    "duration": 0.1,
    "samples": 32,
    "engine": "rebound",
    "particles": [
        {"id": "A", "mass": 1, "position": [-0.5, 0, 0], "velocity": [0, -4.4429, 0]},
        {"id": "B", "mass": 1, "position": [0.5, 0, 0], "velocity": [0, 4.4429, 0]},
    ],
    "explanation": "Circular equal-mass binary in AU, years and solar masses.",
}


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (REQUEST, True),
        ("Do not browse the web; run a two-body simulation.", True),
        ("请给出双星模拟方案，不要运行模拟。", False),
        ("请先列出双星模拟参数供我确认，再运行模拟。", False),
        ("不要执行 N 体模拟。请列出方案。", False),
        ("请运行 N 体模拟。不要提交这个任务。", False),
        ("如何运行 N 体模拟？", False),
    ],
)
def test_simulation_submit_intent_is_scoped(message, expected):
    assert _requests_simulation(message) is expected


@pytest.mark.parametrize(
    ("message", "approved", "expected_status", "summary"),
    [
        (REQUEST, True, "queued", "已提交计算任务，正在排队"),
        (REQUEST, False, "policy_denied", None),
        (
            "请先列出双星模拟参数，供我核对。",
            True,
            "not_submitted",
            "仅生成参数方案，未提交计算任务",
        ),
    ],
)
def test_chat_approval_causes_at_most_one_queue_submission(
    tmp_path, monkeypatch, message, approved, expected_status, summary
):
    approvals = []
    submissions = []
    receipts = []
    events = []
    task_id = str(uuid4())

    class FakeModel:
        count = 0

        def invoke(self, messages):
            self.count += 1
            if self.count > 1:
                receipts.append(
                    json.loads(
                        next(m.content for m in reversed(messages) if isinstance(m, ToolMessage))
                    )
                )
            if self.count <= 2:
                # A second model call must not cause another approval or submission.
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "prepare_nbody_simulation",
                            "id": f"compute-{self.count}",
                            "args": ARGS,
                        }
                    ],
                )
            return AIMessage(content="请查看计算任务回执。")

    monkeypatch.setattr(agent_module, "create_model", lambda *_a, **_kw: FakeModel())
    repository = ConversationRepository(LocalSettings(data_dir=tmp_path, database_url=""))
    repository.initialize()
    try:
        service = ConversationService(repository)
        conversation = repository.create("QA binary")

        def submit_task(project_id, turn_id, proposal):
            submissions.append((project_id, turn_id, proposal))
            return {"id": task_id, "name": proposal.name, "state": "queued"}

        def request_approval(step_id, tool_name, version, decision):
            approvals.append((step_id, tool_name, version, decision.arguments_sha256))
            return "test-approval" if approved else ""

        def consume_approval(approval_id, tool_name, version, digest, _target_version):
            return approval_id == "test-approval" and approvals[0][1:] == (
                tool_name,
                version,
                digest,
            )

        service.submit_simulation = submit_task
        hooks = AgentRunHooks(
            run_id=str(uuid4()),
            conversation_id=conversation["id"],
            project_id=None,
            mode="agent",
            goal=message,
            constraints=extract_constraints(message),
            request_approval_fn=request_approval,
            consume_approval_fn=consume_approval,
        )
        token = active_run_hooks.set(hooks)
        try:
            turn, status = service.submit(
                conversation["id"],
                TurnRequest(message=message, client_request_id=str(uuid4()), expected_revision=0),
                lambda: AstroAgent(
                    None, SimbadService(), Settings(deepseek_api_key="synthetic-key")
                ),
                on_event=events.append,
            )
        finally:
            active_run_hooks.reset(token)
        assert status == 200
        assert len(approvals) == 1
        assert [r["status"] for r in receipts] == [expected_status, "not_repeated"]
        assert len(submissions) == int(expected_status == "queued")
        if expected_status == "queued":
            assert submissions[0][1] == turn.turn_id
            assert submissions[0][2].samples == 32
            assert receipts[0]["task_id"] == task_id
            assert receipts[0]["url"].endswith(f"compute_task={task_id}")
        if summary:
            assert any(
                event["type"] == "step_completed" and event.get("result_summary") == summary
                for event in events
            )
    finally:
        repository.close()
