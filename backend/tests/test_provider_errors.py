"""A failed model call, said so a person can act on it: synthetic errors shaped as each SDK raises them."""

from __future__ import annotations

import anthropic
import httpx2
import openai
import pytest
from google.genai.errors import ClientError
from ollama import ResponseError

from sensor.providers import describe_provider_error
from sensor.providers.chatgpt import SignInError


def response(status: int, url: str) -> httpx2.Response:
    return httpx2.Response(status, request=httpx2.Request("POST", url))


def openai_error(status: int, url: str, body: object = None) -> openai.APIStatusError:
    return openai.APIStatusError("Error code", response=response(status, url), body=body)


OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
CHATGPT = "https://chatgpt.com/backend-api/codex/responses"

CASES = [
    (
        "openrouter shared pool",
        openai_error(
            429,
            OPENROUTER,
            {
                "message": "Rate limited",
                "metadata": {"limit_source": "upstream_provider_shared_pool", "provider_name": "Luna"},
            },
        ),
        "This model is temporarily rate-limited upstream (Luna). Every provider for it is busy right now — "
        "wait a moment and try again, pick another model in Settings, or add your own provider key on OpenRouter.",
    ),
    (
        "openrouter's own limit",
        openai_error(429, OPENROUTER, {"message": "Rate limited"}),
        "Your OpenRouter account has hit its rate limit. Wait for it to reset, or add credit or your own provider key on OpenRouter.",
    ),
    (
        "openai's limit",
        openai_error(429, "https://api.openai.com/v1/chat/completions", {"code": "rate_limit_exceeded"}),
        "OpenAI account has hit its rate limit. Check its quota and billing, or wait and try again.",
    ),
    (
        "vercel key",
        openai_error(403, "https://ai-gateway.vercel.sh/v1/chat/completions"),
        "Vercel AI Gateway rejected the API key or its permissions. Check it in Settings › Model.",
    ),
    (
        "anthropic key",
        anthropic.AuthenticationError(
            "Error code: 401",
            response=response(401, "https://api.anthropic.com/v1/messages"),
            body={"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}},
        ),
        "Anthropic rejected the API key or its permissions. Check it in Settings › Model.",
    ),
    (
        "anthropic's message",
        anthropic.BadRequestError(
            "Error code: 400",
            response=response(400, "https://api.anthropic.com/v1/messages"),
            body={
                "type": "error",
                "error": {"type": "invalid_request_error", "message": "prompt is too long"},
            },
        ),
        "The selected model could not complete this request: prompt is too long",
    ),
    (
        "gemini's message",
        ClientError(
            400, {"error": {"code": 400, "message": "Invalid thinking level", "status": "INVALID_ARGUMENT"}}
        ),
        "The selected model could not complete this request: Invalid thinking level",
    ),
    (
        "upstream refusal",
        openai_error(
            502,
            OPENROUTER,
            {
                "message": "Provider returned error",
                "metadata": {"error_type": "content_filter", "raw": "blocked"},
            },
        ),
        "The selected model could not complete this request: Provider returned error (content filter) — blocked",
    ),
    (
        "sign-in",
        SignInError("ChatGPT was signed out. Sign in again in Settings › Model."),
        "ChatGPT was signed out. Sign in again in Settings › Model.",
    ),
    (
        "sign-in in the transport",
        openai_error(
            401, CHATGPT, {"error": {"code": "codex_local_auth", "message": "Sign in with ChatGPT first"}}
        ),
        "Sign in with ChatGPT first",
    ),
    (
        "chatgpt sign-in turned down",
        openai_error(401, CHATGPT, {"error": {"code": "token_expired"}}),
        "ChatGPT turned down the sign-in. Sign in again in Settings › Model.",
    ),
    (
        "ollama model missing",
        ResponseError('{"error": "model not found"}', 404),
        "This model is not installed in Ollama. Download it in Ollama, then refresh it in Settings › Model.",
    ),
    ("ollama refused", ResponseError("out of memory", 500), "Ollama could not run this model: out of memory"),
    (
        "ollama down",
        ConnectionError(
            "Failed to connect to Ollama. Please check that Ollama is downloaded, running and accessible."
        ),
        "Could not connect to Ollama. Start Ollama and check its server address in Settings › Model.",
    ),
    (
        "nothing said",
        RuntimeError(),
        "The selected model could not complete this request: the provider did not return a response",
    ),
]


@pytest.mark.parametrize(("error", "said"), [case[1:] for case in CASES], ids=[case[0] for case in CASES])
def test_an_error_is_said_in_the_providers_words(error, said):
    assert describe_provider_error(error) == said


def test_a_chatgpt_usage_limit_names_the_subscription_not_a_key():
    error = openai.RateLimitError(
        "Error code: 429",
        response=httpx2.Response(
            429,
            request=httpx2.Request("POST", CHATGPT),
            json={"error": {"code": "usage_limit_reached", "plan_type": "pro"}},
        ),
        body={"error": {"code": "usage_limit_reached", "plan_type": "pro"}},
    )
    assert describe_provider_error(error) == "You have hit your ChatGPT usage limit (pro plan)."


def test_a_timeout_says_what_happened():
    said = describe_provider_error(TimeoutError())
    assert said == "The model didn't answer in time. Try again when the provider is responding."


async def test_a_reply_marked_compressed_that_isnt_is_said_plainly():
    """The SDK wraps the decoding error as a connection error; the cause says what happened."""

    def answer(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            headers={"content-encoding": "gzip", "content-type": "application/json"},
            content=b'{"not": "gzip"}',
        )

    client = openai.AsyncOpenAI(
        api_key="sk-synthetic",
        base_url="http://127.0.0.1:9/v1",
        max_retries=0,
        http_client=openai.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(answer)),
    )
    with pytest.raises(openai.APIConnectionError) as caught:
        await client.chat.completions.create(model="m", messages=[{"role": "user", "content": "hi"}])
    assert describe_provider_error(caught.value).startswith(
        "The provider sent a reply this app could not read — it arrived marked as compressed but was not."
    )
