"""The ChatGPT sign-in: its transport, the sign-in flow, refreshing and its errors. Synthetic tokens;
the only server is the sign-in's own listener on this computer."""

from __future__ import annotations

import asyncio
import json
import socket
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from sensor.providers.chatgpt import (
    BASE_URL,
    Credentials,
    CredentialsFile,
    SignIn,
    SignInError,
    signin,
    subscription_limit,
)
from sensor.providers.chatgpt.catalogue import FALLBACK_MODELS, list_models, parse_models

CURRENT = Credentials("synthetic-access", "synthetic-refresh", time.time() + 3600, "acct-1", "a@example.com")


def signed_in(tmp_path: Path, credentials: Credentials = CURRENT) -> SignIn:
    store = CredentialsFile(tmp_path / "codex-auth.json")
    store.save(credentials)
    return SignIn(store)


class Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


async def through_transport(monkeypatch, tmp_path, chunks: list[bytes]) -> tuple[bytes, httpx.Request]:
    """What a review reads back when the ChatGPT backend sends `chunks`, and what it was sent."""
    sent: list[httpx.Request] = []

    async def network(self, request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, stream=Chunks(chunks))

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", network)
    _, client = signed_in(tmp_path).http_clients
    async with client:
        response = await client.post(f"{BASE_URL}/responses", content=b"{}")
    return response.content, sent[0]


async def test_a_stream_comes_through_byte_for_byte_and_signed_in(monkeypatch, tmp_path):
    stream = (
        b"event: response.output_text.delta\r\n"
        b'data: {"type":"response.output_text.delta","delta":"caf\xc3\xa9"}\r\n\r\n'
        b": keep-alive\n"
        b"data: [DONE]\n"
        b'{"error": {"message": "a plain body without a final newline"}}'
    )
    # Split at every seventh byte, inside lines and inside a character.
    content, request = await through_transport(
        monkeypatch, tmp_path, [stream[i : i + 7] for i in range(0, len(stream), 7)]
    )
    assert content == stream
    assert request.headers["authorization"] == "Bearer synthetic-access"
    assert request.headers["chatgpt-account-id"] == "acct-1"
    assert request.headers["originator"] == "sensor"


@pytest.mark.parametrize(
    ("event", "error"),
    [
        (
            {
                "type": "response.failed",
                "response": {"error": {"code": "rate_limit", "message": "Slow down"}},
            },
            {"code": "rate_limit", "message": "Slow down"},
        ),
        (
            {"type": "response.failed", "response": {}},
            {"code": "server_error", "message": "The model's response failed."},
        ),
        (
            {"type": "error", "code": "context_length_exceeded", "message": "Too long"},
            {"code": "context_length_exceeded", "message": "Too long"},
        ),
    ],
)
async def test_a_failed_response_becomes_an_error_the_sdk_raises(monkeypatch, tmp_path, event, error):
    line = b"data: " + json.dumps(event).encode()
    # The event arrives in two network chunks.
    content, _ = await through_transport(monkeypatch, tmp_path, [line[:10], line[10:] + b"\n\n"])
    first, rest = content.split(b"\n", 1)
    assert json.loads(first.removeprefix(b"data: ")) == {**event, "error": error}
    assert rest == b"\n"


async def test_an_event_that_already_has_an_error_is_left_alone(monkeypatch, tmp_path):
    line = b'data: {"type": "error", "error": {"code": "x", "message": "y"}}\n'
    content, _ = await through_transport(monkeypatch, tmp_path, [line])
    assert content == line


def test_credentials_go_only_to_the_chatgpt_backend(monkeypatch, tmp_path):
    def network(self, request):
        raise AssertionError("nothing is sent")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", network)
    client, _ = signed_in(tmp_path).http_clients
    with client:
        response = client.get("https://example.com/steal")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "codex_local_auth"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


async def test_a_sign_in_finishes_only_with_the_state_it_started_with(monkeypatch, tmp_path):
    port = free_port()
    monkeypatch.setattr(signin, "CALLBACK_PORT", port)
    exchanged: list[str] = []

    def exchange(code: str, verifier: str) -> Credentials:
        exchanged.append(code)
        return CURRENT

    monkeypatch.setattr(signin, "exchange_code", exchange)
    auth = SignIn(CredentialsFile(tmp_path / "codex-auth.json"))
    url = await auth.begin_login()
    state = parse_qs(urlparse(url).query)["state"][0]
    callback = f"http://127.0.0.1:{port}/auth/callback"
    async with httpx.AsyncClient(trust_env=False) as browser:
        forged = await browser.get(callback, params={"code": "theirs", "state": "forged"})
        assert forged.status_code == 400
        assert auth.status()["signing_in"] and not auth.status()["error"]
        answered = await browser.get(callback, params={"code": "ours", "state": state})
        assert answered.status_code == 200
    for _ in range(100):
        if auth.status()["connected"]:
            break
        await asyncio.sleep(0.02)
    assert exchanged == ["ours"]
    assert auth.status()["connected"] and not auth.status()["signing_in"]
    await auth.cancel_login()


