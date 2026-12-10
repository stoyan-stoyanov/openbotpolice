"""The agents' hooks asking for findings to pass on (Steering). They carry the hook's own token,
not the app's, and reach nothing else."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response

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
