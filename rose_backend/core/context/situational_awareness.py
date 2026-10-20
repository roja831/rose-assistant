"""Situational awareness — ROSE knowing what is going on RIGHT NOW.

The user should never have to ask "what was I supposed to do?". When they say
"I'm going out by 5", ROSE must already know:

  * which pending tasks fall due before 5
  * which medication dose falls while they are out
  * their own stated habit ("I always forget my wallet when I go out")
  * what they meant to buy / have run out of at home

This module detects the life-situation deterministically (regex — no LLM), pulls
the relevant rows, and renders a compact prompt block. It NEVER invents
anything: every line traces back to a row the user themselves created.

It returns "" when there is genuinely nothing relevant, so ROSE stays quiet
instead of narrating the user's own life back at them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from loguru import logger

# ─── Situation detection ──────────────────────────────────────────────────────
# Ordered: the first match wins, so "going to bed" is not read as "going out".

_LEAVING = (
    r"\b(?:i(?:'m| am)?\s+)?(?:going|heading|stepping|setting)\s+(?:out|off)\b",
    r"\bi(?:'m| am)?\s+leaving\b",
    r"\b(?:i(?:'ll)?\s+)?(?:leave|leaving)\s+(?:now|in|at|by|around)\b",
    r"\bgoing\s+(?:outside|out\s+now|to\s+(?:the\s+)?(?:office|college|school|work|shop|market|gym|hospital|bank|station))\b",
    r"\b(?:i\s+)?(?:have|need)\s+to\s+go\s+out\b",
    r"\bstep(?:ping)?\s+out\b",
    r"\bheading\s+to\s+(?:the\s+)?(?:office|college|school|work|shop|market|gym)\b",
    r"\bi(?:'m| am)?\s+out\s+(?:now|in)\b",
)

_RETURNING = (
    r"\bi(?:'m| am)?\s+(?:back|home)\b",
    r"\b(?:reached|got|just\s+got|came)\s+home\b",
    r"\bi\s+(?:have\s+)?(?:returned|arrived)\b",
)

_BEDTIME = (
    r"\bgoing\s+to\s+(?:sleep|bed)\b",
    r"\bi(?:'m| am)?\s+off\s+to\s+bed\b",
    r"\bgood\s*night\b",
    r"\b(?:time\s+to|gonna)\s+sleep\b",
    r"\bgoing\s+to\s+bed\s+now\b",
)

_WAKING = (
    r"\bgood\s+morning\b",
    r"\b(?:just\s+)?woke\s+up\b",
    r"\bi(?:'m| am)?\s+awake\b",
    r"\bwaking\s+up\b",
)

_BUSY = (
    r"\bi(?:'m| am)?\s+busy\b",
    r"\bin\s+a\s+meeting\b",
    r"\bdo\s+not\s+disturb\b",
    r"\bcan(?:'t|not)\s+talk\s+(?:now|right\s+now)\b",
    r"\bin\s+class\b",
)

_SITUATION_PATTERNS: list[tuple[str, str, tuple[str, ...]]] = [
    ("bedtime", "going to bed", _BEDTIME),
    ("waking_up", "just woke up", _WAKING),
    ("returning_home", "coming home", _RETURNING),
    ("busy", "busy right now", _BUSY),
    ("leaving_out", "going out", _LEAVING),
]

# How far ahead each situation looks for relevant items.
_WINDOW_DEFAULT_HOURS = {
    "leaving_out": 4,
    "busy": 3,
    "returning_home": 2,
    "bedtime": 6,
    "waking_up": 16,
}


@dataclass
class Situation:
    kind: str
    label: str
    start: datetime                 # when the situation begins (naive UTC, DB clock)
    until: datetime                 # end of the relevant look-ahead window
    departure: datetime | None = None
    raw: str = ""


def _relative_minutes(text: str) -> int | None:
    m = re.search(r"\bin\s+(\d{1,3})\s*(?:min|mins|minutes)\b", text)
    if m:
        return int(m.group(1))
    m = re.search(r"\bin\s+(?:half\s+an?\s+hour|30\s*mins?)\b", text)
    if m:
        return 30
    m = re.search(r"\bin\s+(?:an?\s+)?hour\b", text)
    if m:
        return 60
    m = re.search(r"\bin\s+(\d{1,2})\s*(?:hours|hrs)\b", text)
    if m:
        return int(m.group(1)) * 60
    return None


def _clock_in(text: str) -> tuple[int, int] | None:
    """Extract an explicit clock time ("by 5", "at 5:30pm", "17:00", "8.45am")."""
    # "8.45am" — people often type a dot instead of a colon.
    # NOTE: no trailing \b — there is no word boundary between "45" and "am".
    text = re.sub(r"\b(\d{1,2})\.(\d{2})", r"\1:\2", text)
    m = re.search(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", text)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
        suffix = m.group(3)
    else:
        m = re.search(
            r"\b(?:by|at|around|before|until|till)\s+(\d{1,2})\s*(am|pm)?\b"
            r"|(\d{1,2})\s*(am|pm)\b",
            text,
        )
        if not m:
            return None
        if m.group(3):
            hour, minute, suffix = int(m.group(3)), 0, m.group(4)
        else:
            hour, minute, suffix = int(m.group(1)), 0, m.group(2)
    if suffix == "pm" and hour != 12:
        hour += 12
    elif suffix == "am" and hour == 12:
        hour = 0
    elif suffix is None and 1 <= hour <= 7:
        # "going out at 5" almost always means the evening.
        hour += 12
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour, minute


def detect_situation(message: str, now: datetime | None = None) -> Situation | None:
    """Classify a life-situation message. Deterministic; never raises."""
    if not message:
        return None
    text = message.lower().strip()
    if len(text) > 200:  # a long brief is not a situation statement
        return None

    now = now or datetime.utcnow()
    for kind, label, patterns in _SITUATION_PATTERNS:
        if not any(re.search(p, text) for p in patterns):
            continue

        departure = None
        if kind == "leaving_out":
            minutes = _relative_minutes(text)
            if minutes is not None:
                departure = now + timedelta(minutes=minutes)
            else:
                clock = _clock_in(text)
                if clock:
                    departure = now.replace(
                        hour=clock[0], minute=clock[1], second=0, microsecond=0
                    )
                    # "going out at 8.45am tomorrow" — a clock time already past
                    # means the NEXT day, not "now" (that made the whole
                    # awareness window wrong).
                    if departure < now:
                        departure += timedelta(days=1)
            # An explicit day word adjusts the date: "tomorrow at 8.45am".
            # Only shift when the time did not already roll forward itself.
            if departure is not None:
                if re.search(r"\bday\s+after\s+tomorrow\b", text):
                    departure += timedelta(days=2)
                elif (re.search(r"\btomorrow\b", text)
                      and departure.date() == now.date()):
                    departure += timedelta(days=1)

        start = departure or now
        until = start + timedelta(hours=_WINDOW_DEFAULT_HOURS.get(kind, 4))
        return Situation(
            kind=kind, label=label, start=start, until=until,
            departure=departure, raw=message.strip()[:200],
        )
    return None


# ─── Habit / situation keyword matching ───────────────────────────────────────
# A stored habit is relevant when it shares meaningful vocabulary with the
# situation. "habit of forgetting my wallet when going outside" matches
# leaving_out through {wallet, going, outside}.
_SITUATION_VOCAB: dict[str, set[str]] = {
    "leaving_out": {
        "out", "outside", "leaving", "leave", "going", "go", "office",
        "college", "school", "work", "shop", "market", "gym", "travel",
        "trip", "wallet", "keys", "key", "umbrella", "helmet", "bag",
        "purse", "charger", "phone", "id", "card", "ticket", "mask",
    },
    "returning_home": {"home", "back", "returned", "arrived", "shoes", "wash"},
    "bedtime": {
        "sleep", "bed", "bedtime", "night", "brushing", "brush", "teeth",
        "alarm", "charging", "charge", "phone", "lights", "door", "lock",
    },
    "waking_up": {
        "morning", "wake", "woke", "alarm", "stretch", "coffee", "tea",
        "exercise", "walk", "meditation", "prayer",
    },
    "busy": {"meeting", "class", "busy", "focus", "work", "silent"},
}

_STOPWORDS = {
    "the", "a", "an", "i", "im", "i'm", "my", "me", "of", "to", "and", "or",
    "is", "are", "was", "be", "have", "has", "had", "do", "does", "when",
    "that", "this", "it", "its", "in", "on", "at", "for", "with", "about",
    "always", "usually", "often", "sometimes", "habit", "tends", "tend",
    "forget", "forgetting", "forgets", "going", "go", "out", "outside",
}


def _tokens(text: str) -> set[str]:
    return {
        w for w in re.findall(r"[a-z0-9']+", (text or "").lower())
        if w not in _STOPWORDS and len(w) > 2
    }


def _habit_is_relevant(habit_text: str, situation: Situation) -> bool:
    """True when a stored habit/preference should surface for this situation."""
    vocab = _SITUATION_VOCAB.get(situation.kind, set())
    if not vocab:
        return False
    words = _tokens(habit_text)
    if not words:
        return False
    return bool(words & vocab)


def _fmt_clock(dt: datetime) -> str:
    hour = dt.strftime("%I").lstrip("0") or "12"
    return f"{hour}:{dt.strftime('%M %p')}"


def _today_at(clock: str, reference: datetime) -> datetime | None:
    """Turn a stored 'HH:MM' medication time into today's datetime."""
    try:
        hh, mm = (int(x) for x in str(clock).split(":")[:2])
    except (TypeError, ValueError):
        return None
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return reference.replace(hour=hh, minute=mm, second=0, microsecond=0)


