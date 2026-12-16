"""The agents' hooks: asking for findings to pass on (Steering), and waiting in an open session
for a prompt the user sends it (`wake.py`). They carry the hook's own token, not the app's, and
reach nothing else."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from .common import ServicesDep

router = APIRouter()


@router.post("/api/hooks/{agent_id}", include_in_schema=False)
async def hook(
    agent_id: str,
    request: Request,
    services: ServicesDep,
    x_sensor_hook: Annotated[str | None, Header()] = None,
) -> Any:
    if not services.hook_token or x_sensor_hook != services.hook_token:
        raise HTTPException(401, "Not Sensor's hook")
    try:
        payload = await request.json()
    except ValueError:
        return Response(status_code=204)
    if not isinstance(payload, dict):
        return Response(status_code=204)
    # A stop waits for the review that was running when it came, so its findings are in the answer.
    answer = await services.engine.hook(agent_id, payload)
    return JSONResponse(answer) if answer else Response(status_code=204)


@router.post("/api/hooks/{agent_id}/wait", include_in_schema=False)
async def wait(
    agent_id: str,
    request: Request,
    services: ServicesDep,
    x_sensor_hook: Annotated[str | None, Header()] = None,
    x_sensor_waiter: Annotated[str, Header()] = "",
    x_sensor_host: Annotated[str, Header()] = "",
    x_sensor_owner: Annotated[str, Header()] = "",
) -> Response:
    """A waiting hook's request, held until the user sends its session a prompt: the prompt (200),
    nothing yet (204, and the hook asks again), or 410 when the hook should end."""
    if not services.hook_token or x_sensor_hook != services.hook_token:
        raise HTTPException(401, "Not Sensor's hook")
    try:
        payload = await request.json()
    except ValueError:
        return Response(status_code=410)
    if not isinstance(payload, dict):
        return Response(status_code=410)
    waker = services.engine.waker
    held = asyncio.ensure_future(
        waker.wait(agent_id, payload, waiter=x_sensor_waiter, host=x_sensor_host, owner=x_sensor_owner)
    )
    # A hook goes away with its session, and its request with it: the next thing the request
    # has to say is that it ended from the hook's side. Told so, the session stops counting as
    # one that takes a prompt (`Waker.wait`). `Request.is_disconnected` never says so here: it
    # doesn't wait, and behind the app's middleware what there is to read takes a moment.
    gone = asyncio.ensure_future(request.receive())
    gone.add_done_callback(lambda ended: ended.cancelled() or ended.exception())
    try:
        await asyncio.wait({held, gone}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        gone.cancel()
        if not held.done():
            held.cancel()
    if not held.done():
        with suppress(asyncio.CancelledError):
            await held
    if held.cancelled():
        return Response(status_code=204)
    status, text = held.result()
    return PlainTextResponse(text) if status == 200 else Response(status_code=status)
