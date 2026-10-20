"""Live context for the assistant: the real clock, the user's location and the
current weather.

Everything here is derived from real clocks and real network calls — nothing is
hardcoded — and every helper degrades to "" instead of raising, so a missing
network never breaks a reply.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import urllib.parse
from datetime import datetime

from loguru import logger

# Weather is cached briefly: one chat turn should never wait twice for the same
# fetch, while the value stays current.
_WEATHER_TTL_SECONDS = 600
_weather_cache: dict[str, tuple[float, str]] = {}

# Short, direct questions about the clock — answered from the injected time.
_DATETIME_PATTERNS = (
    r"\bwhat(?:'s| is)?\s+the\s+(?:date|day|time)\b",
    r"\bwhat\s+(?:date|day|time)\s+is\s+it\b",
    r"\bwhat\s+time\s+is\s+it\b",
    r"\b(?:today'?s|current|now)\s+(?:date|day|time)\b",
    r"\bdate\s+today\b",
    r"\btime\s+now\b",
    r"\bwhat\s+year\s+is\s+it\b",
    r"\bwhich\s+(?:day|date)\s+is\s+it\b",
    r"\btell\s+me\s+the\s+(?:date|day|time)\b",
)

# Weather/temperature wording.
_WEATHER_PATTERNS = (
    r"\bweather\b", r"\btemperature\b", r"\bforecast\b", r"\bhumidity\b",
    r"\bhow\s+hot\b", r"\bhow\s+cold\b", r"\bis\s+it\s+raining\b",
    r"\bwill\s+it\s+rain\b", r"\brain(?:ing|y)?\s+(?:today|now|outside)\b",
    r"\bdegrees\b",
)

# A message that asks the assistant to DO something is an action request, not a
# question about the clock or the weather.
_ACTION_WORDS = (
    "remind me", "set a reminder", "add a task", "create a task", "schedule",
    "call me", "call ", "send ", "message ", "add to", "log ", "delete",
    "turn on", "turn off", "enable", "disable",
)


def now_local() -> datetime:
    """The server's real local time (timezone-aware)."""
    return datetime.now().astimezone()


def utc_offset_label(dt: datetime | None = None) -> str:
    """'UTC+05:30' for the machine's timezone — computed, never hardcoded."""
    dt = dt or now_local()
    offset = dt.utcoffset()
    if offset is None:
        return "UTC"
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"UTC{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


def clock_str(dt: datetime) -> str:
    """'1:05 PM' — no zero padding, matching how people speak."""
    hour = dt.strftime("%I").lstrip("0") or "12"
    return f"{hour}:{dt.strftime('%M %p')}"


def format_now_line(dt: datetime | None = None) -> str:
    """Full local timestamp: 'Sunday, 20 September 2026, 1:05 PM (UTC+05:30)'."""
    dt = dt or now_local()
    return f"{dt.strftime('%A, %d %B %Y')}, {clock_str(dt)} ({utc_offset_label(dt)})"


def format_now_reply(dt: datetime | None = None) -> str:
    """A ready-to-send answer to 'what's the date/time?'."""
    dt = dt or now_local()
    return f"It's {dt.strftime('%A, %d %B %Y')}, {clock_str(dt)} ({utc_offset_label(dt)})."


# ─── Instant greetings ───────────────────────────────────────────────────────
# A pure greeting needs no model: on a local 3B model the prompt prefill alone
# costs several seconds, and "hi" should never wait for that. Anything that is
# not a pure greeting (a question, a command, extra words) returns None and goes
# through the normal pipeline.

_GREET_WORDS = re.compile(
    r"^(?:hi+|hey+|hello+|yo+|hola|namaste)[\s!.,?]*$", re.IGNORECASE
)
_MORNING = re.compile(r"^\s*good\s+morning\b[\s!.,?]*$", re.IGNORECASE)
_AFTERNOON = re.compile(r"^\s*good\s+afternoon\b[\s!.,?]*$", re.IGNORECASE)
_EVENING = re.compile(r"^\s*good\s+evening\b[\s!.,?]*$", re.IGNORECASE)
_NIGHT = re.compile(r"^\s*(?:good\s+night|gn)\b[\s!.,?]*$", re.IGNORECASE)
_THANKS = re.compile(
    r"^\s*(?:thanks|thank\s+you|thank\s+u|thx|ty|tysm)[\s!.,?]*$", re.IGNORECASE
)
_ACK = re.compile(r"^\s*(?:ok(?:ay)?|k|cool|great|nice|alright|got\s+it)[\s!.,?]*$",
                  re.IGNORECASE)
_BYE = re.compile(r"^\s*(?:bye+|goodbye|see\s+you|cya|ttyl)[\s!.,?]*$", re.IGNORECASE)
_HOW_ARE_YOU = re.compile(
    r"^\s*(?:how\s+are\s+you|how\s+r\s+u|how'?s\s+it\s+going|what'?s\s+up|wassup)"
    r"[\s!.,?]*$",
    re.IGNORECASE,
)