def _is_junk_title(title: str) -> bool:
    """True for rows that must never be announced.

    The old extraction bug wrote tasks with an empty name, and tasks named
    after the deadline itself ("Friday"). They are unusable, so the awareness
    brief skips them instead of telling the user about a nameless task.
    """
    t = (title or "").strip()
    if not t:
        return True
    try:
        from app.intelligence.canonical import is_temporal_phrase
    except Exception:  # pragma: no cover - defensive
        return False
    try:
        return is_temporal_phrase(t)
    except Exception:  # pragma: no cover
        return False


# ─── Brief assembly ───────────────────────────────────────────────────────────

async def build_awareness_brief(user, db, situation: Situation,
                                now: datetime | None = None) -> str:
    """Gather the rows that matter for this situation and render a prompt block.

    Returns "" when nothing is relevant, so ROSE says nothing extra rather than
    narrating the user's own life back at them.
    """
    from sqlalchemy import select
    from models.database import (
        Bill, CalendarEvent, Habit, InventoryItem, Medication, Memory,
        ShoppingItem, Task,
    )

    now = now or datetime.utcnow()
    window_end = situation.until
    user_id = user.id
    findings: list[str] = []

    # ── 1. Tasks falling due inside the window (plus anything already overdue) ──
    try:
        tasks = (await db.execute(
            select(Task).where(Task.user_id == user_id, Task.status != "completed")
            .order_by(Task.deadline.asc().nulls_last())
            .limit(20)
        )).scalars().all()
        due_soon, undated = [], []
        for t in tasks:
            title = (t.title or "").strip()
            # Rows left behind by the old extraction bug (empty name, or the
            # deadline itself as the name — "Friday") are unusable: never
            # announce them, or ROSE reads out a nameless task.
            if _is_junk_title(title):
                continue
            if t.deadline:
                if t.deadline <= window_end:
                    when = "overdue" if t.deadline < now else _fmt_clock(t.deadline)
                    due_soon.append(f"{title} ({when})")
            else:
                undated.append(title)
        if due_soon:
            findings.append("Pending tasks due before they leave: " + "; ".join(due_soon[:5]))
        if undated:
            shown = ", ".join(undated[:3])
            more = f" (+{len(undated) - 3} more)" if len(undated) > 3 else ""
            findings.append(f"Open tasks with no deadline: {shown}{more}")
    except Exception as e:
        logger.debug(f"[AWARENESS] task scan failed: {e}")

    # ── 2. Medication doses that fall inside the window ──────────────────────
    try:
        meds = (await db.execute(
            select(Medication).where(Medication.user_id == user_id)
        )).scalars().all()
        doses = []
        for m in meds:
            if getattr(m, "notifications_enabled", True) is False:
                continue
            dose_at = _today_at(getattr(m, "time", ""), now)
            if dose_at and situation.start <= dose_at <= window_end:
                doses.append(f"{m.name} at {_fmt_clock(dose_at)}")
        if doses:
            findings.append("Dose(s) falling in this window: " + "; ".join(doses[:4]))
    except Exception as e:
        logger.debug(f"[AWARENESS] medication scan failed: {e}")
    # ── 3. The user's own habits / patterns that this situation triggers ─────
    try:
        habits = (await db.execute(
            select(Habit).where(Habit.user_id == user_id).limit(50)
        )).scalars().all()
        matched = []
        for h in habits:
            blob = " ".join(filter(None, [h.title, h.description, h.context]))
            if _habit_is_relevant(blob, situation):
                matched.append(h.title)
        if not matched:
            # Habits are also stored as memories of type pattern/preference.
            mems = (await db.execute(
                select(Memory).where(
                    Memory.user_id == user_id,
                    Memory.type.in_(("pattern", "habit", "preference")),
                ).limit(50)
            )).scalars().all()
            for mem in mems:
                if _habit_is_relevant(mem.content, situation):
                    matched.append(mem.content)
        if matched:
            findings.append(
                "Their own stated habit/pattern that applies now: "
                + "; ".join(dict.fromkeys(matched))[:300]
            )
    except Exception as e:
        logger.debug(f"[AWARENESS] habit scan failed: {e}")

    # ── 4. Bills due today or tomorrow ──────────────────────────────────────
    try:
        bills = (await db.execute(
            select(Bill).where(Bill.user_id == user_id, Bill.is_paid == False)  # noqa: E712
            .order_by(Bill.due_date.asc()).limit(10)
        )).scalars().all()
        soon = [
            f"{b.name} ({_fmt_clock(b.due_date) if b.due_date else 'no date'})"
            for b in bills
            if b.due_date and b.due_date <= now + timedelta(days=1)
        ]
        if soon:
            findings.append("Bill(s) due within 24h: " + "; ".join(soon[:4]))
    except Exception as e:
        logger.debug(f"[AWARENESS] bill scan failed: {e}")

    # ── 5. Events on today's calendar ───────────────────────────────────────
    try:
        events = (await db.execute(
            select(CalendarEvent).where(CalendarEvent.user_id == user_id)
            .order_by(CalendarEvent.date.asc()).limit(20)
        )).scalars().all()
        today_events = [
            f"{ev.title} ({_fmt_clock(ev.date)})" if getattr(ev, "date", None) else ev.title
            for ev in events
            if getattr(ev, "date", None) and ev.date.date() == now.date()
        ]
        if today_events:
            findings.append("On today's calendar: " + "; ".join(today_events[:4]))
    except Exception as e:
        logger.debug(f"[AWARENESS] calendar scan failed: {e}")

    # ── 6. Going out is the natural moment to pick things up ────────────────
    if situation.kind == "leaving_out":
        try:
            items = (await db.execute(
                select(ShoppingItem).where(
                    ShoppingItem.user_id == user_id,
                    ShoppingItem.status == "pending",
                ).limit(20)
            )).scalars().all()
            if items:
                findings.append(
                    "On their shopping list (they are going out now): "
                    + ", ".join(i.title for i in items[:6])
                )
        except Exception as e:
            logger.debug(f"[AWARENESS] shopping scan failed: {e}")
        try:
            low = (await db.execute(
                select(InventoryItem).where(InventoryItem.user_id == user_id).limit(30)
            )).scalars().all()
            out = [
                i.name for i in low
                if str(getattr(i, "status", "")).lower() in ("out_of_stock", "low", "finished")
            ]
            if out:
                findings.append("Out of stock at home: " + ", ".join(out[:6]))
        except Exception as e:
            logger.debug(f"[AWARENESS] inventory scan failed: {e}")

    if not findings:
        return ""
    return render_awareness_block(situation, findings)


