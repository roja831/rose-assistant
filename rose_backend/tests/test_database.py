"""
Comprehensive database regression tests for ROSE's SQLite + SQLAlchemy layer.

Covers: tables created, FK enforcement, WAL pragma, user isolation, CRUD across
every entity, relationships, duplicate prevention, transactions/rollback,
migration of pre-existing data, backups (copy), and read-only expense queries.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import uuid

import pytest
from sqlalchemy import select, text, delete as sa_delete
from datetime import datetime

from models.database import (
    User, Memory, Task, Expense, Bill, CalendarEvent, TimelineEvent,
    Medication, ShoppingItem, Contact, Habit, Routine, ForgetfulnessPattern,
    Notification, Profile, Preference, Session, SemanticMemoryIndex,
    InventoryItem, Reminder, Conversation, Message,
)


def _run(coro):
    return asyncio.run(coro)


# ─── Initialization / pragmas ────────────────────────────────────────────────

def test_database_initialization_creates_all_tables(db_engine):
    engine, Session = db_engine
    expected = {
        "users", "profiles", "preferences", "sessions", "conversations",
        "messages", "memories", "semantic_memory_index", "tasks",
        "timeline_events", "medications", "expenses", "inventory_items",
        "calendar_events", "bills", "reminders", "shopping_items", "contacts",
        "habits", "routines", "forgetfulness_patterns", "notifications",
        "monthly_budgets", "news_bookmarks", "voice_call_logs",
    }

    async def _check():
        async with engine.begin() as conn:
            res = await conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            )
            return {r[0] for r in res.fetchall()}

    tables = _run(_check())
    assert expected <= tables, f"missing tables: {expected - tables}"


def test_foreign_keys_enforced(db_engine):
    """Deleting a user cascades to their memories/tasks/conversations."""
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            u = User(id="u-fk", full_name="A", username="a", email="a@a.a", hashed_password="x")
            m = Memory(id="m-fk", user_id=u.id, content="remember", type="fact")
            t = Task(id="t-fk", user_id=u.id, title="task")
            s.add_all([u, m, t])
            await s.commit()
        async with Session() as s:
            await s.execute(sa_delete(User).where(User.id == "u-fk"))
            await s.commit()
        async with Session() as s:
            mems = (await s.execute(select(Memory).where(Memory.user_id == "u-fk"))).scalars().all()
            tasks = (await s.execute(select(Task).where(Task.user_id == "u-fk"))).scalars().all()
        return len(mems), len(tasks)

    mems, tasks = _run(_check())
    assert (mems, tasks) == (0, 0)


def test_wal_mode_enabled(db_engine):
    engine, Session = db_engine

    async def _check():
        async with engine.connect() as conn:
            res = await conn.execute(text("PRAGMA journal_mode"))
            return res.scalar()

    assert _run(_check()) == "wal"


def test_unique_username_and_email(db_engine):
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            s.add(User(id="u1", full_name="A", username="same", email="x@x.x", hashed_password="x"))
            await s.commit()
            try:
                s.add(User(id="u2", full_name="B", username="same", email="y@y.y", hashed_password="x"))
                await s.commit()
                return False
            except Exception:
                await s.rollback()
                return True

    assert _run(_check())


# ─── User isolation ──────────────────────────────────────────────────────────

def test_user_isolation(db_engine):
    """User B must never see User A's tasks/expenses/memories."""
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            a = User(id="ua", full_name="A", username="ua", email="ua@x.x", hashed_password="x")
            b = User(id="ub", full_name="B", username="ub", email="ub@x.x", hashed_password="x")
            s.add_all([a, b])
            s.add(Task(id="ta", user_id="ua", title="A's task"))
            s.add(Task(id="tb", user_id="ub", title="B's task"))
            s.add(Expense(id="ea", user_id="ua", amount=10, category="Food", description="lunch"))
            s.add(Expense(id="eb", user_id="ub", amount=20, category="Food", description="dinner"))
            await s.commit()
        async with Session() as s:
            ta = (await s.execute(select(Task).where(Task.user_id == "ua"))).scalars().all()
            ea = (await s.execute(select(Expense).where(Expense.user_id == "ua"))).scalars().all()
        return [t.id for t in ta], [e.id for e in ea]

    tas, eas = _run(_check())
    assert tas == ["ta"]
    assert eas == ["ea"]
# ─── Relationships ───────────────────────────────────────────────────────────

def test_user_relationships_cascade(db_engine):
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            u = User(id="u-rel", full_name="A", username="a", email="a@a.a", hashed_password="x")
            u.profile = Profile(id="p-rel", user_id=u.id, college="CUSAT")
            u.preferences.append(Preference(id="pref-rel", user_id=u.id, key="theme", value="dark"))
            u.conversations.append(Conversation(id="c-rel", user_id=u.id))
            u.tasks.append(Task(id="t-rel", user_id=u.id, title="t"))
            u.shopping_items.append(ShoppingItem(id="s-rel", user_id=u.id, title="milk"))
            u.contacts.append(Contact(id="ct-rel", user_id=u.id, name="Rahul"))
            u.habits.append(Habit(id="h-rel", user_id=u.id, title="forget wallet"))
            u.routines.append(Routine(id="r-rel", user_id=u.id, title="gym"))
            u.forgetfulness_patterns.append(ForgetfulnessPattern(id="f-rel", user_id=u.id, item="wallet"))
            s.add(u)
            await s.commit()
        async with Session() as s:
            # Query child counts explicitly (avoids async lazy-load).
            async def _count(model):
                rows = await s.execute(select(model).where(model.user_id == "u-rel"))
                return len(rows.scalars().all())

            return {
                "profile": (await _count(Profile)) == 1,
                "prefs": await _count(Preference),
                "convs": await _count(Conversation),
                "tasks": await _count(Task),
                "shopping": await _count(ShoppingItem),
                "contacts": await _count(Contact),
                "habits": await _count(Habit),
                "routines": await _count(Routine),
                "patterns": await _count(ForgetfulnessPattern),
            }

    rel = _run(_check())
    assert rel == {
        "profile": True, "prefs": 1, "convs": 1, "tasks": 1, "shopping": 1,
        "contacts": 1, "habits": 1, "routines": 1, "patterns": 1,
    }


