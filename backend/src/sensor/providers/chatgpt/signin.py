"""Signing in with ChatGPT: OAuth 2.0 with PKCE against `auth.openai.com`, the browser sent back to
a listener on this computer, and the tokens refreshed before they expire."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import html
import logging
import os
import secrets
import threading
import time
import urllib.parse
from dataclasses import dataclass
from functools import cached_property
from typing import Any, NamedTuple, TypedDict

import httpx

from . import transport
from .credentials import (
    ORIGINATOR,
    Credentials,
    CredentialsFile,
    SignInError,
    account_id_from_tokens,
    email_from_tokens,
)

logger = logging.getLogger(__name__)

# The Codex CLI's public client id: the only one this endpoint authorizes for this flow.
CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = f"{ISSUER}/oauth/authorize"
TOKEN_URL = f"{ISSUER}/oauth/token"
# Not a preference: this exact port and path are what the Codex client id has registered as a
# redirect, so the login cannot be moved off it.
CALLBACK_PORT = 1455
REDIRECT_URI = f"http://localhost:{CALLBACK_PORT}/auth/callback"
SCOPE = "openid profile email offline_access"
# How long the browser has to come back before the sign-in gives up.
LOGIN_TIMEOUT_SECONDS = 300
# How long a token lasts when OpenAI doesn't say.
DEFAULT_LIFETIME_SECONDS = 3600.0
# Seconds for the token endpoint to answer.
TOKEN_TIMEOUT_SECONDS = 30
# Seconds for the browser to send its request line once connected.
CALLBACK_READ_SECONDS = 10


# The sign-in as Settings shows it, named for the API, where the sign-in is `codex`. No docstring:
# it would become the API schema's description.
class CodexStatus(TypedDict):
    connected: bool
    account_id: str
    email: str
    expires_at: int | float
    signing_in: bool
    error: str


class Callback(NamedTuple):
    """What the browser came back with."""

    code: str
    state: str
    error: str


@dataclass
class PendingLogin:
    """The sign-in the user is in the middle of."""

    state: str
    error: str = ""


def generate_pkce() -> tuple[str, str]:
    """A PKCE verifier and its S256 challenge."""
    verifier = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).decode().rstrip("=")


def authorize_url(challenge: str, state: str) -> str:
    """Where the user signs in.

    `codex_cli_simplified_flow` and `id_token_add_organizations` are not decoration: without the
    first the authorize page runs the full consent flow this client id is not set up for, and
    without the second the id token arrives with no organization to fall back on when the
    account id claim is absent.
    """
    query = urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "scope": SCOPE,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "id_token_add_organizations": "true",
            "codex_cli_simplified_flow": "true",
            "originator": ORIGINATOR,
        }
    )
    return f"{AUTHORIZE_URL}?{query}"


def _token_request(form: dict[str, str], unreachable: str) -> httpx.Response:
    """A POST to the token endpoint. Synchronous: it runs off the event loop."""
    try:
        with httpx.Client(timeout=TOKEN_TIMEOUT_SECONDS) as client:
            return client.post(
                TOKEN_URL,
                data={"client_id": CLIENT_ID, **form},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except httpx.HTTPError as error:
        raise SignInError(unreachable) from error


def _expires_at(payload: dict[str, Any]) -> float:
    expires_in = payload.get("expires_in")
    return time.time() + (float(expires_in) if expires_in else DEFAULT_LIFETIME_SECONDS)


def exchange_code(code: str, verifier: str) -> Credentials:
    """Turn the authorization code into tokens."""
    response = _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": REDIRECT_URI,
        },
        "Could not reach OpenAI to finish signing in",
    )
    if response.status_code != 200:
        raise SignInError(f"OpenAI rejected the sign-in ({response.status_code})")
    payload = response.json()
    access = str(payload.get("access_token") or "")
    refresh = str(payload.get("refresh_token") or "")
    id_token = str(payload.get("id_token") or "")
    if not access or not refresh:
        raise SignInError("OpenAI's reply to the sign-in was missing its tokens")
    account_id = account_id_from_tokens(access, id_token)
    if not account_id:
        raise SignInError(
            "This ChatGPT account did not come back with an account id, so requests would be "
            "rejected. Signing in again usually fixes it."
        )
    return Credentials(
        access=access,
        refresh=refresh,
        expires_at=_expires_at(payload),
        account_id=account_id,
        email=email_from_tokens(access, id_token),
    )


def refresh_credentials(current: Credentials) -> Credentials:
    """A new access token from the refresh token.

    The refresh token is rotated when OpenAI sends a new one and kept when it does not, because
    dropping it would sign the user out at the next refresh for no reason. The account id is
    carried over for the same reason: a refresh response without an id token still belongs to
    the account that was already established.
    """
    response = _token_request(
        {"grant_type": "refresh_token", "refresh_token": current.refresh},
        "Could not reach OpenAI to refresh the ChatGPT sign-in",
    )
    if response.status_code != 200:
        raise SignInError("The ChatGPT sign-in has expired. Sign in again in Settings › Model.")
    payload = response.json()
    access = str(payload.get("access_token") or "")
    if not access:
        raise SignInError("OpenAI's refresh reply was missing its access token")
    id_token = str(payload.get("id_token") or "")
    return Credentials(
        access=access,
        refresh=str(payload.get("refresh_token") or current.refresh),
        expires_at=_expires_at(payload),
        account_id=account_id_from_tokens(access, id_token) or current.account_id,
        email=email_from_tokens(access, id_token) or current.email,
    )


def _page(title: str, text: str) -> str:
    """The page the browser shows when it comes back."""
    return f"""<!doctype html><meta charset="utf-8"><title>{title}</title>
