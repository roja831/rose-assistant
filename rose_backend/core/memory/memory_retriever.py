"""Memory retrieval — send the model only what is RELEVANT.

The spec is explicit: never send every memory, never send the whole database,
never send the full conversation history. This module picks the few facts and
tasks that matter for the current message, and resolves indirect references
("my office", "my home", "my college") through stored facts so the user never
has to repeat a location ROSE already knows.
"""
from __future__ import annotations

import re

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.database import Task, UserFact

# ─── Indirect reference resolution ───────────────────────────────────────────
# "my office" / "at work" → office_location, etc. Maps the phrase the user might
# say to the canonical fact_key that stores the value.
_REFERENCE_KEYS: list[tuple[str, str]] = [
    (r"\bmy\s+office\b|\bmy\s+workplace\b|\bat\s+work\b|\bmy\s+company\b",
     "office_location"),
    (r"\bmy\s+home\b|\bmy\s+house\b|\bmy\s+place\b|\bat\s+home\b",
     "home_location"),
    (r"\bmy\s+college\b|\bmy\s+school\b|\bmy\s+campus\b|\bmy\s+university\b",
     "college_location"),
]

# Question shapes that are answered by a stored fact.
_FACT_QUESTION = re.compile(
    r"\bwhere\s+(?:is|are)\b|\bwhat\s+(?:is|'s)\s+my\b|\bwhat\s+is\s+the\s+"
    r"(?:location|address)\b|\bwhere\s+do\s+i\s+(?:work|live|study)\b|"
    r"\btell\s+me\s+(?:about\s+)?my\b",
    re.IGNORECASE,
)

_STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "my", "me", "i", "to", "of", "for",
    "at", "in", "on", "and", "or", "what", "where", "when", "which", "who",
    "how", "do", "does", "did", "tell", "about", "please", "can", "you",
}


def _tokens(text: str) -> set[str]:
    return {
        w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
        if w not in _STOPWORDS and len(w) > 2
    }


def referenced_fact_key(message: str) -> str | None:
    """Canonical fact_key for an indirect reference, else None.

    "Where is my office?"         -> "office_location"
    "What's the weather at work?" -> "office_location"
    "How is my home?"             -> "home_location"
    """
    text = (message or "").lower()
    for pattern, key in _REFERENCE_KEYS:
        if re.search(pattern, text):
            return key
    return None


def is_fact_question(message: str) -> bool:
    """True when the message is asking about a stored personal fact."""
    text = (message or "").strip()
    if not text or len(text) > 120:
        return False
    return bool(_FACT_QUESTION.search(text)) and referenced_fact_key(text) is not None



# ─── Relevance selection ─────────────────────────────────────────────────────

async def relevant_facts(
    db: AsyncSession, user_id: str, message: str, limit: int = 8,
) -> list[UserFact]:
    """Facts related to the message — with the referenced fact always included.

    Cheap token overlap plus a hard guarantee: if the user pointed at a fact
    indirectly ("my office"), that fact is included even when the wording shares
    no tokens with the stored value.
    """
    try:
        rows = list(
            (await db.execute(
                select(UserFact).where(UserFact.user_id == user_id).limit(200)
            )).scalars().all()
        )
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[RETRIEVE] facts read failed: {e}")
        return []

    if not rows:
        return []

    tokens = _tokens(message)
    key_hit = referenced_fact_key(message)

    def score(f: UserFact) -> tuple[int, float]:
        overlap = len(tokens & _tokens(f"{f.fact_key} {f.fact_value}"))
        return (overlap, f.confidence or 0.0)

    selected = [f for f in rows if key_hit and f.fact_key == key_hit]
    remaining = [f for f in rows if f not in selected]
    remaining.sort(key=score, reverse=True)
    # Only keep facts with a real token overlap; otherwise we would be padding
    # the prompt with unrelated personal data.
    relevant = [f for f in remaining if score(f)[0] > 0]
    selected.extend(relevant[: max(0, limit - len(selected))])
    return selected[:limit]


async def relevant_tasks(
    db: AsyncSession, user_id: str, message: str, limit: int = 10,
) -> list[Task]:
    """Active tasks, relevance-ranked. All active tasks when the user asks."""
    text = message or ""
    completed_query = bool(re.search(r"\b(completed|done|finished|closed)\b", text, re.IGNORECASE))
    try:
        task_filter = Task.status == "completed" if completed_query else Task.status != "completed"
        rows = list(
            (await db.execute(
                select(Task)
                .where(Task.user_id == user_id, task_filter)
                .order_by(Task.deadline.asc().nulls_last())
                .limit(50)
            )).scalars().all()
        )
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[RETRIEVE] task read failed: {e}")
        return []

    if not rows:
        return []

    tokens = _tokens(message)
    # "what are my tasks" → the whole active list is the answer.
    if re.search(r"\b(tasks?|todos?|assignments?|pending|upcoming|completed|done|finished)\b",
                 text, re.IGNORECASE):
        return rows[:limit]

    def score(t: Task) -> tuple[int, str]:
        return (len(tokens & _tokens(t.title or "")), t.title or "")

    ranked = sorted(rows, key=score, reverse=True)
    matching = [t for t in ranked if score(t)[0] > 0]
    return matching[:limit]


