"""How a request reaches the ChatGPT backend: signed with a fresh token as it's sent, and with a
failed response turned into an error the OpenAI SDK raises."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from typing import TYPE_CHECKING, cast

import httpx

from .credentials import Credentials, SignInError, request_headers

if TYPE_CHECKING:
    from .signin import SignIn

HOST = "chatgpt.com"
BASE_URL = f"https://{HOST}/backend-api/codex"
# Seconds without a byte from the backend before a request fails; a reasoning model can think a
# while before it writes.
TIMEOUT_SECONDS = 120.0


def repair_sse_line(line: bytes) -> bytes:
    """One SSE line, with a failed response turned into an error.

    A stream can answer 200 and then end in `response.failed` (a server error, a rate limit, a
    context overflow) or an `error` event. LangChain finishes such a stream as an ordinary reply
    holding whatever text arrived, and the OpenAI SDK raises only for an event with a top-level
    `error`, so the failure is given one, with its code.
    """
    if not line.startswith(b"data:"):
        return line
    raw = line[5:].strip()
    if not raw or raw == b"[DONE]":
        return line
    try:
        event = json.loads(raw)
    except ValueError:
        return line
    if (
        not isinstance(event, dict)
        or event.get("type") not in {"response.failed", "error"}
        or event.get("error")
    ):
        return line
    failure = (event.get("response") or {}).get("error") if event["type"] == "response.failed" else event
    failure = failure if isinstance(failure, dict) else {}
    error = {
        "code": failure.get("code") or "server_error",
        "message": failure.get("message") or "The model's response failed.",
    }
    return b"data: " + json.dumps({**event, "error": error}).encode()


class _LineRepair:
    """Buffers a byte stream into lines, so an event split across network chunks is read whole."""

    def __init__(self) -> None:
        self._buffer = b""

    def feed(self, chunk: bytes) -> bytes:
        """Complete lines, repaired. Byte-exact for every line that is not rewritten.

        Exactness matters because this sits in front of every ChatGPT response, not only the
        event streams: a plain JSON error body must come out the length it went in.
        """
        self._buffer += chunk
        out = bytearray()
        while (break_at := self._buffer.find(b"\n")) != -1:
            line, self._buffer = self._buffer[:break_at], self._buffer[break_at + 1 :]
            carriage = line.endswith(b"\r")
            repaired = repair_sse_line(line[:-1] if carriage else line)
            out += repaired + (b"\r\n" if carriage else b"\n")
        return bytes(out)

    def flush(self) -> bytes:
        """Whatever is left when the stream ends without a final newline."""
        remainder, self._buffer = self._buffer, b""
        return repair_sse_line(remainder) if remainder else b""


class RepairingByteStream(httpx.SyncByteStream):
    def __init__(self, stream: httpx.SyncByteStream) -> None:
        self._stream = stream
        self._repair = _LineRepair()

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self._stream:
            if repaired := self._repair.feed(chunk):
                yield repaired
        if trailing := self._repair.flush():
            yield trailing

    def close(self) -> None:
        self._stream.close()


class RepairingAsyncByteStream(httpx.AsyncByteStream):
    def __init__(self, stream: httpx.AsyncByteStream) -> None:
        self._stream = stream
        self._repair = _LineRepair()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._stream:
            if repaired := self._repair.feed(chunk):
                yield repaired
        if trailing := self._repair.flush():
            yield trailing

    async def aclose(self) -> None:
        await self._stream.aclose()


def _repaired(
    response: httpx.Response, stream: httpx.SyncByteStream | httpx.AsyncByteStream
) -> httpx.Response:
    """The same response, reading through the repair.

    Applied to everything rather than only to declared event streams: this backend answers a
    streaming request with no `content-type` at all, so gating on one silently skipped the
    repair for exactly the model that needed it. Every line but a failed response's comes
    through byte for byte.
    """
    # No `request=`: at transport level it has not been set yet, and reading it raises. The
    # client attaches it to whatever this returns.
    return httpx.Response(
        status_code=response.status_code,
        headers=response.headers,
        stream=stream,
        extensions=response.extensions,
    )


def _signed(request: httpx.Request, credentials: Credentials) -> None:
    if request.url.host != HOST:
        raise SignInError("Refusing to send ChatGPT credentials to another host")
    request.headers.update(request_headers(credentials))


def _sign_in_failure(error: SignInError) -> httpx.Response:
    """A failed sign-in as the answer, not an exception: a transport exception is retried and
    reported as a network outage by the SDK, and this one needs the user to act."""
    return httpx.Response(401, json={"error": {"code": "codex_local_auth", "message": str(error)}})


class Transport(httpx.HTTPTransport):
    def __init__(self, sign_in: SignIn) -> None:
        super().__init__()
        self.sign_in = sign_in

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        try:
            _signed(request, self.sign_in.fresh_credentials())
        except SignInError as error:
            return _sign_in_failure(error)
        response = super().handle_request(request)
        return _repaired(response, RepairingByteStream(cast(httpx.SyncByteStream, response.stream)))


class AsyncTransport(httpx.AsyncHTTPTransport):
    def __init__(self, sign_in: SignIn) -> None:
        super().__init__()
        self.sign_in = sign_in

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        try:
            # In a worker thread: a refresh, and its lock, can't hold up the event loop.
            _signed(request, await asyncio.to_thread(self.sign_in.fresh_credentials))
        except SignInError as error:
            return _sign_in_failure(error)
        response = await super().handle_async_request(request)
        return _repaired(response, RepairingAsyncByteStream(cast(httpx.AsyncByteStream, response.stream)))


def http_clients(sign_in: SignIn) -> tuple[httpx.Client, httpx.AsyncClient]:
    """The pair `ChatCodex` sends through: signed in, and raising for a failed response."""
    timeout = httpx.Timeout(TIMEOUT_SECONDS)
    return (
        httpx.Client(transport=Transport(sign_in), timeout=timeout),
        httpx.AsyncClient(transport=AsyncTransport(sign_in), timeout=timeout),
    )
