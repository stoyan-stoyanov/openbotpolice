"""What the routes share: the app's token, and the services of the app a request reached."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from ..services import Services


async def authorize(request: Request, authorization: Annotated[str | None, Header()] = None) -> None:
    """The desktop app's token, given to the engine and the page at launch. None leaves the API
    open, for development and tests."""
    token = request.app.state.token
    if token is not None and authorization != f"Bearer {token}":
        raise HTTPException(status_code=401, detail="Invalid desktop session")


def services(request: Request) -> Services:
    return request.app.state.services


ServicesDep = Annotated[Services, Depends(services)]
