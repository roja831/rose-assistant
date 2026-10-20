"""Regression tests for dose schedules and reminder routing.

Two more gaps surfaced while verifying the title fix against the live pipeline:

1. "add paracetamol 500mg twice a day" produced ONE medication row at the
   08:00 default — the "twice a day" schedule was discarded, so the second
   dose was never reminded and never appeared on the day's timeline.

2. "remind me to call Arya at 6pm" produced NO reminder at all: the model
   emits a REMINDER intent with no domain span, and the orchestrator's
   plain-chat passthrough swallowed it (the 6pm time was dropped too, because
   the model used a `date_time` span the canonical builder did not read).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.intelligence.action_planner import create_action_plan
from app.intelligence.canonical import CanonicalUnderstanding, build_canonical
from app.intelligence.temporal_parser import parse_dose_times
from core.services.domain_services import _process_medication, _process_task
from models.database import Base, Medication, Task, User, _set_sqlite_pragmas


# ─── Dose schedule parsing ────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "text,expected",
    [
        ("Paracetamol 500mg Twice Daily", ["08:00", "20:00"]),
        ("paracetamol 500mg twice a day", ["08:00", "20:00"]),
        ("metformin 2 times a day", ["08:00", "20:00"]),
        ("amoxicillin 3 times a day", ["08:00", "14:00", "20:00"]),
        ("ibuprofen thrice daily", ["08:00", "14:00", "20:00"]),
        ("azithromycin once daily", ["08:00"]),
        ("tablet at 9am", ["09:00"]),
        ("medicine at night", ["21:00"]),
        ("capsule in the morning", ["08:00"]),
        ("drug every 6 hours", ["02:00", "08:00", "14:00", "20:00"]),
    ],
)
def test_dose_times_are_derived(text, expected):
    assert parse_dose_times(text) == expected


@pytest.mark.parametrize("text", ["", None, "Metformin 500mg", "vitamin D"])
def test_unknown_schedules_return_nothing(text):
    """Nothing recognised -> caller keeps its own 08:00 default."""
    assert parse_dose_times(text) == []


# ─── Multi-dose medication rows ───────────────────────────────────────────────

@pytest.fixture()
def db(tmp_path):
    db_path = tmp_path / f"dose_{uuid.uuid4().hex[:8]}.db"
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


def _add_med(Session, entities):
    async def go():
        async with Session() as session:
            result = await _process_medication("create", entities, "u1", session)
            await session.commit()
            return result

    return _run(go())


def _meds(Session):
    async def go():
        async with Session() as session:
            rows = (await session.execute(select(Medication))).scalars().all()
            return [(m.name, m.time) for m in rows]

    return _run(go())


def test_twice_daily_creates_two_dose_rows(db):
    """The second dose must exist, or it can never be reminded."""
    result = _add_med(db, {"name": "Paracetamol 500mg Twice Daily"})
    assert result["status"] == "success"

    meds = _meds(db)
    assert len(meds) == 2, f"expected 2 dose rows, got {meds}"
    assert sorted(t for _n, t in meds) == ["08:00", "20:00"]
    # The two doses must be distinguishable on the medication page.
    assert len({n for n, _t in meds}) == 2


def test_once_daily_creates_one_dose_row(db):
    _add_med(db, {"name": "Vitamin D once daily"})
    meds = _meds(db)
    assert len(meds) == 1
    assert meds[0][1] == "08:00"


def test_explicit_time_still_wins(db):
    """An explicit dose time must not be overridden by the schedule ladder."""
    _add_med(db, {"name": "Tablet", "time": "14:00"})
    meds = _meds(db)
    assert len(meds) == 1
    assert meds[0][1] == "14:00"


# ─── Reminder routing ─────────────────────────────────────────────────────────

def test_reminder_intent_without_domain_still_creates_the_reminder():
    """The reported gap: 'remind me to call Arya at 6pm' did nothing."""
    result = {
        "text": "remind me to call Arya at 6pm",
        "extractions": [
            {"class": "intent", "text": "remind me to call Arya",
             "attributes": {"value": "REMINDER"}},
            {"class": "date_time", "text": "6pm",
             "attributes": {"value": "RELATIVE_TIME", "time_of_day": "18:00"}},
            {"class": "entity", "text": "call Arya",
             "attributes": {"type": "ACTION", "name": "Call"}},
        ],
    }
    canonical = build_canonical(result)[0]

    # The date_time span must be read, not dropped.
    assert canonical.normalized_time == "18:00"

    plan = _run(create_action_plan(canonical, {}, None, "u1"))
    assert plan["module"] == "reminder"
    assert plan["action"] == "create"
    # With no domain span this used to downgrade to plain chat.
    assert plan["rose_intent"] == "MODULE_ACTION"
    assert plan["time"] == "18:00"
    # An ACTION entity is a verb, so the title comes from the intent span.
    assert plan["entities"]["name"] == "call Arya"


def test_plain_chat_is_still_plain_chat():
    canonical = CanonicalUnderstanding(intent="GREETING", domain="CONVERSATION")
    plan = _run(create_action_plan(canonical, {}, None, "u1"))
    assert plan["rose_intent"] == "CHAT"
    assert plan["module"] is None


def test_reminder_row_is_actually_created(db):
    """Dispatch plus the caller's commit must persist the IST schedule."""
    from core.services.domain_services import process_actions
    from models.database import Reminder

    async def go():
        async with db() as session:
            result = await process_actions(
                [{"module": "reminder", "action": "create",
                  "entities": {"name": "call Arya", "time": "18:00"}}],
                "u1", session,
            )
            await session.commit()
            rows = (await session.execute(select(Reminder))).scalars().all()
            return result, [(r.title, r.time.hour, r.time.minute) for r in rows]

    result, rows = _run(go())
    assert result["success"], result
    assert rows, "no reminder row was created"
    title, hour, minute = rows[0]
    assert title == "call Arya"
    assert (hour, minute) == (12, 30)  # 18:00 Asia/Kolkata stored in UTC
    assert "06:00 PM" in result["success"][0]["message"]


