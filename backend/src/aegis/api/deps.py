from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.core.config import get_settings
from aegis.core.errors import AuthenticationError, PermissionDenied
from aegis.db.session import session_factory
from aegis.security.ratelimit import check_rate
from aegis.security.rbac import Role, role_at_least
from aegis.security.tokens import decode_token


async def db_session() -> AsyncIterator[AsyncSession]:
    async with session_factory()() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    username: str
    role: str

    def require(self, role: Role) -> None:
        if not role_at_least(self.role, role):
            raise PermissionDenied(f"This action needs the '{role.value}' role or higher")


async def current_principal(request: Request, authorization: str | None = Header(default=None)) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthenticationError("Missing bearer token")
    claims = decode_token(authorization.split(" ", 1)[1].strip())
    p = Principal(uuid.UUID(claims["sub"]), str(claims["name"]), str(claims["role"]))
    await check_rate(p.username, get_settings().rate_limit_per_minute)
    request.state.principal = p
    return p


def require_role(role: Role):  # type: ignore[no-untyped-def]
    async def _dep(p: Principal = Depends(current_principal)) -> Principal:
        p.require(role)
        return p

    return _dep
