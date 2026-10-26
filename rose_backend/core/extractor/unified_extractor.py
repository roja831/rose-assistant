"""
Unified Extractor — multi-category extraction pipeline.

Runs ALL extractors in parallel on every user message (chat + voice).
This is designed to run as a background task (asyncio.create_task) so it
NEVER blocks the AI reply.

Flow:
  1. Run all category extractors concurrently
  2. Filter non-None results
  3. Save each to the appropriate module table (Task, Habit, Medication, etc.)
  4. Save an ExtractedItem audit row for each
  5. Schedule reminder calls for time-sensitive items
  6. Broadcast extraction_complete via WebSocket
"""
import asyncio
import re
import uuid
from datetime import datetime, timedelta
from typing import Any

from loguru import logger

from core.extractor.rose_extractor import (
    classify_intent,
    extract_task,
    extract_expense,
    extract_medication,
    extract_calendar_event,
    extract_timeline_event,
    extract_inventory,
    extract_bill,
    extract_shopping,
    extract_call_schedule,
    extract_memory_items,
)


# ─── Habit Extraction ─────────────────────────────────────────────────────────

async def extract_habit(text: str) -> dict | None:
    """Extract recurring habits/behaviors from text."""
    from core.llm.provider_router import HybridLLMClient
    from core.utils.json_parser import parse_json_response
    _client = HybridLLMClient(default_task="extraction")

    prompt = f"""Extract a recurring habit or behavior from: "{text}"

A habit is something the user does regularly or repeatedly:
- "I go to the gym every Tuesday"
- "I always forget my wallet when leaving for college"
- "I meditate every morning"
- "I read before bed every night"

CRITICAL: DO NOT extract taking medications, paying bills, shopping items, or calendar appointments as habits. Return null for those.

Return ONLY valid JSON or null if no habit mentioned:
{{
  "title": "<concise habit description>",
  "description": "<details>",
  "frequency": "<daily|weekly|custom>",
  "context": "<when/where this happens, or null>"
}}"""

    try:
        response = await _client.generate(prompt)
        import json
        result = parse_json_response(response)
        if result and isinstance(result, dict) and result.get("title"):
            return result
    except Exception:
        pass
    return None


# ─── Reminder Extraction ──────────────────────────────────────────────────────

async def extract_reminder(text: str) -> dict | None:
    """Extract explicit reminder requests with times."""
    from core.llm.provider_router import HybridLLMClient
    from core.utils.json_parser import parse_json_response
    _client = HybridLLMClient(default_task="extraction")

    now_str = datetime.utcnow().isoformat()
    prompt = f"""Extract a reminder request from: "{text}"

Current UTC time: {now_str}

A reminder is when the user explicitly asks to be reminded:
- "remind me at 5pm to call mom"
- "set a reminder for tomorrow morning"
- "call me in 30 minutes about the meeting"
- "wake me up at 7am"

Resolve relative times to ISO datetimes.
CRITICAL: DO NOT extract reminders for taking medication, paying bills, shopping items, or calendar appointments. Return null for those.

Return ONLY valid JSON or null if no reminder:
{{
  "title": "<what to remind about>",
  "scheduled_time": "<ISO datetime>",
  "reason": "<why, or null>",
  "category": "<task|medication|bill|personal|reminder>"
}}"""

    try:
        response = await _client.generate(prompt)
        import json
        result = parse_json_response(response)
        if result and isinstance(result, dict) and result.get("title"):
            return result
    except Exception:
        pass
    return None


