"""Public model choices; credentials and provider configuration stay on the server."""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

ReasoningEffort = Literal["auto", "minimal", "low", "medium", "high", "xhigh", "max"]


def reasoning_efforts(protocol: str, model: str, base_url: str) -> list[ReasoningEffort]:
    """Expose only documented model/protocol combinations, never infer from a prompt."""
    host = (urlsplit(str(base_url)).hostname or "").lower()
    name = model.lower().removeprefix("models/").removeprefix("vanchin/")
    alibaba = host.endswith((".qianwenaiapi.com", ".aliyuncs.com", ".dashscope.aliyuncs.com"))
    deepseek = host == "api.deepseek.com"
    if protocol in ("openai_chat", "openai_responses") and (alibaba or deepseek):
        if name in {
            "deepseek-v4.1-flash",
            "deepseek-v4.1-flash-1017",
            "deepseek-v4.1-flash-1214",
            "deepseek-v4-flash",
            "deepseek-v4-flash-0731",
            "deepseek-v4-pro-0813",
        }:
            return ["auto", "low", "high", "max"]
        if name == "deepseek-v4-pro":
            return ["auto", "high", "max"] if alibaba else ["auto", "low", "high", "max"]
    if protocol == "openai_responses" and host == "api.openai.com":
        if name in {"gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"}:
            return ["auto", "low", "medium", "high", "xhigh", "max"]
        if name in {"o3", "o4-mini", "gpt-5", "gpt-5-mini", "gpt-5-nano"}:
            return ["auto", "low", "medium", "high"]
    if protocol == "gemini" and host == "generativelanguage.googleapis.com":
        if name == "gemini-3-flash-preview":
            return ["auto", "minimal", "low", "medium", "high"]
        if name == "gemini-3.8-flash":
            return ["auto", "low", "medium", "high"]
        if name in {"gemini-3-pro-preview", "gemini-3.1-pro-preview"}:
            return ["auto", "low", "high"]
    if protocol == "anthropic" and host == "api.anthropic.com":
        if name in {"claude-sonnet-4-6", "claude-opus-4-6"}:
            return ["auto", "low", "medium", "high", "max"]
    return []


# Model identity for display only; never used for intent or capability routing.
_MODEL_ICON_PREFIXES = (
    ("deepseek", ("deepseek",)),
    ("qwen", ("qwen", "qwq", "qvq")),
    ("openai", ("gpt", "chatgpt", "o1", "o3", "o4")),
    ("claude", ("claude",)),
    ("gemini", ("gemini",)),
    ("gemma", ("gemma",)),
    ("grok", ("grok",)),
    ("kimi", ("kimi", "moonshot")),
    ("zhipu", ("glm", "chatglm", "zhipu")),
    ("minimax", ("minimax", "abab")),
    ("doubao", ("doubao", "seed")),
    ("mistral", ("mistral", "mixtral", "codestral", "pixtral", "magistral")),
    ("meta", ("llama", "meta-llama")),
    ("wenxin", ("ernie", "wenxin")),
    ("hunyuan", ("hunyuan",)),
    ("yi", ("yi",)),
    ("cohere", ("cohere", "command", "aya")),
    ("perplexity", ("sonar", "perplexity")),
    ("stepfun", ("step", "stepfun")),
    ("baichuan", ("baichuan",)),
)


def model_brand_icon(identifier: str) -> str:
    name = identifier.strip().lower().rsplit("/", 1)[-1]
    for icon, prefixes in _MODEL_ICON_PREFIXES:
        for prefix in prefixes:
            if name.startswith(prefix) and (
                len(name) == len(prefix)
                or name[len(prefix)] in "-._:"
                or name[len(prefix)].isdigit()
            ):
                return icon
    return "generic"


class ChatModelOption(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
    label: str = Field(min_length=1, max_length=80)
    provider: str | None = Field(default=None, max_length=60)
    scope: Literal["shared", "personal"] = "shared"
    reasoning_efforts: list[ReasoningEffort] = Field(default_factory=list)
    icon: str = "generic"


class ChatModelCatalog(BaseModel):
    configured: bool
    default_model: str
    models: list[ChatModelOption]
