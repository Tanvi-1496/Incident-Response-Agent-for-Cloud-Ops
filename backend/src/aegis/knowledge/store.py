"""Vector stores: Qdrant when reachable, an in-process store otherwise (same interface, same results)."""

from __future__ import annotations

import asyncio
import math
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from aegis.core.config import get_settings
from aegis.core.logging import get_logger

log = get_logger(__name__)
_NS = uuid.UUID("5d1b3f0e-8f43-4c55-9a59-6f0b3b2b7a11")


def point_id(key: str) -> str:
    """Qdrant ids must be UUIDs or integers; derive a stable one from a chunk id."""
    return str(uuid.uuid5(_NS, key))


@dataclass
class Hit:
    key: str
    score: float
    payload: dict[str, Any]


class VectorStore(Protocol):
    name: str

    async def ensure(self, collection: str, dim: int) -> bool:
        """Create the collection if missing. Returns True if it already existed."""
        ...

    async def count(self, collection: str) -> int: ...
    async def upsert(self, collection: str, items: list[tuple[str, list[float], dict[str, Any]]]) -> None: ...
    async def search(
        self, collection: str, vector: list[float], k: int, where: dict[str, list[str]] | None = None
    ) -> list[Hit]: ...
    async def drop(self, collection: str) -> None: ...
    async def collections(self) -> list[str]: ...


def _matches(payload: dict[str, Any], where: dict[str, list[str]] | None) -> bool:
    """A payload matches if, for every field, it shares at least one value with the filter."""
    for field, wanted in (where or {}).items():
        have = payload.get(field)
        have_set = set(have) if isinstance(have, list) else {have}
        if not have_set & set(wanted):
            return False
    return True


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


class InMemoryStore:
    name = "memory"

    def __init__(self) -> None:
        self._c: dict[str, dict[str, tuple[list[float], dict[str, Any]]]] = {}

    async def ensure(self, collection: str, dim: int) -> bool:
        existed = collection in self._c
        self._c.setdefault(collection, {})
        return existed

    async def count(self, collection: str) -> int:
        return len(self._c.get(collection, {}))

    async def upsert(self, collection: str, items: list[tuple[str, list[float], dict[str, Any]]]) -> None:
        c = self._c.setdefault(collection, {})
        for key, vec, payload in items:
            c[key] = (vec, payload)

    async def search(
        self, collection: str, vector: list[float], k: int, where: dict[str, list[str]] | None = None
    ) -> list[Hit]:
        hits = [
            Hit(key, cosine(vector, vec), payload)
            for key, (vec, payload) in self._c.get(collection, {}).items()
            if _matches(payload, where)
        ]
        hits.sort(key=lambda h: (-h.score, h.key))
        return hits[:k]

    async def drop(self, collection: str) -> None:
        self._c.pop(collection, None)

    async def collections(self) -> list[str]:
        return list(self._c)


class QdrantStore:
    """Thin async wrapper over the synchronous qdrant-client (calls run in a worker thread with a timeout)."""

    name = "qdrant"

    def __init__(self, url: str, timeout: float = 10.0) -> None:
        from qdrant_client import QdrantClient

        self._q = QdrantClient(url=url, timeout=int(timeout), check_compatibility=False)
        self._timeout = timeout

    async def _call(self, fn: Any, *a: Any, **kw: Any) -> Any:
        return await asyncio.wait_for(asyncio.to_thread(fn, *a, **kw), self._timeout)

    async def ensure(self, collection: str, dim: int) -> bool:
        from qdrant_client import models as qm

        if await self._call(self._q.collection_exists, collection):
            return True
        await self._call(
            self._q.create_collection,
            collection,
            vectors_config=qm.VectorParams(size=dim, distance=qm.Distance.COSINE),
        )
        return False

    async def count(self, collection: str) -> int:
        r = await self._call(self._q.count, collection, exact=True)
        return int(r.count)

    async def upsert(self, collection: str, items: list[tuple[str, list[float], dict[str, Any]]]) -> None:
        from qdrant_client import models as qm

        points = [
            qm.PointStruct(id=point_id(key), vector=vec, payload={**payload, "key": key})
            for key, vec, payload in items
        ]
        for i in range(0, len(points), 128):
            await self._call(self._q.upsert, collection, points=points[i : i + 128], wait=True)

    async def search(
        self, collection: str, vector: list[float], k: int, where: dict[str, list[str]] | None = None
    ) -> list[Hit]:
        from qdrant_client import models as qm

        flt = (
            qm.Filter(
                must=[qm.FieldCondition(key=f, match=qm.MatchAny(any=list(v))) for f, v in where.items()]
            )
            if where
            else None
        )
        r = await self._call(
            self._q.query_points, collection, query=vector, limit=k, query_filter=flt, with_payload=True
        )
        return [Hit(str(p.payload.get("key")), float(p.score), dict(p.payload)) for p in r.points]

    async def drop(self, collection: str) -> None:
        await self._call(self._q.delete_collection, collection)

    async def collections(self) -> list[str]:
        r = await self._call(self._q.get_collections)
        return [c.name for c in r.collections]


_STORE: VectorStore | None = None


async def get_store() -> VectorStore:
    """Qdrant if it answers, else the in-process store. Decided once per process and logged."""
    global _STORE
    if _STORE is None:
        s = get_settings()
        try:
            q = QdrantStore(s.qdrant_url, timeout=5.0)
            await q.collections()
            _STORE = q
        except Exception as e:  # unreachable, wrong version, timeout
            log.warning(
                "knowledge.qdrant_unavailable", url=s.qdrant_url, error=f"{type(e).__name__}: {e}"[:200]
            )
            _STORE = InMemoryStore()
        log.info("knowledge.store", backend=_STORE.name)
    return _STORE


def set_store(store: VectorStore | None) -> None:
    """For tests and the eval harness."""
    global _STORE
    _STORE = store
