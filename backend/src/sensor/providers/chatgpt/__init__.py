"""Sign in with ChatGPT: run models on the user's own subscription instead of a key.

Every other provider here is a key someone pastes. This one is a person: the user signs in to
ChatGPT and their Plus/Pro subscription pays for Sensor's reviews. Settings and the API call it
`codex`, after the backend it reaches; it has nothing to do with the Codex agent Sensor watches.

How it works is the same trick the Codex CLI does, and the same one `pi` and `opencode` adopted:
an OAuth 2.0 authorization-code + PKCE login against `auth.openai.com` (`signin.py`), then
requests to the ChatGPT backend at `chatgpt.com/backend-api/codex` rather than to
`api.openai.com` (`transport.py`). The access token *is* the bearer credential, paired with the
account id carried inside its own JWT claims (`credentials.py`).

Two things to be clear-eyed about:

- This uses the Codex CLI's public client id, because that is the only client id the endpoint
  will authorize. It is unofficial. OpenAI can withdraw it at any time, and if they do, the
  failure is a plain 401, and the review's error says so.
- A subscription is one person on one machine: the sign-in stays in this app's data folder.

The endpoint is the Responses API with house rules: `store` must be false and the system prompt
travels in `instructions`; `chat.ChatCodex` applies them. The models it serves are asked of the
account (`catalogue.py`).
"""

from __future__ import annotations

import contextlib
import json
import time
from typing import TYPE_CHECKING, Any

from ..base import MAX_RETRIES, Provider
from ..errors import body, causes, error_host, status_code
from ..reasoning import openai_efforts
from .catalogue import list_models
from .credentials import CREDENTIALS_FILE, Credentials, CredentialsFile, SignInError
from .signin import SignIn
from .transport import BASE_URL, HOST, TIMEOUT_SECONDS

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

    from ...model_spec import ModelSpec
    from ..gateway import ModelGateway

# Codes the backend gives a request the subscription doesn't cover.
LIMITS = ("usage_limit_reached", "usage_not_included", "rate_limit_exceeded")


def subscription_limit(error: BaseException) -> str:
    """A subscription's limit, said the way a person would say it.

    The raw body is `{"error":{"code":"usage_limit_reached","plan_type":"plus","resets_at":…}}`,
    which tells someone nothing about what to do. Returns "" when this is not that error, so the
    caller can fall through to its ordinary handling.
    """
    text = getattr(getattr(error, "response", None), "text", "") or str(error)
    if not any(code in text for code in LIMITS):
        return ""
    plan = ""
    resets = ""
    with contextlib.suppress(ValueError, json.JSONDecodeError, AttributeError, TypeError):
        start = text.index("{")
        parsed = json.loads(text[start:]).get("error", {})
        plan = str(parsed.get("plan_type") or "").lower()
        if parsed.get("resets_at"):
            minutes = max(0, round((float(parsed["resets_at"]) - time.time()) / 60))
            resets = f" It resets in about {minutes} minute{'s' if minutes != 1 else ''}."
    if "usage_not_included" in text:
        named = f"ChatGPT {plan.capitalize()} plan" if plan else "ChatGPT plan"
        return f"This model is not included in your {named}. Pick another model in Settings › Model."
    return f"You have hit your ChatGPT usage limit{f' ({plan} plan)' if plan else ''}.{resets}"


def sign_in_failure(error: BaseException) -> str:
    """What went wrong with the sign-in itself, here or as the transport answered it."""
    for cause in causes(error):
        if isinstance(cause, SignInError):
            return str(cause)
        detail = body(cause).get("error", body(cause))
        if isinstance(detail, dict) and detail.get("code") == "codex_local_auth":
            return str(detail.get("message") or "Sign in again in Settings › Model.")
    return ""


class ChatGPT(Provider):
    # Stored as "codex", after the backend it reaches. It isn't the Codex agent.
    id = "codex"
    name = "ChatGPT"
    hosts = (HOST,)
    models_dev = ("openai",)

    def chat_model(self, spec: ModelSpec, gateway: ModelGateway) -> BaseChatModel:
        """A model on the user's ChatGPT subscription. The transport signs each request with a
        fresh token. `temperature` is not sent: the endpoint's reasoning models reject it."""
        sign_in = gateway.chatgpt
        if sign_in is None or not sign_in.connected():
            raise RuntimeError("Sign in with ChatGPT in Settings › Model before using this model")
        from .chat import ChatCodex

        http_client, http_async_client = sign_in.http_clients
        return ChatCodex(
            model=spec.model,
            # Unused: the transport signs each request with the sign-in's token.
            api_key="signed-in-per-request",  # type: ignore[arg-type]
            base_url=BASE_URL,
            use_responses_api=True,
            # The endpoint refuses a non-streaming request ("Stream must be set to true").
            streaming=True,
            http_client=http_client,
            http_async_client=http_async_client,
            store=False,
            timeout=TIMEOUT_SECONDS,
            max_retries=MAX_RETRIES,
            output_version="responses/v1",
            **self.reasoning_kwargs(spec.reasoning_effort),
        )

    def default_efforts(self, model: str, known: dict[str, Any]) -> list[str] | None:
        return openai_efforts(model)

    def effort_kwargs(self, effort: str) -> dict[str, Any]:
        return {"reasoning": {"effort": effort}}

    def describe_error(self, error: BaseException) -> str:
        if said := sign_in_failure(error):
            return said
        if error_host(error) != HOST:
            return ""
        # Before the general words: a usage limit is a 429 too, and those would name the wrong fix.
        if said := subscription_limit(error):
            return said
        if status_code(error) in {401, 403}:
            return "ChatGPT turned down the sign-in. Sign in again in Settings › Model."
        return ""


__all__ = [
    "BASE_URL",
    "CREDENTIALS_FILE",
    "HOST",
    "ChatGPT",
    "Credentials",
    "CredentialsFile",
    "SignIn",
    "SignInError",
    "list_models",
    "subscription_limit",
]
