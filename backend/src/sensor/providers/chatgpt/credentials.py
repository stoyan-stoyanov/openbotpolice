"""The ChatGPT sign-in's tokens: what they say about the account, and the file they're kept in."""

from __future__ import annotations

import base64
import json
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..private_file import write_private

logger = logging.getLogger(__name__)

# The file beside the API keys; its name dates from when the sign-in was called after Codex.
CREDENTIALS_FILE = "codex-auth.json"
# Where OpenAI puts the ChatGPT account in a token's claims.
JWT_CLAIM = "https://api.openai.com/auth"
# How this client names itself, in the authorize call and on every request. Ours rather than the
# Codex CLI's: the client id has to be theirs, but who is calling does not have to be a lie.
ORIGINATOR = "sensor"
# Refresh this far before the token actually expires, so a review never starts on one about to.
REFRESH_MARGIN_SECONDS = 300


class SignInError(RuntimeError):
    """A sign-in or refresh that failed in a way the user has to act on."""


@dataclass(frozen=True)
class Credentials:
    access: str
    refresh: str
    expires_at: float
    account_id: str
    email: str = ""

    def expiring(self, margin: float = REFRESH_MARGIN_SECONDS) -> bool:
        return time.time() >= self.expires_at - margin

    def to_json(self) -> dict[str, Any]:
        return {
            "access": self.access,
            "refresh": self.refresh,
            "expires_at": self.expires_at,
            "account_id": self.account_id,
            "email": self.email,
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> Credentials:
        return cls(
            access=str(raw["access"]),
            refresh=str(raw["refresh"]),
            expires_at=float(raw.get("expires_at", 0)),
            account_id=str(raw.get("account_id", "")),
            email=str(raw.get("email", "")),
        )


def decode_jwt_claims(token: str) -> dict[str, Any]:
    """The payload of a JWT, without verifying it.

    Verification is the token endpoint's job — this token came straight from it over TLS. All
    that is wanted here is the account id OpenAI put inside, which the request headers need.
    """
    parts = token.split(".")
    if len(parts) != 3:
        return {}
    payload = parts[1]
    payload += "=" * (-len(payload) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(payload))
    except (ValueError, json.JSONDecodeError):
        return {}


def account_id_from_tokens(access: str, id_token: str = "") -> str:
    """The ChatGPT account the tokens belong to.

    Looked for in three places because OpenAI has put it in all of them: the namespaced claim on
    either token, then the flat claim, then the first organization. Without it the backend
    answers 401, so an empty result is a failed login rather than a detail to shrug at.
    """
    for token in (id_token, access):
        if not token:
            continue
        claims = decode_jwt_claims(token)
        namespaced = claims.get(JWT_CLAIM)
        if isinstance(namespaced, dict) and namespaced.get("chatgpt_account_id"):
            return str(namespaced["chatgpt_account_id"])
        if claims.get("chatgpt_account_id"):
            return str(claims["chatgpt_account_id"])
        organizations = claims.get("organizations")
        if isinstance(organizations, list) and organizations:
            first = organizations[0]
            if isinstance(first, dict) and first.get("id"):
                return str(first["id"])
    return ""


def email_from_tokens(access: str, id_token: str = "") -> str:
    """Whose account this is, for the Settings card to show. Absent is fine."""
    for token in (id_token, access):
        if not token:
            continue
        if email := decode_jwt_claims(token).get("email"):
            return str(email)
    return ""


def compute_residency(access: str) -> str:
    """The data-residency region this account is pinned to, when it is pinned to one.

    An account with a residency constraint is rejected without this header. `no_constraint` is
    the ordinary answer and means send nothing.
    """
    claims = decode_jwt_claims(access)
    namespaced = claims.get(JWT_CLAIM)
    residency = ""
    if isinstance(namespaced, dict):
        residency = str(namespaced.get("chatgpt_compute_residency") or "")
    residency = residency or str(claims.get("chatgpt_compute_residency") or "")
    return "" if residency in ("", "no_constraint") else residency


def request_headers(credentials: Credentials) -> dict[str, str]:
    """What every request to the ChatGPT backend carries, the bearer token included."""
    headers = {
        "Authorization": f"Bearer {credentials.access}",
        "chatgpt-account-id": credentials.account_id,
        "originator": ORIGINATOR,
        "OpenAI-Beta": "responses=experimental",
    }
    if residency := compute_residency(credentials.access):
        headers["x-openai-internal-codex-residency"] = residency
    return headers


class CredentialsFile:
    """The tokens on disk, beside the API keys and as private.

    Not in `.sensor.env` with the API keys: this is a rotating structured record, not a value
    someone pasted, and it is rewritten on every refresh. Written by atomic replace so a refresh
    interrupted halfway cannot leave a truncated file that signs the user out.
    """

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> Credentials | None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, json.JSONDecodeError):
            logger.warning("Could not read %s; treating ChatGPT as signed out", self.path.name)
            return None
        try:
            return Credentials.from_json(raw)
        except (KeyError, TypeError, ValueError):
            return None

    def save(self, credentials: Credentials) -> None:
        try:
            write_private(self.path, json.dumps(credentials.to_json()))
        except OSError as error:
            computer = "this Mac" if sys.platform == "darwin" else "this computer"
            raise SignInError(f"Could not save the ChatGPT sign-in on {computer}") from error

    def clear(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError as error:
            raise SignInError("Could not remove the saved ChatGPT sign-in") from error
