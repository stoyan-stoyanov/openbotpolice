"""Issues: listing them, ignoring and reopening one, and sending a fix prompt into its session."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import handoff
from .. import schemas as api
from ..engine import in_use
from ..services import Services
from ..transcripts import split_session_key
from .common import ServicesDep, authorize

router = APIRouter(dependencies=[Depends(authorize)])


@router.get("/api/findings", response_model=list[api.Finding])
def findings(
    services: ServicesDep,
    status: api.Status | None = None,
    session: str | None = None,
    source: api.Source | None = None,
    project: str | None = None,
    brief: bool = False,
    limit: Annotated[int, Query(ge=1, le=100_000)] = 500,
) -> list[dict[str, Any]]:
    """The newest `limit`. With `brief`, without what only an issue's own page shows (its
    evidence, summary and request): lists need a tenth of it."""
    return services.store.findings(
        status=status, session=session, source=source, project=project, limit=limit, brief=brief
    )


def _finding(services: Services, finding_id: str) -> dict[str, Any]:
    try:
        return services.store.finding(finding_id)
    except KeyError as error:
        raise HTTPException(404, "Finding not found") from error


def _set_status(services: Services, finding_id: str, status: str) -> dict[str, Any]:
    try:
        changed = services.store.set_status(finding_id, status)
    except KeyError as error:
        raise HTTPException(404, "Finding not found") from error
    services.engine.changes.ring()
    return changed


@router.get("/api/findings/{finding_id}", response_model=api.Finding)
def finding(finding_id: str, services: ServicesDep) -> dict[str, Any]:
    return _finding(services, finding_id)


@router.post("/api/findings/{finding_id}/ignore", response_model=api.Finding)
def ignore(finding_id: str, services: ServicesDep) -> dict[str, Any]:
    return _set_status(services, finding_id, "ignored")


@router.post("/api/findings/{finding_id}/reopen", response_model=api.Finding)
def reopen(finding_id: str, services: ServicesDep) -> dict[str, Any]:
    return _set_status(services, finding_id, "open")


async def _send(services: Services, session: str, folder: str, prompt: str) -> handoff.Outcome:
    """The prompt, into the session, run where the session itself works now (a worktree, say)."""
    engine = services.engine
    agent_id, session_id = split_session_key(session)
    agent = engine.agents.get(agent_id)
    if agent is None:
        return handoff.failed("Open Bot Police doesn't know this session's agent.")
    main = engine.main_stream(session)
    if main and main.ctx.cwd and Path(main.ctx.cwd).is_dir():
        folder = main.ctx.cwd
    # Finding what runs the session may read the file: off the loop.
    entrypoint = await asyncio.to_thread(engine.entrypoint, main) if main else ""
    return await services.handoff.send(
        agent,
        session_id,
        folder,
        prompt,
        active=in_use(services.store.session(session)),
        entrypoint=entrypoint,
    )


@router.post("/api/findings/{finding_id}/send", response_model=api.SendResult)
async def send_finding(finding_id: str, payload: api.SendRequest, services: ServicesDep) -> handoff.Outcome:
    """The fix prompt the user was shown, into the session the finding came from."""
    finding = _finding(services, finding_id)
    return await _send(services, finding["session"], finding["project"], payload.prompt)


@router.post("/api/sessions/{session}/send", response_model=api.SendResult)
async def send_session(session: str, payload: api.SendAllRequest, services: ServicesDep) -> handoff.Outcome:
    """One prompt with every open issue's fix, as the user was shown it, into the session."""
    known = services.store.session(session)
    if not known:
        raise HTTPException(404, "Session not found")
    if not services.store.findings(status="open", session=session):
        raise HTTPException(409, "This session has no open issues.")
    return await _send(services, session, known["project"], payload.prompt)
