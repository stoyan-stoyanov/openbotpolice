"""The ChatGPT backend's models in LangChain, each review keyed to its session for the prompt cache."""

from __future__ import annotations

from typing import Any

from langchain_core.language_models import LanguageModelInput
from langchain_openai import ChatOpenAI

from ..openai_chat import with_cache_key


def _item_text(content: Any) -> str:
    """The text of one Responses input item, whatever shape it arrived in."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [str(part.get("text", "")) for part in content if isinstance(part, dict) and part.get("text")]
        return "\n".join(parts)
    return ""


class ChatCodex(ChatOpenAI):
    """`ChatOpenAI` with what the ChatGPT backend's Codex endpoint does differently: the system
    prompt goes in `instructions` (as an input item it is ignored), `store` must be false, and
    `max_output_tokens` isn't accepted."""

    def _get_request_payload(
        self, input_: LanguageModelInput, *, stop: list[str] | None = None, **kwargs: Any
    ) -> dict:
        payload = with_cache_key(super()._get_request_payload(input_, stop=stop, **kwargs))
        if key := payload.get("prompt_cache_key"):
            # Per-request headers: client defaults are shared by concurrent reviews.
            payload["extra_headers"] = {
                **(payload.get("extra_headers") or {}),
                "session-id": key,
                "thread-id": key,
            }
        payload["store"] = False
        payload.pop("max_output_tokens", None)

        items = payload.get("input")
        if isinstance(items, list):
            instructions: list[str] = []
            kept: list[Any] = []
            for item in items:
                if isinstance(item, dict) and item.get("role") in ("system", "developer"):
                    if text := _item_text(item.get("content")):
                        instructions.append(text)
                else:
                    kept.append(item)
            if instructions:
                existing = payload.get("instructions")
                if isinstance(existing, str) and existing.strip():
                    instructions.insert(0, existing)
                payload["instructions"] = "\n\n".join(instructions)
                payload["input"] = kept
        return payload
