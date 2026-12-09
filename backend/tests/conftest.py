"""Test configuration.

Unit tests need nothing. Integration tests need PostgreSQL and Redis: set AEGIS_TEST_DATABASE_URL and
AEGIS_TEST_REDIS_URL (CI uses service containers; locally `docker compose up postgres redis`).
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest

TEST_DB = os.environ.get("AEGIS_TEST_DATABASE_URL")
TEST_REDIS = os.environ.get("AEGIS_TEST_REDIS_URL", "redis://localhost:6379/15")

os.environ.setdefault("AEGIS_ENV", "test")
os.environ.setdefault("AEGIS_LOG_JSON", "false")
os.environ.setdefault("AEGIS_LOG_LEVEL", "WARNING")
os.environ["AEGIS_LLM_PROVIDER"] = "heuristic"
os.environ["AEGIS_EMBEDDING_BACKEND"] = "hashing"
# The demo corpus is part of the repository; tests index it into the in-process vector store.
os.environ["AEGIS_KNOWLEDGE_DIR"] = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "knowledge"
)
if TEST_DB:
    os.environ["AEGIS_DATABASE_URL"] = TEST_DB
os.environ["AEGIS_REDIS_URL"] = TEST_REDIS


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if TEST_DB:
        return
    skip = pytest.mark.skip(reason="set AEGIS_TEST_DATABASE_URL to run integration tests")
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def _migrated() -> None:
    from alembic import command
    from alembic.config import Config

    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(here, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(here, "migrations"))
    # Rows left by the previous run can block a downgrade (0002 narrows a column; refusing to truncate data is
    # the right production behaviour), so the test database is emptied first.
    import sqlalchemy as sa

    url = sa.engine.make_url(TEST_DB)
    if not (url.database or "").endswith("_test"):
        raise RuntimeError(f"refusing to reset database {url.database!r}: test databases must end in _test")
    engine = sa.create_engine(url.set(drivername="postgresql+psycopg"))
    with engine.begin() as conn:
        conn.execute(sa.text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    engine.dispose()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


@pytest.fixture
async def db(_migrated: None) -> AsyncIterator[None]:
    """Clean database and Redis for each integration test."""
    from sqlalchemy import text

    from aegis.db.base import Base
    from aegis.db.session import dispose_engine, get_engine
    from aegis.events.bus import close_redis, get_redis

    engine = get_engine()
    tables = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        for seq in ("incident_key_seq", "evidence_key_seq", "action_key_seq"):
            await conn.execute(text(f"ALTER SEQUENCE {seq} RESTART WITH 1"))
    await get_redis().flushdb()
    yield
    await close_redis()
    await dispose_engine()


@pytest.fixture(autouse=True)
def _knowledge_in_memory() -> None:
    """Never reach a real Qdrant from tests; every test starts with an empty in-process store."""
    from aegis.knowledge.retriever import reset_index
    from aegis.knowledge.store import InMemoryStore, set_store

    set_store(InMemoryStore())
    reset_index()
