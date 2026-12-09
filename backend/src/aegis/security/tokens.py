"""JWT access tokens (HS256). Short-lived; carry user id, username and role."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import jwt

from aegis.core.clock import utcnow
from aegis.core.config import get_settings
from aegis.core.errors import AuthenticationError

_ALG = "HS256"
_AUD = "aegis-api"


def issue_token(user_id: uuid.UUID, username: str, role: str) -> tuple[str, int]:
    s = get_settings()
    now = utcnow()
    ttl = s.jwt_ttl_minutes * 60
    claims = {
        "sub": str(user_id),
        "name": username,
        "role": role,
        "aud": _AUD,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(claims, s.jwt_secret.get_secret_value(), algorithm=_ALG), ttl


def decode_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(
            token,
            get_settings().jwt_secret.get_secret_value(),
            algorithms=[_ALG],
            audience=_AUD,
            options={"require": ["exp", "sub", "aud"]},
        )
    except jwt.PyJWTError as e:
        raise AuthenticationError("Invalid or expired token") from e
