"""What a review sends OpenRouter and the Vercel AI Gateway, read off the wire: no real key or
network."""

from __future__ import annotations

import json
from typing import cast

import httpx2
import openai
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables.config import set_config_context
from langchain_core.runnables.utils import coro_with_context
from langchain_openai import ChatOpenAI

from sensor.model_spec import ModelSpec
from sensor.providers.api_keys import MemoryKeys
from sensor.providers.gateway import ModelGateway
from sensor.providers.usage import message_usage
from sensor.review import OUTPUT_CEILING, REASONING_BUDGET, TASK_MARKER, call_limits

KEYS = {
    "openrouter_api_key": "sk-or-synthetic",
    "vercel_api_key": "vck-synthetic",
    "anthropic_api_key": "sk-ant-synthetic",
}


async def review(spec: ModelSpec, sent: list[dict], *, prompt: str = "Review", **limits) -> BaseMessage:
    """One review's call, as the engine makes it for a session; `sent` gets the request's body."""

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200,
            json={
                "id": "r1",
                "object": "chat.completion",
                "created": 0,
                "model": spec.model,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": '{"findings": []}'},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "cost": 0.0012},
            },
        )

    keys = MemoryKeys()
    keys.values.update(KEYS)
    chat = cast(ChatOpenAI, ModelGateway(keys).chat_model(spec))
    client = openai.AsyncOpenAI(
        api_key="synthetic",
        base_url=chat.openai_api_base,
        http_client=openai.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(answer)),
    )
    chat.root_async_client, chat.async_client = client, client.chat.completions
    messages = [SystemMessage(content="Instructions"), HumanMessage(content=prompt)]
    with set_config_context({"configurable": {"thread_id": "sensor-claude:s1"}}) as context:
        return await coro_with_context(chat.ainvoke(messages, **limits), context)


async def test_a_review_asks_openrouter_for_a_reasoning_budget_beside_its_session():
    sent: list[dict] = []
    spec = ModelSpec(provider="openrouter", model="vendor/reviewer")
    # Unbounded, a reasoning model on a large turn can think until its output limit and answer
    # nothing; the budget must reach OpenRouter without losing the session's route.
    reply = await review(spec, sent, **call_limits(spec))
    [body] = sent
    assert body["reasoning"] == {"max_tokens": REASONING_BUDGET}
    assert OUTPUT_CEILING in (body.get("max_tokens"), body.get("max_completion_tokens"))
    assert len(body["session_id"]) == 64
    assert body["messages"][0] == {"role": "system", "content": "Instructions"}
    assert message_usage(reply)["cost"] == 0.0012

    # A reasoning effort chosen for the model replaces both; a retry turns reasoning off only
    # where the model list says the model can answer without it.
    assert call_limits(spec.model_copy(update={"reasoning_effort": "low"})) == {}
    assert call_limits(spec, retry=True, efforts=["high", "none"])["extra_body"] == {
        "reasoning": {"enabled": False}
    }
    assert call_limits(spec, retry=True, efforts=["high", "low"]) == call_limits(spec)


async def test_a_claude_model_on_openrouter_caches_the_instructions_and_evidence_prefix():
    sent: list[dict] = []
    prompt = f"## Request\nFix it\n\n## Diff\n+x = 1{TASK_MARKER}Look for bugs."
    await review(ModelSpec(provider="openrouter", model="anthropic/claude-x"), sent, prompt=prompt)
    [body] = sent
    assert body["messages"][0] == {
        "role": "system",
        "content": [{"type": "text", "text": "Instructions", "cache_control": {"type": "ephemeral"}}],
    }
    assert body["messages"][1] == {
        "role": "user",
        "content": [
            {
                "type": "text",
                "text": "## Request\nFix it\n\n## Diff\n+x = 1",
                "cache_control": {"type": "ephemeral"},
            },
            {"type": "text", "text": f"{TASK_MARKER}Look for bugs."},
        ],
    }


def test_direct_anthropic_caches_system_and_evidence_prefix():
    keys = MemoryKeys()
    keys.values.update(KEYS)
    chat = ModelGateway(keys).chat_model(ModelSpec(provider="anthropic", model="claude-sonnet-4-6"))
    messages = [
        SystemMessage(content="Instructions"),
        HumanMessage(content=f"## Request\nFix it\n\n## Diff\n+x = 1{TASK_MARKER}Look for bugs."),
    ]
    payload = chat._get_request_payload(messages)  # type: ignore[attr-defined]
    assert payload["system"] == [
        {"type": "text", "text": "Instructions", "cache_control": {"type": "ephemeral"}}
    ]
    assert payload["messages"] == [
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": "## Request\nFix it\n\n## Diff\n+x = 1",
                    "cache_control": {"type": "ephemeral"},
                },
                {"type": "text", "text": f"{TASK_MARKER}Look for bugs."},
            ],
        }
    ]


async def test_vercel_is_asked_to_cache_and_reports_the_price():
    sent: list[dict] = []
    reply = await review(ModelSpec(provider="vercel", model="anthropic/claude-x"), sent)
    [body] = sent
    assert body["providerOptions"] == {"gateway": {"caching": "auto"}}
    # Vercel places Anthropic's breakpoints itself, and nothing names the session to it.
    assert body["messages"][0] == {"role": "system", "content": "Instructions"}
    assert "session_id" not in body
    assert message_usage(reply)["cost"] == 0.0012
