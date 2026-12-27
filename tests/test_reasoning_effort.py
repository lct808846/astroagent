"""Thinking effort is a verified, model-specific request parameter, not a prompt."""

import json
from uuid import uuid4

import httpx
import pytest
from langchain_core.messages import HumanMessage, ToolMessage

from astroagent import model_client
from astroagent.agent import _deserialize_run_messages, _serialize_run_messages
from astroagent.agent_runs import AgentRunService
from astroagent.agent_schemas import AgentRunCreateRequest
from astroagent.config import Settings
from astroagent.conversations import request_digest
from astroagent.errors import ServiceError
from astroagent.model_client import ProtocolModel, ReasoningChatOpenAI, chat_model
from astroagent.model_schemas import reasoning_efforts


def settings(
    protocol="openai_chat",
    model="deepseek-v4.1-flash-1017",
    base="https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1",
):
    return Settings(
        _env_file=None,
        model_protocol=protocol,
        deepseek_model=model,
        deepseek_base_url=base,
        deepseek_api_key="synthetic",
    )


@pytest.mark.parametrize("effort", ["auto", "low", "high", "max"])
def test_chat_effort_is_in_actual_provider_payload(effort, monkeypatch):
    base = settings()
    assert base.available_models[0].reasoning_efforts == ["auto", "low", "high", "max"]
    captured = []

    def handle(request):
        captured.append(json.loads(request.content))
        return httpx.Response(
            200,
            request=request,
            json={
                "id": "synthetic",
                "model": base.deepseek_model,
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "Synthetic answer"},
                    }
                ],
            },
        )

    monkeypatch.setattr(
        model_client,
        "ReasoningChatOpenAI",
        lambda **kwargs: ReasoningChatOpenAI(
            **kwargs,
            http_client=httpx.Client(transport=httpx.MockTransport(handle), trust_env=False),
            http_async_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle), trust_env=False
            ),
        ),
    )
    model = chat_model(base.with_reasoning_effort(effort), max_tokens=None)
    assert isinstance(model, ReasoningChatOpenAI)
    assert model.invoke([HumanMessage(content="Synthetic")]).content == "Synthetic answer"
    assert len(captured) == 1
    body = captured[0]
    if effort == "auto":
        assert "enable_thinking" not in body
        assert "reasoning_effort" not in body
    else:
        assert body["enable_thinking"] is True
        assert body["reasoning_effort"] == effort
    assert "temperature" not in body


def test_unknown_models_do_not_advertise_or_accept_effort():
    base = settings(model="unknown-model")
    assert base.available_models[0].reasoning_efforts == []
    with pytest.raises(ServiceError, match="当前模型不支持"):
        base.with_reasoning_effort("high")
    assert (
        reasoning_efforts("openai_chat", "deepseek-v4.1-flash-1017", "https://unknown.example.org")
        == []
    )


@pytest.mark.parametrize(
    ("protocol", "model", "host", "effort", "expected"),
    [
        (
            "openai_responses",
            "gpt-6.3-astra",
            "https://api.openai.com/v1",
            "xhigh",
            ("reasoning", {"effort": "xhigh"}),
        ),
        (
            "anthropic",
            "claude-sonnet-4-6",
            "https://api.anthropic.com/v1",
            "high",
            ("output_config", {"effort": "high"}),
        ),
        (
            "gemini",
            "gemini-3-flash-preview",
            "https://generativelanguage.googleapis.com/v1beta",
            "medium",
            ("generationConfig", {"thinkingConfig": {"thinkingLevel": "MEDIUM"}}),
        ),
    ],
)
def test_native_protocol_controls(protocol, model, host, effort, expected):
    base = settings(protocol, model, host).with_reasoning_effort(effort)
    adapter = ProtocolModel(base, [], None, False, True)
    _, body = getattr(adapter, protocol + "_request")([HumanMessage(content="Synthetic")])
    assert body[expected[0]] == expected[1]


def test_opaque_tool_continuation_checkpoint_and_request_payload():
    model = chat_model(settings().with_reasoning_effort("max"), max_tokens=None)
    response = (
        model._create_chat_result(
            {
                "id": "synthetic",
                "model": "deepseek-v4.1-flash-1017",
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "reasoning_content": "synthetic-private-state",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "synthetic", "arguments": "{}"},
                                }
                            ],
                        },
                    }
                ],
            }
        )
        .generations[0]
        .message
    )
    assert response.content == ""
    history = [
        HumanMessage(content="Synthetic"),
        response,
        ToolMessage(content="{}", tool_call_id="call_1"),
    ]
    checkpoint = _serialize_run_messages(history)
    restored = _deserialize_run_messages(checkpoint)
    assert restored[1].content == ""
    assert restored[1].additional_kwargs["reasoning_content"] == "synthetic-private-state"
    wire = model._get_request_payload(restored)["messages"][1]
    assert wire["reasoning_content"] == "synthetic-private-state"
    assert not wire.get("content")
    assert wire["tool_calls"][0]["id"] == "call_1"


def test_run_request_freezes_effort_in_serializable_turn():
    request = AgentRunCreateRequest(
        message="Synthetic", client_request_id=uuid4(), reasoning_effort="high"
    )
    service = AgentRunService.__new__(AgentRunService)
    turn = service._build_turn_request("synthetic", request, 0)
    assert turn.reasoning_effort == "high"
    restored = type(turn).model_validate(turn.model_dump(mode="json"))
    assert restored.reasoning_effort == "high"
    assert request_digest(restored) != request_digest(
        restored.model_copy(update={"reasoning_effort": "low"})
    )
