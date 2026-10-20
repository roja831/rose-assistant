"""Tests for the long-term memory architecture (spec §24).

The eight specified scenarios, plus the invariants that make them safe:

  1. permanent fact is stored
  2. the fact is retrieved on a later question ("my office" → stored value)
  3. the fact is UPDATED, never duplicated
  4. a task is created
  5. a task is UPDATED in place — no duplicate ("it is not Friday, it is Monday")
  6. asking for tasks returns only active ones
  7. small talk stores nothing
  8. the existing modules are untouched

The LLM is monkeypatched: these tests pin ROSE's own logic (parsing, key
normalisation, matching, upsert, delegation to the existing task service), not
the model's mood.

Every DB call goes through `_call(factory, fn)` which opens a fresh session on
its own event loop, because the app uses one loop per request.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.memory import task_manager
from core.memory.fact_extractor import extract_fact
from core.memory.memory_pipeline import process_memory
from core.memory.memory_retriever import (
    build_memory_block,
    referenced_fact_key,
    relevant_tasks,
)
from core.memory.memory_writer import (
    all_facts,
    cache_message,
    recent_cache,
)
from core.memory.quick_context import build_quick_context, fast_memory_answer
from models.database import (
    Base,
    ConversationCache,
    Expense,
    Medication,
    Task,
    User,
    UserFact,
    _set_sqlite_pragmas,
)


@pytest.fixture()
def db(tmp_path):
    """Session FACTORY for an isolated DB with one user."""
    db_path = tmp_path / f"ltm_{uuid.uuid4().hex[:8]}.db"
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


def _call(Session, fn):
    """Run `fn(session)` with a fresh session (one event loop per call)."""
    async def go():
        async with Session() as s:
            return await fn(s)

    return asyncio.run(go())


@pytest.fixture()
def fake_llm(monkeypatch):
    """Route every background LLM call to a scripted JSON response."""
    from core.llm import provider_router

    state = {"responses": [], "calls": 0}

    async def _generate(self, prompt, system=None, max_tokens=400, model=None):
        state["calls"] += 1
        if state["responses"]:
            return state["responses"].pop(0)
        return "{}"

    monkeypatch.setattr(provider_router.HybridLLMClient, "generate", _generate)
    return state


FACT_JSON = json.dumps({
    "has_fact": True, "fact_type": "WORK_LOCATION",
    "fact_key": "office_location", "fact_value": "Infopark Kakkanad",
    "confidence": 0.95,
})
MOVED_JSON = json.dumps({
    "has_fact": True, "fact_type": "WORK_LOCATION",
    "fact_key": "office_location", "fact_value": "Cyberpark Kozhikode",
    "confidence": 0.95,
})
NO_FACT_JSON = json.dumps({
    "has_fact": False, "fact_type": None, "fact_key": None,
    "fact_value": None, "confidence": 0,
})


def _task_json(intent, title, new_date=None, confidence=0.95):
    return json.dumps({
        "intent": intent, "task_title": title, "old_date": None,
        "new_date": new_date, "confidence": confidence,
    })


# ─── Test 1 — permanent fact ─────────────────────────────────────────────────

def test_1_permanent_fact_is_stored(fake_llm):
    fake_llm["responses"].append(FACT_JSON)
    fact = asyncio.run(extract_fact("I work in Infopark Kakkanad."))
    assert fact is not None
    assert fact["fact_key"] == "office_location"
    assert fact["fact_value"] == "Infopark Kakkanad"
    assert fact["fact_type"] == "WORK_LOCATION"


def test_1b_fact_is_written_to_user_facts(db, fake_llm):
    fake_llm["responses"].append(FACT_JSON)
    report = _call(db, lambda s: process_memory("u1", "I work in Infopark Kakkanad.", s))

    assert report["fact"] is not None
    assert report["fact"]["action"] == "created"

    rows = _call(db, lambda s: all_facts(s, "u1"))
    assert len(rows) == 1
    assert rows[0].fact_key == "office_location"
    assert rows[0].fact_value == "Infopark Kakkanad"


# ─── Test 2 — retrieve the fact ──────────────────────────────────────────────

def test_2_fact_is_retrieved_from_memory(db, fake_llm):
    fake_llm["responses"].append(FACT_JSON)
    _call(db, lambda s: process_memory("u1", "I work in Infopark Kakkanad.", s))

    # "my office" resolves to the stored key without naming the place.
    assert referenced_fact_key("Where is my office?") == "office_location"

    answer = _call(db, lambda s: fast_memory_answer(s, "u1", "Where is my office?"))
    assert answer is not None
    assert "Infopark Kakkanad" in answer

    # A weather/location question resolves the same way.
    assert referenced_fact_key("What's the weather at my office?") == "office_location"


def test_2b_relevant_fact_reaches_the_prompt_block(db, fake_llm):
    fake_llm["responses"].append(FACT_JSON)
    _call(db, lambda s: process_memory("u1", "I work in Infopark Kakkanad.", s))

    block = _call(db, lambda s: build_quick_context(s, "u1", "Where is my office?"))
    assert "office_location" in block
    assert "Infopark Kakkanad" in block


def test_2c_no_fact_no_answer(db):
    """Nothing stored → no invented answer; the normal reply path handles it."""
    assert _call(db, lambda s: fast_memory_answer(s, "u1", "Where is my office?")) is None


# ─── Test 3 — update the fact, never duplicate ───────────────────────────────

def test_3_fact_is_updated_not_duplicated(db, fake_llm):
    fake_llm["responses"].append(FACT_JSON)
    _call(db, lambda s: process_memory("u1", "I work in Infopark Kakkanad.", s))

    fake_llm["responses"].append(MOVED_JSON)
    report = _call(db, lambda s: process_memory(
        "u1", "I moved my office to Cyberpark Kozhikode.", s
    ))
    assert report["fact"]["action"] == "updated"

    rows = _call(db, lambda s: all_facts(s, "u1"))
    assert len(rows) == 1, f"expected ONE office_location, got {len(rows)}"
    assert rows[0].fact_value == "Cyberpark Kozhikode"

    answer = _call(db, lambda s: fast_memory_answer(s, "u1", "Where is my office?"))
    assert "Cyberpark Kozhikode" in answer


def test_3b_same_value_reinforces_without_a_new_row(db, fake_llm):
    fake_llm["responses"].append(FACT_JSON)
    _call(db, lambda s: process_memory("u1", "I work in Infopark Kakkanad.", s))
    fake_llm["responses"].append(FACT_JSON)
    report = _call(db, lambda s: process_memory(
        "u1", "My office is Infopark Kakkanad.", s
    ))
    assert report["fact"]["action"] == "reinforced"
    assert len(_call(db, lambda s: all_facts(s, "u1"))) == 1


# ─── Test 4 — create a task ──────────────────────────────────────────────────

def _tasks(Session):
    async def go():
        async with Session() as s:
            return list((await s.execute(select(Task))).scalars().all())
    return asyncio.run(go())


def test_4_task_is_created(db, fake_llm):
    # "I have an assignment due Friday" carries no permanent fact, so the
    # extractor is skipped entirely and the task manager takes the response.
    fake_llm["responses"].append(
        _task_json("CREATE", "assignment submission", "2026-09-25")
    )
    _call(db, lambda s: process_memory("u1", "I have an assignment due Friday.", s))

    tasks = _tasks(db)
    assert len(tasks) == 1
    assert "assignment" in tasks[0].title.lower()
    assert tasks[0].deadline is not None


# ─── Test 5 — update the task, never duplicate ───────────────────────────────

def test_5_task_update_does_not_create_a_duplicate(db, fake_llm):
    async def seed():
        async with db() as s:
            s.add(Task(id="t1", user_id="u1",
                       title="Submit Advanced DBMS assignment",
                       priority="high", status="active",
                       deadline=datetime(2026, 9, 25, 6, 0)))
            await s.commit()

    asyncio.run(seed())

    fake_llm["responses"].append(
        _task_json("UPDATE", "DBMS assignment", "2026-09-28")
    )
    report = _call(db, lambda s: process_memory(
        "u1", "The DBMS assignment is actually due next Monday.", s
    ))

    assert report["task"]["intent"] == "UPDATE"
    assert report["task"]["duplicate_created"] is False

    tasks = _tasks(db)
    assert len(tasks) == 1, f"duplicate created: {[t.title for t in tasks]}"
    assert tasks[0].title == "Submit Advanced DBMS assignment"


def test_5b_fuzzy_title_matching_finds_the_existing_task():
    class _T:
        def __init__(self, title):
            self.title = title

    tasks = [_T("Submit Advanced DBMS assignment"), _T("Buy groceries")]
    match = task_manager.best_matching_task(tasks, "DBMS assignment")
    assert match is not None and "DBMS" in match.title

    # An unrelated title must NOT match (no silent wrong edit).
    assert task_manager.best_matching_task(tasks, "call the plumber") is None


def test_5c_unmatched_update_asks_instead_of_duplicating(db, fake_llm):
    fake_llm["responses"].append(
        _task_json("UPDATE", "completely unrelated thing", "2026-09-28")
    )
    report = _call(db, lambda s: process_memory(
        "u1", "Actually the completely unrelated thing is due Monday.", s
    ))
    assert report["task"]["handled"] is False
    assert report["task"].get("asked") is True
    assert _tasks(db) == []


# ─── Test 6 — ask for tasks ──────────────────────────────────────────────────

def test_6_asking_returns_only_active_tasks(db):
    async def seed():
        async with db() as s:
            s.add(Task(id="t1", user_id="u1", title="Open task",
                       priority="low", status="active"))
            s.add(Task(id="t2", user_id="u1", title="Finished task",
                       priority="low", status="completed",
                       completed_at=datetime.utcnow()))
            await s.commit()

    asyncio.run(seed())
    rows = _call(db, lambda s: relevant_tasks(s, "u1", "What are my upcoming tasks?"))
    assert [t.title for t in rows] == ["Open task"]


# ─── Test 7 — small talk stores nothing ──────────────────────────────────────

@pytest.mark.parametrize(
    "message",
    ["Hello Rose.", "hi", "how are you", "thanks!", "ok", "good night"],
)
def test_7_small_talk_creates_nothing(db, fake_llm, message):
    report = _call(db, lambda s: process_memory("u1", message, s))

    assert report["fact"] is None, f"fact created from {message!r}"
    assert report["task"] is None, f"task created from {message!r}"
    # And the extractor was never even asked — no model call wasted.
    assert fake_llm["calls"] == 0
    assert _tasks(db) == []
    assert _call(db, lambda s: all_facts(s, "u1")) == []


# ─── Test 8 — existing modules untouched ─────────────────────────────────────

def test_8_existing_services_still_work(db):
    """The new memory layer must not disturb anything that already existed."""
    from core.services.domain_services import _process_medication, _process_task

    async def go():
        async with db() as s:
            t = await _process_task("create", {"name": "Existing task"}, "u1", s, True)
            await s.commit()
            m = await _process_medication(
                "create", {"name": "Metformin 500mg", "time": "09:00"}, "u1", s
            )
            await s.commit()
            tasks = list((await s.execute(select(Task))).scalars().all())
            meds = list((await s.execute(select(Medication))).scalars().all())
            expenses = list((await s.execute(select(Expense))).scalars().all())
            return t, m, tasks, meds, expenses

    t_res, m_res, tasks, meds, expenses = asyncio.run(go())
    assert t_res["status"] == "success"
    assert m_res["status"] == "success"
    assert [x.title for x in tasks] == ["Existing task"]
    assert [x.name for x in meds] == ["Metformin 500mg"]
    assert expenses == []


def test_all_existing_tables_are_still_registered():
    """A guard against the memory work accidentally dropping a model."""
    names = set(Base.metadata.tables.keys())
    for expected in (
        "users", "memories", "tasks", "medications", "expenses", "bills",
        "calendar_events", "timeline_events", "inventory_items", "habits",
        "shopping_items", "reminders", "reminder_calls", "user_facts",
        "conversation_cache",
    ):
        assert expected in names, f"missing table: {expected}"


# ─── Conversation cache (short-term, expiring) ───────────────────────────────

def test_cache_roundtrip_and_expiry(db):
    _call(db, lambda s: cache_message(s, "u1", "I am going out now", ttl_minutes=60))
    lines = _call(db, lambda s: recent_cache(s, "u1"))
    assert [c.message for c in lines] == ["I am going out now"]

    # An already-expired row must not surface.
    async def seed_expired():
        async with db() as s:
            s.add(ConversationCache(
                id="c2", user_id="u1", message="stale context",
                message_type="user",
                created_at=datetime(2020, 1, 1),
                expires_at=datetime(2020, 1, 2),
            ))
            await s.commit()

    asyncio.run(seed_expired())
    lines = _call(db, lambda s: recent_cache(s, "u1"))
    assert "stale context" not in [c.message for c in lines]


def test_memory_block_priority_order(db, fake_llm):
    """Facts come before tasks before cache — the spec's priority order."""
    fake_llm["responses"].append(FACT_JSON)
    _call(db, lambda s: process_memory("u1", "I work in Infopark Kakkanad.", s))

    async def seed():
        async with db() as s:
            s.add(Task(id="t1", user_id="u1", title="Submit report",
                       priority="high", status="active"))
            await s.commit()

    asyncio.run(seed())
    _call(db, lambda s: cache_message(s, "u1", "asked about the report"))

    block = _call(db, lambda s: build_quick_context(
        s, "u1", "Where is my office and my report?"
    ))
    assert "RELEVANT MEMORY" in block
    assert "RELEVANT TASKS" in block
    assert block.index("RELEVANT MEMORY") < block.index("RELEVANT TASKS")


