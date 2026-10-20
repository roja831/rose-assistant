"""Regression tests for the "answer from the brain" behaviour.

Reported problem
----------------
    > what are my task to do
    [SEMANTIC] Running LangExtract for: 'what are my task to do'   <-- 12 seconds
    [CHAT] ROSE (module action): You have 1 pending task(s).       <-- a COUNT
    > which
    ROSE: "there might be some confusion… could you clarify"       <-- lost the thread

Three fixes are pinned here:

1. `detect_read_query` — such questions are answered straight from the database,
   with no Ollama round trip.
2. `_format_module_reply` — a READ reply carries the REAL rows, not a count, so
   the answer is useful and a follow-up ("which?") is answerable from history.
3. `save_conversation_memory` — everything the user says is learned into the
   same brain (SQLite + ChromaDB), skipping only noise.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.intelligence.orchestrator import detect_read_query
from core.memory.memory_engine import save_conversation_memory
from models.database import Base, Memory, User, _set_sqlite_pragmas


# ─── 1. Instant read-query detection ─────────────────────────────────────────

@pytest.mark.parametrize(
    "message,module",
    [
        ("what are my task to do", "task"),
        ("what are my tasks", "task"),
        ("my tasks", "task"),
        ("show my tasks", "task"),
        ("my assignments", "task"),
        ("list my todos", "task"),
        ("my medications", "medication"),
        ("show my medicines", "medication"),
        ("what bills are due", "bill"),
        ("my bills", "bill"),
        ("my expenses", "expense"),
        ("how much did i spend", "expense"),
        ("my shopping list", "shopping"),
        ("my inventory", "inventory"),
        ("my reminders", "reminder"),
        ("my calendar", "calendar"),
        ("my timeline", "timeline"),
        ("what do you remember about me", "memory"),
    ],
)
def test_read_queries_are_detected_instantly(message, module):
    hit = detect_read_query(message)
    assert hit is not None, message
    assert hit["module"] == module
    assert hit["action"] == "read"


@pytest.mark.parametrize(
    "message",
    [
        # Mutations must go through the semantic pipeline, never the read path.
        "add milk to my shopping list",
        "my electricity bill is 1450 due on the 20th",
        "I spent 500 on groceries",
        "remind me to call Arya at 6pm",
        "add paracetamol 500mg twice a day",
        "delete all my tasks",
        "call me in 10 minutes",
        "I have finished the DBMS assignment",
        # Ordinary chat.
        "hi",
        "what is the CM of Kerala",
        "I am going out by 5 o'clock",
        "",
    ],
)
def test_mutations_and_chat_are_not_read_queries(message):
    assert detect_read_query(message) is None, message


# ─── 2. READ replies carry the real rows ─────────────────────────────────────

def test_module_reply_lists_the_real_items():
    from api.chat import _format_module_reply

    success = {
        "module": "task",
        "action": "read",
        "message": "You have 2 pending task(s).",
        "data": [
            {"title": "DBMS assignment", "deadline": "2026-09-25T06:00:00",
             "priority": "high", "status": "pending"},
            {"title": "Buy groceries", "deadline": None, "priority": "low",
             "status": "pending"},
        ],
    }
    reply = _format_module_reply(success)
    assert "DBMS assignment" in reply          # the actual task name
    assert "Buy groceries" in reply
    assert "25 Sep" in reply                   # a human date, not raw ISO
    assert "You have 2 pending task(s)." in reply


def test_module_reply_leaves_writes_untouched():
    from api.chat import _format_module_reply

    success = {"module": "task", "action": "create",
               "message": "Created task 'DBMS assignment'", "data": {"title": "x"}}
    assert _format_module_reply(success) == "Created task 'DBMS assignment'"


def test_module_reply_handles_missing_data():
    from api.chat import _format_module_reply

    success = {"module": "task", "action": "read",
               "message": "You have no pending tasks.", "data": []}
    assert _format_module_reply(success) == "You have no pending tasks."


def test_module_reply_formats_medication_rows():
    from api.chat import _format_module_reply

    success = {
        "module": "medication", "action": "read",
        "message": "You have 2 medication(s).",
        "data": [
            {"name": "Paracetamol", "time": "08:00", "frequency": "twice a day"},
            {"name": "Paracetamol (evening)", "time": "20:00",
             "frequency": "twice a day"},
        ],
    }
    reply = _format_module_reply(success)
    assert "Paracetamol" in reply
    assert "Paracetamol (evening)" in reply


# ─── 3. Everything the user says is learned ──────────────────────────────────

@pytest.fixture()
def db(tmp_path):
    db_path = tmp_path / f"brain_{uuid.uuid4().hex[:8]}.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}", connect_args={"timeout": 30}
    )
    event.listen(engine.sync_engine, "connect", _set_sqlite_pragmas)

    async def _setup():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_setup())
    Session = async_sessionmaker(engine, expire_on_commit=False)

    async def _seed():
        async with Session() as s:
            s.add(User(id="u1", full_name="Roja", username="roja",
                       email="roja@test.local", hashed_password="x"))
            await s.commit()

    asyncio.run(_seed())
    yield Session
    asyncio.run(engine.dispose())


def _run(coro):
    return asyncio.run(coro)


def _learn(Session, text):
    async def go():
        async with Session() as s:
            mid = await save_conversation_memory("u1", text, s)
            rows = (await s.execute(select(Memory))).scalars().all()
            return mid, [(m.content, m.type, m.reinforce_count) for m in rows]

    return _run(go())


def test_user_statements_are_learned(db):
    mid, rows = _learn(db, "I have a habit of forgetting my wallet when going out")
    assert mid is not None
    assert len(rows) == 1
    content, mtype, _ = rows[0]
    assert "wallet" in content
    assert mtype == "conversation"


def test_saying_the_same_thing_reinforces_instead_of_duplicating(db):
    _learn(db, "My sister's birthday is March 5th")
    _learn(db, "My sister's birthday is March 5th")
    _mid, rows = _learn(db, "My sister's birthday is March 5th")
    assert len(rows) == 1, f"duplicated: {rows}"
    assert rows[0][2] >= 2


@pytest.mark.parametrize(
    "text",
    [
        "hi", "hello", "ok", "yes", "thanks", "which", "good night",
        "my tasks",                      # answered from the DB, not learned
        "what are my task to do",
        "show my medications",
        "short",                         # too short to carry information
        "",
        None,
    ],
)
def test_noise_is_not_learned(db, text):
    mid, rows = _learn(db, text)
    assert mid is None
    assert rows == []


def test_several_distinct_statements_all_persist(db):
    for text_ in (
        "I work at TCS",
        "I have a dog named Max",
        "I go to the gym every Tuesday",
    ):
        _learn(db, text_)
    _mid, rows = _learn(db, "My office is in Koramangala")
    assert len(rows) == 4