<style>body{{font:16px -apple-system,system-ui,sans-serif;display:grid;place-items:center;
height:100vh;margin:0;color:#1d1d1f;background:#f2f2f5}}div{{text-align:center}}
h1{{font-size:20px;margin:0 0 8px}}p{{color:#6e6e73;margin:0}}</style>
<div><h1>{title}</h1><p>{text}</p></div>
"""


SIGNED_IN = _page("Signed in to ChatGPT", "You can close this window and go back to Open Bot Police.")


def _failed(reason: str) -> str:
    return _page("Sign-in failed", reason)


class SignIn:
    """The ChatGPT sign-in, from the button in Settings to the bearer token on a request."""

    def __init__(self, store: CredentialsFile):
        self.store = store
        self._pending: PendingLogin | None = None
        self._task: asyncio.Task[None] | None = None
        # One refresh at a time. Several reviews can build models at once, and each racing its
        # own refresh would spend the rotating refresh token more than once, which invalidates it.
        self._refresh_lock = threading.Lock()
        self._cached: Credentials | None = None
        self._loaded = False
        # Settled by the callback handler, awaited by the waiter task. Created when a login
        # starts rather than when the task first runs, because the browser can arrive first.
        self._callback: asyncio.Future[Callback] | None = None

    # State ---------------------------------------------------------------------------------

    def credentials(self) -> Credentials | None:
        if not self._loaded:
            self._cached = self.store.load()
            self._loaded = True
        return self._cached

    def connected(self) -> bool:
        return self.credentials() is not None

    def status(self) -> CodexStatus:
        credentials = self.credentials()
        pending = self._pending
        return {
            "connected": credentials is not None,
            "account_id": credentials.account_id if credentials else "",
            "email": credentials.email if credentials else "",
            "expires_at": credentials.expires_at if credentials else 0,
            "signing_in": pending is not None and not pending.error,
            "error": pending.error if pending else "",
        }

    def logout(self) -> None:
        self.store.clear()
        self._cached = None
        self._loaded = True

    def _remember(self, credentials: Credentials) -> None:
        self.store.save(credentials)
        self._cached = credentials
        self._loaded = True

    # The credentials a request carries ------------------------------------------------------

    def fresh_credentials(self) -> Credentials:
        """The credentials, refreshed first when the token is about to expire. Blocks while it
        refreshes: async callers run it in a worker thread."""
        credentials = self.credentials()
        if credentials is None:
            raise SignInError("Sign in with ChatGPT in Settings › Model before using this model")
        if not credentials.expiring():
            return credentials
        with self._refresh_lock:
            # Re-read inside the lock: whoever held it may have just refreshed for us.
            current = self.credentials()
            if current is None:
                raise SignInError("ChatGPT was signed out. Sign in again in Settings › Model.")
            if not current.expiring():
                return current
            refreshed = refresh_credentials(current)
            if self.credentials() is not current:
                raise SignInError("ChatGPT sign-in changed while refreshing. Try the request again.")
            self._remember(refreshed)
            return refreshed

    @cached_property
    def http_clients(self) -> tuple[httpx.Client, httpx.AsyncClient]:
        """The pair every request to the backend goes through, made once for the sign-in."""
        return transport.http_clients(self)

    # Signing in ------------------------------------------------------------------------------

    async def begin_login(self) -> str:
        """Start a sign-in and return the URL the user has to open.

        The listener is started before the URL is handed back, so a browser that is already open
        and very fast cannot arrive before anything is listening.
        """
        await self.cancel_login()
        verifier, challenge = generate_pkce()
        state = secrets.token_urlsafe(24)
        server = await self._listen()
        self._callback = asyncio.get_running_loop().create_future()
        self._pending = PendingLogin(state=state)
        self._task = asyncio.create_task(self._await_callback(server, state, verifier))
        return authorize_url(challenge, state)

    async def cancel_login(self) -> None:
        task, self._task, self._pending = self._task, None, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _listen(self) -> asyncio.Server:
        try:
            return await asyncio.start_server(self._handle_request, "127.0.0.1", CALLBACK_PORT)
        except OSError as error:
            raise SignInError(
                f"Port {CALLBACK_PORT} is already in use, and OpenAI will only send the sign-in "
                "back to that port. Quit anything else signing in to ChatGPT — the Codex CLI, "
                "or another copy of Open Bot Police — and try again."
            ) from error

    async def _handle_request(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Answer the browser and hand the query back through `self._callback`.

        Hand-rolled rather than a real server because this handles exactly one request shape:
        OpenAI's redirect. Everything else gets a 404 and is forgotten.
        """
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=CALLBACK_READ_SECONDS)
            target = line.decode("latin-1").split(" ")[1] if b" " in line else "/"
            parsed = urllib.parse.urlparse(target)
            query = urllib.parse.parse_qs(parsed.query)
            if self._callback is None or self._callback.done():
                await self._respond(writer, 404, "<h1>Nothing is signing in</h1>")
                return
            if parsed.path != "/auth/callback":
                await self._respond(writer, 404, "<h1>Not found</h1>")
                return
            returned = Callback(*((query.get(name) or [""])[0] for name in ("code", "state", "error")))
            expected = self._pending.state if self._pending else ""
            if returned.state != expected:
                # Not the sign-in Sensor started, whatever it says: answered, and the waiting
                # sign-in carries on.
                await self._respond(
                    writer, 400, _failed("This sign-in did not match the one Open Bot Police started.")
                )
                return
            if returned.error:
                await self._respond(writer, 400, _failed(html.escape(returned.error)))
            elif not returned.code:
                await self._respond(writer, 400, _failed("No authorization code came back."))
            else:
                await self._respond(writer, 200, SIGNED_IN)
            self._callback.set_result(returned)
        except (TimeoutError, asyncio.IncompleteReadError, IndexError, UnicodeDecodeError):
            pass
        except asyncio.InvalidStateError:
            # A second request after the first already settled the login: the browser reloading
            # the callback page, or a favicon fetch. The answer is already given.
            pass
        finally:
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()

    @staticmethod
    async def _respond(writer: asyncio.StreamWriter, status: int, body: str) -> None:
        payload = body.encode("utf-8")
        reason = {200: "OK", 400: "Bad Request", 404: "Not Found"}.get(status, "OK")
        writer.write(
            f"HTTP/1.1 {status} {reason}\r\n"
            "Content-Type: text/html; charset=utf-8\r\n"
            f"Content-Length: {len(payload)}\r\n"
            "Connection: close\r\n\r\n".encode("latin-1")
            + payload
        )
        with contextlib.suppress(Exception):
            await writer.drain()

    async def _await_callback(self, server: asyncio.Server, state: str, verifier: str) -> None:
        """Wait for the redirect, exchange the code, and store the result.

        Failures are recorded on the pending login rather than raised: nothing is awaiting this
        task, and the Settings card polls the status to find out how it went.
        """
        callback = self._callback
        assert callback is not None
        try:
            async with server:
                returned = await asyncio.wait_for(callback, timeout=LOGIN_TIMEOUT_SECONDS)
                if returned.error:
                    raise SignInError(f"OpenAI reported: {returned.error}")
                if returned.state != state:
                    # The one check that matters here: without it a link someone else crafted
                    # could complete a sign-in into this app.
                    raise SignInError("The sign-in came back with the wrong state and was ignored")
                credentials = await asyncio.to_thread(exchange_code, returned.code, verifier)
                self._remember(credentials)
                self._pending = None
        except TimeoutError:
            if self._pending is not None:
                self._pending.error = "The sign-in was not finished in time. Try again."
        except SignInError as failure:
            if self._pending is not None:
                self._pending.error = str(failure)
        except Exception as failure:  # noqa: BLE001 - reported through the status endpoint
            logger.exception("ChatGPT sign-in failed")
            if self._pending is not None:
                self._pending.error = str(failure)
