"""Regression tests for live context awareness (clock, weather, current facts).

Reported symptom: in 2026 the assistant answered "which country is hosting the
BRICS summit 2026" from training memory ("Russia 2023 / Brazil 2025").

Causes pinned here:
- `should_web_search` had no trigger for a dated/event question without an
  interrogative from its hint list, so no live search ran at all
- nothing told the model that its training data is older than the current year
- there was no live weather/temperature source and no deterministic clock answer
"""

from __future__ import annotations

import re
from datetime import datetime

from core.context.live_context import (
    format_now_line,
    format_now_reply,
    format_weather,
    is_datetime_question,
    is_weather_question,
    live_context_block,
    utc_offset_label,
)
from core.llm.web_search import should_web_search


# ─── Search routing ─────────────────────────────────────────────────────────

def test_dated_event_questions_trigger_a_live_search():
    """The exact question that failed: no hint word, but a dated event."""
    for q in (
        "which country is hosting the BRICS summit 2026",
        "who won the 2026 world cup",
        "who is hosting the olympics this year",
        "where will the 2027 summit be held",
        "which city is hosting the G20 venue",
    ):
        assert should_web_search(q) is True, q


def test_clock_questions_do_not_waste_a_search():
    """The clock lives in the prompt — searching for it only adds latency."""
    for q in ("what is the date today", "what time is it", "what's the day today"):
        assert should_web_search(q) is False, q


def test_plain_task_messages_still_skip_search():
    for q in (
        "remind me to call mom at 5pm",
        "I have to submit my assignment on Friday 2026",
        "add milk to my shopping list",
    ):
        assert should_web_search(q) is False, q


# ─── Clock ──────────────────────────────────────────────────────────────────

def test_now_line_carries_full_date_time_and_offset():
    line = format_now_line()
    now = datetime.now()
    assert now.strftime("%Y") in line
    assert now.strftime("%A") in line
    assert re.search(r"\d{1,2}:\d{2} (AM|PM)", line)
    assert re.search(r"UTC[+-]\d{2}:\d{2}", line)


def test_now_reply_is_a_complete_sentence():
    reply = format_now_reply()
    assert reply.startswith("It's ")
    assert reply.endswith(").")


def test_offset_label_is_computed_not_hardcoded():
    label = utc_offset_label()
    assert re.fullmatch(r"UTC[+-]\d{2}:\d{2}", label)


def test_datetime_question_detection():
    assert is_datetime_question("what is the date today") is True
    assert is_datetime_question("what time is it") is True
    assert is_datetime_question("which day is it") is True
    # Action requests are never clock questions.
    assert is_datetime_question("remind me at 5pm to call mom") is False
    assert is_datetime_question("what time is my meeting") is False


# ─── Weather ────────────────────────────────────────────────────────────────

WTTR_PAYLOAD = {
    "current_condition": [{
        "temp_C": "28",
        "FeelsLikeC": "32",
        "humidity": "82",
        "weatherDesc": [{"value": "Partly cloudy"}],
        "windspeedKmph": "11",
        "observation_time": "12:29 PM",
    }],
    "nearest_area": [{
        "areaName": [{"value": "Pala"}],
        "region": [{"value": "Kerala"}],
        "country": [{"value": "India"}],
    }],
    "weather": [{"maxtempC": "31", "mintempC": "24"}],
}


def test_weather_line_reports_real_values():
    line = format_weather(WTTR_PAYLOAD)
    assert "28°C" in line
    assert "feels like 32°C" in line
    assert "Partly cloudy" in line
    assert "humidity 82%" in line
    assert "today 24–31°C" in line
    assert "observed 12:29 PM" in line


def test_weather_line_does_not_repeat_the_region():
    line = format_weather(WTTR_PAYLOAD, "Pala, Kerala")
    assert line.count("Kerala") == 1
    assert line.startswith("Pala, Kerala, India:")


def test_weather_line_is_empty_without_conditions():
    assert format_weather({}) == ""
    assert format_weather({"current_condition": []}) == ""


