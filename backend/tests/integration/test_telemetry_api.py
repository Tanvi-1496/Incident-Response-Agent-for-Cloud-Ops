"""Read-only telemetry explorer: catalogue queries only, validated parameters, redacted untrusted output."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.integration.helpers import client, login, make_user

pytestmark = pytest.mark.integration


def _write(d: Path, template: str, name: str, body: dict[str, object]) -> None:
    (d / template).mkdir(parents=True, exist_ok=True)
    (d / template / f"{name}.json").write_text(json.dumps(body), encoding="utf-8")


async def test_explorer_runs_only_catalogue_queries_and_redacts(db: None, fixtures_dir: Path) -> None:
    _write(
        fixtures_dir,
        "db_pool_utilisation",
        "inventory",
        {
            "type": "series",
            "rel": True,
            "series": [{"labels": {"service": "inventory"}, "points": [[-60, 0.8], [0, 1.0]]}],
        },
    )
    _write(
        fixtures_dir,
        "error_logs",
        "inventory",
        {
            "type": "logs",
            "rel": True,
            "lines": [{"ts": -5, "line": "timeout acquiring connection; password=hunter2-very-secret"}],
        },
    )
    await make_user("viewer1", "viewer")
    async with client() as c:
        assert (await c.get("/api/v1/telemetry/catalogue")).status_code == 401
        h = await login(c, "viewer1")
        cat = (await c.get("/api/v1/telemetry/catalogue", headers=h)).json()
        names = {t["name"] for t in cat}
        assert {"db_pool_utilisation", "error_logs", "logs_matching", "error_traces"} <= names
        assert "service_inventory" not in names and "recent_changes" not in names

        r = await c.get(
            "/api/v1/telemetry/query",
            params={"template": "db_pool_utilisation", "service": "inventory"},
            headers=h,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["backend"] == "fixture" and body["unit"] == "ratio"
        assert [p[1] for p in body["result"]["series"][0]["points"]] == [0.8, 1.0]

        logs = (
            await c.get(
                "/api/v1/telemetry/query",
                params={"template": "error_logs", "service": "inventory"},
                headers=h,
            )
        ).json()
        line = logs["result"]["lines"][0]["line"]
        assert "hunter2" not in line and "timeout acquiring connection" in line

        # Not in the catalogue, injection-shaped parameters, missing text, range caps: all refused.
        bad = [
            ({"template": "up", "service": "inventory"}, 404),
            ({"template": "service_inventory", "service": "inventory"}, 404),
            ({"template": "error_ratio", "service": 'inventory"} or vector(1) #'}, 422),
            ({"template": "logs_matching", "service": "inventory"}, 422),
            ({"template": "error_ratio", "service": "inventory", "minutes": 100000}, 422),
        ]
        for params, code in bad:
            assert (await c.get("/api/v1/telemetry/query", params=params, headers=h)).status_code == code, (
                params
            )
