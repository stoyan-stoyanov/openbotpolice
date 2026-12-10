"""Reasoning settings: what each provider offers, what a request sends for each, and what's refused."""

from __future__ import annotations

import pytest

from sensor.providers import PROVIDERS, anthropic, openrouter, vercel
from sensor.providers.chatgpt import catalogue


def catalogue_efforts(provider, raw):
    lists = {"codex": catalogue, "openrouter": openrouter, "vercel": vercel, "anthropic": anthropic}
    return lists[provider].efforts(raw)


def reasoning_efforts(provider, model, known):
    return PROVIDERS[provider].efforts(model, known)


def reasoning_kwargs(provider, effort):
    return PROVIDERS[provider].reasoning_kwargs(effort)


def validate_reasoning(provider, model, effort, known):
    PROVIDERS[provider].validate_effort(model, effort, known)


EVERY_GATEWAY_EFFORT = ["none", "minimal", "low", "medium", "high", "xhigh", "max"]


@pytest.mark.parametrize(
    ("provider", "raw", "efforts"),
    [
        (
            "codex",
            {"supported_reasoning_levels": [{"effort": "high"}, "low", {"effort": "ultra"}]},
            ["low", "high"],
        ),
        ("codex", {}, None),
        ("openrouter", {"reasoning": {"supported_efforts": ["high", "none"]}}, ["none", "high"]),
        ("openrouter", {"reasoning": {"supported_efforts": ["high", "none"], "mandatory": True}}, ["high"]),
        ("openrouter", {"reasoning": {"supported_efforts": None}}, EVERY_GATEWAY_EFFORT),
        ("openrouter", {"reasoning": {}}, []),
        ("openrouter", {"supported_parameters": ["reasoning"]}, None),
        ("openrouter", {"supported_parameters": ["tools"]}, []),
        (
            "vercel",
            {"reasoning_options": [{"type": "effort", "values": ["max", "low", "ultra"]}]},
            ["low", "max"],
        ),
        ("vercel", {"reasoning_options": [{"type": "toggle"}]}, ["none", "enabled"]),
        ("vercel", {}, None),
        (
            "anthropic",
            {
                "capabilities": {
                    "effort": {"supported": True, "xhigh": {"supported": True}, "low": {"supported": True}}
                }
            },
            ["low", "xhigh"],
        ),
        ("anthropic", {"capabilities": {"effort": {"supported": False, "low": {"supported": True}}}}, []),
        ("anthropic", {"capabilities": {}}, None),
    ],
)
def test_a_catalogue_says_which_efforts_a_model_takes(provider, raw, efforts):
    assert catalogue_efforts(provider, raw) == efforts


@pytest.mark.parametrize(
    ("provider", "model", "known", "efforts"),
    [
        ("openrouter", "vendor/model", {"reasoning_efforts": ["low"]}, ["low"]),
        ("openrouter", "vendor/model", {}, None),
        ("openai", "gpt-4o", {}, []),
        ("codex", "o1-mini", {}, []),
        ("openai-compatible", "gpt-3.5-turbo", {}, []),
        ("openai", "gpt-6", {}, None),
        ("openrouter", "gpt-4o", {}, None),
        ("ollama", "library/gpt-oss:20b", {}, ["low", "medium", "high"]),
        ("ollama", "qwen-x", {"capabilities": ["completion", "thinking"]}, ["none", "enabled"]),
        ("ollama", "llama-x", {"capabilities": ["completion"]}, []),
        ("ollama", "llama-x", {}, None),
        ("gemini", "gemini-x", {"reasoning_efforts": []}, []),
    ],
)
def test_a_model_without_a_catalogue_entry_gets_its_familys_efforts(provider, model, known, efforts):
    assert reasoning_efforts(provider, model, known) == efforts


@pytest.mark.parametrize(
    ("provider", "effort", "sent"),
    [
        ("openai", None, {}),
        ("openai", "high", {"reasoning_effort": "high"}),
        ("openai-compatible", "low", {"reasoning_effort": "low"}),
        ("openrouter", "none", {"extra_body": {"reasoning": {"enabled": False}}}),
        ("openrouter", "enabled", {"extra_body": {"reasoning": {"enabled": True}}}),
        ("vercel", "high", {"extra_body": {"reasoning": {"effort": "high"}}}),
        ("codex", "xhigh", {"reasoning": {"effort": "xhigh"}}),
        ("anthropic", "max", {"output_config": {"effort": "max"}}),
        ("anthropic", "minimal", {}),
        ("gemini", "minimal", {"thinking_level": "minimal"}),
        ("gemini", "xhigh", {}),
        ("ollama", "none", {"reasoning": False}),
        ("ollama", "enabled", {"reasoning": True}),
        ("ollama", "high", {"reasoning": "high"}),
    ],
)
def test_a_request_sends_the_effort_in_its_providers_terms(provider, effort, sent):
    assert reasoning_kwargs(provider, effort) == sent


@pytest.mark.parametrize(
    ("provider", "effort", "known", "refused"),
    [
        ("openai", None, {}, None),
        ("openrouter", "enabled", {}, None),
        ("ollama", "none", {"capabilities": ["thinking"]}, None),
        (
            "openai",
            "high",
            {"reasoning_efforts": ["low", "medium"]},
            "m does not support reasoning setting 'high'. Choose low, medium.",
        ),
        (
            "anthropic",
            "low",
            {"reasoning_efforts": []},
            "m does not support reasoning setting 'low'. Choose provider default.",
        ),
        ("openai", "turbo", {}, "m does not support reasoning setting 'turbo'. Choose provider default."),
        (
            "openai",
            "enabled",
            {},
            "This provider needs a reasoning effort level rather than an on/off setting.",
        ),
        (
            "codex",
            "enabled",
            {},
            "This provider needs a reasoning effort level rather than an on/off setting.",
        ),
    ],
)
def test_an_effort_the_model_doesnt_take_is_refused(provider, effort, known, refused):
    if refused is None:
        validate_reasoning(provider, "m", effort, known)
    else:
        with pytest.raises(ValueError) as caught:
            validate_reasoning(provider, "m", effort, known)
        assert str(caught.value) == refused
