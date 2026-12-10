"""Each provider's model list, read from synthetic answers shaped as the provider's own."""

from __future__ import annotations

import json

import httpx
from langchain_google_genai.data import _profiles

from sensor.providers import anthropic, gemini, openrouter, vercel
from sensor.providers.catalogue import as_listed
from sensor.providers.ollama import discover_models


def option(id: str, name: str, **fields):
    return {
        "id": id,
        "name": name,
        "description": "",
        "context_length": 0,
        "input_modalities": [],
        "output_modalities": [],
        "supported_parameters": [],
        "pricing": {},
        "reasoning_efforts": None,
        **fields,
    }


def dumped(options):
    return as_listed(options)


def test_openrouter_lists_models_that_call_tools_and_write_text():
    payload = {
        "data": [
            {
                "id": "vendor/b-model",
                "name": "B Model",
                "description": "Big",
                "context_length": 128000,
                "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
                "supported_parameters": ["tools", "reasoning"],
                "pricing": {"prompt": "0.000001", "completion": "0.000002", "image": None},
                "reasoning": {"supported_efforts": ["high", "none", "low"], "mandatory": True},
            },
            {"id": "vendor/a-model", "name": "a model", "supported_parameters": ["tools"]},
            {
                "id": "vendor/every-effort",
                "name": "C",
                "supported_parameters": ["tools"],
                "reasoning": {"supported_efforts": None},
            },
            {"id": "vendor/unsaid", "name": "D", "supported_parameters": ["tools", "reasoning"]},
            {"id": "vendor/no-tools", "supported_parameters": ["temperature"]},
            {
                "id": "vendor/pictures",
                "supported_parameters": ["tools"],
                "architecture": {"output_modalities": ["image"]},
            },
            {"id": " ", "supported_parameters": ["tools"]},
        ]
    }
    assert dumped(openrouter.parse_models(payload)) == [
        option("vendor/a-model", "a model", supported_parameters=["tools"], reasoning_efforts=[]),
        option(
            "vendor/b-model",
            "B Model",
            description="Big",
            context_length=128000,
            input_modalities=["text", "image"],
            output_modalities=["text"],
            supported_parameters=["tools", "reasoning"],
            pricing={"prompt": "0.000001", "completion": "0.000002"},
            reasoning_efforts=["low", "high"],
        ),
        option(
            "vendor/every-effort",
            "C",
            supported_parameters=["tools"],
            reasoning_efforts=["none", "minimal", "low", "medium", "high", "xhigh", "max"],
        ),
        option("vendor/unsaid", "D", supported_parameters=["tools", "reasoning"]),
    ]


def test_vercel_lists_language_models():
    payload = {
        "data": [
            {
                "id": "openai/gpt-x",
                "name": "GPT X",
                "type": "language",
                "context_window": 400000,
                "pricing": {"input": "0.000001", "output": None},
                "reasoning_options": [
                    {"type": "effort", "values": ["low", "high", "ultra"]},
                    {"type": "toggle"},
                ],
            },
            {"id": "vendor/embed", "type": "embedding"},
            {"id": "vendor/plain", "name": "Plain", "description": "No type"},
        ]
    }
    text = {"input_modalities": ["text"], "output_modalities": ["text"], "supported_parameters": ["tools"]}
    assert dumped(vercel.parse_models(payload)) == [
        option(
            "openai/gpt-x",
            "GPT X",
            context_length=400000,
            pricing={"input": "0.000001"},
            reasoning_efforts=["none", "enabled", "low", "high"],
            **text,
        ),
        option("vendor/plain", "Plain", description="No type", **text),
    ]