def _is_category_candidate(category: str, t_low: str) -> bool:
    """Pre-filter categories based on high-precision keyword patterns.
    Avoids firing 11 LLM calls when a message only mentions medication or a bill.
    """
    if category == "medication":
        return any(k in t_low for k in (
            "med", "pill", "tablet", "capsule", "syrup", "drops", "dose", "dosage",
            "mg", "ml", "take ", "taking", "prescription", "doctor", "ointment",
            "insulin", "vitamin", "paracetamol", "aspirin", "antibiotic", "medicine",
            "citrus", "tablets", "pharma", "painkiller",
        ))
    if category == "expense":
        return any(k in t_low for k in (
            "rs", "rupee", "rupees", "₹", "$", "dollar", "euro", "spent", "cost",
            "paid", "bought for", "expense", "price", "bill of", "paid for",
        ))
    if category == "bill":
        return any(k in t_low for k in (
            "bill", "rent", "electricity", "current bill", "water bill", "wifi",
            "broadband", "recharge", "due", "pay bill", "postpaid", "prepaid",
            "subscription", "emi", "premium", "fees", "fee",
        ))
    if category in ("inventory", "shopping"):
        return any(k in t_low for k in (
            "buy", "shopping", "groceries", "grocery", "out of", "running low",
            "stock", "supermarket", "store", "market", "kg", "packet", "litre",
            "liter", "bottle", "milk", "rice", "sugar", "oil", "bread", "eggs",
            "vegetables", "fruits", "need to buy", "add to list", "shopping list",
        ))
    if category == "calendar":
        return any(k in t_low for k in (
            "meeting", "appointment", "interview", "flight", "train", "conference",
            "event", "calendar", "party", "dinner", "lunch", "wedding",
            "anniversary", "exam", "class", "lecture", "seminar", "webinar",
        ))
    if category == "timeline":
        return any(k in t_low for k in (
            "happened", "went to", "visited", "met with", "attended", "today i ",
            "yesterday i ", "finished ", "completed ", "did today",
        ))
    if category == "habit":
        return any(k in t_low for k in (
            "every", "daily", "always", "habit", "routine", "regularly",
            "each day", "each week", "mondays", "tuesdays", "wednesdays",
            "thursdays", "fridays", "saturdays", "sundays",
        ))
    if category == "reminder":
        return any(k in t_low for k in (
            "remind", "reminder", "wake me", "alarm", "at 10", "at 5", "at 6",
            "at 7", "at 8", "at 9", "at 11", "at 12", "at 1", "at 2", "at 3", "at 4",
            " am", " pm", "morning", "evening", "tonight", "tomorrow",
        ))
    if category == "schedule_call":
        return any(k in t_low for k in (
            "call me", "schedule a call", "give me a call", "voice call me",
        ))
    if category == "task":
        return any(k in t_low for k in (
            "task", "todo", "need to", "have to", "must", "submit", "finish",
            "prepare", "send", "write", "do the", "complete", "work on",
        ))
    return True


# ─── Multi-Category Pipeline ─────────────────────────────────────────────────

