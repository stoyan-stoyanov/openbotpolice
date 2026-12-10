"""The local API's routes, by area. Each needs the app's token, apart from the agents' hooks, which
carry a token of their own."""

from __future__ import annotations

from . import findings, hooks, models, notifications, state

ROUTERS = [state.router, findings.router, notifications.router, models.router, hooks.router]
