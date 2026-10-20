"""Hurry Mode checklist + Busy Mode call-reply tests.

These lock in the behaviour the user asked for:

* the Hurry Mode list is built from THEIR OWN data — the day's tasks, the next
  dose, their stated habits ("I always forget my wallet when I go out"), bills,
  calendar events and what has run out at home. It used to be LLM-invented and
  fell back to generic filler, which is why a stated habit never showed up.
* the words spoken to a caller in Busy Mode come from what the user typed or
  told ROSE, with a sensible default when they have not said anything.

Both are deterministic, so nothing here needs a live model.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta

import pytest

from api.modules import hurry as hurry_mod
from core.extractor.proactive_extractor import parse_proactive_command
from models.database import (
    Bill,
    CalendarEvent,
    Habit,
    InventoryItem,
    Medication,
    Memory,
    ShoppingItem,
    Task,
)


def _run(coro):
    return asyncio.run(coro)


def _checklist(user, Session):
    """Call the endpoint function directly with a real session."""
    async def _call():
        async with Session() as session:
            return await hurry_mod.get_hurry_checklist(user=user, db=session)
    return _run(_call())


def _texts(result) -> list[str]:
    return [i["text"] for i in result["items"]]


# ─── The reported bug: a stated habit must appear ───────────────────────────

def test_stated_habit_appears_in_checklist(seeded_user):
    """"I always forget my wallet when I go out" -> must be listed."""
    user, Session = seeded_user

    async def _seed():
        async with Session() as s:
            s.add(Habit(
                id=str(uuid.uuid4()), user_id=user.id,
                title="I forget my wallet when going outside",
                description="always forget it when leaving the house",
                frequency="custom", context="when going outside",
            ))
            await s.commit()
    _run(_seed())

    texts = _texts(_checklist(user, Session))
    assert any("wallet" in t.lower() for t in texts), texts


def test_unrelated_habit_is_not_shown(seeded_user):
    """A habit with no going-out/going-to-sleep vocabulary stays out.

    ("Read before bed" is deliberately NOT used here: bedtime vocabulary is
    considered relevant to a leaving/sleeping moment and is shown by design.)
    """
    user, Session = seeded_user

    async def _seed():
        async with Session() as s:
            s.add(Habit(
                id=str(uuid.uuid4()), user_id=user.id,
                title="Practice guitar on Sundays", description="music practice",
                frequency="weekly", context="hobby",
            ))
            await s.commit()
    _run(_seed())

    texts = _texts(_checklist(user, Session))
    assert not any("guitar" in t.lower() for t in texts), texts


def test_habit_is_read_from_memories_when_no_habit_rows(seeded_user):
    """Pattern-type memories are the fallback source for stated habits."""
    user, Session = seeded_user

    async def _seed():
        async with Session() as s:
            s.add(Memory(
                id=str(uuid.uuid4()), user_id=user.id,
                content="I always forget to take my keys when I leave home",
                type="pattern",
            ))
            await s.commit()
    _run(_seed())

    texts = _texts(_checklist(user, Session))
    assert any("keys" in t.lower() for t in texts), texts



# ─── The day's own data ─────────────────────────────────────────────────────

def test_todays_task_and_dose_are_listed(seeded_user):
    user, Session = seeded_user
    now = datetime.now()
    hhmm = (now + timedelta(hours=1)).strftime("%H:%M")

    async def _seed():
        async with Session() as s:
            s.add(Task(
                id=str(uuid.uuid4()), user_id=user.id,
                title="Submit DBMS assignment",
                deadline=now.replace(hour=23, minute=0, second=0, microsecond=0),
                status="active",
            ))
            s.add(Medication(
                id=str(uuid.uuid4()), user_id=user.id, name="Vitamin C",
                dosage="500mg", time=hhmm, frequency="daily",
                notifications_enabled=True,
            ))
            await s.commit()
    _run(_seed())

    texts = _texts(_checklist(user, Session))
    assert any("DBMS assignment" in t for t in texts), texts
    assert any("Vitamin C" in t for t in texts), texts


def test_completed_task_is_not_listed(seeded_user):
    user, Session = seeded_user
    now = datetime.now()

    async def _seed():
        async with Session() as s:
            s.add(Task(
                id=str(uuid.uuid4()), user_id=user.id, title="Old chore",
                deadline=now, status="completed",
            ))
            await s.commit()
    _run(_seed())

    texts = _texts(_checklist(user, Session))
    assert not any("Old chore" in t for t in texts), texts


def test_bill_due_tomorrow_is_listed_and_far_bill_is_not(seeded_user):
    user, Session = seeded_user
    now = datetime.now()

    async def _seed():
        async with Session() as s:
            s.add(Bill(
                id=str(uuid.uuid4()), user_id=user.id, name="Electricity",
                amount=1450.0, due_date=now + timedelta(days=1), is_paid=False,
            ))
            s.add(Bill(
                id=str(uuid.uuid4()), user_id=user.id, name="Water",
                amount=300.0, due_date=now + timedelta(days=20), is_paid=False,
            ))
            await s.commit()
    _run(_seed())

    texts = _texts(_checklist(user, Session))
    assert any("Electricity" in t for t in texts), texts
    assert not any("Water" in t for t in texts), texts


def test_upcoming_medication_listed_and_shopping_excluded(seeded_user):
    user, Session = seeded_user
    now = datetime.now()
    upcoming_time = (now + timedelta(hours=2)).strftime("%H:%M")
    past_time = (now - timedelta(hours=2)).strftime("%H:%M")

    async def _seed():
        async with Session() as s:
            # Upcoming medication
            s.add(Medication(
                id=str(uuid.uuid4()), user_id=user.id,
                name="Vitamin C", dosage="500mg", time=upcoming_time,
                frequency="daily", notifications_enabled=True,
            ))
            # Past medication (should NOT be listed)
            s.add(Medication(
                id=str(uuid.uuid4()), user_id=user.id,
                name="Old Med", dosage="100mg", time=past_time,
                frequency="daily", notifications_enabled=True,
            ))
            # Shopping item (should NOT be listed in Hurry Mode)
            s.add(ShoppingItem(
                id=str(uuid.uuid4()), user_id=user.id,
                title="Milk", status="pending",
            ))
            await s.commit()
    _run(_seed())

    texts = _texts(_checklist(user, Session))
    assert any("Vitamin C" in t for t in texts), f"Upcoming med should be listed: {texts}"
    assert not any("Old Med" in t for t in texts), f"Past med should not be listed: {texts}"
    assert not any("Buy Milk" in t for t in texts), f"Shopping should not be in hurry mode: {texts}"


def test_calendar_event_today_is_listed(seeded_user):
    user, Session = seeded_user
    now = datetime.now()

    async def _seed():
        async with Session() as s:
            s.add(CalendarEvent(
                id=str(uuid.uuid4()), user_id=user.id, title="Team standup",
                type="appointment", date=now + timedelta(hours=2),
            ))
            await s.commit()
    _run(_seed())

    texts = _texts(_checklist(user, Session))
    assert any("Team standup" in t for t in texts), texts


# ─── Shape / robustness ─────────────────────────────────────────────────────

def test_empty_day_gets_a_friendly_line_not_an_error(seeded_user):
    """A brand-new user must still get a usable list."""
    user, Session = seeded_user
    result = _checklist(user, Session)
    assert result["checklist"], "checklist must never be empty"
    assert isinstance(result["checklist"][0], str)


def test_response_shape_is_backward_compatible(seeded_user):
    """The Flutter client reads `checklist` (list of strings) - keep it."""
    user, Session = seeded_user
    result = _checklist(user, Session)
    assert set(result) >= {"checklist", "items", "generated_at"}
    assert all(isinstance(x, str) for x in result["checklist"])
    for item in result["items"]:
        assert {"text", "kind", "priority"} <= set(item)


def test_duplicate_lines_are_collapsed(seeded_user):
    """Two rows that render identically must appear once."""
    user, Session = seeded_user

    async def _seed():
        async with Session() as s:
            for _ in range(2):
                s.add(Bill(
                    id=str(uuid.uuid4()), user_id=user.id,
                    name="Internet", amount=1500, due_date=datetime.now(),
                    is_paid=False,
                ))
            await s.commit()
    _run(_seed())

    texts = _texts(_checklist(user, Session))
    assert texts.count("Pay Internet ₹1500") == 1, texts


# ─── Busy Mode: the words spoken to the caller ──────────────────────────────

def _busy(text: str) -> dict:
    """Parse a message and return the busy_mode output (or {})."""
    out = _run(parse_proactive_command(text))
    if not out or out.get("intent_type") != "busy_mode":
        return {}
    return out


@pytest.mark.parametrize(
    "text",
    [
        "I am going into a meeting",
        "I'm in a class",
        "busy mode on",
        "I'm busy for 2 hours",
        "when someone calls please attend it",
    ],
)
def test_busy_mode_is_armed_by_these_phrases(text):
    out = _busy(text)
    assert out, f"busy_mode not detected for: {text}"
    assert out["action"]["active"] is True
    # A caller must always have something to hear.
    assert out["action"]["auto_reply"].strip()


def test_busy_mode_off_is_detected():
    out = _busy("busy mode off")
    assert out and out["action"]["active"] is False


def test_caller_message_comes_from_the_users_own_words():
    """The reported need: "you can tell the AI what it should reply"."""
    out = _busy("I am in a meeting, tell them I will call back after 6")
    assert out, "busy_mode not detected"
    reply = out["action"]["auto_reply"]
    assert "call back after 6" in reply.lower(), reply


def test_caller_message_defaults_when_the_user_gives_none():
    """No custom words -> a sensible default mentioning the activity."""
    out = _busy("I am going into a meeting")
    assert out, "busy_mode not detected"
    reply = out["action"]["auto_reply"].lower()
    assert "meeting" in reply
    assert "call" in reply


def test_tell_them_phrasing_variants_are_captured():
    for text in (
        "I'm in a class, tell them I'll message later",
        'I am in a meeting, say "please wait, I will call you"',
        "I am busy, reply with I am unavailable right now",
    ):
        out = _busy(text)
        assert out, f"busy_mode not detected for: {text}"
        assert out["action"]["auto_reply"].strip()
        assert out["action"]["auto_reply"].lower() != "the user is in a busy right now and will call you back shortly."


def test_activity_is_recorded_for_the_call_summary():
    out = _busy("I am going into a class")
    assert out, "busy_mode not detected"
    assert out["action"]["activity"] == "class"


def test_duration_is_parsed_when_stated():
    out = _busy("I'm busy for 2 hours")
    assert out, "busy_mode not detected"
    assert out["action"]["duration_seconds"] == 2 * 3600


# ─── Weather, Forgetfulness & Time-of-Day Enhancements ──────────────────────

def test_hurry_mode_includes_weather_temperature_and_recommendations(seeded_user, monkeypatch):
    """Weather and temperature are reported with gear recommendations."""
    user, Session = seeded_user

    async def _mock_rain_weather(loc=None):
        return {
            "temperature_c": 24,
            "feels_like_c": 26,
            "condition": "Heavy rain shower",
            "description": "Heavy rain shower",
            "location": "Kochi, Kerala",
            "humidity": 92,
            "wind_kmph": 15,
            "rain_chance": 85,
            "is_rain": True,
            "is_sunny": False,
            "is_hot": False,
            "is_cold": False,
            "icon": "rain",
            "recommendations": [
                {"item": "Umbrella", "action": "Carry an umbrella", "reason": "Heavy rain", "icon": "umbrella"},
                {"item": "Raincoat", "action": "Take a raincoat", "reason": "Wet conditions", "icon": "raincoat"},
            ],
        }

    monkeypatch.setattr(hurry_mod, "get_structured_weather", _mock_rain_weather)
    result = _checklist(user, Session)

    assert "weather" in result
    assert result["weather"]["temperature_c"] == 24
    assert result["weather"]["is_rain"] is True

    texts = _texts(result)
    assert any("umbrella" in t.lower() for t in texts), texts
    assert any("raincoat" in t.lower() for t in texts), texts
    assert any("24°C" in t for t in texts), texts
    assert "spoken_summary" in result
    assert "umbrella" in result["spoken_summary"].lower()


def test_hurry_mode_sunny_recommends_sunglasses(seeded_user, monkeypatch):
    """Sunny warm day triggers sunglasses recommendation."""
    user, Session = seeded_user

    async def _mock_sunny_weather(loc=None):
        return {
            "temperature_c": 31,
            "feels_like_c": 35,
            "condition": "Sunny",
            "description": "Sunny and clear",
            "location": "Bengaluru",
            "humidity": 45,
            "wind_kmph": 8,
            "rain_chance": 0,
            "is_rain": False,
            "is_sunny": True,
            "is_hot": True,
            "is_cold": False,
            "icon": "sunny",
            "recommendations": [
                {"item": "Sunglasses", "action": "Wear sunglasses", "reason": "Sunny", "icon": "sunglasses"},
                {"item": "Water Bottle", "action": "Carry water", "reason": "Hot", "icon": "water_bottle"},
            ],
        }

    monkeypatch.setattr(hurry_mod, "get_structured_weather", _mock_sunny_weather)
    result = _checklist(user, Session)

    texts = _texts(result)
    assert any("sunglasses" in t.lower() for t in texts), texts
    assert any("water bottle" in t.lower() for t in texts), texts


def test_forgetfulness_pattern_table_items_are_highlighted(seeded_user):
    """Items recorded in ForgetfulnessPattern table (e.g. key, wallet) are listed."""
    user, Session = seeded_user
    from models.database import ForgetfulnessPattern

    async def _seed():
        async with Session() as s:
            s.add(ForgetfulnessPattern(
                id=str(uuid.uuid4()), user_id=user.id,
                item="laptop charger", context="going to college",
            ))
            await s.commit()
    _run(_seed())

    texts = _texts(_checklist(user, Session))
    assert any("laptop charger" in t.lower() for t in texts), texts

