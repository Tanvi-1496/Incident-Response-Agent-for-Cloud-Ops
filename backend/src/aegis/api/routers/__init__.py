from fastapi import APIRouter

from aegis.api.routers import (
    actions,
    alerts,
    analytics,
    audit,
    auth,
    health,
    incidents,
    investigation,
    knowledge,
    policies,
    rca,
    stream,
    system,
    telemetry,
    topology,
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
    analytics.router,
    topology.router,
    policies.router,
    rca.router,
    telemetry.router,
    knowledge.router,
]
