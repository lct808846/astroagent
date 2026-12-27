import pytest

from astroagent.model_schemas import model_brand_icon


@pytest.mark.parametrize(
    ("model", "icon"),
    [
        ("deepseek-ai/DeepSeek-V4.1-Flash", "deepseek"),
        ("qwen3.8-max", "qwen"),
        ("gpt-6.3-astra", "openai"),
        ("claude-sonnet-4-6", "claude"),
        ("models/gemini-3.8-flash", "gemini"),
        ("gemma-3", "gemma"),
        ("grok-4", "grok"),
        ("moonshotai/kimi-k3", "kimi"),
        ("glm-5.2", "zhipu"),
        ("MiniMax-M4", "minimax"),
        ("doubao-seed-2", "doubao"),
        ("mistral-large", "mistral"),
        ("meta-llama/Llama-4", "meta"),
        ("ernie-5", "wenxin"),
        ("hunyuan-large", "hunyuan"),
        ("yi-large", "yi"),
        ("command-a", "cohere"),
        ("sonar-pro", "perplexity"),
        ("step-3", "stepfun"),
        ("baichuan-4", "baichuan"),
        ("custom-science-model", "generic"),
        ("qwenfake", "generic"),
    ],
)
def test_model_brand_from_upstream_identifier(model, icon):
    assert model_brand_icon(model) == icon
