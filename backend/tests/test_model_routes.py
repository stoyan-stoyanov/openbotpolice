"""The model routes: each provider's list, a key checked before it's kept, and each failure in the
provider's own words. Every request a provider's SDK makes is answered here; nothing leaves."""

from __future__ import annotations

import httpx
import httpx2
import pytest

from sensor.main import create_app

KEY_VARIABLES = (
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "AI_GATEWAY_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
)
REFUSED = object()


@pytest.fixture(autouse=True)
def no_keys_in_the_environment(monkeypatch):
    for name in KEY_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def network(monkeypatch):
    """Answers every provider request with `answers[host]`: a status, a JSON body, or REFUSED."""
    answers: dict[str, object] = {}

    def answer(request, response_class, refused_class):
        reply = answers[request.url.host]
        if reply is REFUSED:
            raise refused_class("refused", request=request)
        status, body = reply if isinstance(reply, tuple) else (reply, {"error": {"message": "synthetic"}})
        return response_class(status, json=body, request=request)

    async def legacy(self, request):
        return answer(request, httpx.Response, httpx.ConnectError)

    async def current(self, request):
        return answer(request, httpx2.Response, httpx2.ConnectError)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", legacy)
    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", current)
    return answers


@pytest.fixture
async def api(tmp_path):
    app = create_app(tmp_path / "data", watch=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
    ) as client:
        yield client


OPENROUTER, VERCEL = "openrouter.ai", "ai-gateway.vercel.sh"
ANTHROPIC, GEMINI = "api.anthropic.com", "generativelanguage.googleapis.com"
GEMINI_BAD_KEY = (
    400,
    {
        "error": {
            "code": 400,
            "message": "API key not valid.",
            "status": "INVALID_ARGUMENT",
            "details": [{"reason": "API_KEY_INVALID"}],
        }
    },
)

LISTS = [
    ("openrouter", None, None, 409, "Add an OpenRouter API key in Settings › Model to load models"),
    ("openrouter", "OPENROUTER_API_KEY", 401, 401, "OpenRouter rejected this API key"),
    ("openrouter", "OPENROUTER_API_KEY", 500, 502, "OpenRouter could not return the available models"),
    ("openrouter", "OPENROUTER_API_KEY", REFUSED, 502, "Could not connect to OpenRouter"),
    ("vercel", None, 403, 409, "The Vercel AI Gateway key was rejected."),
    ("vercel", "AI_GATEWAY_API_KEY", REFUSED, 502, "The Vercel AI Gateway is unreachable."),
    ("anthropic", None, None, 409, "Connect an Anthropic API key to list Claude models"),
    ("anthropic", "ANTHROPIC_API_KEY", 401, 401, "Anthropic rejected this API key"),
    ("anthropic", "ANTHROPIC_API_KEY", 400, 502, "Could not reach Anthropic"),
    ("gemini", None, None, 409, "Connect a Gemini API key to list Gemini models"),
    ("gemini", "GEMINI_API_KEY", GEMINI_BAD_KEY, 401, "Google rejected this Gemini API key"),
    ("gemini", "GEMINI_API_KEY", REFUSED, 502, "Could not reach the Gemini API"),
]
HOSTS = {"openrouter": OPENROUTER, "vercel": VERCEL, "anthropic": ANTHROPIC, "gemini": GEMINI}


@pytest.mark.parametrize(("provider", "variable", "reply", "status", "detail"), LISTS)
async def test_a_list_that_fails_says_why(
    api, network, monkeypatch, provider, variable, reply, status, detail
):
    if variable:
        monkeypatch.setenv(variable, "synthetic-key")
    network[HOSTS[provider]] = reply
    response = await api.get(f"/api/{provider}/models")
    assert (response.status_code, response.json()["detail"]) == (status, detail)


async def test_a_list_is_remembered_and_dated(api, network, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-synthetic")
    network[OPENROUTER] = (
        200,
        {"data": [{"id": "vendor/model", "name": "Model", "supported_parameters": ["tools"]}]},
    )
    response = await api.get("/api/openrouter/models")
    assert response.status_code == 200
    [model] = response.json()["models"]
    assert (model["id"], model["release_date"], model["reasoning_efforts"]) == ("vendor/model", None, [])
    options = await api.post(
        "/api/models/reasoning-options", json={"provider": "openrouter", "model": "vendor/model"}
    )
    assert options.json() == {"efforts": []}


KEYS = [
    ("openrouter_api_key", OPENROUTER, 401, 401, "OpenRouter rejected this API key"),
    ("openrouter_api_key", OPENROUTER, 500, 502, "OpenRouter could not check this API key"),
    ("openrouter_api_key", OPENROUTER, REFUSED, 502, "Could not connect to OpenRouter"),
    ("anthropic_api_key", ANTHROPIC, 401, 401, "Anthropic rejected this API key"),
    ("gemini_api_key", GEMINI, GEMINI_BAD_KEY, 401, "Google rejected this Gemini API key"),
    ("gemini_api_key", GEMINI, REFUSED, 502, "Could not reach the Gemini API"),
]


@pytest.mark.parametrize(("key", "host", "reply", "status", "detail"), KEYS)
async def test_a_key_the_provider_turns_down_isnt_kept(api, network, key, host, reply, status, detail):
    network[host] = reply
    response = await api.put(f"/api/connections/secrets/{key}", json={"value": "synthetic-key"})
    assert (response.status_code, response.json()["detail"]) == (status, detail)
    assert (await api.get("/api/connections")).json()["secrets"][key] is False


async def test_a_key_is_kept_once_checked(api, network):
    network[OPENROUTER] = (200, {"data": []})
    assert (
        await api.put("/api/connections/secrets/openrouter_api_key", json={"value": "sk-or-x"})
    ).status_code == 204
    # OpenAI's and Vercel's keys aren't checked.
    assert (
        await api.put("/api/connections/secrets/openai_api_key", json={"value": "sk-x"})
    ).status_code == 204
    secrets = (await api.get("/api/connections")).json()["secrets"]
    assert secrets == {
        "openai_api_key": True,
        "openrouter_api_key": True,
        "vercel_api_key": False,
        "anthropic_api_key": False,
        "gemini_api_key": False,
    }
    assert (await api.delete("/api/connections/secrets/openai_api_key")).status_code == 204
    assert (await api.put("/api/connections/secrets/github_token", json={"value": "x"})).status_code == 404


async def test_a_key_from_the_environment_is_removed_there(api, monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "vck-synthetic")
    response = await api.delete("/api/connections/secrets/vercel_api_key")
    assert response.status_code == 409
    assert response.json()["detail"].startswith("AI_GATEWAY_API_KEY is set in the environment")
