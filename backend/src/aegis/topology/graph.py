"""Service dependency graph: pure functions over ``caller → callee`` edges.

Vocabulary: if ``orders`` calls ``inventory``, then ``inventory`` is a *dependency* of ``orders`` and ``orders`` is a
*dependant* of ``inventory``. When ``inventory`` fails, its dependants (transitively) are the **blast radius**:
they are where symptoms appear even though nothing is wrong with them.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any

# Trace data is untrusted input: accept only plain service names, and a bounded number of them.
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,127}$")
MAX_EDGES = 2000


@dataclass(frozen=True)
class Edge:
    caller: str
    callee: str
    calls: int


@dataclass
class Topology:
    edges: list[Edge] = field(default_factory=list)

    @classmethod
    def from_pairs(cls, raw: list[dict[str, Any]]) -> Topology:
        """Build from Jaeger-style ``{"parent", "child", "callCount"}`` records, dropping self-calls,
        malformed names and duplicates (call counts are summed)."""
        counts: dict[tuple[str, str], int] = {}
        for r in raw[:MAX_EDGES]:
            p, c = str(r.get("parent", "")), str(r.get("child", ""))
            if p == c or not _NAME.match(p) or not _NAME.match(c):
                continue
            try:
                n = max(0, int(r.get("callCount", 0)))
            except (TypeError, ValueError):
                n = 0
            counts[(p, c)] = counts.get((p, c), 0) + n
        return cls([Edge(p, c, n) for (p, c), n in sorted(counts.items())])

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Topology:
        return cls([Edge(e["caller"], e["callee"], int(e.get("calls", 0))) for e in d.get("edges", [])])

    def to_dict(self) -> dict[str, Any]:
        return {
            "services": self.services(),
            "edges": [{"caller": e.caller, "callee": e.callee, "calls": e.calls} for e in self.edges],
        }

    def services(self) -> list[str]:
        return sorted({e.caller for e in self.edges} | {e.callee for e in self.edges})

    def _walk(self, start: str, forward: bool) -> dict[str, int]:
        """Breadth-first: every service reachable from ``start`` with its hop distance."""
        nxt: dict[str, set[str]] = {}
        for e in self.edges:
            a, b = (e.caller, e.callee) if forward else (e.callee, e.caller)
            nxt.setdefault(a, set()).add(b)
        seen: dict[str, int] = {}
        q = deque([(start, 0)])
        while q:
            s, d = q.popleft()
            for n in sorted(nxt.get(s, ())):
                if n != start and n not in seen:
                    seen[n] = d + 1
                    q.append((n, d + 1))
        return seen

    def dependencies(self, service: str) -> dict[str, int]:
        """What ``service`` calls, directly or indirectly, with hop counts."""
        return self._walk(service, forward=True)

    def dependants(self, service: str) -> dict[str, int]:
        """Who calls ``service``, directly or indirectly: the blast radius if it fails."""
        return self._walk(service, forward=False)

    def depends_on(self, service: str, other: str) -> bool:
        return other in self.dependencies(service)
