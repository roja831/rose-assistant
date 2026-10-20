"""Regression tests for the chat-thread identity bug.

Symptom the user reported: the app's single chat thread kept renaming itself
between "New Chat" and "Main Chat".

Cause: typed chat stored the default thread as `u:<user>:main` ("New Chat")
while voice calls created a SECOND row with the literal id `main`
("Main Chat"). `GET /conversations` strips the per-user prefix, so both rows
were listed under the id `main` and the app showed whichever was newest.

These tests pin the fixed behaviour:
- one row per user for the default chat, written to by chat AND voice
- the thread's name never changes on its own (no auto-rename, ever)
- legacy duplicate rows merge into one on the next write
- rename/delete work with the display id the app actually holds
"""

from __future__ import annotations

import asyncio
import uuid

import httpx
import pytest
from sqlalchemy import select

from models.database import AsyncSessionLocal, Conversation, Message, User
import core.llm.provider_router as pr


@pytest.fixture()
def api_client(monkeypatch, tmp_path):
    """FastAPI app on an ISOLATED SQLite DB with a stubbed streaming LLM."""
    monkeypatch.setattr(pr, "reset_provider_health", lambda: None)

    async def fake_local_stream(**kwargs):
        yield "Hello"
        yield ", how are"
        yield " you?"

    from core.llm import llm_client as local_client
    monkeypatch.setattr(local_client, "stream_chat", fake_local_stream)
    monkeypatch.setattr(pr, "_ollama_cloud_api_key", lambda: None)
    monkeypatch.setattr(pr, "_groq_api_key", lambda: None)

    # Voice transcripts would otherwise run the full extraction pipeline
    # (real LLM calls) — replace it with a no-op.
    async def _no_extract(*args, **kwargs):
        return None

    monkeypatch.setattr("api.voice.extract_and_classify_all", _no_extract)

    import models.database as dbmod
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from sqlalchemy import event

    db_path = tmp_path / f"conv_{uuid.uuid4().hex[:8]}.db"
    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}", connect_args={"timeout": 30}
    )
    event.listen(test_engine.sync_engine, "connect", dbmod._set_sqlite_pragmas)

    async def _create():
        async with test_engine.begin() as conn:
            await conn.run_sync(dbmod.Base.metadata.create_all)

    asyncio.run(_create())
    TestSession = async_sessionmaker(test_engine, expire_on_commit=False)

    monkeypatch.setattr(dbmod, "engine", test_engine)
    monkeypatch.setattr(dbmod, "AsyncSessionLocal", TestSession)

    from main import app

    user_id = uuid.uuid4()
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": f"Bearer {_make_token(user_id)}"},
    )
    asyncio.run(_seed_user(user_id, TestSession))
    yield client, user_id, TestSession

    async def _teardown():
        await test_engine.dispose()
        for suffix in ("", "-wal", "-shm"):
            try:
                import os
                os.remove(str(db_path) + suffix)
            except OSError:
                pass

    asyncio.run(_teardown())


async def _rows(session_factory, model):
    async with session_factory() as db:
        return (await db.execute(select(model))).scalars().all()


def test_chat_and_voice_share_one_default_conversation(api_client):
    """A typed message and a voice transcript must land in the SAME thread."""
    client, user_id, Session = api_client
    storage_id = f"u:{user_id}:main"

    async def run():
        chat = await client.post(
            "/api/chat/send",
            json={"conversation_id": "main", "content": "hello rose", "type": "text"},
        )
        voice = await client.post(
            "/api/voice/save-call",
            json={"conversation_id": "main", "transcript": "I took my tablets today"},
        )
        convs = await _rows(Session, Conversation)
        msgs = await _rows(Session, Message)
        return chat, voice, convs, msgs

    chat, voice, convs, msgs = asyncio.run(run())
    assert chat.status_code == 200, chat.text
    assert voice.status_code == 200, voice.text
    assert voice.json()["ok"] is True

    # Exactly one default thread, titled consistently.
    assert len(convs) == 1, [c.id for c in convs]
    assert convs[0].id == storage_id
    assert convs[0].title == "New Chat"

    # Chat reply + voice transcript share the conversation.
    assert len(msgs) == 3
    assert {m.conversation_id for m in msgs} == {storage_id}