def test_resolve_date_skips_the_negated_day():
    """A correction negates the first day and states the real one."""
    got = task_manager.resolve_date_from_text("It is not Friday, it is next Monday.")
    assert got is not None
    # Friday must NOT win — that is the date being corrected away.
    from app.intelligence.temporal_parser import normalize_date
    assert got != normalize_date("friday", {"value": "RELATIVE_DATE"})
    assert got == normalize_date("next monday", {"value": "RELATIVE_DATE"})


def test_resolve_date_plain_and_relative_forms():
    from app.intelligence.temporal_parser import normalize_date
    assert task_manager.resolve_date_from_text("due Friday") == normalize_date(
        "friday", {"value": "RELATIVE_DATE"}
    )
    assert task_manager.resolve_date_from_text("due tomorrow") == normalize_date(
        "tomorrow", None
    )
    assert task_manager.resolve_date_from_text("no date here") is None


# ─── Clothing sizes are remembered like any other fact ───────────────────────

SIZE_JSON = json.dumps({
    "has_fact": True, "fact_type": "PREFERENCE",
    "fact_key": "shirt_size", "fact_value": "M", "confidence": 0.95,
})


@pytest.mark.parametrize(
    "message",
    [
        "My t-shirt size is M.",
        "my shirt size is L",
        "My shoe size is 9.",
        "I wear size L shirts.",
        "my jeans size is 32",
    ],
)
def test_size_statements_look_like_facts(message):
    from core.memory.fact_extractor import looks_like_fact
    assert looks_like_fact(message) is True