async def relevant_domain_records(
    db: AsyncSession, user_id: str, message: str, limit_per_domain: int = 6,
) -> list[str]:
    """Return a compact, live view of the domain records asked about.

    This deliberately queries the database on every turn. It is therefore
    immediately consistent with edits and deletions made in either the app or
    through an AI action, and never resurrects records from chat history.
    """
    from models.database import (
        Bill, CalendarEvent, Expense, InventoryItem, Medication, Reminder,
        ShoppingItem, TimelineEvent,
    )

    text = (message or "").lower()
    specifications = [
        ("tasks", Task, r"\b(tasks?|todos?|assignments?|homework|deadlines?|pending work)\b", lambda r: f"{r.title} (due {r.deadline:%a %d %b %Y})" if r.deadline else r.title, None),
        ("medications", Medication, r"\b(meds?|medicines?|medications?|tablets?|pills?|doses?)\b", lambda r: f"{r.name} {r.dosage or ''}, {r.frequency or 'scheduled'} at {r.time or 'unspecified time'}".strip(), None),
        ("bills", Bill, r"\b(bills?|payments?|unpaid|due dates?)\b", lambda r: f"{r.name}: {r.amount}, {'paid' if r.is_paid else 'unpaid'}" + (f", due {r.due_date:%d %b %Y}" if r.due_date else ""), None),
        ("expenses", Expense, r"\b(expenses?|spending|spent|spend|costs?)\b", lambda r: f"{r.category}: {r.amount} ({r.description or 'expense'}) on {r.date:%d %b %Y}" if r.date else f"{r.category}: {r.amount} ({r.description or 'expense'})", None),
        ("home inventory", InventoryItem, r"\b(inventory|stock|at home|ran out|running low|need to buy)\b", lambda r: f"{r.name}: {r.quantity} {r.unit or ''} in stock, {r.quantity_to_buy or 0} to buy".strip(), None),
        ("reminders", Reminder, r"\b(reminders?|alarms?|alerts?)\b", lambda r: f"{r.title} ({r.time:%d %b %Y %H:%M})" if r.time else r.title, None),
        ("calendar", CalendarEvent, r"\b(calendar|events?|appointments?|birthdays?|meetings?)\b", lambda r: f"{r.title} ({r.date:%d %b %Y %H:%M})" if r.date else r.title, None),
        ("routines", TimelineEvent, r"\b(routines?|habits?|schedule|timeline)\b", lambda r: f"{r.title} ({r.start_time:%H:%M})" if r.start_time else r.title, None),
        ("shopping list", ShoppingItem, r"\b(shopping list|shopping|still need to buy|items to buy)\b", lambda r: r.title, None),
    ]

    requested = [spec for spec in specifications if re.search(spec[2], text)]
    if not requested:
        return []

    # If the message is asking for a domain list, current rows below are the
    # only source of truth. Historical chat/memory can contain items that were
    # later edited or deleted, so callers should not combine it with this list.
    lines: list[str] = []
    for label, model, _pattern, render, extra_filter in requested:
        try:
            query = select(model).where(model.user_id == user_id)
            if extra_filter is not None:
                query = query.where(extra_filter)
            if label == "tasks":
                task_filter = Task.status == "completed" if re.search(r"\b(completed|done|finished|closed)\b", text) else Task.status != "completed"
                query = query.where(task_filter)
            rows = list((await db.execute(query.limit(100))).scalars().all())
        except Exception as exc:  # noqa: BLE001
            logger.debug(f"[RETRIEVE] {label} read failed: {exc}")
            continue

        if label == "bills":
            rows = [row for row in rows if not row.is_paid] if re.search(r"\b(unpaid|remaining|still due)\b", text) else rows
        if label == "shopping list":
            rows = [row for row in rows if (row.status or "").lower() not in {"purchased", "completed"}]

        rows = rows[:limit_per_domain]
        if rows:
            lines.append(f"{label.title()} (current records):")
            lines.extend(f"  - {render(row)}" for row in rows)
        else:
            lines.append(f"{label.title()}: no matching active records are currently stored.")
    return lines





def build_memory_block(
    facts: list[UserFact], tasks: list[Task], cache_lines: list[str] | None = None,
) -> str:
    """Compact prompt block in the spec's priority order (2 → 3 → 4).

    Returns "" when there is nothing — an empty memory adds no noise.
    """
    lines: list[str] = []
    if facts:
        lines.append("RELEVANT MEMORY (stored facts about the user — use these, "
                     "do not recite them as a list):")
        for f in facts:
            lines.append(f"  - {f.fact_key}: {f.fact_value}")
    if tasks:
        lines.append("RELEVANT TASKS (active):")
        for t in tasks:
            when = ""
            if t.deadline:
                hour = t.deadline.strftime("%I").lstrip("0") or "12"
                when = (f" — due {t.deadline.strftime('%a %d %b')}, "
                        f"{hour}:{t.deadline.strftime('%M %p')}")
            lines.append(f"  - {t.title}{when}")
    if cache_lines:
        lines.append("RECENT CONTEXT (short-term, may expire):")
        lines.extend(f"  - {c}" for c in cache_lines[-4:])

    if not lines:
        return ""

    lines.append(
        "HOW TO USE: answer using this memory naturally, in the user's own "
        "language and register. Resolve \"my office\"/\"my home\"/\"my college\" "
        "through the keys above. Never say \"according to my memory/database\" "
        "and never invent a value that is not listed here."
    )
    return "\n".join(lines)