def test_reminder_without_time_does_not_create_a_now_reminder(db):
    from core.services.domain_services import _process_reminder
    from models.database import Reminder

    async def go():
        async with db() as session:
            result = await _process_reminder("create", {"name": "Call Amma"}, "u1", session)
            await session.commit()
            rows = (await session.execute(select(Reminder))).scalars().all()
            return result, rows

    result, rows = _run(go())
    assert result["status"] == "error"
    assert "what time" in result["message"].lower()
    assert not rows


def test_mixed_task_and_medication_are_saved_independently_and_read_back(db):
    from app.intelligence.orchestrator import detect_multi_domain_write_commands
    from core.services.domain_services import process_actions
    from api.modules.timeline import get_daily_timeline
    from api.modules.medications import get_medications

    text = (
        "I have an assignment to be submitted on Wednesday and "
        "I have to take calcium tablets daily at 9:00 a.m."
    )
    actions = detect_multi_domain_write_commands(text)
    assert actions is not None
    assert {(a["module"], a["action"]) for a in actions} == {
        ("task", "create"), ("medication", "create")
    }

    async def go():
        async with db() as session:
            result = await process_actions(actions, "u1", session, raw_user_text=text)
            await session.commit()
            user = (await session.execute(select(User).where(User.id == "u1"))).scalar_one()
            saved_task = (await session.execute(
                select(Task).where(Task.user_id == "u1")
            )).scalars().first()
            timeline = await get_daily_timeline(
                date=saved_task.deadline.date().isoformat(), user=user, db=session
            )
            meds = (await session.execute(
                select(Medication).where(Medication.user_id == "u1")
            )).scalars().all()
            medication_page = await get_medications(user=user, db=session)
            tasks = (await session.execute(
                select(Task).where(Task.user_id == "u1")
            )).scalars().all()
            return result, timeline, meds, tasks, medication_page

    result, timeline, meds, tasks, medication_page = _run(go())
    assert len(result["success"]) == 2, result
    assert not result["errors"], result
    assert any(t.title.lower() == "assignment" for t in tasks)
    calcium = [m for m in meds if "calcium" in m.name.lower()]
    assert calcium and calcium[0].time == "09:00"
    assert any(m["name"] == calcium[0].name and m["time"] == "09:00"
               for m in medication_page)
    assert any(i["title"].lower() == "assignment" for i in timeline)
    assert any("calcium" in i["title"].lower() for i in timeline)


def test_deadline_statement_cannot_mark_assignment_done(db):
    from core.services.domain_services import process_actions

    async def go():
        async with db() as session:
            result = await process_actions(
                [{"module": "task", "action": "mark_done",
                  "entities": {"title": "Data Science Assignment"}}],
                "u1", session,
                raw_user_text="I have to submit my data science assignment tomorrow",
            )
            await session.commit()
            rows = (await session.execute(select(Task))).scalars().all()
            return result, rows

    result, rows = _run(go())
    assert not result["success"]
    assert result["errors"]
    assert not rows