def greeting_reply(message: str, name: str = "there",
                   dt: datetime | None = None) -> str | None:
    """Instant warm reply for a PURE greeting, else None."""
    text = (message or "").strip()
    if not text or len(text) > 40:
        return None
    who = (name or "there").strip() or "there"
    dt = dt or now_local()
    hour = dt.hour

    if _MORNING.match(text):
        return f"Good morning, {who}! What would you like to get done today?"
    if _AFTERNOON.match(text):
        return f"Good afternoon, {who}! How can I help?"
    if _EVENING.match(text):
        return f"Good evening, {who}! What's on your mind?"
    if _NIGHT.match(text):
        return (f"Good night, {who}! Shall I set anything for tomorrow "
                f"before you sleep?")
    if _THANKS.match(text):
        return f"You're welcome, {who}! Anything else?"
    if _ACK.match(text):
        return f"Got it, {who}."
    if _BYE.match(text):
        return f"Bye, {who}! I'm here whenever you need me."
    if _HOW_ARE_YOU.match(text):
        return f"I'm doing well, thank you for asking, {who}! How are you?"
    if _GREET_WORDS.match(text):
        if hour < 12:
            return f"Good morning, {who}! How can I help?"
        if hour < 17:
            return f"Hi {who}! What can I do for you?"
        if hour < 21:
            return f"Good evening, {who}! How can I help?"
        return f"Hi {who}! What do you need tonight?"
    return None


def _is_question_about(text: str, patterns: tuple[str, ...]) -> bool:
    lowered = (text or "").lower().strip()
    if not lowered or len(lowered.split()) > 14:
        return False
    if any(w in lowered for w in _ACTION_WORDS):
        return False
    return any(re.search(p, lowered) for p in patterns)


def is_datetime_question(text: str) -> bool:
    """True for 'what's the date today', 'what time is it', 'which day is it'."""
    return _is_question_about(text, _DATETIME_PATTERNS)


def is_weather_question(text: str) -> bool:
    """True for 'what's the weather/temperature/humidity' style questions."""
    return _is_question_about(text, _WEATHER_PATTERNS)


def format_weather(payload: dict, location: str | None = None) -> str:
    """Turn a wttr.in `format=j1` payload into one compact line.

    Returns "" when the payload carries no usable current conditions.
    """
    try:
        current = (payload.get("current_condition") or [{}])[0]
        area = (payload.get("nearest_area") or [{}])[0]

        def _first(seq) -> str:
            try:
                return str(seq[0].get("value", "")).strip()
            except Exception:
                return ""

        raw_parts = (
            location or _first(area.get("areaName")),
            _first(area.get("region")),
            _first(area.get("country")),
        )
        seen_places: list[str] = []
        for part in raw_parts:
            part = (part or "").strip()
            if not part:
                continue
            # "Pala, Kerala" + region "Kerala" must not repeat the region.
            if any(part.lower() in s.lower() or s.lower() in part.lower() for s in seen_places):
                continue
            seen_places.append(part)
        place = ", ".join(seen_places)
        temp = current.get("temp_C")
        if temp in (None, ""):
            return ""
        feels = current.get("FeelsLikeC")
        desc = _first(current.get("weatherDesc"))
        humidity = current.get("humidity")
        wind = current.get("windspeedKmph")
        observed = current.get("observation_time") or current.get("localObsDateTime")

        parts = [f"{place}: {temp}°C" if place else f"{temp}°C"]
        if feels not in (None, ""):
            parts[-1] += f" (feels like {feels}°C)"
        if desc:
            parts.append(str(desc))
        if humidity not in (None, ""):
            parts.append(f"humidity {humidity}%")
        if wind not in (None, ""):
            parts.append(f"wind {wind} km/h")

        days = payload.get("weather") or []
        if days:
            hi, lo = days[0].get("maxtempC"), days[0].get("mintempC")
            if hi not in (None, "") and lo not in (None, ""):
                parts.append(f"today {lo}–{hi}°C")

        line = ", ".join(parts)
        if observed:
            line += f" (observed {observed})"
        return line
    except Exception as e:
        logger.debug(f"[LIVE] weather parse failed: {e}")
        return ""


async def get_live_weather(location: str | None) -> str:
    """Current weather for `location` (falls back to the caller's IP location)."""
    key = (location or "auto").strip().lower()
    cached = _weather_cache.get(key)
    if cached and (time.time() - cached[0]) < _WEATHER_TTL_SECONDS:
        return cached[1]

    try:
        from core.llm.web_search import _fetch_url  # reuse the browser-UA fetcher

        place = urllib.parse.quote((location or "").strip())
        url = f"https://wttr.in/{place}?format=j1" if place else "https://wttr.in/?format=j1"
        raw = await asyncio.to_thread(_fetch_url, url, None, 8)
        line = format_weather(json.loads(raw), location)
        if line:
            _weather_cache[key] = (time.time(), line)
        return line
    except Exception as e:
        logger.debug(f"[LIVE] weather fetch failed: {e}")
        return ""


def live_context_block(weather: str = "") -> str:
    """Prompt block carrying the live values fetched for this message."""
    if not weather:
        return ""
    return (
        "━━━ LIVE WEATHER (fetched for this message — use THIS, not memory) ━━━\n"
        f"{weather}\n"
        "This is the current weather/temperature for the user's location. Answer any "
        "weather or temperature question ONLY from this line. If they ask about a "
        "different city, tell them to name the city and you will check it.\n"
    )
