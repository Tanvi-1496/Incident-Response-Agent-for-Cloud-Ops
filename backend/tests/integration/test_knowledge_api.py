"""Knowledge page API: corpus search with the agents' mode, documents, validated memory. Read-only."""

from __future__ import annotations

from pathlib import Path

import pytest

from aegis.knowledge import retriever
from aegis.knowledge.embeddings import HashingEmbedder
from aegis.knowledge.retriever import KnowledgeIndex
from aegis.knowledge.store import InMemoryStore
from tests.integration.helpers import client, login, make_user

pytestmark = pytest.mark.integration
CORPUS = Path(__file__).resolve().parents[3] / "knowledge"


@pytest.fixture
async def index() -> object:
    idx = await KnowledgeIndex.open(CORPUS, store=InMemoryStore(), embedder=HashingEmbedder(), reranker=None)
    retriever._INDEX = idx
    yield idx
    retriever.reset_index()


async def test_search_documents_and_memory(db: None, index: KnowledgeIndex) -> None:
    await make_user("viewer1", "viewer")
    async with client() as c:
        assert (await c.get("/api/v1/knowledge/search", params={"q": "pool"})).status_code == 401
        h = await login(c, "viewer1")
        r = await c.get(
            "/api/v1/knowledge/search", params={"q": "database connection pool exhausted"}, headers=h
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["index"]["documents"] == len(index.docs) and body["results"]
        top = body["results"][0]
        assert "pool" in (top["title"] + top["snippet"]).lower()
        assert len({x["doc_id"] for x in body["results"]}) == len(body["results"])  # one hit per document

        doc = (await c.get(f"/api/v1/knowledge/documents/{top['doc_id']}", headers=h)).json()
        assert doc["id"] == top["doc_id"] and len(doc["body"]) > 100
        docs = (await c.get("/api/v1/knowledge/documents", headers=h)).json()
        assert len(docs) == len(index.docs)
        assert (await c.get("/api/v1/knowledge/documents/nope", headers=h)).status_code == 404
        assert (await c.get("/api/v1/knowledge/search", params={"q": "x"}, headers=h)).status_code == 422
        assert (
            await c.get("/api/v1/knowledge/search", params={"q": "pool", "kind": "a;b"}, headers=h)
        ).status_code == 422
        assert (await c.get("/api/v1/knowledge/memory", headers=h)).json() == []


async def test_compiled_runbooks_api(db: None) -> None:
    await make_user("viewer1", "viewer")
    async with client() as c:
        assert (await c.get("/api/v1/knowledge/runbooks/compiled")).status_code == 401
        h = await login(c, "viewer1")
        books = {b["id"]: b for b in (await c.get("/api/v1/knowledge/runbooks/compiled", headers=h)).json()}
    pool = books["rb-db-pool-exhaustion"]
    assert pool["ok"] and pool["errors"] == []
    assert [(s["id"], s["action"], s["tier"], s["required_role"]) for s in pool["steps"]] == [
        ("restart-leaking-service", "rollout_restart", "MEDIUM", "approver"),
        ("add-capacity", "scale_replicas", "MEDIUM", "approver"),
    ]
    assert books["rb-bad-deployment-rollback"]["steps"][0]["required_role"] == "admin"
