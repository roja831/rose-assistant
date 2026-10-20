"""Regression tests for ROSE's situational awareness.

The behaviour these pin down (all requested explicitly):

  * "If the user tells I am going out by 5 o'clock, the AI can tell: you have
    so many tasks to do before 5, shall I postpone to tomorrow?"
  * "If the user is going outside and there is a medicine time while out,
    remind the user of the thing."
  * "If the user says they have a habit of forgetting their wallet when going
    out, then when they say they are going out, remind them."
  * "But it should not tell 'you are from Pala, Kerala' always and irritate the
    user" — awareness must never turn into reciting the profile back at them.

Everything is deterministic (regex + DB rows). Nothing here calls an LLM.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.context.situational_awareness import (
    Situation,
    awareness_rules,
    build_awareness_brief,
    detect_situation,
    render_awareness_block,
    situation_prompt_blocks,
)
from models.database import (
    Base,
    Bill,
    Habit,
    InventoryItem,
    Medication,
    Memory,
    ShoppingItem,
    Task,
    User,
    _set_sqlite_pragmas,
)


# ─── Detection ────────────────────────────────────────────────────────────────

FIXED = datetime(2026, 9, 21, 10, 0, 0)  # 10:00, a Monday


@pytest.mark.parametrize(
    "message,kind",
    [
        ("I am going out by 5 o'clock", "leaving_out"),
        ("I'm going out now", "leaving_out"),
        ("I am going outside", "leaving_out"),
        ("I'm leaving now", "leaving_out"),
        ("I have to go out", "leaving_out"),
        ("heading to the office", "leaving_out"),
        ("I'm going to sleep", "bedtime"),
        ("good night", "bedtime"),
        ("good morning", "waking_up"),
        ("just woke up", "waking_up"),
        ("I'm back home", "returning_home"),
        ("reached home", "returning_home"),
        ("I'm busy right now", "busy"),
        ("I'm in a meeting", "busy"),
    ],
)
def test_life_situations_are_detected(message, kind):
    situation = detect_situation(message, now=FIXED)
    assert situation is not None, message
    assert situation.kind == kind


def test_bedtime_is_not_read_as_going_out():
    """'going to sleep' must not match the 'going out' pattern."""
    situation = detect_situation("I am going to sleep", now=FIXED)
    assert situation.kind == "bedtime"


@pytest.mark.parametrize(
    "message",
    [
        "what is the CM of Kerala",
        "add milk to my shopping list",
        "I spent 500 on groceries",
        "remind me to call Arya at 6pm",
        "who are you",
        "",
    ],
)
def test_ordinary_messages_are_not_situations(message):
    assert detect_situation(message, now=FIXED) is None


def test_departure_time_is_parsed():
    situation = detect_situation("I am going out by 5 o'clock", now=FIXED)
    assert situation.departure is not None
    assert situation.departure.hour == 17
    assert situation.departure.minute == 0


def test_relative_departure_is_parsed():
    situation = detect_situation("I'm going out in 30 minutes", now=FIXED)
    assert situation.departure == FIXED + timedelta(minutes=30)


def test_evening_inference_for_bare_hour():
    """"going out at 5" means the evening, not 05:00."""
    situation = detect_situation("I am going out at 5", now=FIXED)
    assert situation.departure.hour == 17



# ─── Brief assembly against a real DB ─────────────────────────────────────────

@pytest.fixture()
def db(tmp_path):
    db_path = tmp_path / f"aware_{uuid.uuid4().hex[:8]}.db"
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


class _U:
    id = "u1"


def _seed_busy_day(Session, now=FIXED):
    async def go():
        async with Session() as s:
            # Due before the 5 PM departure.
            s.add(Task(id="t1", user_id="u1", title="Submit DBMS assignment",
                       priority="high", status="active",
                       deadline=now.replace(hour=12, minute=0)))
            # Due in two days — NOT relevant to today's outing.
            s.add(Task(id="t2", user_id="u1", title="Renew passport",
                       priority="low", status="active",
                       deadline=now + timedelta(days=2)))
            # A dose that falls while they are out (window 17:00-21:00).
            s.add(Medication(id="m1", user_id="u1", name="Paracetamol 500mg",
                             dosage="500mg", time="18:00", frequency="daily"))
            # A dose well before the outing — not relevant.
            s.add(Medication(id="m2", user_id="u1", name="Vitamin D",
                             dosage="", time="08:00", frequency="daily"))
            # Their own stated habit.
            s.add(Habit(id="h1", user_id="u1",
                        title="Tends to forget wallet when going out",
                        description="forgetting my wallet when going outside",
                        context="when leaving the house"))
            # A shopping item to pick up while out.
            s.add(ShoppingItem(id="s1", user_id="u1", title="Milk",
                               status="pending"))
            # A home item they have run out of.
            s.add(InventoryItem(id="i1", user_id="u1", name="Rice",
                                status="out_of_stock", quantity=0))
            # A bill due today.
            s.add(Bill(id="b1", user_id="u1", name="Electricity bill",
                       amount=1450, due_date=now.replace(hour=20, minute=0),
                       is_paid=False))
            await s.commit()

    _run(go())


def _brief(Session, message="I am going out by 5 o'clock", now=FIXED):
    situation = detect_situation(message, now=now)
    assert situation is not None, message

    async def go():
        async with Session() as s:
            return await build_awareness_brief(_U(), s, situation, now=now)

    return _run(go())



def test_brief_surfaces_tasks_doses_habits_and_lists(db):
    _seed_busy_day(db)
    brief = _brief(db)

    assert "Submit DBMS assignment" in brief          # due before departure
    assert "Renew passport" not in brief              # not in the window
    assert "Paracetamol 500mg" in brief               # dose while out
    assert "Vitamin D" not in brief                   # dose already passed
    assert "wallet" in brief.lower()                  # their own habit
    assert "Milk" in brief                            # shopping list
    assert "Rice" in brief                            # out of stock at home
    assert "Electricity bill" in brief                # bill due within 24h


def test_brief_offers_postpone_and_forbids_narrating_location(db):
    _seed_busy_day(db)
    brief = _brief(db)
    assert "postpone" in brief.lower()
    assert "city" in brief.lower(), "must be told not to recite their location"
    assert "never read this block out" in brief.lower()


def test_brief_is_empty_when_nothing_is_relevant(db):
    """An empty DB must produce NO brief — ROSE stays quiet, not chatty."""
    assert _brief(db) == ""


def test_junk_titles_are_never_announced(db):
    """Rows left by the old bug (empty name / date-as-name) stay out of the brief."""
    async def seed():
        async with db() as s:
            s.add(Task(id="bad1", user_id="u1", title="   ",
                       priority="low", status="pending", deadline=None))
            s.add(Task(id="bad2", user_id="u1", title="Friday",
                       priority="low", status="pending", deadline=None))
            s.add(Task(id="good", user_id="u1", title="Submit DBMS assignment",
                       priority="high", status="pending",
                       deadline=FIXED.replace(hour=12)))
            await s.commit()

    _run(seed())
    brief = _brief(db)

    assert "Submit DBMS assignment" in brief
    assert "no deadline" not in brief, "nameless/date-titled rows must be skipped"


def test_undated_tasks_are_named_not_counted(db):
    async def seed():
        async with db() as s:
            s.add(Task(id="t9", user_id="u1", title="Collect laundry",
                       priority="low", status="pending", deadline=None))
            await s.commit()

    _run(seed())
    brief = _brief(db)
    assert "Collect laundry" in brief


def test_rules_only_for_an_ordinary_message(db):
    async def go():
        async with db() as s:
            return await situation_prompt_blocks(_U(), s, "what is the CM of Kerala",
                                                 now=FIXED)

    block = _run(go())
    assert "SITUATIONAL AWARENESS" in block
    # Rules only — no situation brief attached.
    assert "a real life moment" not in block


def test_full_block_for_a_situation_message(db):
    _seed_busy_day(db)

    async def go():
        async with db() as s:
            return await situation_prompt_blocks(_U(), s, "I am going out by 5 o'clock",
                                                 now=FIXED)

    block = _run(go())
    assert "SITUATIONAL AWARENESS" in block
    assert "Submit DBMS assignment" in block
    assert "wallet" in block.lower()


# ─── Habit vocabulary matching ────────────────────────────────────────────────

def test_habits_match_by_situation_vocabulary():
    from core.context.situational_awareness import _habit_is_relevant

    leaving = Situation("leaving_out", "going out", FIXED, FIXED)
    bedtime = Situation("bedtime", "going to bed", FIXED, FIXED)

    assert _habit_is_relevant("Tends to forget wallet when going out", leaving)
    assert _habit_is_relevant("habit of forgetting my keys", leaving)
    assert not _habit_is_relevant("I prefer dark mode", leaving)
    assert _habit_is_relevant("always forgets to brush teeth at night", bedtime)


def test_awareness_rules_cover_the_habits_and_quiet_rules():
    rules = awareness_rules()
    assert "SITUATIONAL AWARENESS" in rules
    assert "HABITS" in rules
    assert "Never invent a habit" in rules
    assert "not the same as announcing" in rules.lower()
    assert "LEARN continuously" in rules


def test_render_is_empty_for_no_findings():
    situation = Situation("leaving_out", "going out", FIXED, FIXED)
    assert render_awareness_block(situation, []) == ""


def test_memories_of_type_pattern_also_trigger_habits(db):
    """The wallet habit may be stored as a memory rather than a Habit row."""
    async def seed():
        async with db() as s:
            s.add(Memory(id="mem1", user_id="u1",
                         content="Tends to forget wallet when going out",
                         type="pattern", category="habit"))
            await s.commit()

    _run(seed())
    situation = detect_situation("I am going outside", now=FIXED)

    async def go():
        async with db() as s:
            return await build_awareness_brief(_U(), s, situation, now=FIXED)

    assert "wallet" in _run(go()).lower()
