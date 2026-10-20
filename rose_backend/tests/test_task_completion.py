"""Regression tests for natural-language task COMPLETION.

The original bug: `_process_task` handled create / update / delete / read but
had no `mark_done` branch. So "I have finished the DBMS assignment" — which the
semantic layer correctly resolves to MARK_DONE → action "mark_done" — fell
through to the final `return {"status": "error", "message": "Unknown action"}`.
The task stayed active forever and the timeline never reflected the completion.

These tests pin down:
- mark_done actually completes the matching task (and is never "Unknown action")
- the completion is projected onto the timeline as a done entry
- scope safety: only the named task changes, never its siblings
- a genuinely ambiguous "I finished it" ASKS instead of guessing
- an unmatched title changes NOTHING
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.services.domain_services import _process_task
from models.database import (
    Base,
    Task,
    TimelineEvent,
    User,
    _set_sqlite_pragmas,
)


@pytest.fixture()
def db(tmp_path):
    """Isolated SQLite DB + one user with two open tasks and one done task."""
    db_path = tmp_path / f"completion_{uuid.uuid4().hex[:8]}.db"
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
            s.add(Task(id="t1", user_id="u1", title="DBMS assignment",
                       priority="high", status="active"))
            s.add(Task(id="t2", user_id="u1", title="Buy groceries",
                       priority="low", status="active"))
            s.add(Task(id="t3", user_id="u1", title="Old finished thing",
                       priority="low", status="completed",
                       completed_at=datetime.utcnow()))
            await s.commit()

    asyncio.run(_seed())
    yield Session
    asyncio.run(engine.dispose())


def _run(coro):
    return asyncio.run(coro)


def _mark_done(Session, entities):
    async def go():
        async with Session() as db:
            result = await _process_task("mark_done", entities, "u1", db, True)
            await db.commit()
            return result

    return _run(go())


def _task(Session, task_id):
    async def go():
        async with Session() as db:
            return (
                await db.execute(select(Task).where(Task.id == task_id))
            ).scalars().first()

    return _run(go())


def _timeline(Session):
    async def go():
        async with Session() as db:
            return (await db.execute(select(TimelineEvent))).scalars().all()

    return _run(go())


# ─── The exact regression ─────────────────────────────────────────────────────

def test_mark_done_is_no_longer_unknown_action(db):
    """The literal failure: action 'mark_done' used to return Unknown action."""
    result = _mark_done(db, {"title": "DBMS assignment"})
    assert result["status"] == "success"
    assert "Unknown action" not in result["message"]


def test_process_actions_rejects_deadline_as_completion(db):
    from core.services.domain_services import process_actions

    async def go():
        async with db() as session:
            result = await process_actions(
                [{"module": "task", "action": "mark_done",
                  "entities": {"title": "DBMS assignment"}}],
                "u1", session,
                raw_user_text="I have to submit my DBMS assignment tomorrow",
            )
            await session.commit()
            return result

    result = _run(go())
    assert not result["success"]
    assert result["errors"]
    assert _task(db, "t1").status == "active"


def test_process_actions_accepts_explicit_task_completion(db):
    from core.services.domain_services import process_actions

    async def go():
        async with db() as session:
            result = await process_actions(
                [{"module": "task", "action": "mark_done",
                  "entities": {"title": "DBMS assignment"}}],
                "u1", session,
                raw_user_text="I finished the DBMS assignment",
            )
            await session.commit()
            return result

    result = _run(go())
    assert len(result["success"]) == 1
    assert _task(db, "t1").status == "completed"


def test_mark_done_completes_the_matching_task(db):
    result = _mark_done(db, {"title": "DBMS assignment"})

    assert result["status"] == "success"
    assert result["data"]["title"] == "DBMS assignment"

    task = _task(db, "t1")
    assert task.status == "completed"
    assert task.completed_at is not None
    assert task.progress == 100
    assert result["data"]["status"] == "completed"


def test_mark_done_accepts_partial_title_match(db):
    """The user rarely repeats the full stored title verbatim."""
    result = _mark_done(db, {"title": "DBMS"})
    assert result["status"] == "success"
    assert _task(db, "t1").status == "completed"


# ─── Scope safety ─────────────────────────────────────────────────────────────

def test_mark_done_leaves_other_tasks_active(db):
    _mark_done(db, {"title": "DBMS assignment"})

    assert _task(db, "t1").status == "completed"
    assert _task(db, "t2").status == "active", "sibling task must NOT be touched"
    assert _task(db, "t3").status == "completed"


def test_unmatched_title_completes_nothing(db):
    result = _mark_done(db, {"title": "quantum physics thesis"})

    assert result["status"] == "error"
    assert _task(db, "t1").status == "active"
    assert _task(db, "t2").status == "active"


def test_ambiguous_completion_asks_instead_of_guessing(db):
    """No title + several open tasks → ask. ROSE must never complete the
    wrong item."""
    result = _mark_done(db, {})

    assert result["status"] == "error"
    assert "which task" in result["message"].lower()
    # Both real candidates are offered so the user can just reply.
    assert "DBMS assignment" in result["message"]
    assert "Buy groceries" in result["message"]

    # Nothing was completed by the question itself.
    assert _task(db, "t1").status == "active"
    assert _task(db, "t2").status == "active"


def test_done_items_are_not_recompletable(db):
    """Re-running completion must not resurrect or double-complete the row."""
    _mark_done(db, {"title": "DBMS assignment"})
    second = _mark_done(db, {"title": "DBMS assignment"})

    assert second["status"] == "error"
    assert _task(db, "t1").status == "completed"


# ─── Timeline projection ──────────────────────────────────────────────────────

def test_completion_is_written_to_the_timeline(db):
    _mark_done(db, {"title": "DBMS assignment"})

    entries = [e for e in _timeline(db) if e.type == "task_done"]
    assert len(entries) == 1

    entry = entries[0]
    assert entry.related_task_id == "t1"
    assert entry.status == "completed"
    assert "DBMS assignment" in entry.title
    # A completion entry is history, not a future reminder.
    assert entry.reminders_enabled is False
    assert entry.call_reminders is False
    assert entry.start_time is not None


def test_timeline_daily_shows_completed_tasks(db):
    """The /daily timeline must surface finished work instead of hiding it —
    the payload marks it done so the UI can tick it off."""
    from api.modules.timeline import get_daily_timeline

    _mark_done(db, {"title": "DBMS assignment"})
    today = datetime.utcnow().date().isoformat()

    async def go():
        async with db() as session:
            user = (
                await session.execute(select(User).where(User.id == "u1"))
            ).scalars().first()
            return await get_daily_timeline(date=today, user=user, db=session)

    items = _run(go())
    dbms = [i for i in items if i["title"] == "DBMS assignment"]

    assert dbms, "completed task must still appear on the day's timeline"
    assert dbms[0]["done"] is True
    assert dbms[0]["subtitle"] == "Completed"

    # ...and the completion marker entry created by mark_done is there too.
    markers = [i for i in items if i["source"] == "timeline_event"
               and "completed" in i["title"].lower()]
    assert markers
