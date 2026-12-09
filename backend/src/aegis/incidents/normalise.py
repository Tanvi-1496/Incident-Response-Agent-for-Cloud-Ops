"""Normalise source-specific alert payloads into ``AlertEvent``."""

from __future__ import annotations

from aegis.incidents.schemas import AlertEvent, AlertmanagerPayload, Severity

# Prometheus convention: critical / warning / info. ``page`` is an explicit SEV1 opt-in label.
_SEVERITY: dict[str, Severity] = {
    "page": "sev1",
    "critical": "sev2",
    "high": "sev2",
    "warning": "sev3",
    "medium": "sev3",
    "info": "sev4",
    "low": "sev4",
}


def map_severity(label: str | None) -> Severity:
    if label and label.lower() in ("sev1", "sev2", "sev3", "sev4"):
        return label.lower()  # type: ignore[return-value]
    return _SEVERITY.get((label or "").lower(), "sev3")


def from_alertmanager(payload: AlertmanagerPayload) -> list[AlertEvent]:
    out: list[AlertEvent] = []
    for a in payload.alerts:
        labels = {str(k)[:128]: str(v)[:512] for k, v in a.labels.items()}
        service = labels.get("service") or labels.get("app") or labels.get("job")
        ends = a.endsAt if a.endsAt and a.endsAt.year > 1 else None
        out.append(
            AlertEvent(
                source="alertmanager",
                alertname=labels.get("alertname", "unnamed")[:128],
                status="resolved" if a.status == "resolved" else "firing",
                severity=map_severity(labels.get("severity")),
                service=service,
                namespace=labels.get("namespace"),
                labels=labels,
                annotations={str(k)[:128]: str(v)[:4000] for k, v in a.annotations.items()},
                starts_at=a.startsAt,
                ends_at=ends,
            )
        )
    return out
