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


# Which role a risk tier needs to approve an action. Matches the Warden policy (remediation.rego) for MEDIUM and
# HIGH; AEGIS additionally asks a responder to approve LOW actions, which the policy alone would let run.
APPROVAL_ROLE_FOR_TIER = {"LOW": Role.RESPONDER, "MEDIUM": Role.APPROVER, "HIGH": Role.ADMIN}