@pytest.mark.parametrize(
    "raw_key,expected",
    [
        ("shirt size", "shirt_size"),
        ("t-shirt size", "shirt_size"),
        ("tshirt_size", "shirt_size"),
        ("shoe size", "shoe_size"),
        ("pant size", "pant_size"),
        ("jeans size", "pant_size"),
        ("clothing size", "clothing_size"),
    ],
)
def test_size_keys_are_canonicalised(raw_key, expected):
    from core.memory.fact_extractor import _normalize_key
    assert _normalize_key(raw_key, "PREFERENCE") == expected


def test_size_is_stored_and_surfaced_for_recommendations(db, fake_llm):
    """The size must persist and reach the prompt so a recommendation can use it."""
    fake_llm["responses"].append(SIZE_JSON)
    report = _call(db, lambda s: process_memory("u1", "My t-shirt size is M.", s))
    assert report["fact"] is not None
    assert report["fact"]["fact_key"] == "shirt_size"
    assert report["fact"]["fact_value"] == "M"

    rows = _call(db, lambda s: all_facts(s, "u1"))
    assert [(f.fact_key, f.fact_value) for f in rows] == [("shirt_size", "M")]

    # A shopping question retrieves the size by relevance.
    block = _call(db, lambda s: build_quick_context(
        s, "u1", "recommend me a t-shirt"
    ))
    assert "shirt_size" in block
    assert "M" in block


