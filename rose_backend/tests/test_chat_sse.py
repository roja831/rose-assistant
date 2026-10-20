"""
In-process end-to-end test for the /api/chat/send streaming upgrade.

Uses httpx ASGI transport against the real FastAPI app. The LLM layer is
stubbed to a provider that streams deterministic tokens so no network/Ollama
is required. Verifies:
- legacy JSON reply path still returns the original shape (backward compat)
- SSE path streams token events then a done event
- SSE path persists the assistant message
"""

from __future__ import annotations

import asyncio
import json
import uuid

import httpx
import pytest
from sqlalchemy import select

from models.database import AsyncSessionLocal, Message, User


@pytest.fixture()
def api_client(monkeypatch, tmp_path):
    """FastAPI app wired to a fake streamed provider + a test user.

    Uses an ISOLATED SQLite database so the real `rose.db` is never touched.
    """
    monkeypatch.setattr(pr, "reset_provider_health", lambda: None)

    # Local fallback streams deterministic chunks — mirrors provider routing
    # without any network dependency.
    async def fake_local_stream(**kwargs):
        yield "Hello"
        yield ", how are"
        yield " you?"

    from core.llm import llm_client as local_client
    monkeypatch.setattr(local_client, "stream_chat", fake_local_stream)
    # Force the provider router directly to the fake local fallback by making
    # it believe there are no cloud providers.
    monkeypatch.setattr(pr, "_ollama_cloud_api_key", lambda: None)
    monkeypatch.setattr(pr, "_groq_api_key", lambda: None)

    # ── Isolated DB ──────────────────────────────────────────────────────────
    import models.database as dbmod
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from sqlalchemy import event

    db_path = tmp_path / f"sse_{uuid.uuid4().hex[:8]}.db"
    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}", connect_args={"timeout": 30}
    )
    event.listen(test_engine.sync_engine, "connect", dbmod._set_sqlite_pragmas)

    async def _create():
        async with test_engine.begin() as conn:
            await conn.run_sync(dbmod.Base.metadata.create_all)

    asyncio.run(_create())
    TestSession = async_sessionmaker(test_engine, expire_on_commit=False)

    # Patch so get_db()/lazy imports inside the app use the isolated DB.
    monkeypatch.setattr(dbmod, "engine", test_engine)
    monkeypatch.setattr(dbmod, "AsyncSessionLocal", TestSession)

    from api.chat import router as chat_router
    from main import app

    user_id = uuid.uuid4()
    token = _make_token(user_id)

    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {token}"},
    )
    asyncio.run(_seed_user(user_id, TestSession))
    yield client, user_id, chat_router

    async def _teardown():
        await test_engine.dispose()
        for suffix in ("", "-wal", "-shm"):
            try:
                import os
                os.remove(str(db_path) + suffix)
            except OSError:
                pass

    asyncio.run(_teardown())


def test_legacy_json_send_returns_original_shape(api_client):
    client, user_id, _router = api_client
    conv_id = f"main-{uuid.uuid4().hex[:8]}"

    async def run():
        resp = await client.post(
            "/api/chat/send",
            json={"conversation_id": conv_id, "content": "hello there", "type": "text"},
        )
        return resp

    resp = asyncio.run(run())
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert set(data.keys()).issuperset({"user_message", "ai_message", "intent", "structured_results"})
    assert data["ai_message"]["content"] == "Hello, how are you?"
    assert data["user_message"]["content"].startswith("hello")


def test_sse_send_streams_tokens_then_done(api_client):
    client, user_id, _router = api_client
    conv_id = f"conv-{uuid.uuid4()}"

    async def run():
        async with client.stream(
            "POST",
            "/api/chat/send",
            json={"conversation_id": conv_id, "content": "stream me", "type": "text"},
            headers={"Accept": "text/event-stream"},
        ) as resp:
            assert resp.status_code == 200
            body = ""
            async for chunk in resp.aiter_text():
                body += chunk
        return resp, body

    resp, body = asyncio.run(run())
    assert resp.headers["content-type"].startswith("text/event-stream")
    tokens = [json.loads(l[5:]) for l in body.splitlines() if l.startswith("data: ")]

    # The stream OPENS with a `thinking` keepalive: it is yielded before the
    # (slow) semantic pipeline runs so the client can show its typing indicator
    # immediately instead of waiting 35s+ in silence. It carries no content, so
    # the first CONTENT event must still be a token — a keepalive must never be
    # mistaken for streamed text.
    assert tokens[0]["type"] == "thinking"
    content_events = [t for t in tokens if t["type"] != "thinking"]
    assert content_events[0]["type"] == "token"

    streamed = "".join(t["text"] for t in content_events if t["type"] == "token")
    assert streamed == "Hello, how are you?"
    done = tokens[-1]
    assert done["type"] == "done"
    assert done["ai_message"]["content"] == "Hello, how are you?"


def test_sse_send_persists_assistant_message(api_client):
    client, user_id, _router = api_client
    conv_id = f"conv-{uuid.uuid4()}"

    async def run():
        async with client.stream(
            "POST",
            "/api/chat/send",
            json={"conversation_id": conv_id, "content": "persist me", "type": "text"},
            headers={"Accept": "text/event-stream"},
        ) as resp:
            async for _ in resp.aiter_text():
                pass
        # Resolve the session dynamically so the isolated test DB is used.
        import models.database as dbmod
        async with dbmod.AsyncSessionLocal() as db:
            rows = (
                await db.execute(
                    select(Message)
                    .where(Message.conversation_id == conv_id, Message.role == "assistant")
                )
            ).scalars().all()
            return rows

    rows = asyncio.run(run())
    assert len(rows) == 1
    assert rows[0].content == "Hello, how are you?"


# ─── Helpers ─────────────────────────────────────────────────────────────────

import core.llm.provider_router as pr  # noqa: E402


def _make_token(user_id: str) -> str:
    from jose import jwt
    from api.auth import SECRET_KEY, ALGORITHM
    from datetime import datetime, timedelta

    payload = {"sub": str(user_id), "exp": datetime.utcnow() + timedelta(minutes=30)}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


async def _seed_user(user_id: str, Session=None) -> None:
    Session = Session or AsyncSessionLocal
    async with Session() as db:
        existing = (await db.execute(select(User).where(User.id == str(user_id)))).scalar_one_or_none()
        if existing:
            return
        db.add(
            User(
                id=str(user_id),
                full_name="Test User",
                username=f"tester_{user_id.hex[:6]}",
                email=f"tester_{user_id.hex[:6]}@test.local",
                hashed_password="not-used",
            )
        )
        await db.commit()