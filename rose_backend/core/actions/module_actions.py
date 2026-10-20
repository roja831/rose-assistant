"""Natural-language CRUD over the user's modules.

Turns plain instructions into real database changes:

    "mark the report task as done"          -> completes that ONE task
    "change submit report to tomorrow 6pm"  -> edits that task's date only
    "delete buy milk from my shopping list" -> removes that one item
    "delete all my tasks"                   -> deletes TASKS ONLY

SCOPE SAFETY (the important part)
---------------------------------
A request that names ONE module must never touch another. "delete all my tasks"
is the classic footgun: a naive `DELETE FROM ...` or a model-chosen table could
wipe unrelated data. Here the table is selected exclusively from an explicit
module keyword in the user's own words, and `delete_all` is hard-scoped to that
single mapped model — there is no code path that can delete from two tables.

The parser is deterministic (regex + fuzzy title match). No LLM decides what to
delete, so a hallucination can never destroy the wrong data.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.database import (
    Bill,
    CalendarEvent,
    Expense,
    InventoryItem,
    Medication,
    Memory,
    Reminder,
    ShoppingItem,
    Task,
    TimelineEvent,
)

DELETE = "delete"
COMPLETE = "complete"
UPDATE = "update"

# ─── Module vocabulary ───────────────────────────────────────────────────────
# Longest phrases first so "shopping list" wins over "shopping".
_MODULE_WORDS: list[tuple[str, str]] = [
    ("shopping list", "shopping"),
    ("shopping items", "shopping"),
    ("calendar events", "calendar"),
    ("calendar event", "calendar"),
    ("appointments", "calendar"),
    ("birthdays", "calendar"),
    ("shopping", "shopping"),
    ("calendar", "calendar"),
    ("timeline", "timeline"),
    ("inventory", "inventory"),
    ("medications", "medication"),
    ("medication", "medication"),
    ("medicines", "medication"),
    ("medicine", "medication"),
    ("tablets", "medication"),
    ("meds", "medication"),
    ("med", "medication"),
    ("expenses", "expense"),
    ("expense", "expense"),
    ("spending", "expense"),
    ("bills", "bill"),
    ("bill", "bill"),
    ("reminders", "reminder"),
    ("reminder", "reminder"),
    ("memories", "memory"),
    ("memory", "memory"),
    ("tasks", "task"),
    ("task", "task"),
    ("todos", "task"),
    ("to-do", "task"),
    ("todo", "task"),
    ("events", "calendar"),
    ("stock", "inventory"),
]

_PLURAL = {
    "task": "tasks", "medication": "medications", "expense": "expenses",
    "bill": "bills", "inventory": "inventory items", "shopping": "shopping items",
    "calendar": "calendar events", "timeline": "timeline entries",
    "memory": "memories", "reminder": "reminders",
}

# model + the human-readable title column used for fuzzy matching
_SPECS: dict[str, dict] = {
    "task": {"model": Task, "title": "title", "order": "created_at"},
    "medication": {"model": Medication, "title": "name", "order": "created_at"},
    "expense": {"model": Expense, "title": "description", "order": "date"},
    "bill": {"model": Bill, "title": "name", "order": "due_date"},
    "inventory": {"model": InventoryItem, "title": "name", "order": "created_at"},
    "shopping": {"model": ShoppingItem, "title": "title", "order": "created_at"},
    "calendar": {"model": CalendarEvent, "title": "title", "order": "date"},
    "timeline": {"model": TimelineEvent, "title": "title", "order": "created_at"},
    "memory": {"model": Memory, "title": "content", "order": "saved_at"},
    "reminder": {"model": Reminder, "title": "title", "order": "time"},
}

# Words that mean "everything in this ONE module".
_ALL_WORDS = re.compile(r"\b(?:all|every|everything|entire|whole|each)\b", re.IGNORECASE)

# Questions are NEVER instructions. Without this guard a data question such as
# "how much did I spend on food" matched the completion rule on the word "did"
# and would have marked an unrelated task as done.
_QUESTION_RE = re.compile(
    r"^\s*(?:how|what|when|where|why|who|whom|which|whose|do|does|did|is|are|was|"
    r"were|can|could|should|would|will|shall|may|am)\b",
    re.IGNORECASE,
)

# Words that are never part of an item title.
_STOPWORDS = frozenset(
    """a an the my me i from of for to in on at and or please now all every
    everything task tasks todo todos medication medications meds medicine
    medicines tablet tablets expense expenses spending bill bills inventory
    stock shopping calendar event events appointment appointments timeline
    memory memories reminder reminders item items list that this it is
    completed complete done finished mark delete remove clear erase drop
    change update move reschedule edit shift postpone""".split()
)


def _find_module(text_lower: str) -> str | None:
    for phrase, module in _MODULE_WORDS:
        if re.search(rf"\b{re.escape(phrase)}\b", text_lower):
            return module
    return None


def _tokens(text: str) -> set[str]:
    return {
        t for t in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(t) > 1 and t not in _STOPWORDS
    }


def _score(query_tokens: set[str], title: str) -> float:
    """Overlap between the user's words and a row title (0.0 – 1.0)."""
    if not query_tokens:
        return 0.0
    title_tokens = _tokens(title)
    if not title_tokens:
        return 0.0
    overlap = len(query_tokens & title_tokens)
    if not overlap:
        # Fall back to substring containment ("report" inside "submit report")
        joined = " ".join(sorted(query_tokens))
        return 0.6 if joined and joined in title.lower() else 0.0
    return overlap / len(query_tokens | title_tokens) + 0.4 * (overlap / len(query_tokens))


