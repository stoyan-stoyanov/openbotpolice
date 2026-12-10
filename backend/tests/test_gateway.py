"""The chat model a spec builds: which class, on which server, with which key and settings. Nothing
is sent; building a model makes no request."""

from __future__ import annotations

import time
from typing import Any, get_args

import pytest
from support import Gateway, ScriptedModel

from sensor.fixture import FixtureGateway
from sensor.model_spec import ModelSpec, ProviderId
from sensor.providers import PROVIDERS
from sensor.providers.api_keys import ENV_KEYS, MemoryKeys
from sensor.providers.chatgpt import BASE_URL, Credentials, CredentialsFile, SignIn
from sensor.providers.gateway import ModelGateway, ReviewModels
from sensor.schemas import SavedSecrets

KEYS = {
    "openai_api_key": "sk-openai",
    "openrouter_api_key": "sk-or",
    "vercel_api_key": "vck",
    "anthropic_api_key": "sk-ant",
    "gemini_api_key": "AIza",
}
OLLAMA = {
    "base_url": "http://127.0.0.1:11434",
    "num_ctx": 32768,
    "models": [{"id": "qwen-x", "capabilities": ["thinking"], "context_length": 8192}],
}
CATALOGUES = {
    "anthropic": {"claude-x": {"max_output_tokens": 32000}},
    "gemini": {"gemini-x": {"max_output_tokens": 65536}},
}


def gateway(tmp_path, keys: dict[str, str] = KEYS) -> ModelGateway:
    secrets = MemoryKeys()
    secrets.values.update(keys)
    store = CredentialsFile(tmp_path / "codex-auth.json")
    store.save(Credentials("synthetic-access", "synthetic-refresh", time.time() + 3600, "acct-1"))
    return ModelGateway(secrets, chatgpt=SignIn(store), ollama=lambda: OLLAMA, catalogues=lambda: CATALOGUES)


def secret(value: Any) -> Any:
    return value.get_secret_value() if hasattr(value, "get_secret_value") else value


BUILDS = [
    (
        {"provider": "openai", "model": "gpt-x", "reasoning_effort": "high"},
        "ChatOpenAIDirect",
        {
            "openai_api_key": "sk-openai",
            "openai_api_base": None,
            "temperature": None,
            "reasoning_effort": "high",
            "request_timeout": 60,
            "max_retries": 2,
            "stream_usage": True,
            "use_responses_api": False,
        },
    ),
    (
        {
            "provider": "openai-compatible",
            "model": "local-x",
            "base_url": "http://127.0.0.1:1234/v1",
            "max_tokens": 900,
        },
        "ChatOpenAI",
        {
            "openai_api_key": "not-needed",
            "openai_api_base": "http://127.0.0.1:1234/v1",
            "temperature": 0.1,
            "max_tokens": 900,
            "use_responses_api": False,
        },
    ),
    (
        {"provider": "openrouter", "model": "vendor/model", "reasoning_effort": "none"},
        "ChatOpenRouter",
        {
            "openai_api_key": "sk-or",
            "openai_api_base": "https://openrouter.ai/api/v1",
            "default_headers": {"X-OpenRouter-Title": "Open Bot Police", "X-OpenRouter-Metadata": "enabled"},
            "extra_body": {"reasoning": {"enabled": False}},
            "temperature": 0.1,
            "max_tokens": None,
        },
    ),
    (
        {"provider": "vercel", "model": "vendor/model", "reasoning_effort": "low", "max_tokens": 500},
        "ChatVercel",
        {
            "openai_api_key": "vck",
            "openai_api_base": "https://ai-gateway.vercel.sh/v1",
            "extra_body": {"reasoning": {"effort": "low"}},
            "max_tokens": 500,
        },
    ),
    (
        {"provider": "anthropic", "model": "claude-x", "reasoning_effort": "high"},
        "ChatAnthropicDirect",
        {
            "anthropic_api_key": "sk-ant",
            "max_tokens": 32000,
            "output_config": {"effort": "high"},
            "model_kwargs": {"cache_control": {"type": "ephemeral"}},
            "default_request_timeout": 300,
            "max_retries": 2,
            "streaming": True,
        },
    ),
    (
        {"provider": "anthropic", "model": "claude-new"},
        "ChatAnthropicDirect",
        {"max_tokens": 64000, "output_config": None},
    ),
    (
        {"provider": "gemini", "model": "gemini-x", "reasoning_effort": "low"},
        "ChatGoogleGenerativeAI",
        {
            "temperature": None,
            "max_output_tokens": 65536,
            "thinking_level": "low",
            "timeout": 300,
            "max_retries": 2,
            "streaming": True,
        },
    ),
    (
        {"provider": "ollama", "model": "qwen-x"},
        "ChatOllama",
        {
            "base_url": "http://127.0.0.1:11434",
            "num_ctx": 8192,
            "reasoning": True,
            "num_predict": None,
            "client_kwargs": {"timeout": 300, "trust_env": False},
        },
    ),
    (
        {
            "provider": "ollama",
            "model": "qwen-x",
            "base_url": "http://10.0.0.2:11434",
            "reasoning_effort": "none",
        },
        "ChatOllama",
        {"base_url": "http://10.0.0.2:11434", "num_ctx": 32768, "reasoning": False},
    ),
    (
        {"provider": "codex", "model": "gpt-x", "reasoning_effort": "low"},
        "ChatCodex",
        {
            "openai_api_base": BASE_URL,
            "reasoning": {"effort": "low"},
            "streaming": True,
            "store": False,
            "use_responses_api": True,
            "request_timeout": 120,
            "output_version": "responses/v1",
        },
    ),
]


