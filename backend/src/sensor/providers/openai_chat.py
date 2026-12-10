"""LangChain's OpenAI client as each provider on the OpenAI protocol needs it.

OpenAI's own API keys each review to its session for the prompt cache. OpenRouter and the Vercel
AI Gateway report what each call cost beside its token counts, which the plain client leaves out,
and each caches Anthropic's models its own way: those cache a prompt only where the request marks
it, and Sensor's instructions, which every review of a session repeats, are worth marking.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from langchain_core.runnables import ensure_config
from langchain_openai import ChatOpenAI

from .anthropic import CACHE_POINT, mark_evidence_cache_point
from .usage import is_number

# The longest `prompt_cache_key` OpenAI takes.
CACHE_KEY_LENGTH = 64


def review_thread_id() -> str | None:
    """The session the review being sent belongs to: the engine names it as the run's `thread_id`."""
    thread = (ensure_config().get("configurable") or {}).get("thread_id")
    return str(thread) if thread else None


def with_cache_key(payload: dict) -> dict:
    """Name the session a review belongs to as its `prompt_cache_key`, so its reviews share the
    provider's cache of Sensor's instructions and no other session's do."""
    if (thread := review_thread_id()) and "prompt_cache_key" not in payload:
        fits = len(thread) <= CACHE_KEY_LENGTH
        payload["prompt_cache_key"] = thread if fits else hashlib.sha256(thread.encode()).hexdigest()
    return payload


def one_api(chat: Any) -> Any:
    """Keep a model on Chat Completions: LangChain can move a request to the Responses API, a path
    an OpenAI-compatible server may not have."""
    if chat.use_responses_api is None:
        chat.use_responses_api = False
    return chat


class ChatOpenAIDirect(ChatOpenAI):
    """OpenAI's own API."""

    def _get_request_payload(self, input_: Any, *, stop: list[str] | None = None, **kwargs: Any) -> dict:
        return with_cache_key(super()._get_request_payload(input_, stop=stop, **kwargs))


def _cost(usage: Any) -> dict[str, Any]:
    """A gateway's price for a call, which LangChain's token counts leave out."""
    cost = usage.get("cost") if isinstance(usage, dict) else None
    return {"cost": cost} if is_number(cost) else {}


class _ChatPriced(ChatOpenAI):
    """`ChatOpenAI` that keeps the price a gateway reports with each reply."""

    def _create_chat_result(self, response, generation_info=None):
        result = super()._create_chat_result(response, generation_info)
        data = response if isinstance(response, dict) else response.model_dump()
        if result.generations:
            result.generations[0].message.response_metadata.update(_cost(data.get("usage")))
        return result

    def _convert_chunk_to_generation_chunk(self, chunk, default_chunk_class, base_generation_info):
        result = super()._convert_chunk_to_generation_chunk(chunk, default_chunk_class, base_generation_info)
        if result is not None:
            result.message.response_metadata.update(_cost(chunk.get("usage")))
        return result


def mark_cache_points(messages: list[dict]) -> None:
    """Anthropic's cache breakpoints on the static instructions and shared evidence prefix."""
    for message in messages:
        if message.get("role") == "system" and isinstance(message.get("content"), str) and message["content"]:
            message["content"] = [{"type": "text", "text": message["content"], "cache_control": CACHE_POINT}]
            break
    mark_evidence_cache_point(messages)


class ChatOpenRouter(_ChatPriced):
    def _get_request_payload(self, input_, *, stop=None, **kwargs):
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        if "claude" in self.model_name.lower() and payload.get("messages"):
            mark_cache_points(payload["messages"])
        if (thread := review_thread_id()) and self.openai_api_key:
            # OpenRouter keeps one session's requests on one host, where its cache is. Scoped to the
            # session and the key; neither is sent as written.
            session = hmac.new(
                self.openai_api_key.get_secret_value().encode(),
                f"sensor:openrouter:{thread}".encode(),
                hashlib.sha256,
            ).hexdigest()
            payload["extra_body"] = {**(payload.get("extra_body") or {}), "session_id": session}
        return payload


class ChatVercel(_ChatPriced):
    def _get_request_payload(self, input_, *, stop=None, **kwargs):
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        # Vercel places Anthropic's cache breakpoints itself when asked, and leaves models that
        # cache on their own untouched.
        extra = payload.get("extra_body") or {}
        payload["extra_body"] = {**extra, "providerOptions": {"gateway": {"caching": "auto"}}}
        return payload