def test_personal_multidomain_write_is_not_classified_for_web_search():
    from app.intelligence.orchestrator import (
        is_personal_crud_request, separate_information_query,
    )

    text = "I have to submit my assignment tomorrow and take calcium tablets at 9 a.m."
    assert is_personal_crud_request(text)
    assert separate_information_query(text) is None
    assert separate_information_query(
        "Add a calcium dose at 9 a.m. and what are common calcium food sources?"
    ) == "what are common calcium food sources?"
    assert not is_personal_crud_request("What is calcium used for?")


def test_medication_read_and_ai_context_follow_manual_database_deletes(db):
    from app.intelligence.orchestrator import detect_read_query
    from core.memory.quick_context import build_quick_context
    from core.services.domain_services import process_actions

    async def seed():
        async with db() as session:
            session.add_all([
                Medication(id="calcium", user_id="u1", name="Calcium tablet",
                           dosage="1 tablet", time="09:00", frequency="daily"),
                Medication(id="vitc", user_id="u1", name="Vitamin C tablet",
                           dosage="1 tablet", time="10:00", frequency="daily"),
            ])
            await session.commit()

    _run(seed())
    read_action = detect_read_query("What are my medications?")
    assert read_action == {"module": "medication", "action": "read", "entities": {}}

    async def delete_manually_then_read():
        async with db() as session:
            await session.delete((await session.execute(
                select(Medication).where(Medication.id == "vitc")
            )).scalar_one())
            await session.commit()
            result = await process_actions([read_action], "u1", session)
            context = await build_quick_context(
                session, "u1", "What are my medications?"
            )
            return result, context

    result, context = _run(delete_manually_then_read())
    names = [item["name"] for item in result["success"][0]["data"]]
    assert names == ["Calcium tablet"]
    assert "Calcium tablet" in context
    assert "Vitamin C tablet" not in context


def test_failure_in_one_action_does_not_cancel_other_action(db):
    from core.services.domain_services import process_actions

    async def go():
        async with db() as session:
            result = await process_actions([
                {"module": "task", "action": "create",
                 "entities": {"title": "Submit assignment"}},
                {"module": "medication", "action": "create",
                 "entities": {"name": "Calcium"}, "action": "unsupported"},
            ], "u1", session)
            await session.commit()
            tasks = (await session.execute(select(Task))).scalars().all()
            meds = (await session.execute(select(Medication))).scalars().all()
            return result, tasks, meds

    result, tasks, meds = _run(go())
    assert len(result["success"]) == 1
    assert result["success"][0]["module"] == "task"
    assert result["errors"] and result["errors"][0]["module"] == "medication"
    assert len(tasks) == 1
    assert not meds


# ─── Keyword matching must be word-based ──────────────────────────────────────

def test_short_keywords_do_not_match_inside_unrelated_words():
    """'emi' (a BILL keyword) must not match 'r-EMI-nder'."""
    from app.intelligence.canonical import resolve_domain_keywords

    assert resolve_domain_keywords("REMINDER") == "reminder"
    assert resolve_domain_keywords("reminder") == "reminder"
    # "remind me ..." must never be hijacked into BILL by the "emi" keyword.
    # (It may resolve to "communication" via the word "call", which the module
    # resolver correctly skips as a non-dispatcher name.)
    assert resolve_domain_keywords("remind me to call Arya") != "bill"
    # Words that merely CONTAIN a short keyword must not be hijacked.
    assert resolve_domain_keywords("premium") != "bill"
    assert resolve_domain_keywords("semi automatic") != "bill"


def test_real_keywords_still_resolve():
    from app.intelligence.canonical import resolve_domain_keywords

    assert resolve_domain_keywords("MEDICATION_SCHEDULE") == "medication"
    assert resolve_domain_keywords("medications") == "medication"
    assert resolve_domain_keywords("electricity bill") == "bill"
    assert resolve_domain_keywords("TASK_LIST") == "task"
    assert resolve_domain_keywords("DUE_DATE") is None
    assert resolve_domain_keywords("ACTION") is None


# ─── Task list query ──────────────────────────────────────────────────────────

def test_task_query_with_unmatched_name_lists_the_real_tasks(db):
    """'I have so many tasks to do today' must answer with the open tasks."""

    async def seed():
        async with db() as session:
            session.add(Task(id="t1", user_id="u1", title="DBMS assignment",
                             priority="high", status="active"))
            await session.commit()

    _run(seed())

    async def go():
        async with db() as session:
            return await _process_task(
                "read", {"name": "Tasks for Today"}, "u1", session, True
            )

    result = _run(go())
    assert result["status"] == "success"
    assert [t["title"] for t in result["data"]] == ["DBMS assignment"]
