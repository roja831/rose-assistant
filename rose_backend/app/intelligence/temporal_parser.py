"""
Deterministic date/time parser for ROSE.
The LLM identifies "September 25" — Python determines the exact date 2026-09-25.
This makes dates authoritative and immune to LLM hallucination.
"""
import re
from datetime import datetime, date, timedelta
from typing import Optional

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}

WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}


def normalize_date(date_text: str | None, date_attrs: dict | None = None, now: datetime | None = None) -> Optional[str]:
    """
    Convert a date_text (e.g. "Friday", "25th", "December 12", "tomorrow") to
    an ISO date string (YYYY-MM-DD). Returns None if unparseable.
    """
    if not date_text:
        return None

    now = now or datetime.now()
    attrs = date_attrs or {}
    text = date_text.strip().lower()

    # Explicit TODAY / TOMORROW
    if text in ("today", "today."):
        return now.date().isoformat()
    if text in ("tomorrow",):
        return (now.date() + timedelta(days=1)).isoformat()
    if text in ("yesterday",):
        return (now.date() - timedelta(days=1)).isoformat()

    # DAY_OF_MONTH: "25th", "1st", etc.
    day_only = re.match(r"^(\d{1,2})(?:st|nd|rd|th)?$", text)
    if day_only or attrs.get("value") == "DAY_OF_MONTH":
        day = int(attrs.get("day") or (day_only.group(1) if day_only else 0))
        if day:
            candidate = now.replace(day=min(day, 28))
            if candidate.date() < now.date():
                # Next month
                if now.month == 12:
                    candidate = candidate.replace(year=now.year + 1, month=1)
                else:
                    candidate = candidate.replace(month=now.month + 1)
            return candidate.date().isoformat()

    # RELATIVE_DATE weekday: "friday", "next monday"
    for wday, wnum in WEEKDAYS.items():
        if wday in text:
            diff = (wnum - now.weekday() + 7) % 7
            if diff == 0:
                diff = 7  # "friday" means next Friday if today is Friday
            if "next" in text:
                diff += 7
            return (now.date() + timedelta(days=diff)).isoformat()

    # "September 25" or "25 September"
    match = re.search(
        r"(\d{1,2})(?:st|nd|rd|th)?\s+(january|february|march|april|may|june|"
        r"july|august|september|october|november|december)",
        text, re.IGNORECASE,
    )
    if not match:
        match = re.search(
            r"(january|february|march|april|may|june|july|august|"
            r"september|october|november|december)\s+(\d{1,2})(?:st|nd|rd|th)?",
            text, re.IGNORECASE,
        )
        if match:
            month_name = match.group(1).lower()
            day = int(match.group(2))
        else:
            month_name = None
            day = None
    else:
        day = int(match.group(1))
        month_name = match.group(2).lower()

    if month_name and day:
        month = MONTHS[month_name]
        year = now.year
        try:
            d = date(year, month, day)
            if d < now.date():
                d = date(year + 1, month, day)
            return d.isoformat()
        except ValueError:
            pass

    # Attrs-based fallback
    m = attrs.get("month")
    d = attrs.get("day")
    if m and d:
        try:
            return date(now.year, int(m), int(d)).isoformat()
        except ValueError:
            pass

    return None


