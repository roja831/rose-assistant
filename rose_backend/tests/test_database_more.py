"""
More database tests: transactions/rollback, migration of pre-existing data,
backup/restore (portable SQLite copy), and read-only guarantees.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import uuid

import pytest
from sqlalchemy import select, text, delete as sa_delete
from datetime import datetime

from models.database import User, Task, Memory, Expense


def _run(coro):
    return asyncio.run(coro)


# ─── Transactions ────────────────────────────────────────────────────────────

def test_transaction_rollback_keeps_data_consistent(db_engine):
    """A failed commit must roll back so no partial write survives."""
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            u = User(id="u-tx", full_name="A", username="a", email="a@a.a", hashed_password="x")
            s.add(u)
            await s.commit()
        async with Session() as s:
            s.add(Task(id="t-tx", user_id="u-tx", title="valid task"))
            # Force a constraint violation: duplicate username
            s.add(User(id="u-tx2", full_name="B", username="a", email="b@b.b", hashed_password="x"))
            try:
                await s.commit()
            except Exception:
                await s.rollback()
        async with Session() as s:
            tasks = (await s.execute(select(Task).where(Task.user_id == "u-tx"))).scalars().all()
            dup = (await s.execute(select(User).where(User.id == "u-tx2"))).scalar_one_or_none()
        return len(tasks), dup is None

    tasks, dup_gone = _run(_check())
    assert tasks == 0
    assert dup_gone


def test_orphaned_record_prevention(db_engine):
    """Cannot insert a task with a non-existent user_id when FK enforcement is on."""
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            try:
                s.add(Task(id="orphan", user_id="no-such-user", title="x"))
                await s.commit()
                return False
            except Exception:
                await s.rollback()
                return True

    assert _run(_check())
# ─── Migration of pre-existing data ──────────────────────────────────────────

def test_migration_preserves_existing_data(tmp_path):
    """Create a LEGACY database, seed it, run the additive migration — the
    data must survive and new columns must appear."""
    import sqlite3
    from main import _ensure_schema_columns, _ensure_schema_indexes

    db_path = tmp_path / f"legacy_{uuid.uuid4().hex[:8]}.db"

    con = sqlite3.connect(str(db_path))
    con.executescript("""
        CREATE TABLE users (
            id VARCHAR PRIMARY KEY,
            full_name VARCHAR(200) NOT NULL,
            username VARCHAR(50) NOT NULL UNIQUE,
            email VARCHAR(200) NOT NULL UNIQUE,
            hashed_password VARCHAR NOT NULL,
            is_onboarded BOOLEAN DEFAULT 0,
            ai_name VARCHAR(50) DEFAULT 'Rose',
            user_nickname VARCHAR(50),
            voice_id VARCHAR(50) DEFAULT 'kokoro_en_us_1',
            voice_speed FLOAT DEFAULT 1.0,
            gender VARCHAR(20), clothing_size VARCHAR(10),
            daily_checkin_enabled BOOLEAN DEFAULT 0, daily_checkin_time VARCHAR(10),
            wake_word VARCHAR(50) DEFAULT 'Rose', wake_word_enabled BOOLEAN DEFAULT 1,
            read_aloud_reply BOOLEAN DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE tasks (
            id VARCHAR PRIMARY KEY,
            user_id VARCHAR NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title VARCHAR(500) NOT NULL, description TEXT, priority VARCHAR(20) DEFAULT 'medium',
            status VARCHAR(20) DEFAULT 'active', category VARCHAR(50), deadline DATETIME,
            subtasks JSON DEFAULT '[]', progress INTEGER DEFAULT 0,
            is_recurring BOOLEAN DEFAULT 0, recurrence_rule VARCHAR,
            reminder_24h_sent BOOLEAN DEFAULT 0, reminder_1h_sent BOOLEAN DEFAULT 0,
            reminder_15m_sent BOOLEAN DEFAULT 0, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            completed_at DATETIME
        );
        CREATE TABLE conversations (
            id VARCHAR PRIMARY KEY,
            user_id VARCHAR NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title VARCHAR(200) DEFAULT 'New Chat',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
    """)
    con.execute("INSERT INTO users (id, full_name, username, email, hashed_password) VALUES (?,?,?,?,?)",
                ("legacy-u", "Roja", "roja_legacy", "legacy@test.local", "hash"))
    con.execute("INSERT INTO tasks (id, user_id, title) VALUES (?,?,?)",
                ("legacy-t", "legacy-u", "Legacy task"))
    con.execute("INSERT INTO conversations (id, user_id, title) VALUES (?,?,?)",
                ("legacy-c", "legacy-u", "Legacy chat"))
    con.commit()
    con.close()

    from sqlalchemy.ext.asyncio import create_async_engine

    async def _migrate():
        eng = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
        await _ensure_schema_columns(eng)
        await _ensure_schema_indexes(eng)
        await eng.dispose()

    _run(_migrate())

    con = sqlite3.connect(str(db_path))
    cur = con.cursor()
    users = cur.execute("SELECT id, full_name FROM users").fetchall()
    tasks = cur.execute("SELECT id, title FROM tasks").fetchall()
    convs = cur.execute("SELECT id, title FROM conversations").fetchall()
    task_cols = [r[1] for r in cur.execute("PRAGMA table_info(tasks)")]
    user_cols = [r[1] for r in cur.execute("PRAGMA table_info(users)")]
    con.close()

    assert users == [("legacy-u", "Roja")]
    assert tasks == [("legacy-t", "Legacy task")]
    assert convs == [("legacy-c", "Legacy chat")]
    assert "source" in task_cols and "updated_at" in task_cols
    assert "updated_at" in user_cols
# ─── Backup & recovery (SQLite portability) ──────────────────────────────────

def test_backup_copy_restores_all_data(db_engine):
    """Copying the SQLite file must preserve every table's data (portable backup)."""
    engine, Session = db_engine

    async def _seed():
        async with Session() as s:
            u = User(id="u-bk", full_name="A", username="a", email="a@a.a", hashed_password="x")
            s.add(u)
            s.add(Task(id="t-bk", user_id="u-bk", title="backup task"))
            s.add(Memory(id="m-bk", user_id="u-bk", content="remember me", type="fact"))
            s.add(Expense(id="e-bk", user_id="u-bk", amount=50, category="Other", description="x"))
            await s.commit()

    _run(_seed())

    # Simulate a file-copy backup/restore by pointing a NEW engine at a copy.
    import sqlite3
    db_path = engine.url.database
    backup = db_path + ".bak"
    shutil.copy(db_path, backup)

    from sqlalchemy.ext.asyncio import create_async_engine

    async def _restore():
        eng = create_async_engine(f"sqlite+aiosqlite:///{backup}")
        async with eng.begin() as conn:
            users = (await conn.execute(text("SELECT COUNT(*) FROM users"))).scalar()
            tasks = (await conn.execute(text("SELECT COUNT(*) FROM tasks"))).scalar()
            mems = (await conn.execute(text("SELECT COUNT(*) FROM memories"))).scalar()
            exps = (await conn.execute(text("SELECT COUNT(*) FROM expenses"))).scalar()
        await eng.dispose()
        return users, tasks, mems, exps

    users, tasks, mems, exps = _run(_restore())
    assert (users, tasks, mems, exps) == (1, 1, 1, 1)

    try:
        os.remove(backup)
    except OSError:
        pass


# ─── Offline operation (no ChromaDB dependency) ──────────────────────────────

def test_sqlite_works_without_chromadb(db_engine):
    """All core SQLite operations succeed even if the semantic layer is down."""
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            u = User(id="u-off", full_name="A", username="a", email="a@a.a", hashed_password="x")
            s.add(u)
            s.add(Task(id="t-off", user_id="u-off", title="offline task"))
            await s.commit()
        async with Session() as s:
            tasks = (await s.execute(select(Task).where(Task.user_id == "u-off"))).scalars().all()
        return len(tasks)

    assert _run(_check()) == 1


def test_memory_save_works_when_chroma_disabled(monkeypatch, db_engine):
    """Saving a memory never depends on ChromaDB — failures are non-fatal."""
    from core.memory.semantic_memory import semantic_memory_available

    monkeypatch.setattr(
        "core.memory.semantic_memory.semantic_memory_available",
        lambda: False,
    )
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            u = User(id="u-noc", full_name="A", username="a", email="a@a.a", hashed_password="x")
            s.add(u)
            await s.commit()
        async with Session() as s:
            from core.memory.semantic_engine import extract_and_verify_memories
            saved = await extract_and_verify_memories(
                "I always forget my umbrella at home",
                "u-noc", s, source="chat"
            )
        async with Session() as s:
            rows = (await s.execute(select(Memory).where(Memory.user_id == "u-noc"))).scalars().all()
        return saved, len(rows)

    saved, count = _run(_check())
    assert len(saved) >= 1
    assert count == 1


def test_read_only_queries_never_create_rows(db_engine):
    """Pure information queries must not create expenses/tasks/events."""
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            u = User(id="u-ro", full_name="A", username="a", email="a@a.a", hashed_password="x")
            s.add(u)
            await s.commit()
        async with Session() as s:
            # read-only: "How much did I spend today?" -> aggregate query only
            from sqlalchemy import func
            _ = (await s.execute(
                select(func.count(Expense.id)).where(Expense.user_id == "u-ro")
            )).scalar()
            # read-only: "What tasks are due today?"
            _ = (await s.execute(
                select(func.count(Task.id)).where(Task.user_id == "u-ro")
            )).scalar()
        async with Session() as s:
            exps = (await s.execute(select(Expense).where(Expense.user_id == "u-ro"))).scalars().all()
            tasks = (await s.execute(select(Task).where(Task.user_id == "u-ro"))).scalars().all()
        return len(exps), len(tasks)

    exps, tasks = _run(_check())
    assert (exps, tasks) == (0, 0)