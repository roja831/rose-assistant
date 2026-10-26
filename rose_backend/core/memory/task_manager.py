"""Task manager — CREATE / UPDATE / ASK using the EXISTING task system.

There is deliberately NO new task table here. This module only *decides* what the
user meant and then delegates the actual write to the existing
`core.services.domain_services._process_task`, so every existing behaviour
(reminders, the Tasks page, the timeline, duplicate checks) keeps working.

The bug this fixes:

    > I have an assignment due Friday.
    [task created: "assignment" due Friday]
    > It is not Friday, it is next Monday.
    [OLD] second task created -> "assignment Monday"   (duplicate!)
    [NEW] the existing task is UPDATED to Monday

Matching is NOT `LIKE '%title%'` alone: titles are normalized and scored by token
overlap, and the model is given the existing task list so it can pick the right
one. Only when nothing matches is a new task created.
"""
from __future__ import annotations

import os
import re
from datetime import date as _date

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.database import Task

MEMORY_MODEL = os.environ.get("ROSE_MEMORY_MODEL", "phi3:mini")

_TASK_PROMPT = """You are ROSE Task Manager.

Today's date:
"{today}"

User said:
"{message}"

Existing tasks:
{existing}

Determine whether the user is:

CREATE
UPDATE
ASK

Rules:

CREATE:
The user is creating a new task.

UPDATE:
The user is changing an existing task.

ASK:
The user is asking about existing tasks.

Important:

If the user says something like:

"It is not Friday, it is Monday."

Find the relevant existing task and update it.

Do not create a duplicate task.

Convert relative dates such as:
today
tomorrow
Friday
next Monday
this weekend

into YYYY-MM-DD using today's date.

Return JSON ONLY:

{{"intent": "CREATE", "task_title": "assignment submission", "old_date": null, "new_date": "2026-09-25", "confidence": 0.95}}"""

# ─── Deterministic pre-filter ────────────────────────────────────────────────
# A correction/update is usually phrased as a change, not as a new request.
_UPDATE_CUES = re.compile(
    r"\b(actually|instead|rather\s+than|"
    r"change|reschedule|postpone|prepone|move\s+(?:it|that|the)|"
    r"update|correct|sorry|i\s+meant|make\s+it|shift\s+it|"
    r"is\s+actually|due\s+instead)\b"
    # "It is not Friday, it is next Monday." / "no, it's Tuesday"
    r"|\bnot\s+\w+\b[^.!?]*\b(it'?s|it\s+is|its|actually|next)\b"
    r"|\bit'?s\s+next\b"
    r"|\b(?:no|nope),?\s+it'?s\b",
    re.IGNORECASE,
)

# A brand-new one-time task.
_CREATE_CUES = re.compile(
    r"\b(i\s+have|i\s+need|i\s+must|i\s+should|add\s+(?:a\s+)?task|"
    r"new\s+task|remind\s+me|remember\s+to|don'?t\s+forget|"
    r"submit|submission|assignment|homework|deadline|due)\b",
    re.IGNORECASE,
)

# Grocery / inventory buy patterns that must NOT be treated as tasks.
_GROCERY_BUY_CUES = re.compile(
    r"\b(?:i\s+)?(?:need\s+(?:you\s+)?(?:to\s+)?buy|need\s+to\s+buy|want\s+to\s+buy|buy)\b"
    r".{1,60}\b(?:packet|packets|kg|kilogram|litre|liter|litre|bottle|bottles|can|cans|box|boxes|bag|bags|piece|pieces|dozen|unit|units)\b",
    re.IGNORECASE,
)

# Medication messages that must NOT be treated as tasks.
_MEDICATION_CUES = re.compile(
    r"\b(medicine|tablet|capsule|pill|syrup|aspirin|paracetamol|ibuprofen|metformin|"
    r"antibiotic|medication|mg|dose|dosage)\b"
    r"|\b(take|taking)\s+\w+(\s+\w+)?\s+(medicine|tablet|capsule|pill|daily|everyday|morning|night|pm|am)\b",
    re.IGNORECASE,
)

# Bill payment messages that must NOT be treated as tasks.
# e.g. "I have paid the electricity bill", "paid my electricity bill"
_BILL_PAYMENT_CUES = re.compile(
    r"\b(paid|pay|paid\s+(?:the|my|our)|have\s+paid|just\s+paid|already\s+paid)\b"
    r".{0,60}"
    r"\b(bill|bills|electricity|water|rent|emi|insurance|internet|wifi|broadband|recharge|subscription)\b",
    re.IGNORECASE,
)