def render_awareness_block(situation: Situation, findings: list[str]) -> str:
    """Render the prompt block. Kept separate so it can be tested directly."""
    if not findings:
        return ""
    if situation.departure:
        opening = (
            f"\"{situation.raw}\" — they are {situation.label} at "
            f"{_fmt_clock(situation.departure)}. Facts that apply right now:"
        )
    else:
        opening = (
            f"\"{situation.raw}\" — they are {situation.label}. "
            "Facts that apply right now:"
        )
    lines = [
        "━━━ SITUATION AWARENESS (a real life moment, not a question) ━━━",
        opening,
    ]
    lines += [f"  - {f}" for f in findings]
    lines.append(
        "HOW TO USE THIS (never read this block out):\n"
        "  - Lead with the MOST time-critical item in ONE short sentence.\n"
        "  - Tasks due before they leave: name them and offer to postpone\n"
        "    (\"want me to move the report to tomorrow?\"). If they say yes, the\n"
        "    normal task-update path reschedules it — never create a new task.\n"
        "  - A dose falling while they are out: remind them to carry it.\n"
        "  - A habit listed above is THEIR OWN words — mention it briefly\n"
        "    (\"you usually forget your wallet — take it\"). Never invent one.\n"
        "  - Mention the shopping/inventory line only if picking things up now\n"
        "    makes sense; it is a suggestion, not a demand.\n"
        "  - Never state or hint at their city, weather or profile unless relevant.\n"
        "  - If nothing here actually matters to them, ignore this block entirely."
    )
    return "\n".join(lines) + "\n"


