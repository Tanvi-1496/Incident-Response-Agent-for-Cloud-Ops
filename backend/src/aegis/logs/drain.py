"""A compact Drain log-template miner (He et al., ICWS 2017).

Lines are tokenised, variable-looking tokens are masked up front, then each line is routed through a
fixed-depth prefix tree keyed by token count and leading tokens to a small set of clusters. A line joins the
most similar cluster when similarity >= ``sim_threshold``; differing positions in that cluster become ``<*>``.

Own implementation (rather than drain3) to avoid its dependency conflicts and to keep templates deterministic.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

_MASKS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "<UUID>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b"), "<IP>"),
    (re.compile(r"\b0x[0-9a-f]+\b|\b[0-9a-f]{16,}\b", re.I), "<HEX>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?\b"), "<TS>"),
    (re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?:ms|s|%|b|kb|mb)?\b", re.I), "<NUM>"),
]
_WILDCARD = "<*>"


def mask(text: str) -> str:
    for pat, repl in _MASKS:
        text = pat.sub(repl, text)
    return text


def message_of(line: str) -> str:
    """For JSON log lines, mine the human-meaningful fields, not timestamps and ids."""
    s = line.strip()
    if s.startswith("{"):
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            return s
        if isinstance(obj, dict):
            parts = [str(obj.get(k)) for k in ("level", "msg", "message", "error", "exception") if obj.get(k)]
            if obj.get("route"):
                parts.append(f"route={obj['route']}")
            if obj.get("status"):
                parts.append(f"status={obj['status']}")
            return " ".join(parts) or s
    return s


@dataclass
class Cluster:
    id: int
    tokens: list[str]
    size: int = 0
    first_ts: float | None = None
    last_ts: float | None = None
    samples: list[str] = field(default_factory=list)

    @property
    def template(self) -> str:
        return " ".join(self.tokens)


class Drain:
    def __init__(self, depth: int = 4, sim_threshold: float = 0.5, max_children: int = 100) -> None:
        self.depth = max(depth - 2, 1)
        self.sim = sim_threshold
        self.max_children = max_children
        self.root: dict[int, dict[str, object]] = {}
        self.clusters: list[Cluster] = []

    @staticmethod
    def _tokens(text: str) -> list[str]:
        return mask(text).split()

    def _similarity(self, a: list[str], b: list[str]) -> tuple[float, int]:
        same = params = 0
        for x, y in zip(a, b, strict=True):
            if x == _WILDCARD:
                params += 1
            elif x == y:
                same += 1
        return same / len(a), params

    def add(self, text: str, ts: float | None = None) -> Cluster:
        toks = self._tokens(text) or ["<EMPTY>"]
        node: dict[str, object] = self.root.setdefault(len(toks), {})
        for tok in toks[: self.depth]:
            key = _WILDCARD if any(c.isdigit() for c in tok) or tok.startswith("<") else tok
            if key not in node and len(node) >= self.max_children:
                key = _WILDCARD
            node = node.setdefault(key, {})  # type: ignore[assignment]
        leaf: list[Cluster] = node.setdefault("__clusters__", [])  # type: ignore[assignment]
        best, best_sim, best_params = None, -1.0, -1
        for c in leaf:
            sim, params = self._similarity(c.tokens, toks)
            if sim > best_sim or (sim == best_sim and params > best_params):
                best, best_sim, best_params = c, sim, params
        if best is None or best_sim < self.sim:
            best = Cluster(id=len(self.clusters) + 1, tokens=list(toks))
            leaf.append(best)
            self.clusters.append(best)
        else:
            best.tokens = [x if x == y else _WILDCARD for x, y in zip(best.tokens, toks, strict=True)]
        best.size += 1
        if ts is not None:
            best.first_ts = ts if best.first_ts is None else min(best.first_ts, ts)
            best.last_ts = ts if best.last_ts is None else max(best.last_ts, ts)
        if len(best.samples) < 2:
            best.samples.append(text[:300])
        return best

    def top(self, n: int = 10) -> list[Cluster]:
        return sorted(self.clusters, key=lambda c: (-c.size, c.id))[:n]