@pytest.mark.parametrize(
    ("spec", "kind", "fields"), BUILDS, ids=[f"{b[0]['provider']}-{b[0]['model']}" for b in BUILDS]
)
def test_a_spec_builds_its_providers_model(tmp_path, spec, kind, fields):
    chat = gateway(tmp_path).chat_model(ModelSpec.model_validate(spec))
    assert type(chat).__name__ == kind
    assert {name: secret(getattr(chat, name)) for name in fields} == fields


@pytest.mark.parametrize(
    ("provider", "refused"),
    [
        ("openai", "Connect an OpenAI API key before using this model"),
        ("openrouter", "Connect an OpenRouter API key before using this model"),
        ("vercel", "Connect a Vercel AI Gateway API key before using this model"),
        ("anthropic", "Connect an Anthropic API key before using this model"),
        ("gemini", "Connect a Gemini API key before using this model"),
    ],
)
def test_a_provider_without_its_key_says_to_connect_one(tmp_path, provider, refused):
    with pytest.raises(RuntimeError) as caught:
        gateway(tmp_path, keys={}).chat_model(ModelSpec(provider=provider, model="m"))
    assert str(caught.value) == refused


def test_chatgpt_needs_a_sign_in(tmp_path):
    signed_out = ModelGateway(MemoryKeys(), chatgpt=SignIn(CredentialsFile(tmp_path / "none.json")))
    with pytest.raises(RuntimeError, match="Sign in with ChatGPT in Settings › Model"):
        signed_out.chat_model(ModelSpec(provider="codex", model="gpt-x"))


def test_the_reasoning_options_come_from_what_the_provider_listed(tmp_path):
    models = gateway(tmp_path)
    assert models.reasoning_options(ModelSpec(provider="ollama", model="qwen-x")) == ["none", "enabled"]
    # Another server's model isn't the connected server's.
    assert (
        models.reasoning_options(ModelSpec(provider="ollama", model="qwen-x", base_url="http://10.0.0.2:1"))
        is None
    )
    with pytest.raises(ValueError):
        models.validate_reasoning(ModelSpec(provider="ollama", model="qwen-x", reasoning_effort="high"))


def test_every_provider_is_built_here_and_named_in_the_api():
    assert {build[0]["provider"] for build in BUILDS} == set(PROVIDERS)
    # Ids are stored in settings and typed in the API: the registry and the types agree.
    assert set(get_args(ProviderId)) == set(PROVIDERS)
    assert all(provider.id == id for id, provider in PROVIDERS.items())
    assert list(SavedSecrets.__annotations__) == list(ENV_KEYS)
    assert all(provider.key_label for provider in PROVIDERS.values() if provider.key)


def test_the_engine_takes_the_gateway_or_a_stand_in():
    # pyright checks each against the protocol; the engine is typed with it.
    models: list[ReviewModels] = [ModelGateway(MemoryKeys()), FixtureGateway(), Gateway(ScriptedModel([]))]
    assert all(
        model.reasoning_options(ModelSpec(provider="openai", model="gpt-4o")) in ([], None)
        for model in models
    )
