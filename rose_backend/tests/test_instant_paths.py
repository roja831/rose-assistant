"""Tests for the instant fast-paths and the awareness departure fix.

Context — measured from a real session log:

    > i have spend 250 on groceries
    [SEMANTIC] Running LangExtract ... (10s)   <-- only then the reply
    > remind me to call arya at 6pm Tommorow
    Reminder set: 'Call Aarya at 6 PM Tomorrow' at 12:00 AM on Sep 23   <-- time LOST
    > i am going out at 8.45am Tommorow
    [AWARENESS] situation=leaving_out departure=<now>                   <-- wrong window

So: unambiguous commands are now executed deterministically (no model at all),
the reminder time survives, and a dotted time with "tomorrow" resolves correctly.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.intelligence.orchestrator import (
    detect_read_query,
    detect_write_command,
    detect_correction,
)
from api.chat import _chat_plan_for_slow_semantics
from core.context.situational_awareness import detect_situation


# ─── Instant WRITE commands ──────────────────────────────────────────────────

def test_expense_is_recognised_instantly():
    hit = detect_write_command("i have spend 250 on groceries")
    assert hit is not None
    assert hit["module"] == "expense"
    assert hit["action"] == "create"
    assert hit["entities"]["amount"] == 250.0
    assert "groceries" in hit["entities"]["category"].lower()


@pytest.mark.parametrize(
    "message,amount",
    [
        ("spent 450 on fuel", 450.0),
        ("I paid 120 for petrol", 120.0),
        ("bought 60 snacks", 60.0),
        ("spent rs 300 on stationery", 300.0),
        ("spend 99 on a phone case", 99.0),
    ],
)
def test_expense_variants(message, amount):
    hit = detect_write_command(message)
    assert hit is not None, message
    assert hit["module"] == "expense"
    assert hit["entities"]["amount"] == amount


def test_a_bill_is_not_an_expense():
    """"paid the electricity bill" belongs to the bills module."""
    assert detect_write_command("i paid the electricity bill") is None
    assert detect_write_command("paid the mobile recharge") is None


def test_reminder_keeps_its_time():
    """The reported bug: 6pm became 00:00."""
    hit = detect_write_command("remind me to call arya at 6pm Tommorow")
    assert hit is not None
    assert hit["module"] == "reminder"
    assert hit["entities"]["time"] == "18:00"          # NOT lost
    assert hit["entities"]["date"] is not None          # tomorrow resolved
    assert "call arya" in hit["entities"]["name"].lower()


@pytest.mark.parametrize(
    "message,expected",
    [
        ("remind me to take my medicine at 9pm", "21:00"),
        ("remind me at 7am to call mom", "07:00"),
        ("remind me to water the plants at 6", "18:00"),
        ("remind me to call dad at 2:30pm", "14:30"),
    ],
)
def test_reminder_time_variants(message, expected):
    hit = detect_write_command(message)
    assert hit is not None, message
    assert hit["entities"]["time"] == expected


def test_write_commands_never_hijack_queries_or_chat():
    for message in ("what are my tasks", "my bills", "hi", "who is the cm of kerala",
                    "remind me", "", None):
        assert detect_write_command(message) is None, message


# ─── Read query must catch "i have so many tasks to do" ──────────────────────

def test_have_style_task_query_is_a_read():
    hit = detect_read_query("i have so many tasks to do")
    assert hit is not None and hit["module"] == "task"


def test_have_style_with_a_deadline_is_NOT_a_read():
    """A real task statement must reach the create path, not the list path."""
    assert detect_read_query("i have an assignment due Friday") is None
    assert detect_read_query("i have a meeting tomorrow at 3pm") is None


@pytest.mark.parametrize(
    "message",
    [
        "Set a reminder for 6 PM the previous day.",
        "Add milk, bread, and eggs to my shopping list.",
        "Add two packets of milk instead of one.",
        "Add a 100 rupee expense for food.",
        "Create a bill",
        "Add an expense",
    ],
)
def test_generic_add_create_phrases_never_become_tasks(message):
    hit = detect_write_command(message)
    if isinstance(hit, list):
        for h in hit:
            assert h.get("module") != "task"
    else:
        assert not hit or hit.get("module") != "task"


def test_task_due_tomorrow_is_created_not_marked_done():
    hit = detect_write_command("I need to finish my DBMS assignment tomorrow.")
    assert hit is not None
    assert hit["module"] == "task"
    assert hit["action"] == "create"
    assert hit["entities"]["due_date"] == "tomorrow"


def test_manglish_expense_is_recognized():
    hit = detect_write_command("Innu 150 rupa foodinu spend cheythu")
    assert hit is not None
    assert hit["module"] == "expense"
    assert hit["entities"]["amount"] == 150
    assert hit["entities"]["category"].lower() == "food"


def test_expense_delete_keeps_amount_and_category():
    hit = detect_write_command("Delete the 80 rupee vegetable expense")
    assert hit is not None
    assert hit["module"] == "expense"
    assert hit["action"] == "delete"
    assert hit["entities"]["amount"] == 80
    assert hit["entities"]["category"].lower() == "vegetable"


def test_total_grocery_spending_is_an_expense_read():
    hit = detect_read_query("What is my total grocery spending?")
    assert hit is not None
    assert hit["module"] == "expense"


def test_add_expense_phrase_keeps_amount_and_category():
    hit = detect_write_command("Add a 100 rupee expense for food.")
    assert hit is not None
    assert hit["module"] == "expense"
    assert hit["entities"]["amount"] == 100
    assert hit["entities"]["category"].lower() == "food"


def test_inventory_followups_are_not_misrouted_as_tasks():
    assert not detect_write_command("Add two packets of milk instead of one.").get("module") == "task"
    hit = detect_write_command("Remove eggs from the list.")
    assert hit is not None
    assert hit["module"] == "inventory"
    assert hit["entities"]["name"] == "Eggs"


def test_explicit_expense_category_overrides_recent_context():
    recent = [{"role": "assistant", "content": "Recorded expense of 100 for Transport"}]
    change = detect_correction("Change the food expense to 150 rupees.", recent)
    assert change is not None
    assert change["entities"]["category"] == "Food"


def test_amendment_keeps_frequency_priority_and_due_date():
    medicine_context = [{"role": "assistant", "content": 'Added medication "Vitamin D"'}]
    medication_change = detect_correction("Actually, make it every alternate day.", medicine_context)
    assert medication_change["entities"]["frequency"] == "every other day"

    task_context = [{"role": "assistant", "content": "Created task 'DBMS assignment'"}]
    task_change = detect_correction("Make it urgent.", task_context)
    assert task_change["entities"]["priority"] == "high"

    bill_context = [{"role": "assistant", "content": "Added bill 'Internet Bill'"}]
    bill_change = detect_correction("The due date is actually the 28th.", bill_context)
    assert bill_change["module"] == "bill"
    assert "due_date" in bill_change["entities"]


# ─── Awareness departure parsing ─────────────────────────────────────────────

NOW = datetime(2026, 9, 22, 16, 19, 0)   # 4:19 PM, from the real log


def test_dotted_time_with_tomorrow_resolves_to_tomorrow():
    """"i am going out at 8.45am Tommorow" must not collapse to 'now'."""
    situation = detect_situation("i am going out at 8.45am Tommorow", now=NOW)
    assert situation is not None
    assert situation.departure is not None
    assert situation.departure.hour == 8
    assert situation.departure.minute == 45
    assert situation.departure.date() == (NOW + timedelta(days=1)).date()


def test_future_time_today_is_not_shifted():
    situation = detect_situation("i am going out at 8pm", now=NOW)
    assert situation.departure.date() == NOW.date()
    assert situation.departure.hour == 20


def test_past_time_today_rolls_to_the_next_day():
    situation = detect_situation("i am going out at 9am", now=NOW)
    assert situation.departure.date() == (NOW + timedelta(days=1)).date()


def test_relative_minutes_still_work():
    situation = detect_situation("I am going out in 30 minutes", now=NOW)
    assert situation.departure == NOW + timedelta(minutes=30)


# ─── Slow-semantics fallback ─────────────────────────────────────────────────

def test_slow_semantics_fallback_is_a_plain_chat_plan():
    plan = _chat_plan_for_slow_semantics()
    assert plan[0]["rose_intent"] == "CHAT"
    assert plan[0]["module"] is None