def test_size_change_updates_in_place(db, fake_llm):
    fake_llm["responses"].append(SIZE_JSON)
    _call(db, lambda s: process_memory("u1", "My t-shirt size is M.", s))

    fake_llm["responses"].append(json.dumps({
        "has_fact": True, "fact_type": "PREFERENCE",
        "fact_key": "shirt_size", "fact_value": "L", "confidence": 0.95,
    }))
    report = _call(db, lambda s: process_memory("u1", "My shirt size is L now.", s))
    assert report["fact"]["action"] == "updated"

    rows = _call(db, lambda s: all_facts(s, "u1"))
    assert len(rows) == 1, "a size change must not create a second row"
    assert rows[0].fact_value == "L"


def test_a_size_is_never_filed_as_a_location(db, fake_llm):
    """phi3 really did return office_location = L for "my shirt size is L now"."""
    fake_llm["responses"].append(json.dumps({
        "has_fact": True, "fact_type": "WORK_LOCATION",
        "fact_key": "office_location", "fact_value": "L", "confidence": 0.95,
    }))
    report = _call(db, lambda s: process_memory("u1", "My shirt size is L now.", s))

    assert report["fact"] is not None
    # Corrected to the garment key, never stored as the office.
    assert report["fact"]["fact_key"] == "shirt_size"
    rows = _call(db, lambda s: all_facts(s, "u1"))
    assert [(f.fact_key, f.fact_value) for f in rows] == [("shirt_size", "L")]


def test_bare_size_without_a_garment_is_rejected_as_location(db, fake_llm):
    """A bare "M" must never overwrite a real location."""
    fake_llm["responses"].append(json.dumps({
        "has_fact": True, "fact_type": "WORK_LOCATION",
        "fact_key": "office_location", "fact_value": "M", "confidence": 0.95,
    }))
    report = _call(db, lambda s: process_memory("u1", "It is M.", s))
    assert report["fact"] is None
    assert _call(db, lambda s: all_facts(s, "u1")) == []


def test_a_real_location_is_still_stored(db, fake_llm):
    """The guard must not block genuine locations."""
    fake_llm["responses"].append(json.dumps({
        "has_fact": True, "fact_type": "WORK_LOCATION",
        "fact_key": "office_location", "fact_value": "Infopark Kakkanad",
        "confidence": 0.95,
    }))
    report = _call(db, lambda s: process_memory("u1", "I work at Infopark Kakkanad.", s))
    assert report["fact"]["fact_key"] == "office_location"
    assert report["fact"]["fact_value"] == "Infopark Kakkanad"


def test_build_memory_block_empty_returns_nothing():
    """Nothing relevant must add no noise to the prompt."""
    assert build_memory_block([], [], []) == ""
