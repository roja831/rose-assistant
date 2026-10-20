"""Regression tests for AI-driven module CRUD (`core.actions.module_actions`).

The important guarantees:
- "delete all my tasks" deletes TASKS ONLY — medications/expenses/memory are
  untouched (the classic destructive-scope bug).
- complete / delete-one / update target the right row via fuzzy title match.
- An unmatched target changes NOTHING.
- Unrelated chat is never parsed as an action.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.actions.module_actions import (
    COMPLETE,
    DELETE,
    UPDATE,
    execute_module_action,
    parse_module_action,
)
from models.database import (
    Base,
    Expense,
    Medication,
    Memory,
    Task,
    User,
    _set_sqlite_pragmas,
)


@pytest.fixture()
def db(tmp_path):
    """Isolated SQLite DB + one seeded user (3 tasks + other-module rows)."""
    db_path = tmp_path / f"actions_{uuid.uuid4().hex[:8]}.db"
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
            s.add(Task(id="t1", user_id="u1", title="Submit report",
                       priority="high", status="active",
                       deadline=datetime.utcnow() + timedelta(days=2)))
            s.add(Task(id="t2", user_id="u1", title="Buy milk",
                       priority="low", status="active"))
            s.add(Task(id="t3", user_id="u1", title="Call dentist",
                       priority="medium", status="active"))
            # These must SURVIVE any task deletion.
            s.add(Medication(id="m1", user_id="u1", name="Metformin",
                             dosage="500mg", time="09:00", frequency="daily"))
            s.add(Expense(id="e1", user_id="u1", amount=450.0, currency="INR",
                          category="Groceries", description="weekly groceries"))
            s.add(Memory(id="y1", user_id="u1", content="wifi password is hunter2",
                         type="fact"))
            await s.commit()

    asyncio.run(_seed())
    yield Session
    asyncio.run(engine.dispose())


def _apply(factory, action) -> dict:
    """Run `execute_module_action` against a fresh session."""

    async def _inner():
        async with factory() as s:
            return await execute_module_action("u1", action, s)

    return asyncio.run(_inner())


def _count(factory, model) -> int:
    async def _inner():
        async with factory() as s:
            res = await s.execute(select(model).where(model.user_id == "u1"))
            return len(list(res.scalars().all()))

    return asyncio.run(_inner())


# ─── Parsing ─────────────────────────────────────────────────────────────────

def test_parse_ignores_plain_chat():
    for text in [
        "hi",
        "who are you",
        "what is my balance",
        "how much did I spend on food",
        "add task submit report by tomorrow 5pm",
    ]:
        assert parse_module_action(text) is None, text


def test_parse_delete_all_is_scoped_to_one_module():
    a = parse_module_action("delete all my tasks")
    assert a and a["action"] == DELETE and a["module"] == "task"
    assert a["scope"] == "all"

    b = parse_module_action("delete all my medications")
    assert b and b["module"] == "medication" and b["scope"] == "all"


def test_parse_delete_one_keeps_target():
    a = parse_module_action("delete the buy milk task")
    assert a and a["action"] == DELETE and a["scope"] == "one"
    assert "buy milk" in (a["target"] or "")


def test_parse_complete_and_update():
    c = parse_module_action("mark the report task as done")
    assert c and c["action"] == COMPLETE and c["module"] == "task"
    assert "report" in (c["target"] or "")

    f = parse_module_action("I finished the dentist task")
    assert f and f["action"] == COMPLETE

    u = parse_module_action("change the report task to tomorrow 6pm")
    assert u and u["action"] == UPDATE and u["module"] == "task"
    assert u["when"] and "tomorrow" in u["when"]


def test_parse_update_without_module_is_ignored():
    # No module keyword → not a module action (must not hijack normal chat).
    assert parse_module_action("change my mind to Friday") is None


# ─── Execution: the scope guarantees ─────────────────────────────────────────

def test_delete_all_tasks_never_touches_other_modules(db):
    """THE critical guarantee: scoped deletion touches ONE table only."""
    a = parse_module_action("delete all my tasks")
    result = _apply(db, a)

    assert result["ok"] is True
    assert result["scope"] == "all" and result["deleted"] == 3

    assert _count(db, Task) == 0, "all tasks deleted"
    assert _count(db, Medication) == 1, "medication MUST survive"
    assert _count(db, Expense) == 1, "expense MUST survive"
    assert _count(db, Memory) == 1, "memory MUST survive"


def test_delete_one_task_removes_only_that_task(db):
    a = parse_module_action("delete the buy milk task")
    result = _apply(db, a)
    assert result["ok"] is True
    assert result["deleted"] == 1
    assert "milk" in result["title"].lower()
    assert _count(db, Task) == 2

    async def _titles():
        async with db() as s:
            res = await s.execute(select(Task).where(Task.user_id == "u1"))
            return sorted(t.title for t in res.scalars().all())

    assert asyncio.run(_titles()) == ["Call dentist", "Submit report"]


def test_complete_task_marks_only_that_task(db):
    a = parse_module_action("mark the report task as done")
    result = _apply(db, a)
    assert result["ok"] is True
    assert result["action"] == COMPLETE

    async def _statuses():
        async with db() as s:
            res = await s.execute(select(Task).where(Task.user_id == "u1"))
            return {t.title: t.status for t in res.scalars().all()}

    st = asyncio.run(_statuses())
    assert st["Submit report"] == "completed"
    assert st["Buy milk"] == "active", "other tasks must be untouched"


def test_update_task_date_changes_only_that_task(db):
    a = parse_module_action("change the report task to tomorrow 6pm")
    result = _apply(db, a)
    assert result["ok"] is True
    assert result["action"] == UPDATE

    async def _rows():
        async with db() as s:
            res = await s.execute(select(Task).where(Task.user_id == "u1"))
            return {t.title: t.deadline for t in res.scalars().all()}

    rows = asyncio.run(_rows())
    moved = rows["Submit report"]
    assert moved is not None
    assert moved.date() == (datetime.now() + timedelta(days=1)).date()
    assert moved.hour == 18
    assert rows["Buy milk"] is None, "other tasks must be untouched"


def test_unknown_target_changes_nothing(db):
    a = parse_module_action("delete the quantum physics homework task")
    result = _apply(db, a)
    assert result["ok"] is False
    assert result["reason"] == "not_found"
    assert _count(db, Task) == 3, "nothing may be deleted on a failed match"


def test_delete_all_on_empty_module_is_safe(db):
    """Deleting everything from a module with no rows is a no-op, not an error."""
    result = _apply(db, {"action": DELETE, "module": "bill",
                         "scope": "all", "target": None})
    assert result["ok"] is True
    assert result["deleted"] == 0
    assert _count(db, Task) == 3, "unrelated module untouched"