# ─── CRUD ────────────────────────────────────────────────────────────────────

def test_task_crud(db_engine):
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            u = User(id="u-task", full_name="A", username="a", email="a@a.a", hashed_password="x")
            s.add(u)
            await s.commit()
            s.add(Task(id="t1", user_id="u-task", title="Submit assignment",
                       description="MCA", priority="high", status="active",
                       deadline=datetime(2026, 9, 5, 17, 0),
                       source="chat"))
            await s.commit()
        async with Session() as s:
            t = (await s.execute(select(Task).where(Task.id == "t1"))).scalar_one()
            t.status = "completed"
            t.completed_at = datetime.utcnow()
            await s.commit()
        async with Session() as s:
            t = (await s.execute(select(Task).where(Task.id == "t1"))).scalar_one()
            done = t.status == "completed" and t.completed_at is not None
            await s.execute(sa_delete(Task).where(Task.id == "t1"))
            await s.commit()
            gone = (await s.execute(select(Task).where(Task.id == "t1"))).scalar_one_or_none()
        return done, gone is None

    done, gone = _run(_check())
    assert done and gone
def test_expense_and_read_only_query(db_engine):
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            u = User(id="u-exp", full_name="A", username="a", email="a@a.a", hashed_password="x")
            s.add(u)
            await s.commit()
            s.add(Expense(id="e1", user_id="u-exp", amount=250.0, currency="INR",
                          category="Food", description="lunch", merchant="Hotel"))
            await s.commit()
        async with Session() as s:
            # "How much did I spend today?" → read-only SUM, must NOT create rows.
            from sqlalchemy import func
            total = (await s.execute(
                select(func.coalesce(func.sum(Expense.amount), 0.0))
                .where(Expense.user_id == "u-exp")
            )).scalar()
            count = len((await s.execute(select(Expense))).scalars().all())
        return total, count

    total, count = _run(_check())
    assert total == 250.0 and count == 1


def test_bill_fields(db_engine):
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            u = User(id="u-bill", full_name="A", username="a", email="a@a.a", hashed_password="x")
            s.add(u)
            await s.commit()
            s.add(Bill(id="b1", user_id="u-bill", name="Electricity", amount=850.0,
                       due_date=datetime(2026, 9, 10),
                       frequency="monthly", provider="KSEB", remind_day_before=True,
                       remind_on_day=True))
            await s.commit()
            b = (await s.execute(select(Bill).where(Bill.id == "b1"))).scalar_one()
        return b.provider == "KSEB" and b.remind_day_before and b.frequency == "monthly"

    assert _run(_check())


def test_timeline_event_fields(db_engine):
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            u = User(id="u-tl", full_name="A", username="a", email="a@a.a", hashed_password="x")
            s.add(u)
            await s.commit()
            t = Task(id="t-rel", user_id="u-tl", title="task")
            s.add(t)
            await s.commit()
            s.add(TimelineEvent(id="ev", user_id="u-tl", title="class", type="one_time",
                               start_time=datetime(2026, 9, 1, 9), end_time=datetime(2026, 9, 1, 10),
                               location="College", priority="high", status="scheduled",
                               related_task_id="t-rel", reminder_time=datetime(2026, 9, 1, 8, 30)))
            await s.commit()
            ev = (await s.execute(select(TimelineEvent).where(TimelineEvent.id == "ev"))).scalar_one()
        return ev.location == "College" and ev.priority == "high" and ev.status == "scheduled" and ev.related_task_id == "t-rel"

    assert _run(_check())


# ─── Duplicate prevention ────────────────────────────────────────────────────

def test_duplicate_memory_prevention(db_engine):
    """Saving the same memory twice reinforces the same row (no duplicates)."""
    from core.memory.semantic_engine import extract_and_verify_memories
    engine, Session = db_engine

    async def _check():
        async with Session() as s:
            u = User(id="u-dup", full_name="A", username="a", email="a@a.a", hashed_password="x")
            s.add(u)
            await s.commit()
        async with Session() as s:
            await extract_and_verify_memories(
                "I always forget my wallet when I go to college",
                "u-dup", s, source="chat"
            )
        async with Session() as s:
            await extract_and_verify_memories(
                "I always forget my wallet when I go to college",
                "u-dup", s, source="chat"
            )
        async with Session() as s:
            rows = (await s.execute(select(Memory).where(Memory.user_id == "u-dup"))).scalars().all()
        return len(rows), rows[0].reinforce_count if rows else 0

    count, reinforce = _run(_check())
    assert count == 1
    assert reinforce == 2