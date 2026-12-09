from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from aegis.api.deps import Principal, db_session, require_role
from aegis.audit.chain import append_audit
from aegis.core.errors import ConflictError
from aegis.db.models import User
from aegis.incidents.schemas import UserOut
from aegis.security.passwords import hash_password
from aegis.security.rbac import Role

router = APIRouter(prefix="/api/v1/users", tags=["users"])


class AdminUserOut(UserOut):
    """Admin view: adds the last sign-in time (recorded at login)."""

    last_login_at: datetime | None = None


class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9._-]+$")
    display_name: str = Field(min_length=1, max_length=128)
    role: Role
    password: str = Field(min_length=12, max_length=256)


@router.get("", response_model=list[AdminUserOut], summary="List users")
async def list_users(
    session: AsyncSession = Depends(db_session), _: Principal = Depends(require_role(Role.ADMIN))
) -> list[AdminUserOut]:
    rows = (await session.execute(select(User).order_by(User.username))).scalars().all()
    return [AdminUserOut.model_validate(u) for u in rows]


@router.post("", response_model=UserOut, status_code=201, summary="Create a user")
async def create_user(
    body: UserIn,
    session: AsyncSession = Depends(db_session),
    p: Principal = Depends(require_role(Role.ADMIN)),
) -> UserOut:
    if (await session.execute(select(User).where(User.username == body.username))).scalar_one_or_none():
        raise ConflictError("Username already exists")
    user = User(
        username=body.username,
        display_name=body.display_name,
        role=body.role.value,
        password_hash=hash_password(body.password),
    )
    session.add(user)
    await session.flush()
    await append_audit(
        session,
        actor=p.username,
        action="user.create",
        subject=body.username,
        payload={"role": body.role.value},
    )
    return UserOut.model_validate(user)
