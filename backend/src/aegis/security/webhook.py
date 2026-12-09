"""HMAC verification for inbound webhooks (Alertmanager, Sentinel).

Senders put ``sha256=<hex>`` of the raw body in ``X-Aegis-Signature``. Alertmanager cannot sign bodies,
so it may instead send the shared secret as a bearer token (Alertmanager ``http_config.authorization``);
both are compared in constant time.
"""

from __future__ import annotations

import hashlib
import hmac

from aegis.core.config import get_settings


def sign(body: bytes, secret: str | None = None) -> str:
    key = (secret or get_settings().alert_webhook_secret.get_secret_value()).encode()
    return "sha256=" + hmac.new(key, body, hashlib.sha256).hexdigest()


def verify(body: bytes, signature: str | None, bearer: str | None) -> bool:
    secret = get_settings().alert_webhook_secret.get_secret_value()
    if signature and hmac.compare_digest(signature, sign(body, secret)):
        return True
    return bool(bearer and hmac.compare_digest(bearer, secret))