async def extract_and_classify_all(
    text: str,
    user_id: str,
    source: str = "chat",
    message_id: str | None = None,
) -> list[dict]:
    """Run ALL extractors in parallel. Never blocks the caller.

    Returns list of {category, title, data, entity_id} dicts.
    Saves to DB and schedules reminders automatically.
    """
    if not text or len(text.strip()) < 3:
        return []

    t_low = text.lower().strip()

    # ── Guard 1: Skip structured extractors for proactive action commands ──
    # "send whatsapp to amma", "call my brother", "sms to john" — these are
    # instructions to execute, not user data to store. Running task/calendar
    # extractors on them creates noisy false-positive entries.
    _PROACTIVE_PREFIXES = re.compile(
        r"^(?:send|snd|share|whatsapp|sms|call|message|msg|text|forward|open\s+whatsapp|"
        r"dial|ring|make\s+a\s+call|make\s+call|whatsapp\s+(?:call|message|msg|video\s+call)|"
        r"video\s+call|voice\s+call|emergency|alert)\b",
        re.IGNORECASE,
    )
    _PROACTIVE_STRONG = re.compile(
        r"\b(?:send\s+(?:a\s+)?(?:message|msg|whatsapp|sms|text)\s+to\b|"
        r"call\s+(?:my\s+)?[a-z]+(?:\s+in\s+whatsapp|\s+on\s+whatsapp)?$|"
        r"whatsapp\s+(?:call|msg|message)\s+(?:to\s+)?[a-z]|"
        r"snd\s+(?:whatsapp|msg|message|sms)\s+(?:to\s+)?[a-z])",
        re.IGNORECASE,
    )
    _is_proactive_cmd = bool(_PROACTIVE_PREFIXES.match(t_low) or _PROACTIVE_STRONG.search(t_low))

    # ── Guard 2: Skip structured extractors for general knowledge questions ──
    # "who is the CM of TN", "what is data science", "explain machine learning"
    _QA_PREFIXES = re.compile(
        r"^(?:who\s+is|what\s+is|what\s+are|what\s+was|where\s+is|when\s+is|"
        r"how\s+(?:do|does|can|to|is|are)|why\s+(?:is|are|do|does)|"
        r"explain|define|tell\s+me\s+about|what\s+does|meaning\s+of|"
        r"can\s+you\s+(?:explain|tell|describe)|what\s+happened|"
        r"describe\s+(?:the|a|an))",
        re.IGNORECASE,
    )
    _is_qa = bool(_QA_PREFIXES.match(t_low))

    user_context = {"user_name": "user"}
    detections: list[dict] = []

    # Cap concurrency: 11 LLM extractors at once would pile up on local Ollama
    # and then all hit the cloud limiter simultaneously (429 cascade). 3 at a
    # time keeps the background pipeline fast without rate-limit collisions,
    # while the visible reply is already streaming.
    _extract_sem = asyncio.Semaphore(2)

    async def _capped(category, extractor, *args):
        async with _extract_sem:
            return await _safe_extract(category, extractor, *args)

    if _is_proactive_cmd or _is_qa:
        # For proactive commands and QA: ONLY extract memories. No task/calendar/etc.
        if _is_qa:
            logger.info(f"[UNIFIED_EXTRACT] Skipping structured extractors (general knowledge question)")
        else:
            logger.info(f"[UNIFIED_EXTRACT] Skipping structured extractors (proactive action command)")
        results = []
    else:
        # Filter candidate categories by keyword patterns so we don't spam 11 LLM calls at once
        candidate_coros = []
        all_extractors = [
            ("medication", extract_medication, (text,)),
            ("task", extract_task, (text, user_context)),
            ("habit", extract_habit, (text,)),
            ("reminder", extract_reminder, (text,)),
            ("bill", extract_bill, (text,)),
            ("expense", extract_expense, (text,)),
            ("calendar", extract_calendar_event, (text,)),
            ("inventory", extract_inventory, (text,)),
            ("shopping", extract_shopping, (text,)),
            ("timeline", extract_timeline_event, (text,)),
            ("schedule_call", extract_call_schedule, (text,)),
        ]
        for cat, ext_fn, args in all_extractors:
            if _is_category_candidate(cat, t_low):
                candidate_coros.append(_capped(cat, ext_fn, *args))

        if not candidate_coros:
            # Fallback if nothing specific matched: try task
            candidate_coros.append(_capped("task", extract_task, text, user_context))

        results = await asyncio.gather(*candidate_coros, return_exceptions=True)

    for result in results:
        if isinstance(result, Exception):
            logger.debug(f"[UNIFIED_EXTRACT] Extractor error (non-fatal): {result}")
            continue
        if result is not None:
            detections.append(result)


    # Extract memories (always, regardless of other categories). Prefer the
    # local LangExtract (Ollama) pipeline when the message sounds PERSONAL
    # ("I work / my family / I like / we live...") AND when it's not already
    # a structured module message (a task/bill/med phrase). For data-heavy
    # messages, skip LangExtract to avoid its ~9s token-level parse altogether
    # and go straight to the lightweight regex/LM extractor.
    try:
        from core.extractor.langextract_integration import (
            LANGEXTRACT_AVAILABLE,
            extract_memories_langextract,
        )
        t_low = (text or "").lower()
        # Never mine personal memories from an ACTION/PROACTIVE command
        # ("send my location to brother", "watch emails for X", "emergency",
        # "whatsapp/sms/call me"...). Those are instructions to execute, not
        # facts to remember — and they'd otherwise drag LangExtract through a
        # ~9s parse that fails anyway.
        _action_hint = any(
            w in t_low
            for w in (
                " send ", " share ", " watch ", " monitor ", " track ",
                " notify ", " remind me ", " call me when ", " call my ",
                " whatsapp ", " sms ", " emergency ", " alert me ",
                " tell me when ", " send my location", " send my live location",
                " please send", " forward ", " text ", " order ", " book ",
                " buy ", " set a ", " create a ", " schedule ",
            )
        )
        _personal_hint = any(
            kw in t_low
            for kw in (
                "i work", "i'm", "i am", "my", "our", "we ", "i like", "i love",
                "i prefer", "i hate", "i live", "i stay", "i'm from", "i go to",
                "i wake", "i sleep", "i have a", "i studied", "i study", "my brother",
                "my sister", "my mom", "my dad", "my friend", "i always",
            )
        )
        if LANGEXTRACT_AVAILABLE and _personal_hint and not _action_hint:
            memories = await asyncio.to_thread(extract_memories_langextract, text)
        else:
            memories = []
        if not memories:
            memories = await extract_memory_items(text)
        for mem in memories:
            if isinstance(mem, dict) and mem.get("content"):
                detections.append({
                    "category": "memory",
                    "title": mem["content"],
                    "data": mem,
                })
    except Exception as e:
        logger.debug(f"[UNIFIED_EXTRACT] Memory extraction error: {e}")

    if not detections:
        return []

    # Persist all detections
    await _persist_detections(detections, user_id, source, message_id, text)

    logger.info(
        f"[UNIFIED_EXTRACT] Extracted {len(detections)} items from "
        f"{source} message: {[d['category'] for d in detections]}"
    )
    return detections


