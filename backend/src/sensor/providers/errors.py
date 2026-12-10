"""Reading a failed model call, whichever SDK raised it, and the words for what every provider's
failures have in common. A provider's own words come first: `describe_provider_error`."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import urlparse

import httpx
import httpx2

# How much of an upstream provider's raw answer a sentence quotes.
RAW_QUOTE = 200


def causes(error: BaseException) -> Iterator[BaseException]:
    """The error and what led to it, each once: an SDK wraps the error that says what went wrong."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _google_error(error: BaseException) -> Any:
    """Gemini's SDK error, which LangChain's Gemini model keeps as the cause of its own."""
    from google.genai.errors import APIError

    return next((item for item in (error, error.__cause__) if isinstance(item, APIError)), None)


def status_code(error: BaseException) -> int | None:
    """The HTTP status of a provider error. Google's SDK calls it `code`."""
    google = _google_error(error)
    return google.code if google is not None else getattr(error, "status_code", None)


def error_host(error: BaseException) -> str:
    """The host of the request that failed, or "" when the error carries none."""
    error = _google_error(error) or error
    try:
        request = getattr(error, "request", None)
        if request is None:
            request = getattr(getattr(error, "response", None), "request", None)
        return urlparse(str(getattr(request, "url", ""))).hostname or ""
    except (ValueError, RuntimeError):
        return ""


def body(error: BaseException) -> dict[str, Any]:
    """The JSON the provider answered with, where the SDK kept it."""
    value = getattr(error, "body", None)
    return value if isinstance(value, dict) else {}


def metadata(error: BaseException) -> dict[str, Any]:
    """What OpenRouter says about the upstream provider behind a failure."""
    value = body(error).get("metadata")
    return value if isinstance(value, dict) else {}


def _message(error: BaseException) -> str:
    """What the provider said went wrong."""
    if (google := _google_error(error)) is not None:
        return str(google.message or "")
    answer = body(error)
    message = answer.get("message")
    # Anthropic nests it: {"type": "error", "error": {"type": ..., "message": ...}}.
    if not message and isinstance(answer.get("error"), dict):
        message = answer["error"].get("message")
    return str(message or "")


def describe_failure(error: BaseException, provider: str) -> str:
    """The words for a failure any provider can have; `provider` names the one it came from."""
    if isinstance(error, TimeoutError):
        return "The model didn't answer in time. Try again when the provider is responding."
    status = status_code(error)
    if status == 429:
        return (
            f"{provider} account has hit its rate limit. Check its quota and billing, or wait and try again."
        )
    if status in {401, 403}:
        return f"{provider} rejected the API key or its permissions. Check it in Settings › Model."
    # The SDKs wrap it as a connection error.
    if any(isinstance(cause, httpx.DecodingError | httpx2.DecodingError) for cause in causes(error)):
        # The raw text is a zlib complaint about header bytes. True, and no use to anyone.
        return (
            "The provider sent a reply this app could not read — it arrived marked as compressed "
            "but was not. That is usually a blip; try again. If it keeps happening, a VPN or "
            "proxy between you and the provider is the usual cause."
        )
    detail = _message(error) or str(error) or "the provider did not return a response"
    # "Provider returned error" is what OpenRouter says when the upstream model refused; the
    # reason is in the metadata, and without it the run records a sentence with no cause in it.
    upstream = metadata(error)
    if (kind := upstream.get("error_type")) and "returned error" in detail.casefold():
        detail = f"{detail} ({str(kind).replace('_', ' ')})"
    if (raw := upstream.get("raw")) and str(raw)[:RAW_QUOTE] not in detail:
        detail = f"{detail} — {str(raw)[:RAW_QUOTE]}"
    return f"The selected model could not complete this request: {detail}"
