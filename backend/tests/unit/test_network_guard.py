import httpx
import pytest


def test_unit_tests_cannot_reach_the_network() -> None:
    with pytest.raises(RuntimeError, match="network connection"):
        httpx.get("https://example.com", timeout=3)
