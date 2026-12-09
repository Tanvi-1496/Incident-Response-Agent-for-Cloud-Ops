from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from asgi_lifespan import LifespanManager

from aegis.api.app import create_app
from aegis.db.models import User
from aegis.db.session import session_scope
from aegis.security.passwords import hash_password

PASSWORD = "correct-horse-battery"


async def make_user(username: str, role: str) -> None:
    async with session_scope() as s:
        s.add(
            User(
                username=username,
                display_name=username.title(),
                role=role,
                password_hash=hash_password(PASSWORD),
            )
        )


@asynccontextmanager
async def client() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app()
    async with LifespanManager(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


async def login(c: httpx.AsyncClient, username: str) -> dict[str, str]:
    r = await c.post("/api/v1/auth/token", data={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