async def _safe_extract(category: str, extractor, *args) -> dict | None:
    """Wrap an extractor call, returning None on failure."""
    try:
        result = await extractor(*args)
        if result is None:
            return None
        return {
            "category": category,
            "title": result.get("title") or result.get("name") or str(result)[:100],
            "data": result,
        }
    except Exception as e:
        logger.debug(f"[UNIFIED_EXTRACT] {category} extraction error: {e}")
        return None


async def _persist_detections(
    detections: list[dict],
    user_id: str,
    source: str,
    message_id: str | None,
    raw_text: str,
):
    """Persist extracted items to DB and schedule reminder calls."""
    from models.database import (
        AsyncSessionLocal, ExtractedItem, ReminderCall,
        Task, Habit, Medication, Expense, CalendarEvent,
        TimelineEvent, InventoryItem, Bill,
    )
    from api.chat import save_extraction_to_db, _add_user_reminder_row
    from core.scheduler.task_scheduler import scheduler
    from core.memory.memory_engine import save_memories_from_extraction
    from api.websocket import manager

    async with AsyncSessionLocal() as db:
        try:
            for det in detections:
                category = det["category"]
                data = det.get("data", {})
                title = det.get("title", "")

                # Skip memory items here — they have their own save path
                if category == "memory":
                    continue

                # Save to the appropriate module table
                entity_id = None
                if category in ("task", "expense", "medication", "calendar",
                                "timeline", "inventory", "bill", "shopping",
                                "schedule_call"):
                    try:
                        await save_extraction_to_db(user_id, category, data, db)
                    except Exception as e:
                        logger.warning(f"[UNIFIED_EXTRACT] save_extraction_to_db({category}) error: {e}")

                elif category == "habit":
                    try:
                        h_title = str(data.get("title") or title).strip().title()
                        h_freq = data.get("frequency") or "daily"
                        h_time = data.get("time") or "09:00"
                        habit = Habit(
                            id=str(uuid.uuid4()),
                            user_id=user_id,
                            title=h_title,
                            description=data.get("description"),
                            frequency=h_freq,
                            time=h_time,
                            context=data.get("context"),
                            is_active=True,
                            reminders_enabled=True,
                            call_reminders=True,
                            reminder_channel="both",
                        )
                        db.add(habit)
                        entity_id = habit.id

                        # Also add TimelineEvent routine so it appears on timeline daily
                        from zoneinfo import ZoneInfo
                        zone = ZoneInfo("Asia/Kolkata")
                        target_d = datetime.now(zone).date()
                        hr, mn = 9, 0
                        try:
                            p_time = str(h_time).split(":")
                            hr, mn = int(p_time[0]), int(p_time[1])
                        except Exception:
                            pass
                        dt_local = datetime.combine(target_d, datetime.min.time().replace(hour=hr, minute=mn), tzinfo=zone)
                        dt_utc = dt_local.astimezone(timezone.utc).replace(tzinfo=None)
                        te = TimelineEvent(
                            id=str(uuid.uuid4()),
                            user_id=user_id,
                            title=habit.title,
                            type="routine",
                            recurrence=h_freq,
                            start_time=dt_utc,
                            reminders_enabled=True,
                            call_reminders=True,
                            reminder_channel="both",
                        )
                        db.add(te)

                        # Surface habit reminder
                        try:
                            from datetime import timedelta as _td
                            _hh9 = datetime.utcnow().replace(hour=9, minute=0, second=0, microsecond=0)
                            if _hh9 <= datetime.utcnow():
                                _hh9 += _td(days=1)
                            await _add_user_reminder_row(
                                db, user_id, f"Habit: {habit.title}", "daily_checkins", _hh9
                            )
                        except Exception:
                            pass
                    except Exception as e:
                        logger.warning(f"[UNIFIED_EXTRACT] Habit save error: {e}")

                elif category == "reminder":
                    try:
                        scheduled_time = None
                        scheduled_time_str = data.get("scheduled_time")
                        from api.chat import _safe_parse_dt
                        if scheduled_time_str:
                            scheduled_time = _safe_parse_dt(scheduled_time_str)
                            if scheduled_time and scheduled_time > datetime.utcnow():
                                rc = ReminderCall(
                                    id=str(uuid.uuid4()),
                                    user_id=user_id,
                                    title=data.get("title", title),
                                    reason=data.get("reason"),
                                    category=data.get("category", "reminder"),
                                    scheduled_time=scheduled_time,
                                )
                                db.add(rc)
                                entity_id = rc.id

                                # Schedule APScheduler job
                                scheduler.schedule_call(
                                    job_id=f"reminder_call_{rc.id}",
                                    trigger_time=scheduled_time,
                                    payload={
                                        "type": "reminder_call",
                                        "reminder_call_id": rc.id,
                                        "title": rc.title,
                                        "reason": rc.reason,
                                        "category": rc.category,
                                        "user_id": user_id,
                                    },
                                )
                    except Exception as e:
                        logger.warning(f"[UNIFIED_EXTRACT] Reminder save error: {e}")

                # Create ExtractedItem audit record
                try:
                    ei = ExtractedItem(
                        id=str(uuid.uuid4()),
                        user_id=user_id,
                        message_id=message_id,
                        source=source,
                        category=category,
                        title=title[:500],
                        raw_text=raw_text[:2000] if raw_text else None,
                        extracted_data=data if isinstance(data, dict) else {},
                        status="confirmed",
                        linked_entity_id=entity_id,
                    )
                    db.add(ei)
                except Exception as e:
                    logger.debug(f"[UNIFIED_EXTRACT] ExtractedItem save error: {e}")

            # Save memories through the dedicated pipeline
            memory_items = [d["data"] for d in detections if d["category"] == "memory"]
            if memory_items:
                try:
                    await save_memories_from_extraction(user_id, memory_items, db, source=source)
                except Exception as e:
                    logger.debug(f"[UNIFIED_EXTRACT] Memory save error: {e}")

            await db.commit()

            # Broadcast extraction_complete to the user's connected clients
            non_memory = [d for d in detections if d["category"] != "memory"]
            if non_memory:
                await manager.broadcast(
                    {
                        "type": "extraction_complete",
                        "items": [
                            {"category": d["category"], "title": d["title"]}
                            for d in non_memory
                        ],
                    },
                    target_user_id=user_id,
                )

        except Exception as e:
            logger.warning(f"[UNIFIED_EXTRACT] Persistence error: {e}")
            await db.rollback()
