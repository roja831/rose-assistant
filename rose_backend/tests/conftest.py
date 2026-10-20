"""
Shared pytest fixtures for ROSE backend tests.

Each test gets an isolated SQLite database file (fresh schema + empty),
created via `Base.metadata.create_all` and dropped afterward. This keeps the
real `rose.db` untouched and makes tests deterministic.
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid

import pytest

# ─── Test environment ────────────────────────────────────────────────────────
# `api.auth` reads ROSE_SECRET_KEY at import time and hard-fails when it is
# missing (production guard). Tests must therefore install a deterministic
# throwaway secret BEFORE any backend module is imported, otherwise collection
# aborts with "ROSE_SECRET_KEY environment variable is not set".
#
# ROSE_DATABASE_URL is pinned to a scratch file inside pytest's tmp dir so that
# importing `models.database` can never create or migrate the real `rose.db`.
os.environ.setdefault("ROSE_SECRET_KEY", "rose-test-secret-do-not-use-in-prod")
os.environ.setdefault(
    "ROSE_DATABASE_URL",
    "sqlite+aiosqlite:///" + os.path.join(os.environ.get("TEMP", "."), "rose_pytest_never_used.db"),
)
# Never let the APScheduler background jobs spin up during tests.
os.environ.setdefault("DISABLE_SCHEDULER", "1")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture()
def db_engine(tmp_path, monkeypatch):
    """Build a fresh isolated async SQLite engine with the full schema.

    Reuses the SAME SQLite pragma listener as the real engine so foreign-key
    enforcement + WAL mode behave identically in tests. Also redirects the
    ChromaDB semantic store to a temp dir so test-originated embeddings never
    touch the real `./chroma_data`.
    """
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from sqlalchemy import event
    from models.database import Base, _set_sqlite_pragmas

    db_path = tmp_path / f"test_{uuid.uuid4().hex[:8]}.db"
    url = f"sqlite+aiosqlite:///{db_path}"

    engine = create_async_engine(url, echo=False, connect_args={"timeout": 30})
    event.listen(engine.sync_engine, "connect", _set_sqlite_pragmas)

    # Redirect semantic memory writes to an isolated ChromaDB dir.
    import core.memory.semantic_memory as sm
    monkeypatch.setattr(sm, "CHROMA_DIR", str(tmp_path / "chroma_test"))
    monkeypatch.setattr(sm, "_client", None)
    monkeypatch.setattr(sm, "_client_ready", False)

    async def _setup():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_setup())

    Session = async_sessionmaker(engine, expire_on_commit=False)
    yield engine, Session

    async def _teardown():
        await engine.dispose()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(str(db_path) + suffix)
            except OSError:
                pass

    asyncio.run(_teardown())


@pytest.fixture
async def db_session(db_engine):
    _engine, Session = db_engine
    async with Session() as session:
        yield session


@pytest.fixture()
def seeded_user(db_engine):
    """Insert one user + return (user, session_factory)."""
    _engine, Session = db_engine
    user_id = str(uuid.uuid4())

    from models.database import User

    async def _seed():
        async with Session() as session:
            user = User(
                id=user_id,
                full_name="Roja Test",
                username=f"roja_{user_id[:8]}",
                email=f"roja_{user_id[:8]}@test.local",
                hashed_password="x",
            )
            session.add(user)
            await session.commit()
            return user

    return asyncio.run(_seed()), Session