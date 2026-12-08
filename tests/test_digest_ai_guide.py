from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from pydantic import SecretStr

from astroagent import digest_service, model_client


@pytest.mark.parametrize("fail", [False, True])
def test_digest_ai_guide_uses_resolved_model_and_charges_once(monkeypatch, fail):
    settings = SimpleNamespace(
        deepseek_api_key=SecretStr("synthetic-key"),
        deepseek_model="test-model",
        selected_model_label="Test Model",
    )
    monkeypatch.setattr(
        digest_service, "Settings", lambda: SimpleNamespace(for_model=lambda: settings)
    )
    charged = []
    monkeypatch.setattr(model_client, "reserve_request", charged.append)

    class FakeModel:
        def invoke(self, messages):
            assert [message.type for message in messages] == ["system", "human"]
            assert "Paper about star clusters" in messages[1].content
            if fail:
                raise RuntimeError("synthetic provider failure")
            return AIMessage(content='{"overview":"摘要导读","notes":{"paper-1":"研究看点"}}')

    def chat_model(resolved, *, json_mode):
        assert resolved is settings
        assert json_mode is True
        return FakeModel()

    monkeypatch.setattr(model_client, "chat_model", chat_model)
    result = digest_service._generate_ai_digest_guide(
        "Star clusters",
        [{"dedupe_key": "paper-1", "title": "Paper about star clusters"}],
    )

    assert charged == ["model_requests"]
    if fail:
        assert result == (None, None, {})
    else:
        overview, label, notes = result
        assert overview.endswith("摘要导读")
        assert label == "Test Model"
        assert notes == {"paper-1": "研究看点"}
