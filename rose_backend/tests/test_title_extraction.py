"""Regression tests for task/record TITLE extraction.

The reported bug
----------------
    "I need to submit my DBMS assignment by Friday"
        -> [SEMANTIC] 3 extractions
        -> [PLANNER] READY | intent=CREATE_DEADLINE | domain=DUE_DATE
        -> [CHAT] ROSE (module action): Created task 'Friday'

LangExtract is non-deterministic about which SPAN it labels as the ENTITY. When
it returned the deadline ("Friday") instead of the work item, the raw date was
written as the task NAME. The knock-on effects were:

  * the timeline showed "Friday" instead of the assignment
  * "I have finished the DBMS assignment" matched NO task, so the completion
    never reached the timeline
  * `date_attrs` (internal planner state) leaked into the row's entities
  * "I have so many tasks to do today" (CREATE_TASK_LIST) was read as a CREATE
    and invented a task called "Tasks for Today"

These tests pin the deterministic guards that make all of that impossible.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.intelligence.canonical import (
    CanonicalUnderstanding,
    build_canonical,
    derive_title,
    is_temporal_phrase,
)
from core.services.domain_services import _process_task
from models.database import Base, Task, User, _set_sqlite_pragmas


# ─── Pure helpers ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "text",
    [
        "Friday", "friday", "by Friday", "on Friday", "next friday",
        "tomorrow", "today", "tonight", "tomorrow at 5pm", "tomorrow morning",
        "25th", "on the 12th", "September", "September 12", "12 September",
        "5pm", "5 pm", "17:00", "at 9 am", "friday evening", "next week",
        "due by Monday", "12/09/2026",
    ],
)
def test_temporal_phrases_are_detected(text):
    assert is_temporal_phrase(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "DBMS assignment", "Friday meeting", "pay rent", "Submit report by Friday",
        "electricity bill", "buy milk", "Call mom", "renew passport",
        "assignment", "Meditation", "9am standup",  # 'standup' is real content
        "", None,
    ],
)
def test_real_titles_are_not_temporal(text):
    assert is_temporal_phrase(text) is False


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("submit my DBMS assignment by Friday", "DBMS assignment"),
        ("I need to submit my assignment", "assignment"),
        ("finish the report by 25th", "report"),
        ("complete homework tomorrow at 5pm", "homework"),
        ("add paracetamol 500mg twice a day", "paracetamol 500mg twice a day"),
        ("Call mom", "Call mom"),
    ],
)
def test_derive_title_recovers_real_content(raw, expected):
    assert derive_title(raw) == expected


@pytest.mark.parametrize("raw", ["Friday", "by Friday", "tomorrow", "12th", "5pm", ""])
def test_derive_title_never_returns_a_date(raw):
    assert derive_title(raw) is None



# ─── The exact failing extraction ─────────────────────────────────────────────

def _extraction_entity_came_back_as_the_date():
    """Reproduce the log's 3-extraction output where the entity IS the date."""
    return {
        "text": "I need to submit my DBMS assignment by Friday",
        "extractions": [
            {"class": "intent",
             "text": "submit my DBMS assignment by Friday",
             "attributes": {"value": "CREATE_DEADLINE"}},
            {"class": "domain",
             "text": "DBMS assignment submission",
             "attributes": {"value": "DUE_DATE"}},
            {"class": "entity",
             "text": "Friday",
             "attributes": {"type": "DUE_DATE", "name": "Friday"}},
        ],
    }


def test_date_entity_is_reclassified_as_the_deadline():
    canonical = build_canonical(_extraction_entity_came_back_as_the_date())[0]

    # The bare date became the DATE...
    assert canonical.date_text == "Friday"
    # ...and never the record name.
    assert not canonical.entity_name


def test_task_title_is_recovered_when_entity_is_a_date():
    canonical = build_canonical(_extraction_entity_came_back_as_the_date())[0]
    action = canonical.to_module_action()

    assert action["module"] == "task"
    assert action["action"] == "create"
    name = action["entities"]["name"]
    # The recovered name must be the real work item — never the date.
    assert "DBMS assignment" in name
    assert name != "Friday"
    assert not is_temporal_phrase(name)


def test_date_attrs_never_leak_into_entities():
    result = {
        "text": "submit assignment by Friday",
        "extractions": [
            {"class": "intent", "text": "submit assignment by Friday",
             "attributes": {"value": "CREATE_DEADLINE"}},
            {"class": "domain", "text": "assignment submission",
             "attributes": {"value": "TASK"}},
            {"class": "entity", "text": "assignment",
             "attributes": {"type": "TASK", "name": "assignment"}},
            {"class": "date", "text": "Friday",
             "attributes": {"value": "RELATIVE_DATE", "dayOfWeek": "Friday"}},
        ],
    }
    entities = build_canonical(result)[0].to_module_action()["entities"]
    assert "date_attrs" not in entities
    assert entities["name"] == "assignment"


