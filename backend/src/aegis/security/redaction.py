"""Secret and personal-data redaction applied to every piece of telemetry before it reaches an LLM,
the database or the UI.

Two detectors: known credential patterns, and high-entropy tokens (random-looking strings of 24+ chars).
Redactions are replaced with a typed marker, e.g. ``[REDACTED:aws_access_key]``, so evidence stays readable.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "private_key",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    ),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("slack_token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{20,}\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("bearer_token", re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("connection_string", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:[^\s@/]+@[^\s]+", re.I)),
    (
        "secret_assignment",
        re.compile(
            r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)"
            r"(\s*[=:]\s*|\"\s*:\s*\")([^\s\"',;]{4,})"
        ),
    ),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("card_number", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
]

_TOKEN = re.compile(r"[A-Za-z0-9+/_=\-]{24,}")
_HEXISH = re.compile(r"^[0-9a-f]+$")
# Identifiers we must not destroy: trace ids, span ids, sha256 digests, UUIDs are hex/structured, low risk.
_ALLOW = re.compile(r"^[0-9a-f]{16}$|^[0-9a-f]{32}$|^[0-9a-f]{64}$")


def shannon_entropy(s: str) -> float:
    if not s:
        return 0.0
    counts = Counter(s)
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def _luhn_ok(digits: str) -> bool:
    nums = [int(c) for c in digits if c.isdigit()]
    if not 13 <= len(nums) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(nums)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


@dataclass
class RedactionReport:
    counts: Counter[str] = field(default_factory=Counter)

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def redact(text: str, report: RedactionReport | None = None) -> str:
    rep = report if report is not None else RedactionReport()

    for name, pat in _PATTERNS:

        def _sub(m: re.Match[str], name: str = name) -> str:
            if name == "card_number" and not _luhn_ok(m.group(0)):
                return m.group(0)
            rep.counts[name] += 1
            if name == "secret_assignment":
                return f"{m.group(1)}{m.group(2)}[REDACTED:{name}]"
            if name == "bearer_token":
                return f"{m.group(1)} [REDACTED:{name}]"
            return f"[REDACTED:{name}]"

        text = pat.sub(_sub, text)

    def _entropy(m: re.Match[str]) -> str:
        tok = m.group(0)
        if "REDACTED" in tok or _ALLOW.match(tok.lower()) or _HEXISH.match(tok.lower()):
            return tok
        has_upper = any(c.isupper() for c in tok)
        has_lower = any(c.islower() for c in tok)
        has_digit = any(c.isdigit() for c in tok)
        if has_upper and has_lower and has_digit and shannon_entropy(tok) >= 4.0:
            rep.counts["high_entropy"] += 1
            return "[REDACTED:high_entropy]"
        return tok

    return _TOKEN.sub(_entropy, text)


def redact_obj(value: Any, report: RedactionReport | None = None) -> Any:
    """Recursively redact strings inside dicts/lists. Keys that name secrets have their values removed."""
    rep = report if report is not None else RedactionReport()
    if isinstance(value, str):
        return redact(value, rep)
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            if re.search(
                r"(?i)(password|secret|token|api[_-]?key|authorization|cookie)", str(k)
            ) and isinstance(v, str):
                rep.counts["secret_field"] += 1
                out[k] = "[REDACTED:secret_field]"
            else:
                out[k] = redact_obj(v, rep)
        return out
    if isinstance(value, list | tuple):
        return [redact_obj(v, rep) for v in value]
    return value