def awareness_rules() -> str:
    """Always-on directive: be aware, volunteer only what matters, never nag."""
    return (
        "━━━ SITUATIONAL AWARENESS (always on) ━━━\n"
        "- Notice life-situation statements (\"I'm going out\", \"going to bed\",\n"
        "  \"just woke up\", \"I'm busy\") and line them up with the sections above.\n"
        "- Volunteering is limited to ONE genuinely time-critical thing. If several\n"
        "  things matter, lead with the nearest deadline and keep it to two lines.\n"
        "- HABITS: when a situation matches a habit or pattern the user themselves\n"
        "  stated, remind them of it in their own words. Never invent a habit.\n"
        "- Being aware is NOT the same as announcing: never recite their city, the\n"
        "  weather, the date, or their profile back at them unprompted.\n"
        "- If the relevant section says \"(none yet)\", there is nothing to say.\n"
        "- You LEARN continuously: when the user states a fact, preference or\n"
        "  pattern it is stored and reused later without them repeating it.\n"
    )


async def situation_prompt_blocks(user, db, message: str,
                                  now: datetime | None = None) -> str:
    """Convenience entry point for chat: always-on rules + any situation brief.

    Safe to call on every message — returns just the rules when the message is
    not a life-situation statement.
    """
    rules = awareness_rules()
    try:
        situation = detect_situation(message, now=now)
    except Exception as e:  # pragma: no cover - detection is defensive already
        logger.debug(f"[AWARENESS] detect failed: {e}")
        return rules
    if not situation:
        return rules
    try:
        brief = await build_awareness_brief(user, db, situation, now=now)
    except Exception as e:
        logger.warning(f"[AWARENESS] brief failed: {e}")
        return rules
    if not brief:
        return rules
    logger.info(
        f"[AWARENESS] situation={situation.kind} "
        f"departure={situation.departure} for user {getattr(user, 'id', '?')}"
    )
    return rules + "\n" + brief