def _clean_target(raw: str | None, module: str | None) -> str | None:
    """Strip the module keyword and filler from the captured target text."""
    if not raw:
        return None
    t = raw.strip().strip(" .,'\"")
    if module:
        for phrase, mod in _MODULE_WORDS:
            if mod == module:
                t = re.sub(rf"\b{re.escape(phrase)}\b", " ", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(?:all|every|everything|entire|whole|each)\b", " ", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(?:from|in|on|of|my|the|please|now)\b", " ", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+", " ", t).strip(" .,'\"")
    return t or None


# ─── Parsing ─────────────────────────────────────────────────────────────────

_COMPLETE_RE = re.compile(
    r"(?:"
    r"(?:mark|set|tick|check)\s+(?:the\s+)?(.+?)\s+(?:as\s+)?(?:done|complete[d]?|finished)"
    r"|(?:i\s+)?(?:have\s+)?(?:completed|finished|done\s+with)\s+(?:the\s+)?(.+)$"
    r")",
    re.IGNORECASE,
)

_DELETE_RE = re.compile(
    r"\b(?:delete|remove|clear|erase|drop|get\s+rid\s+of|take\s+off|discard)\b\s*(.*)$",
    re.IGNORECASE,
)

_UPDATE_RE = re.compile(
    r"\b(?:change|update|move|reschedule|edit|shift|postpone|push)\b\s+"
    r"(?:the\s+)?(.+?)\s+(?:to|for|until|till|on)\s+(.+)$",
    re.IGNORECASE,
)


def parse_module_action(text: str) -> dict | None:
    """Detect a module CRUD instruction. Returns None when the message is not one.

    Shape: {"action": delete|complete|update, "module": <module>, "target": str|None,
            "scope": "one"|"all", "when": str|None, "original_text": str}
    """
    if not text or not text.strip():
        return None
    raw = re.sub(r"\[Context[^\]]*\]", "", text, flags=re.IGNORECASE).strip()
    text_lower = raw.lower()

    # A question is a request for information, never a mutation.
    if _QUESTION_RE.match(raw) or raw.endswith("?"):
        return None

    # ── update (checked first: "change X to Y" also contains no delete word,
    #    but "move X to Friday" must not be read as a delete) ───────────────
    m = _UPDATE_RE.search(raw)
    if m:
        module = _find_module(text_lower)
        if module:
            target = _clean_target(m.group(1), module)
            when = m.group(2).strip(" .,'\"") or None
            # A bare "change it to ..." has no usable target — skip rather than
            # guessing which row the user means.
            if target and when:
                return {
                    "action": UPDATE, "module": module, "target": target,
                    "scope": "one", "when": when, "original_text": raw,
                }

    # ── complete ────────────────────────────────────────────────────────────
    m = _COMPLETE_RE.search(raw)
    if m:
        target = next((g for g in m.groups() if g), None)
        module = _find_module(text_lower) or "task"
        clean = _clean_target(target, module)
        if clean:
            return {
                "action": COMPLETE, "module": module, "target": clean,
                "scope": "one", "when": None, "original_text": raw,
            }

    # ── delete ──────────────────────────────────────────────────────────────
    m = _DELETE_RE.search(raw)
    if m:
        module = _find_module(text_lower)
        if module:
            tail = m.group(1) or ""
            scope = "all" if _ALL_WORDS.search(tail) else "one"
            target = _clean_target(tail, module)
            if scope == "all":
                target = None
            if scope == "all" or target:
                return {
                    "action": DELETE, "module": module, "target": target,
                    "scope": scope, "when": None, "original_text": raw,
                }

    return None


# ─── Date parsing for UPDATE ─────────────────────────────────────────────────

def _parse_when(when: str) -> datetime | None:
    """Resolve a human date phrase into a naive (server-local) datetime."""
    if not when:
        return None
    w = when.strip().lower()
    try:
        from dateutil import parser as dparser

        base = datetime.now()
        m = re.match(r"^(today|tonight|tomorrow|day after tomorrow)\b\s*(.*)$", w)
        if m:
            word, rest = m.group(1), m.group(2).strip()
            if word == "today":
                base_date = base
            elif word == "tonight":
                base_date = base.replace(hour=20, minute=0, second=0, microsecond=0)
                if not rest:
                    return base_date
            elif word == "tomorrow":
                base_date = base + timedelta(days=1)
            else:
                base_date = base + timedelta(days=2)
            if rest:
                t = dparser.parse(
                    rest,
                    default=base_date.replace(hour=9, minute=0, second=0, microsecond=0),
                )
                return t.replace(
                    year=base_date.year, month=base_date.month, day=base_date.day
                )
            return base_date.replace(hour=9, minute=0, second=0, microsecond=0)

        m = re.match(
            r"^in\s+(\d+)\s*(min|mins|minute|minutes|hour|hours|day|days|week|weeks)$", w
        )
        if m:
            n, unit = int(m.group(1)), m.group(2)
            if unit.startswith("min"):
                return base + timedelta(minutes=n)
            if unit.startswith("hour"):
                return base + timedelta(hours=n)
            if unit.startswith("day"):
                return base + timedelta(days=n)
            return base + timedelta(weeks=n)

        parsed = dparser.parse(w, fuzzy=True)
        # A bare time that already passed today means the next occurrence.
        if parsed.date() == datetime.now().date() and parsed < datetime.now():
            parsed = parsed + timedelta(days=1)
        return parsed.replace(tzinfo=None)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[MODULE_ACTION] could not parse '{when}': {e}")
        return None


# ─── Execution ───────────────────────────────────────────────────────────────

_MATCH_FLOOR = 0.25


async def _rows_for(db: AsyncSession, model, user_id: str, order_attr: str):
    order_col = getattr(model, order_attr, None)
    stmt = select(model).where(model.user_id == user_id)
    if order_col is not None:
        stmt = stmt.order_by(order_col.desc())
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def _best_match(db, spec, user_id: str, target: str):
    """Return (row, score) for the closest title match, or (None, 0.0)."""
    rows = await _rows_for(db, spec["model"], user_id, spec["order"])
    if not rows:
        return None, 0.0
    q = _tokens(target)
    best, best_score = None, 0.0
    for row in rows:
        title = getattr(row, spec["title"], "") or ""
        s = _score(q, str(title))
        if s > best_score:
            best, best_score = row, s
    return best, best_score


async def _find_for_module(db, spec, user_id: str, module: str, label: str, target: str):
    """Shared lookup used by delete-one / complete / update."""
    row, score = await _best_match(db, spec, user_id, target or "")
    if row is None or score < _MATCH_FLOOR:
        return None, {
            "ok": False, "reason": "not_found", "module": module,
            "target": target, "label": label,
            "say": f"I couldn't find a {module} matching \"{target}\".",
        }
    return row, None


async def execute_module_action(user_id: str, action: dict, db: AsyncSession) -> dict:
    """Apply a parsed action. Returns a result dict the caller can speak."""
    kind = action.get("action")
    module = action.get("module")
    spec = _SPECS.get(module or "")
    if not spec:
        return {"ok": False, "reason": "unknown_module", "module": module}

    model = spec["model"]
    label = _PLURAL.get(module, module)
    target = action.get("target")

    # ── delete ──────────────────────────────────────────────────────────────
    if kind == DELETE:
        if action.get("scope") == "all":
            # HARD SCOPE: exactly ONE table, chosen from the user's own keyword.
            # There is deliberately no path here that can touch a second model,
            # so "delete all my tasks" can never remove medications or anything
            # else.
            res = await db.execute(select(model).where(model.user_id == user_id))
            rows = list(res.scalars().all())
            n = len(rows)
            for row in rows:
                await db.delete(row)
            await db.commit()
            logger.info(
                f"[MODULE_ACTION] Deleted ALL {n} {label} for {user_id} "
                f"(scope={module} ONLY)"
            )
            return {
                "ok": True, "action": DELETE, "module": module, "scope": "all",
                "deleted": n, "label": label,
                "say": (
                    f"Deleted all {n} {label}."
                    if n else f"You have no {label} to delete."
                ),
            }

        row, err = await _find_for_module(db, spec, user_id, module, label, target)
        if err:
            return err
        title = str(getattr(row, spec["title"], "") or "")
        await db.delete(row)
        await db.commit()
        logger.info(f"[MODULE_ACTION] Deleted {module} '{title}' for {user_id}")
        return {
            "ok": True, "action": DELETE, "module": module, "scope": "one",
            "deleted": 1, "title": title, "label": label,
            "say": f"Deleted \"{title}\" from your {label}.",
        }

    # ── complete ────────────────────────────────────────────────────────────
    if kind == COMPLETE:
        row, err = await _find_for_module(db, spec, user_id, module, label, target)
        if err:
            return err
        title = str(getattr(row, spec["title"], "") or "")
        changed = False
        if hasattr(row, "status"):
            row.status = "completed"
            changed = True
        if hasattr(row, "is_paid"):
            row.is_paid = True
            row.paid_at = datetime.utcnow()
            changed = True
        if hasattr(row, "progress"):
            row.progress = 100
        if hasattr(row, "purchased_at"):
            row.purchased_at = datetime.utcnow()
        if not changed:
            return {
                "ok": False, "reason": "not_completable", "module": module,
                "title": title, "label": label,
                "say": f"\"{title}\" can't be marked complete.",
            }
        await db.commit()
        logger.info(f"[MODULE_ACTION] Completed {module} '{title}' for {user_id}")
        return {
            "ok": True, "action": COMPLETE, "module": module, "scope": "one",
            "title": title, "label": label,
            "say": f"Marked \"{title}\" as done.",
        }

    # ── update ──────────────────────────────────────────────────────────────
    if kind == UPDATE:
        entities: dict = action.get("entities") or {}

        # ── Find the row to update ─────────────────────────────────────────
        # If a target name was given (parse_module_action path), use fuzzy match.
        # If this came from detect_correction, target may be None — fall back to
        # the most recently created record for this module.
        row = None
        title = ""
        if target:
            row, err = await _find_for_module(db, spec, user_id, module, label, target)
            if err:
                return err
        else:
            # Correction path: use name from entities first, then latest row
            name_hint = entities.get("name") or ""
            if name_hint:
                row, score = await _best_match(db, spec, user_id, name_hint)
                if row is None or score < _MATCH_FLOOR:
                    row = None  # fall through to latest
            if row is None:
                rows = await _rows_for(db, spec["model"], user_id, spec["order"])
                row = rows[0] if rows else None

        if row is None:
            return {
                "ok": False, "reason": "not_found", "module": module,
                "label": label,
                "say": f"I couldn't find any {module} to update.",
            }

        title = str(getattr(row, spec["title"], "") or "")
        changed_fields: list[str] = []

        # ── Apply field corrections from entities dict ─────────────────────
        # dosage  -> medication.dosage
        if "dosage" in entities and hasattr(row, "dosage"):
            row.dosage = str(entities["dosage"])
            changed_fields.append(f"dosage -> {entities['dosage']}")

        # quantity -> inventory/shopping quantity
        if "quantity" in entities:
            for qty_field in ("quantity", "qty", "amount"):
                if hasattr(row, qty_field):
                    setattr(row, qty_field, entities["quantity"])
                    changed_fields.append(f"{qty_field} -> {entities['quantity']}")
                    break

        # amount -> bill/expense amount
        if "amount" in entities and hasattr(row, "amount"):
            row.amount = float(entities["amount"])
            changed_fields.append(f"amount -> Rs. {entities['amount']:.0f}")

        # time -> reminder/medication time string (HH:MM)
        if "time" in entities and hasattr(row, "time"):
            row.time = str(entities["time"])
            changed_fields.append(f"time -> {entities['time']}")

        # name -> rename the entity if explicitly provided and row has the field
        if "name" in entities and hasattr(row, spec["title"]) and not target:
            # Only rename if it came from a name-override correction
            pass  # name is used for lookup, not as a rename signal here

        # ── Date/time update (classic parse_module_action path) ────────────
        if not changed_fields:
            when_str = action.get("when") or entities.get("when") or ""
            when = _parse_when(str(when_str))
            if when is None and not changed_fields:
                return {
                    "ok": False, "reason": "nothing_to_update", "module": module,
                    "label": label,
                    "say": f"I'm not sure what to change on \"{title}\". "
                           f"You can say things like \"actually that was 2 tablets\" or "
                           f"\"change the time to 9 PM\".",
                }
            if when:
                field = next(
                    (c for c in ("deadline", "due_date", "date", "time") if hasattr(row, c)),
                    None,
                )
                if field:
                    setattr(row, field, when)
                    pretty = when.strftime("%d %b %Y, %I:%M %p").lstrip("0")
                    changed_fields.append(f"{field} -> {pretty}")

        await db.commit()

        changes_str = ", ".join(changed_fields) if changed_fields else "updated"
        logger.info(
            f"[MODULE_ACTION] Updated {module} '{title}': {changes_str} for {user_id}"
        )

        # Build a natural reply
        if len(changed_fields) == 1:
            say = f"Got it - updated \"{title}\": {changed_fields[0]}."
        elif changed_fields:
            say = f"Updated \"{title}\": {', '.join(changed_fields)}."
        else:
            say = f"Updated \"{title}\"."

        return {
            "ok": True, "action": UPDATE, "module": module, "scope": "one",
            "title": title, "label": label,
            "changes": changed_fields,
            "say": say,
        }

    return {"ok": False, "reason": "unknown_action", "module": module}

