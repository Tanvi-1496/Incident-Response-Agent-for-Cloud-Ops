"""Domain errors. The API layer maps them to the JSON error envelope ``{"error": {...}}``."""

from __future__ import annotations

from typing import Any


class AegisError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str, *, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(AegisError):
    status_code = 404
    code = "not_found"


class ConflictError(AegisError):
    status_code = 409
    code = "conflict"


class ValidationFailed(AegisError):
    status_code = 422
    code = "validation_failed"


class AuthenticationError(AegisError):
    status_code = 401
    code = "unauthenticated"


class PermissionDenied(AegisError):
    status_code = 403
    code = "forbidden"


class InvalidTransition(ConflictError):
    code = "invalid_transition"


class RateLimited(AegisError):
    status_code = 429
    code = "rate_limited"


class UpstreamError(AegisError):
    """A dependency (Prometheus, Loki, LLM provider, Warden …) failed or timed out."""

    status_code = 502
    code = "upstream_error"


class PolicyDenied(AegisError):
    status_code = 403
    code = "policy_denied"