_ASK_CUES = re.compile(
    r"\b(what|which|show|list|any|my|upcoming|pending)\b.{0,30}"
    r"\b(tasks?|todos?|assignments?|deadline)\b",
    re.IGNORECASE,
)


def looks_like_task_message(message: str) -> bool:
    """Cheap gate: is this message plausibly about tasks at all?"""
    text = (message or "").strip()
    if not text or len(text) > 300:
        return False
    # Grocery/inventory buy requests must never become tasks
    if _GROCERY_BUY_CUES.search(text):
        return False
    # Medication-taking messages must never become tasks
    if _MEDICATION_CUES.search(text):
        return False
    # Bill payment messages must never become tasks
    if _BILL_PAYMENT_CUES.search(text):
        return False
    return bool(
        _UPDATE_CUES.search(text)
        or _CREATE_CUES.search(text)
        or _ASK_CUES.search(text)
    )


def _parse_json(raw: str) -> dict | None:
    from core.memory.fact_extractor import _parse_json as _pj
    return _pj(raw)


def normalize_title(title: str) -> str:
    """Lowercase, strip punctuation/filler — for stable comparison."""
    t = re.sub(r"[^a-z0-9\s]", " ", (title or "").lower())
    t = re.sub(r"\b(the|a|an|my|to|for|of|on|by|is|it|that|this)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def title_similarity(a: str, b: str) -> float:
    """Token-overlap ratio between two titles (0..1)."""
    ta, tb = set(normalize_title(a).split()), set(normalize_title(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


# ─── Existing-task matching (semantic-ish, not plain LIKE) ───────────────────

async def active_tasks(db: AsyncSession, user_id: str, limit: int = 25) -> list[Task]:
    try:
        return list(
            (await db.execute(
                select(Task)
                .where(Task.user_id == user_id, Task.status != "completed")
                .order_by(Task.deadline.asc().nulls_last())
                .limit(limit)
            )).scalars().all()
        )
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[TASKS] active_tasks failed: {e}")
        return []


def best_matching_task(tasks: list[Task], wanted: str,
                       threshold: float = 0.34) -> Task | None:
    """Pick the existing task the user most likely means.

    Scores by normalized title overlap AND by containment of significant words,
    so "the DBMS assignment" still finds "Submit Advanced DBMS assignment".
    Returns None unless the best score clears `threshold`, so an unclear
    reference asks rather than silently editing the wrong task.
    """
    if not tasks or not (wanted or "").strip():
        return None
    wanted_tokens = set(normalize_title(wanted).split())

    best, best_score = None, 0.0
    for t in tasks:
        title = t.title or ""
        score = title_similarity(title, wanted)
        title_tokens = set(normalize_title(title).split())
        if wanted_tokens and title_tokens:
            contained = len(wanted_tokens & title_tokens) / len(wanted_tokens)
            score = max(score, contained)
        if score > best_score:
            best, best_score = t, score

    if best is not None and best_score >= threshold:
        return best
    if best is not None:
        logger.debug(
            f"[TASKS] best match {best.title!r} scored {best_score:.2f} "
            f"(< {threshold}) — not confident enough to edit"
        )
    return None


# ─── Decision (LLM, tiny budget) ─────────────────────────────────────────────

async def decide(message: str, existing: list[Task],
                 today: str | None = None,
                 model: str | None = None) -> dict | None:
    """CREATE / UPDATE / ASK decision. Returns None when uncertain."""
    if not looks_like_task_message(message):
        return None
    if today is None:
        today = _date.today().isoformat()

    if existing:
        listing = "\n".join(
            f"- {t.title}"
            + (f" (due {t.deadline.date().isoformat()})" if t.deadline else "")
            for t in existing
        )
    else:
        listing = "(none)"

    prompt = _TASK_PROMPT.format(
        today=today, message=message.strip()[:400], existing=listing[:800]
    )

    try:
        from core.llm.provider_router import HybridLLMClient
        client = HybridLLMClient(default_task="extraction")
        raw = await client.generate(
            prompt, max_tokens=100, model=model or MEMORY_MODEL
        )
    except Exception as e:
        logger.warning(f"[TASKS] decision call failed (non-fatal): {e}")
        return None

    data = _parse_json(raw)
    if not data:
        return None
    intent = str(data.get("intent") or "").strip().upper()
    if intent not in ("CREATE", "UPDATE", "ASK"):
        return None
    try:
        confidence = float(data.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    if confidence < 0.5:
        return None

    return {
        "intent": intent,
        "task_title": (str(data.get("task_title") or "").strip() or None),
        "old_date": data.get("old_date") or None,
        "new_date": data.get("new_date") or None,
        "confidence": min(confidence, 1.0),
    }


# ─── Apply: CREATE / UPDATE / ASK via the EXISTING task service ──────────────

def resolve_date_from_text(message: str, today: str | None = None) -> str | None:
    """Deterministically resolve a relative date mentioned in the message.

    The spec requires dates to be computed from the runtime's current date, not
    trusted blindly from the model. Used to validate/override the model's answer.
    """
    text = (message or "").lower()
    # People misspell day words constantly ("Tommorow", "tomorow", "tommorrow").
    text = re.sub(r"\btom+o+r+ow\b", "tomorrow", text)
    text = re.sub(r"\bto+day\b", "today", text)
    text = re.sub(r"\bton+ight\b", "tonight", text)
    try:
        from app.intelligence.temporal_parser import normalize_date
    except Exception:  # pragma: no cover
        return None

    # A correction negates the FIRST date and states the real one:
    #   "It is not Friday, it is next Monday."  -> Monday, not Friday
    # So: prefer an explicit "next/coming <weekday>", otherwise the first
    # weekday that is NOT immediately preceded by a negation.
    weekday = (r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)")
    prefixed = re.search(r"\b(next|coming)\s+" + weekday + r"\b", text)
    if prefixed:
        got = normalize_date(prefixed.group(0).strip(), {"value": "RELATIVE_DATE"})
        if got:
            return got

    for mm in re.finditer(r"\b((?:next|this|coming)\s+)?" + weekday + r"\b", text):
        prefix = text[max(0, mm.start() - 6):mm.start()]
        if re.search(r"\bnot\s+$", prefix):
            continue  # this is the date being corrected away
        got = normalize_date(mm.group(0).strip(), {"value": "RELATIVE_DATE"})
        if got:
            return got

    m = re.search(r"\b(today|tomorrow|tonight)\b", text)
    if m:
        got = normalize_date(m.group(1), None)
        if got:
            return got

    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)\b", text)
    if m:
        got = normalize_date(m.group(0), {"value": "DAY_OF_MONTH", "day": m.group(1)})
        if got:
            return got

    m = re.search(r"\b(january|february|march|april|may|june|july|august|"
                  r"september|october|november|december)\s+(\d{1,2})\b", text)
    if m:
        got = normalize_date(m.group(0), None)
        if got:
            return got
    return None


def resolve_time_from_text(message: str) -> str | None:
    """Deterministically resolve a time mentioned in the message.
    Handles '4:00 PM', '4:00 p.m.', '4pm', 'at 4', 'by 4:00 PM', '16:00', '4:30 pm', etc.
    Returns 'HH:MM' 24-hour string or None.
    """
    text = (message or "").strip().lower()
    # 1. 12-hour clock with am/pm or a.m./p.m.: 4:00 pm, 4:00 p.m., 4pm, 4 pm, 11:30 am
    tm = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)\b", text, re.IGNORECASE)
    if tm:
        hr = int(tm.group(1))
        mn = int(tm.group(2) or 0)
        sfx = tm.group(3).lower().replace(".", "")
        if sfx == "pm" and hr != 12:
            hr += 12
        elif sfx == "am" and hr == 12:
            hr = 0
        return f"{hr:02d}:{mn:02d}"

    # 2. "at 4", "by 4", "at 4:30", "by 4:30"
    tm2 = re.search(r"\b(?:at|by|before)\s+(\d{1,2})(?::(\d{2}))?\b", text, re.IGNORECASE)
    if tm2:
        hr = int(tm2.group(1))
        mn = int(tm2.group(2) or 0)
        if 1 <= hr <= 7:
            hr += 12  # Afternoon/evening default in task context (e.g. by 4 PM)
        return f"{hr:02d}:{mn:02d}"

    # 3. 24-hour time "16:00"
    tm3 = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text)
    if tm3:
        return f"{int(tm3.group(1)):02d}:{int(tm3.group(2)):02d}"

    return None


async def process(message: str, user_id: str, db: AsyncSession) -> dict | None:
    """Understand a task message and act through `_process_task`.

    Returns a small result dict for logging/tests, or None when the message was
    not a task message or the decision was not confident. NEVER raises, and
    NEVER writes directly to the DB itself — all writes go through the existing
    domain service so reminders/timeline/duplicate rules stay in one place.
    """
    try:
        tasks = await active_tasks(db, user_id)

        # Deterministic first: an explicit update/correction cue with a clear
        # subject is handled without asking the model, which keeps the common
        # "no, it's Monday" case instant and reliable.
        decision = await decide(message, tasks)
        if decision is None:
            return None

        intent = decision["intent"]
        title = decision["task_title"]

        # ── Deterministic guards (independent of the model's mood) ──────────
        # 1. With no active tasks an UPDATE is impossible. phi3 occasionally
        #    still answers UPDATE, which then silently created nothing. An
        #    EXPLICIT correction ("actually…", "not Friday…") is left alone so
        #    it still asks instead of inventing a task.
        if intent == "UPDATE" and not tasks and not _UPDATE_CUES.search(message):
            logger.info("[TASKS] UPDATE with no existing tasks → treating as CREATE")
            intent = "CREATE"

        # 2. Dates come from the runtime clock, not the model. If the message
        #    contains a resolvable relative date, that value wins.
        detected_date = resolve_date_from_text(message)
        if detected_date and detected_date != decision.get("new_date"):
            logger.info(
                f"[TASKS] date {decision.get('new_date')!r} → "
                f"{detected_date!r} (deterministic parse)"
            )
            decision["new_date"] = detected_date

        # 3. Deterministic time extraction
        detected_time = resolve_time_from_text(message)
        if detected_time:
            decision["time"] = detected_time

        if intent == "ASK":
            return {"intent": "ASK", "handled": False,
                    "reason": "read path answers task questions"}

        if intent == "CREATE":
            if not title:
                return None
            from core.services.domain_services import _process_task
            entities = {"name": title}
            if decision.get("new_date"):
                entities["date"] = decision["new_date"]
            if decision.get("time"):
                entities["time"] = decision["time"]
            res = await _process_task("create", entities, user_id, db, True)
            # `_process_task` only stages the row (the caller owns the commit),
            # so without this the task was reported as created but never saved.
            await db.commit()
            return {"intent": "CREATE", "handled": True,
                    "title": title, "result": res.get("message")}

        # intent == "UPDATE"
        target = best_matching_task(tasks, title or message)
        if target is None:
            # A correction with no identifiable target: ASK, never guess.
            # (Creating a duplicate here is exactly the bug this module fixes.)
            logger.info(
                f"[TASKS] UPDATE intent but no confident match for {title!r} "
                f"— asking instead of duplicating"
            )
            return {"intent": "UPDATE", "handled": False,
                    "reason": "no confident match — clarification needed",
                    "asked": True}

        from core.services.domain_services import _process_task
        entities: dict = {"name": target.title}
        if decision.get("new_date"):
            entities["date"] = decision["new_date"]
        if decision.get("time"):
            entities["time"] = decision["time"]
        res = await _process_task("update", entities, user_id, db, True)
        # Commit the edit before recounting (see the CREATE branch above).
        await db.commit()
        # `_process_task` falls back to CREATE when the title does not match, so
        # confirm the task count did not grow — the whole point is no duplicate.
        after = await active_tasks(db, user_id)
        return {
            "intent": "UPDATE",
            "handled": True,
            "title": target.title,
            "new_date": decision.get("new_date"),
            "time": decision.get("time"),
            "result": res.get("message"),
            "duplicate_created": len(after) > len(tasks),
        }

    except Exception as e:  # noqa: BLE001
        logger.warning(f"[TASKS] process failed (non-fatal): {e}")
        return None


    return {
        "intent": intent,
        "task_title": (str(data.get("task_title") or "").strip() or None),
        "old_date": data.get("old_date") or None,
        "new_date": data.get("new_date") or None,
        "confidence": min(confidence, 1.0),
    }

    if not ta or not tb:
        return 0.0
