from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, current_principal, db_session
from aegis.audit.chain import append_audit
from aegis.core.clock import utcnow
from aegis.core.config import get_settings
from aegis.core.errors import AuthenticationError, NotFoundError
from aegis.db.models import User
from aegis.incidents.schemas import UserOut
from aegis.security.passwords import hash_password, verify_password
from aegis.security.ratelimit import check_rate
from aegis.security.tokens import issue_token

router = APIRouter(prefix="/api/v1", tags=["auth"])

# A real hash so failed logins for unknown users cost the same time as for known ones.
_DUMMY_HASH = hash_password("aegis-timing-equaliser")


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth2 token type, not a secret
    expires_in: int
    user: UserOut


@router.post(
    "/auth/token", response_model=TokenOut, summary="Exchange username and password for an access token"
)
async def login(
    request: Request,
    username: Annotated[str, Form(max_length=64)],
    password: Annotated[str, Form(max_length=256)],
    session: AsyncSession = Depends(db_session),
) -> TokenOut:
    client = request.client.host if request.client else "unknown"
    await check_rate(f"{client}:{username}", get_settings().login_rate_limit_per_minute, scope="login")
    user = (await session.execute(select(User).where(User.username == username))).scalar_one_or_none()
    # Same error and similar work whether the user exists or not (no user enumeration).
    if user is None or not user.is_active or not verify_password(user.password_hash, password):
        if user is None:
            verify_password(_DUMMY_HASH, password)
        await append_audit(
            session, actor=username, action="auth.login_failed", subject=username, payload={"client": client}
        )
        await session.commit()
        raise AuthenticationError("Incorrect username or password")
    user.last_login_at = utcnow()
    token, ttl = issue_token(user.id, user.username, user.role)
    await append_audit(
        session, actor=user.username, action="auth.login", subject=user.username, payload={"client": client}
    )
    return TokenOut(access_token=token, expires_in=ttl, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut, summary="The signed-in user")
async def me(
    p: Principal = Depends(current_principal), session: AsyncSession = Depends(db_session)
) -> UserOut:
    user = await session.get(User, p.user_id)
    if user is None:
        raise NotFoundError("User no longer exists")
    return UserOut.model_validate(user)
