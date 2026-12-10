"""Desktop notifications: their settings, and the long wait the desktop shell keeps for new ones."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from .. import notifications
from .. import schemas as api
from .common import ServicesDep, authorize

router = APIRouter(dependencies=[Depends(authorize)])


@router.get("/api/notifications/settings", response_model=api.NotificationSettings)
def notification_settings(services: ServicesDep) -> dict[str, bool]:
    return notifications.settings(services.store)


@router.put("/api/notifications/settings", response_model=api.NotificationSettings)
def put_notification_settings(payload: api.NotificationSettings, services: ServicesDep) -> dict[str, bool]:
    services.store.set_setting("notifications", payload.model_dump())
    services.engine.changes.ring()
    return notifications.settings(services.store)


@router.get("/api/notifications/pending", response_model=api.PendingNotifications)
async def pending_notifications(
    services: ServicesDep, after: str | None = None, wait: Annotated[float, Query(ge=0, le=30)] = 0
) -> dict[str, Any]:
    return await notifications.wait_pending(services.store, services.engine.news, after, wait)
