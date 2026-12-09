from fastapi import APIRouter

from aegis.api.routers import (
    actions,
    alerts,
    audit,
    auth,
    health,
    incidents,
    investigation,
    stream,
    system,
    users,
)

ROUTERS: list[APIRouter] = [
    health.router,
    auth.router,
    system.router,
    incidents.router,
    alerts.router,
    stream.router,
    audit.router,
    users.router,
    actions.router,
    investigation.router,
]