def test_anthropic_lists_each_model_with_its_effort_levels():
    raw = [
        {
            "id": "claude-x",
            "display_name": "Claude X",
            "max_input_tokens": 200000,
            "max_tokens": 64000,
            "capabilities": {
                "effort": {
                    "supported": True,
                    "low": {"supported": True},
                    "high": {"supported": True},
                    "max": {"supported": False},
                },
                "thinking": {"types": {"adaptive": {"supported": True}}},
            },
        },
        {
            "id": "claude-haiku",
            "display_name": "Claude Haiku",
            "capabilities": {"effort": {"supported": False}},
        },
        {"id": "claude-old"},
        {"id": ""},
    ]
    claude = {
        "input_modalities": ["text", "image"],
        "output_modalities": ["text"],
        "supported_parameters": ["tools"],
    }
    assert dumped(anthropic.parse_models(raw)) == [
        option(
            "claude-x",
            "Claude X",
            context_length=200000,
            reasoning_efforts=["low", "high"],
            max_output_tokens=64000,
            **claude,
        ),
        option("claude-haiku", "Claude Haiku", reasoning_efforts=[], max_output_tokens=None, **claude),
        option("claude-old", "claude-old", max_output_tokens=None, **claude),
    ]


def test_gemini_lists_text_models_that_call_tools(monkeypatch):
    monkeypatch.setattr(
        _profiles,
        "_PROFILES",
        {
            "gemini-x-pro": {"reasoning_effort_levels": ["high", "ultra", "low"]},
            "gemini-x-quiet": {"tool_calling": False},
        },
    )
    generate = {"supported_actions": ["generateContent", "countTokens"]}
    raw = [
        {
            "name": "models/gemini-x-pro",
            "display_name": "Gemini X Pro",
            "description": "Pro",
            "input_token_limit": 1048576,
            "output_token_limit": 65536,
            "thinking": True,
            **generate,
        },
        {"name": "models/gemini-x-flash", "display_name": "Gemini X Flash", "thinking": False, **generate},
        {"name": "models/gemini-x-new", "display_name": "a new one", **generate},
        {"name": "models/gemini-x-tts", "display_name": "Speech", **generate},
        {"name": "models/gemini-x-quiet", "display_name": "No tools", **generate},
        {"name": "models/gemma-x", "display_name": "Gemma", **generate},
        {"name": "models/gemini-x-embedder", "display_name": "Embeds", "supported_actions": ["embedContent"]},
    ]
    reads = {
        "input_modalities": ["text", "image"],
        "output_modalities": ["text"],
        "supported_parameters": ["tools"],
    }
    assert dumped(gemini.parse_models(raw)) == [
        option("gemini-x-new", "a new one", max_output_tokens=None, **reads),
        option("gemini-x-flash", "Gemini X Flash", reasoning_efforts=[], max_output_tokens=None, **reads),
        option(
            "gemini-x-pro",
            "Gemini X Pro",
            description="Pro",
            context_length=1048576,
            reasoning_efforts=["low", "high"],
            max_output_tokens=65536,
            **reads,
        ),
    ]


async def test_ollama_lists_each_model_with_what_it_can_do(monkeypatch):
    def server(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith("http://127.0.0.1:11434/api/")
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": "qwen-x:8b", "size": 5}, {"name": "gpt-oss:20b"}]}
            )
        thinks = json.loads(request.content)["model"].startswith("qwen")
        return httpx.Response(
            200,
            json={
                "capabilities": ["completion", "thinking"] if thinks else ["completion"],
                "model_info": {"general.architecture": "x", "x.context_length": 40960 if thinks else 131072},
            },
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kwargs: real(transport=httpx.MockTransport(server), **kwargs)
    )
    assert await discover_models("http://127.0.0.1:11434") == [
        {
            "id": "gpt-oss:20b",
            "name": "gpt-oss:20b",
            "capabilities": ["completion"],
            "context_length": 131072,
            "size": 0,
            "description": "Ollama · gpt-oss:20b",
        },
        {
            "id": "qwen-x:8b",
            "name": "qwen-x:8b",
            "capabilities": ["completion", "thinking"],
            "context_length": 40960,
            "size": 5,
            "description": "Ollama · qwen-x:8b",
        },
    ]
