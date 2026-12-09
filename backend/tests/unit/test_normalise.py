from datetime import UTC, datetime

from aegis.incidents.normalise import from_alertmanager, map_severity
from aegis.incidents.schemas import AlertEvent, AlertmanagerPayload
from aegis.incidents.service import fingerprint


def test_severity_mapping() -> None:
    assert map_severity("critical") == "sev2"
    assert map_severity("page") == "sev1"
    assert map_severity("SEV4") == "sev4"
    assert map_severity(None) == "sev3"


def test_alertmanager_normalisation() -> None:
    payload = AlertmanagerPayload.model_validate(
        {
            "status": "firing",
            "alerts": [
                {
                    "status": "firing",
                    "labels": {
                        "alertname": "HighErrorRate",
                        "service": "orders",
                        "namespace": "meridian",
                        "severity": "critical",
                    },
                    "annotations": {"summary": "orders 5xx above 5%"},
                    "startsAt": "2026-12-09T10:00:00Z",
                    "endsAt": "0001-01-01T00:00:00Z",
                }
            ],
        }
    )
    [a] = from_alertmanager(payload)
    assert a.alertname == "HighErrorRate" and a.service == "orders" and a.severity == "sev2"
    assert a.ends_at is None


def test_fingerprint_ignores_volatile_labels() -> None:
    base = dict(source="alertmanager", alertname="X", service="s", namespace="n", starts_at=datetime.now(UTC))
    a = AlertEvent(**base, labels={"pod": "s-abc", "code": "500"})  # type: ignore[arg-type]
    b = AlertEvent(**base, labels={"pod": "s-xyz", "code": "500"})  # type: ignore[arg-type]
    c = AlertEvent(**base, labels={"pod": "s-abc", "code": "503"})  # type: ignore[arg-type]
    assert fingerprint(a) == fingerprint(b) != fingerprint(c)