def normalize_time(time_text: str | None) -> Optional[str]:
    """Convert "7 PM", "19:00", "9 AM", "half past 8" -> "HH:MM". Returns None if unparseable."""
    if not time_text:
        return None

    text = time_text.strip().lower()

    # Already HH:MM
    if re.match(r"^\d{1,2}:\d{2}$", text):
        return text.zfill(5)

    # HH:MM AM/PM
    m = re.match(r"(\d{1,2}):(\d{2})\s*(am|pm)?", text)
    if m:
        h, mn = int(m.group(1)), int(m.group(2))
        if m.group(3) == "pm" and h != 12:
            h += 12
        elif m.group(3) == "am" and h == 12:
            h = 0
        return f"{h:02d}:{mn:02d}"

    # "7 PM", "9 AM", "7:00 PM"
    m = re.match(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", text)
    if m:
        h = int(m.group(1))
        mn = int(m.group(2) or 0)
        if m.group(3) == "pm" and h != 12:
            h += 12
        elif m.group(3) == "am" and h == 12:
            h = 0
        return f"{h:02d}:{mn:02d}"

    # Plain hour "at 7", "at 9"
    m = re.match(r"(?:at\s+)?(\d{1,2})$", text)
    if m:
        h = int(m.group(1))
        # Guess AM/PM: 1-6 -> PM, else AM
        if 1 <= h <= 6:
            h += 12
        return f"{h:02d}:00"

    return None


# ─── Dose schedules ───────────────────────────────────────────────────────────
# "twice a day" used to be thrown away, so a twice-daily medicine got ONE row
# at the 08:00 default and the second dose was never reminded (and the timeline
# only ever showed one entry). These helpers derive the real dose times.

# Conventional slots for N doses per day.
_DOSE_LADDER = {
    1: ["08:00"],
    2: ["08:00", "20:00"],
    3: ["08:00", "14:00", "20:00"],
    4: ["08:00", "12:00", "16:00", "20:00"],
}

_WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "once": 1, "twice": 2, "thrice": 3,
}

_TIME_OF_DAY = {
    "before bed": "21:00", "bedtime": "21:00", "night": "21:00",
    "evening": "18:00", "afternoon": "14:00", "morning": "08:00",
}


def parse_dose_times(text: str) -> list[str]:
    """Derive daily dose times from a free-text medication phrase.

    "twice a day"           -> ["08:00", "20:00"]
    "3 times a day"         -> ["08:00", "14:00", "20:00"]
    "twice daily"           -> ["08:00", "20:00"]
    "every 6 hours"         -> four evenly spaced slots
    "at 9am"                -> ["09:00"]
    "at night"              -> ["21:00"]

    Returns [] when nothing is recognised, so the caller keeps its own default.
    """
    if not text:
        return []
    t = f" {str(text).lower()} "

    # 1. "every 6 hours"
    m = re.search(r"every\s+(\d{1,2})\s*(?:hours?|hrs?|h)\b", t)
    if m:
        step = max(1, min(24, int(m.group(1))))
        slots, hour = [], 8
        for _ in range(max(1, 24 // step)):
            slots.append(f"{hour:02d}:00")
            hour = (hour + step) % 24
        return sorted(set(slots))

    # 2. An explicit clock time
    explicit = None
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", t)
    if m:
        explicit = normalize_time(f"{m.group(1)}:{m.group(2) or '00'}{m.group(3)}")
    if explicit is None:
        m = re.search(r"\b(\d{1,2}):(\d{2})\b", t)
        if m:
            explicit = normalize_time(m.group(0))

    # 3. How many doses per day?
    per_day = None
    m = re.search(r"(\d+)\s*(?:x|times?)\s*(?:a|per|each)\s*day", t)
    if m:
        per_day = int(m.group(1))
    if per_day is None:
        m = re.search(
            r"\b(once|twice|thrice|one|two|three|four|five|six)\s*(?:times?)?"
            r"\s*(?:a|per|each)\s*day\b",
            t,
        )
        if m:
            per_day = _WORD_NUMBERS.get(m.group(1))
    if per_day is None:
        m = re.search(r"\b(once|twice|thrice|one|two|three|four)\s+daily\b", t)
        if m:
            per_day = _WORD_NUMBERS.get(m.group(1))
    if per_day is None:
        for abbr, n in ((" qid", 4), (" tds", 3), (" tid", 3), (" bd", 2),
                        (" bid", 2), (" od", 1)):
            if abbr in t:
                per_day = n
                break
    if per_day is None and re.search(r"\b(?:daily|every\s+day)\b", t):
        per_day = 1

    # 4. Time-of-day wording ("at night", "in the morning")
    if explicit is None:
        for word, slot in _TIME_OF_DAY.items():
            if word in t:
                explicit = slot
                break

    if per_day and per_day >= 1:
        if explicit and per_day == 1:
            return [explicit]
        if explicit and per_day == 2:
            return sorted({explicit, _DOSE_LADDER[2][1]})
        return list(_DOSE_LADDER.get(min(per_day, 4), _DOSE_LADDER[1]))

    if explicit:
        return [explicit]
    return []