# ─── "I have so many tasks to do today" must be a QUERY ───────────────────────

def test_task_list_intent_is_a_read_not_a_create():
    result = {
        "text": "I have so many tasks to do today",
        "extractions": [
            {"class": "intent", "text": "have so many tasks to do today",
             "attributes": {"value": "CREATE_TASK_LIST"}},
            {"class": "domain", "text": "tasks to do today",
             "attributes": {"value": "TASK_LIST"}},
            {"class": "entity", "text": "so many tasks to do today",
             "attributes": {"type": "TASK_LIST", "name": "Tasks for Today"}},
        ],
    }
    action = build_canonical(result)[0].to_module_action()
    assert action["module"] == "task"
    # The old code matched "CREATE" first and invented a phantom task.
    assert action["action"] == "read"


def test_explicit_create_intent_still_creates():
    canonical = CanonicalUnderstanding(
        intent="CREATE_TASK",
        domain="TASK",
        entity_name="DBMS assignment",
    )
    assert canonical.to_module_action()["action"] == "create"


def test_explicit_delete_all_intent_still_deletes():
    canonical = CanonicalUnderstanding(intent="DELETE", domain="TASK")
    assert canonical.to_module_action()["action"] == "delete"


def test_medication_and_bill_domains_still_resolve_to_their_modules():
    assert CanonicalUnderstanding(
        intent="CREATE_MEDICATION", domain="MEDICATION", entity_name="Paracetamol"
    ).to_module_action()["module"] == "medication"
    assert CanonicalUnderstanding(
        intent="CREATE_BILL", domain="BILL", entity_name="electricity bill"
    ).to_module_action()["module"] == "bill"


# ─── DB layer: a date can never become a stored task name ─────────────────────

@pytest.fixture()
def db(tmp_path):
    """Isolated SQLite DB + one user."""
    db_path = tmp_path / f"title_{uuid.uuid4().hex[:8]}.db"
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


def _create(Session, entities):
    async def go():
        async with Session() as session:
            result = await _process_task("create", entities, "u1", session, True)
            await session.commit()
            return result

    return _run(go())


def _titles(Session):
    async def go():
        async with Session() as session:
            rows = (await session.execute(select(Task))).scalars().all()
            return [t.title for t in rows]

    return _run(go())


def test_a_date_is_never_stored_as_a_task_title(db):
    """The literal bug: `Created task 'Friday'` must be impossible."""
    result = _create(db, {"name": "Friday", "date": None})
    assert result["status"] == "error"
    assert _titles(db) == []


def test_empty_title_asks_instead_of_storing_a_blank_task(db):
    result = _create(db, {"name": ""})
    assert result["status"] == "error"
    assert _titles(db) == []


def test_a_real_title_is_still_created(db):
    result = _create(db, {"name": "DBMS assignment"})
    assert result["status"] == "success"
    assert _titles(db) == ["DBMS assignment"]


def test_completing_with_different_wording_still_finds_the_task(db):
    """'I finished the DBMS assignment' vs a longer stored title."""
    _create(db, {"name": "Submit the DBMS assignment by Friday"})

    async def go():
        async with db() as session:
            result = await _process_task(
                "mark_done", {"name": "the assignment"}, "u1", session, True
            )
            await session.commit()
            return result

    result = _run(go())
    assert result["status"] != "error"
    assert "Unknown action" not in result["message"]

    async def check():
        async with db() as session:
            task = (await session.execute(select(Task))).scalars().first()
            return task.status, task.completed_at

    status, completed_at = _run(check())
    assert completed_at is not None, "timeline projects completions by completed_at"
    assert status not in ("active", "pending")


def test_ambiguous_completion_is_refused(db):
    """Two open tasks matching by token -> must ask, never guess."""
    _create(db, {"name": "DBMS assignment work"})
    _create(db, {"name": "DBMS assignment work lab"})

    async def go():
        async with db() as session:
            result = await _process_task(
                "mark_done", {"name": "the DBMS assignment work"}, "u1", session, True
            )
            await session.commit()
            return result

    result = _run(go())
    assert result["status"] == "error"

    async def check():
        async with db() as session:
            rows = (await session.execute(select(Task))).scalars().all()
            return [t.status for t in rows]

    assert all(s != "completed" for s in _run(check()))


def test_update_with_reworded_title_edits_the_existing_task(db):
    """'change the DBMS assignment to Monday' must EDIT, not duplicate."""
    _create(db, {"name": "Submit the DBMS assignment by Friday"})

    async def go():
        async with db() as session:
            result = await _process_task(
                "update",
                {"name": "the assignment", "date": "2026-12-31"},
                "u1", session, True,
            )
            await session.commit()
            return result

    result = _run(go())
    assert result["status"] == "success"
    assert "Updated task" in result["message"]
    assert len(_titles(db)) == 1, "update must not create a second task"

