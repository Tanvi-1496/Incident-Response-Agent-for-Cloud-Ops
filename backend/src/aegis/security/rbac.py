"""Role-based access control. Roles are ordered; a higher role has every permission of a lower one."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    VIEWER = "viewer"
    RESPONDER = "responder"
    APPROVER = "approver"
    ADMIN = "admin"


_RANK = {Role.VIEWER: 0, Role.RESPONDER: 1, Role.APPROVER: 2, Role.ADMIN: 3}


def role_at_least(role: str, required: Role) -> bool:
    try:
        return _RANK[Role(role)] >= _RANK[required]
    except ValueError:
        return False


# Which role a risk tier needs to approve an action (policy may raise this, never lower it).
APPROVAL_ROLE_FOR_TIER = {"medium": Role.RESPONDER, "high": Role.APPROVER}
