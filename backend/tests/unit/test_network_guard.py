import socket

import httpx
import pytest

# A literal TEST-NET-1 address (RFC 5737): no DNS lookup, so the guard is reached whatever the resolver does, and
# trust_env=False keeps a loopback HTTP(S) proxy from the environment out of the path.
OUTSIDE = "192.0.2.1"


def test_unit_tests_cannot_reach_the_network() -> None:
    with pytest.raises(RuntimeError, match="network connection"):
        httpx.get(f"http://{OUTSIDE}/", timeout=3, trust_env=False)


def test_raw_sockets_are_guarded_too() -> None:
    with pytest.raises(RuntimeError, match="network connection"):
        socket.create_connection((OUTSIDE, 80), timeout=1)
