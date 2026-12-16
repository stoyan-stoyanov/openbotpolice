"""Issues: listing them, ignoring and reopening one, and sending a fix prompt into its session."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import handoff
from .. import schemas as api
from ..services import Services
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


@router.post("/api/findings/{finding_id}/send", response_model=api.SendResult)
async def send_finding(finding_id: str, payload: api.SendRequest, services: ServicesDep) -> handoff.Outcome:
    """The fix prompt the user was shown, into the session the finding came from."""
    finding = _finding(services, finding_id)
    if finding["status"] != "open":
        raise HTTPException(409, "This issue isn't open.")
    return await services.engine.send(finding["session"], payload.prompt, [finding_id], finding["project"])


@router.post("/api/sessions/{session}/send", response_model=api.SendResult)
async def send_session(session: str, payload: api.SendAllRequest, services: ServicesDep) -> handoff.Outcome:
    """One prompt with the fixes for a session's open issues, as the user was shown it, into the
    session: for the issues the prompt was made from (`ids`), or every open one."""
    known = services.store.session(session)
    if not known:
        raise HTTPException(404, "Session not found")
    open_ids = {
        finding["id"] for finding in services.store.findings(status="open", session=session, brief=True)
    }
    if not open_ids:
        raise HTTPException(409, "This session has no open issues.")
    ids = open_ids & set(payload.ids) if payload.ids else open_ids
    return await services.engine.send(session, payload.prompt, ids, known["project"])