def test_weather_question_detection():
    assert is_weather_question("what is the temperature now") is True
    assert is_weather_question("is it raining") is True
    assert is_weather_question("how hot is it outside") is True
    # Not weather, and action requests are excluded.
    assert is_weather_question("add milk to my shopping list") is False
    assert is_weather_question("remind me to check the weather tomorrow") is False


def test_live_context_block_carries_the_weather_and_rules():
    block = live_context_block("Pala, Kerala: 28°C, Partly cloudy")
    assert "Pala, Kerala: 28°C" in block
    assert "ONLY from this line" in block
    assert live_context_block("") == ""


# ─── System prompt awareness ─────────────────────────────────────────────────

import asyncio  # noqa: E402
import uuid  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture()
def db_session(monkeypatch, tmp_path):
    """Isolated SQLite DB (never touches the real rose.db)."""
    import models.database as dbmod
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from sqlalchemy import event

    db_path = tmp_path / f"ctx_{uuid.uuid4().hex[:8]}.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}", connect_args={"timeout": 30}
    )
    event.listen(engine.sync_engine, "connect", dbmod._set_sqlite_pragmas)

    async def _create():
        async with engine.begin() as conn:
            await conn.run_sync(dbmod.Base.metadata.create_all)

    asyncio.run(_create())
    Session = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(dbmod, "engine", engine)
    monkeypatch.setattr(dbmod, "AsyncSessionLocal", Session)
    yield Session
    asyncio.run(engine.dispose())


async def _make_user(Session):
    from models.database import User

    async with Session() as db:
        user = User(
            id="u-ctx", full_name="Test User", username="tester_ctx",
            email="ctx@test.local", hashed_password="x",
            ai_name="Rose", location="Pala, Kerala, India",
        )
        db.add(user)
        await db.commit()
        return user


def _build_prompt(Session, extra_context: str = "") -> str:
    from core.memory.memory_engine import build_system_prompt

    async def run():
        user = await _make_user(Session)
        async with Session() as db:
            return await build_system_prompt(user, db, extra_context=extra_context)

    return asyncio.run(run())


def test_system_prompt_states_the_current_year_and_timezone(db_session):
    prompt = _build_prompt(db_session)
    now = datetime.now()
    assert str(now.year) in prompt
    assert "REALITY CHECK" in prompt
    assert re.search(r"UTC[+-]\d{2}:\d{2}", prompt)
    assert now.strftime("%A") in prompt


def test_system_prompt_is_location_and_user_aware(db_session):
    prompt = _build_prompt(db_session)
    assert "Pala, Kerala, India" in prompt          # location awareness
    assert "tester_ctx" in prompt                   # user awareness
    assert "ACTIVE TASKS" in prompt                 # system/module awareness


def test_system_prompt_embeds_the_live_weather_block(db_session):
    prompt = _build_prompt(db_session, live_context_block("Pala, Kerala: 28°C, Light rain"))
    assert "LIVE WEATHER" in prompt
    assert "28°C" in prompt


def test_clock_question_is_answered_without_the_model(monkeypatch):
    import api.chat as chat_mod

    async def _boom(*args, **kwargs):
        raise AssertionError("the model must not be called for a clock question")

    monkeypatch.setattr(chat_mod._llm, "chat", _boom)

    ctx = {
        "datetime_answer": "It's Sunday, 20 September 2026, 12:37 PM (UTC+05:30).",
        "module_action_result": None,
        "is_proactive": False,
        "proactive_intent": None,
        "is_pure_office_q": False,
        "user_content": "what time is it",
        "llm_messages": [],
        "grounded_system": "sys",
    }
    assert asyncio.run(chat_mod._generate_ai_response(ctx)) == ctx["datetime_answer"]


def test_grounding_rules_carry_todays_date():
    from api.chat import _web_grounding_rules

    rules = _web_grounding_rules()
    assert "Today is" in rules
    assert str(datetime.now().strftime("%d %B %Y")) in rules
    assert "NEVER use training-data facts" in rules

