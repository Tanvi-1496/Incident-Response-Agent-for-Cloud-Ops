from __future__ import annotations

from typing import Any

import pytest

from aegis import demo


def test_rejects_unknown_service_and_fault() -> None:
    with pytest.raises(SystemExit):
        demo.inject("postgres", "db_pool_leak")
    with pytest.raises(SystemExit):
        demo.inject("inventory", "rm_rf")


def test_inject_posts_the_named_fault(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, Any]]] = []
    monkeypatch.setattr(demo, "_post", lambda s, p, b: calls.append((s, p, b)) or {"ok": True})
    demo.inject("inventory", "db_pool_leak")
    demo.reset("inventory")
    assert calls == [
        ("inventory", "faults", {"db_pool_leak": 0.05}),
        ("inventory", "faults", {"reset": True}),
        ("inventory", "restart", {}),
    ]