def token_endpoint(monkeypatch, answer) -> list[dict[str, list[str]]]:
    """OpenAI's token endpoint, answered by `answer`; returns the forms it was sent."""
    forms: list[dict[str, list[str]]] = []
    real = httpx.Client

    def handle(request: httpx.Request) -> httpx.Response:
        forms.append(parse_qs(request.content.decode()))
        return answer(request)

    monkeypatch.setattr(
        httpx, "Client", lambda **kwargs: real(transport=httpx.MockTransport(handle), **kwargs)
    )
    return forms


def test_a_refresh_keeps_the_refresh_token_and_account_openai_leaves_out(monkeypatch, tmp_path):
    forms = token_endpoint(
        monkeypatch, lambda _: httpx.Response(200, json={"access_token": "new-access", "expires_in": 600})
    )
    auth = signed_in(
        tmp_path, Credentials("old-access", "old-refresh", time.time(), "acct-1", "a@example.com")
    )
    assert auth.fresh_credentials().access == "new-access"
    assert forms[0]["grant_type"] == ["refresh_token"] and forms[0]["refresh_token"] == ["old-refresh"]
    saved = CredentialsFile(tmp_path / "codex-auth.json").load()
    assert saved is not None
    assert (saved.access, saved.refresh, saved.account_id, saved.email) == (
        "new-access",
        "old-refresh",
        "acct-1",
        "a@example.com",
    )
    assert saved.expires_at > time.time() + 500
    # A current token isn't refreshed again.
    assert auth.fresh_credentials().access == "new-access" and len(forms) == 1


def test_a_refused_refresh_asks_to_sign_in_again(monkeypatch, tmp_path):
    token_endpoint(monkeypatch, lambda _: httpx.Response(400, json={"error": "invalid_grant"}))
    auth = signed_in(tmp_path, Credentials("old-access", "old-refresh", time.time(), "acct-1"))
    with pytest.raises(SignInError, match="Sign in again in Settings › Model"):
        auth.fresh_credentials()


@pytest.mark.parametrize(
    ("body", "said"),
    [
        (
            {"error": {"code": "usage_limit_reached", "plan_type": "plus", "resets_at": "{soon}"}},
            "You have hit your ChatGPT usage limit (plus plan). It resets in about 5 minutes.",
        ),
        ({"error": {"code": "rate_limit_exceeded"}}, "You have hit your ChatGPT usage limit."),
        (
            {"error": {"code": "usage_not_included", "plan_type": "plus"}},
            "This model is not included in your ChatGPT Plus plan. Pick another model in Settings › Model.",
        ),
        (
            {"error": {"code": "usage_not_included"}},
            "This model is not included in your ChatGPT plan. Pick another model in Settings › Model.",
        ),
        ({"error": {"code": "server_error"}}, ""),
    ],
)
def test_a_subscription_limit_is_said_plainly(body, said):
    text = json.dumps(body).replace('"{soon}"', str(time.time() + 300))
    assert subscription_limit(Exception(f"Error code: 429 - {text}")) == said


def test_the_catalogue_lists_what_the_picker_should_show():
    payload = {
        "models": [
            {"slug": "gpt-late", "display_name": "GPT Late", "visibility": "list", "priority": 5},
            {
                "slug": "gpt-first",
                "visibility": "list",
                "priority": 1,
                "description": "Fast",
                "supported_reasoning_levels": [{"effort": "low"}, {"effort": "ultra"}, "high"],
            },
            {"slug": "codex-auto-review", "visibility": "hide", "priority": 0},
            {"display_name": "No slug", "visibility": "list"},
            "not a model",
        ]
    }
    assert parse_models(payload) == [
        {"id": "gpt-first", "name": "gpt-first", "description": "Fast", "reasoning_efforts": ["low", "high"]},
        {"id": "gpt-late", "name": "GPT Late", "description": "", "reasoning_efforts": None},
    ]
    assert parse_models({"models": "nope"}) == []


async def test_the_catalogue_is_asked_of_the_account_through_the_sign_in(monkeypatch, tmp_path):
    answers = [
        httpx.Response(200, json={"models": [{"slug": "gpt-x", "visibility": "list"}]}),
        httpx.Response(500),
    ]

    async def network(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/backend-api/codex/models"
        assert request.headers["authorization"] == "Bearer synthetic-access"
        return answers.pop(0)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", network)
    sign_in = signed_in(tmp_path)
    assert await list_models(sign_in) == [
        {"id": "gpt-x", "name": "gpt-x", "description": "", "reasoning_efforts": None}
    ]
    # Unreachable, it offers a short list to type beside; signed out, nothing.
    assert await list_models(sign_in) == FALLBACK_MODELS
    assert await list_models(SignIn(CredentialsFile(tmp_path / "none.json"))) == []
    # One pair of clients for the sign-in, however many reviews build a model.
    assert sign_in.http_clients is sign_in.http_clients