def test_legacy_duplicate_default_rows_are_merged(api_client):
    """Existing installs with both 'main' and 'u:<user>:main' collapse to one."""
    client, user_id, Session = api_client
    storage_id = f"u:{user_id}:main"

    async def seed():
        async with Session() as db:
            db.add_all([
                # The legacy voice writer's row (title it used) …
                Conversation(id="main", user_id=str(user_id), title="Main Chat"),
                # … and the canonical per-user row used by typed chat.
                Conversation(id=storage_id, user_id=str(user_id), title="New Chat"),
            ])
            await db.flush()
            db.add_all([
                Message(id=str(uuid.uuid4()), conversation_id="main",
                        role="assistant", type="text", content="voice transcript"),
                Message(id=str(uuid.uuid4()), conversation_id=storage_id,
                        role="user", type="text", content="typed message"),
            ])
            await db.commit()

    async def run():
        listed = await client.get("/api/chat/conversations")
        # Any read/write on the default chat triggers the merge.
        fetched = await client.get(
            "/api/chat/messages", params={"conversation_id": "main"}
        )
        convs = await _rows(Session, Conversation)
        msgs = await _rows(Session, Message)
        return listed, fetched, convs, msgs

    asyncio.run(seed())
    listed, fetched, convs, msgs = asyncio.run(run())

    # The list shows ONE entry under the id the app uses.
    items = listed.json()
    assert [i["id"] for i in items] == ["main"], items
    # …and the name is exactly the one the user last saw: no auto-rename.
    assert items[0]["title"] == "New Chat"

    # The duplicates are physically merged, keeping both messages.
    assert len(convs) == 1
    assert convs[0].id == storage_id
    assert convs[0].title == "New Chat"
    assert len(msgs) == 2
    assert {m.conversation_id for m in msgs} == {storage_id}
    assert fetched.status_code == 200


def test_rename_and_delete_default_chat_by_display_id(api_client):
    """The app holds the display id ('main') — rename/delete must resolve it."""
    client, user_id, Session = api_client

    async def run():
        await client.post(
            "/api/chat/send",
            json={"conversation_id": "main", "content": "hi", "type": "text"},
        )
        renamed = await client.patch(
            "/api/chat/conversations/main", json={"title": "Rose"}
        )
        listed = await client.get("/api/chat/conversations")
        deleted = await client.delete("/api/chat/conversations/main")
        convs = await _rows(Session, Conversation)
        msgs = await _rows(Session, Message)
        return renamed, listed, deleted, convs, msgs

    renamed, listed, deleted, convs, msgs = asyncio.run(run())
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["title"] == "Rose"
    assert [i["title"] for i in listed.json()] == ["Rose"]

    assert deleted.status_code == 200, deleted.text
    assert convs == []
    assert msgs == []


def test_user_created_chat_keeps_its_own_name_and_id(api_client):
    """Explicit new chats (uuid ids) are untouched by default-chat handling."""
    client, user_id, Session = api_client

    async def run():
        created = await client.post("/api/chat/conversations", json={"title": "Project"})
        conv_id = created.json()["id"]
        await client.post(
            "/api/chat/send",
            json={"conversation_id": conv_id, "content": "plan it", "type": "text"},
        )
        convs = await _rows(Session, Conversation)
        return created, conv_id, convs

    created, conv_id, convs = asyncio.run(run())
    assert created.status_code == 201, created.text
    titles = {c.id: c.title for c in convs}
    assert titles[conv_id] == "Project"


# ─── Helpers ────────────────────────────────────────────────────────────────

def _make_token(user_id) -> str:
    from jose import jwt
    from api.auth import SECRET_KEY, ALGORITHM
    from datetime import datetime, timedelta

    payload = {"sub": str(user_id), "exp": datetime.utcnow() + timedelta(minutes=30)}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


async def _seed_user(user_id, Session=None) -> None:
    Session = Session or AsyncSessionLocal
    async with Session() as db:
        existing = (
            await db.execute(select(User).where(User.id == str(user_id)))
        ).scalar_one_or_none()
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


def test_busy_call_summary_uses_the_same_default_conversation(api_client):
    """Busy-mode summaries must not spawn a second default-chat row either."""
    client, user_id, Session = api_client
    storage_id = f"u:{user_id}:main"

    async def run():
        await client.post(
            "/api/chat/send",
            json={"conversation_id": "main", "content": "hi", "type": "text"},
        )
        busy = await client.post(
            "/api/voice/busy-call-summary",
            json={
                "conversation_id": "main",
                "caller_number": "+911234567890",
                "activity": "class",
                "auto_reply_used": "I am in class",
            },
        )
        convs = await _rows(Session, Conversation)
        msgs = await _rows(Session, Message)
        return busy, convs, msgs

    busy, convs, msgs = asyncio.run(run())
    assert busy.status_code in (200, 201), busy.text
    assert len(convs) == 1
    assert convs[0].id == storage_id
    assert {m.conversation_id for m in msgs} == {storage_id}

