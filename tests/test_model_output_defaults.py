import json

import httpx
import pytest
from langchain_core.messages import HumanMessage

from astroagent import model_client
from astroagent.config import Settings


@pytest.mark.parametrize("max_tokens", [None, 1234])
@pytest.mark.parametrize("protocol", ["openai_responses", "anthropic", "gemini"])
def test_model_output_defaults_respect_protocol(protocol, max_tokens):
    model = model_client.chat_model(
        Settings(_env_file=None, model_protocol=protocol), max_tokens=max_tokens
    )
    _, body = getattr(model, protocol + "_request")([HumanMessage(content="Synthetic")])
    if protocol == "anthropic":
        assert body["max_tokens"] == (8192 if max_tokens is None else max_tokens)
    elif protocol == "openai_responses":
        if max_tokens is None:
            assert "max_output_tokens" not in body
        else:
            assert body["max_output_tokens"] == max_tokens
    elif max_tokens is None:
        assert "maxOutputTokens" not in body.get("generationConfig", {})
    else:
        assert body["generationConfig"]["maxOutputTokens"] == max_tokens


def test_openai_chat_sdk_omits_default_output_cap(monkeypatch):
    requests = []

    def handle(request):
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            request=request,
            json={
                "id": "synthetic",
                "model": "synthetic-model",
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

    original = model_client.ChatOpenAI
    monkeypatch.setattr(
        model_client,
        "ChatOpenAI",
        lambda **kwargs: original(
            **kwargs,
            http_client=httpx.Client(transport=httpx.MockTransport(handle), trust_env=False),
            http_async_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handle), trust_env=False
            ),
        ),
    )
    settings = Settings(_env_file=None, deepseek_api_key="synthetic")
    for maximum in (None, 1234):
        model = model_client.chat_model(settings, max_tokens=maximum)
        assert model.invoke([HumanMessage(content="Synthetic")]).content == "Synthetic answer"
    assert "max_tokens" not in requests[0]
    assert "max_completion_tokens" not in requests[0]
    assert requests[1].get("max_tokens", requests[1].get("max_completion_tokens")) == 1234


def test_openai_chat_real_sdk_client_accepts_operation_timeouts():
    settings = Settings(
        _env_file=None,
        deepseek_api_key="synthetic",
        llm_timeout_seconds=9,
    )
    # The unmocked constructor exercises the SDK's own HTTP client factory.
    model = model_client.chat_model(settings, max_tokens=None)
    assert model.request_timeout == (9, None, 9, 9)
    parsed = httpx.Timeout(model.request_timeout)
    assert (parsed.connect, parsed.read, parsed.write, parsed.pool) == (9, None, 9, 9)
