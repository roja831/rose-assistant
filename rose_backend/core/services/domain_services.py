"""
Domain Services — Unified business logic for CRUD operations.
Validates extracted actions, detects duplicates, parses relative dates, and executes database transactions safely.
"""
import re
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from loguru import logger
from sqlalchemy import select, or_, and_
from sqlalchemy.ext.asyncio import AsyncSession

from models.database import (
    User, Task, Expense, Bill, BillPayment, Medication, CalendarEvent,
    InventoryItem, ShoppingItem, MonthlyBudget, DailyBudget, Memory, SemanticMemoryIndex, ReminderCall,
    Habit, TimelineEvent
)
from core.services.record_resolver import RecordResolver
from api.chat import _safe_parse_dt

# --- Helper for frontend reminders ---
async def _add_user_reminder_row(
    db: AsyncSession, user_id: str, title: str, rtype: str, trigger_time: datetime,
) -> None:
    if not title or not title.strip() or not trigger_time:
        return
    now = datetime.utcnow()
    try:
        stmt = select(ReminderCall).where(
            ReminderCall.user_id == user_id, 
            ReminderCall.title.ilike(f"%{title}%"), 
            ReminderCall.category == rtype
        ).order_by(ReminderCall.created_at.desc())
        latest = (await db.execute(stmt)).scalars().first()
        if latest and (now - latest.created_at).total_seconds() < 7200:
            return
        rem = ReminderCall(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=title.strip()[:300],
            category=rtype,
            scheduled_time=trigger_time,
            status="scheduled"
        )
        db.add(rem)
    except Exception as e:
        logger.warning(f"Failed to add ReminderCall row: {e}")

async def _safe_schedule_call(
    job_id: str, trigger_time: datetime, payload: dict,
) -> None:
    try:
        from core.scheduler.task_scheduler import scheduler
        scheduler.schedule_call(job_id=job_id, trigger_time=trigger_time, payload=payload)
    except Exception as e:
        logger.warning(f"Failed to schedule call {job_id}: {e}")

# In-memory store for pending confirmations, keyed by user_id
# Format: { user_id: {"actions": [...], "timestamp": datetime} }
PENDING_CONFIRMATIONS = {}

async def resolve_pending_confirmation(user_id: str, text: str, db: AsyncSession) -> dict | None:
    """
    Checks if there's a pending confirmation for this user.
    If the user says 'yes', executes it as an update.
    If 'no', executes it as a create.
    Returns the execution result if resolved, else None.
    """
    pending = PENDING_CONFIRMATIONS.get(user_id)
    if not pending:
        return None
        
    # Expire after 5 minutes
    if datetime.utcnow() - pending["timestamp"] > timedelta(minutes=5):
        del PENDING_CONFIRMATIONS[user_id]
        return None
        
    text_lower = text.lower().strip()
    is_yes = text_lower in ["yes", "yeah", "yep", "sure", "do it", "update", "update it"]
    is_no = text_lower in ["no", "nope", "create new", "new", "don't update"]
    
    if not is_yes and not is_no:
        # Ambiguous response, clear it or leave it?
        # Better to clear it so they aren't permanently stuck
        del PENDING_CONFIRMATIONS[user_id]
        return None
        
    actions = pending["actions"]
    del PENDING_CONFIRMATIONS[user_id]
    
    # If YES, change the action to 'update'
    if is_yes:
        for act in actions:
            act["action"] = "update"
            
    # Process actions directly
    return await process_actions(actions, user_id, db, skip_duplicate_check=True)


import re
def _extract_explicit_date(raw_text: str, current_dt) -> str:
    if not raw_text: return None
    months = {
        'january': 1, 'jan': 1, 'february': 2, 'feb': 2, 'march': 3, 'mar': 3,
        'april': 4, 'apr': 4, 'may': 5, 'june': 6, 'jun': 6,
        'july': 7, 'jul': 7, 'august': 8, 'aug': 8, 'september': 9, 'sep': 9, 'sept': 9,
        'october': 10, 'oct': 10, 'november': 11, 'nov': 11, 'december': 12, 'dec': 12
    }
    pattern = re.compile(r'\b(january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|august|aug|september|sep|sept|october|oct|november|nov|december|dec)\s+(\d{1,2})(?:st|nd|rd|th)?\b|\b(\d{1,2})(?:st|nd|rd|th)?\s+(january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|august|aug|september|sep|sept|october|oct|november|nov|december|dec)\b', re.IGNORECASE)
    
    match = pattern.search(raw_text)
    if match:
        if match.group(1): # Month first
            month_str = match.group(1).lower()
            day_str = match.group(2)
        else: # Day first
            day_str = match.group(3)
            month_str = match.group(4).lower()
            
        month = months[month_str]
        day = int(day_str)
        try:
            return current_dt.replace(month=month, day=day).strftime('%Y-%m-%d')
        except ValueError:
            pass
    return None

async def process_actions(actions: list[dict], user_id: str, db: AsyncSession, skip_duplicate_check: bool = False, raw_user_text: str = "") -> dict:
    """
    Processes an array of CRUD actions extracted by the Action Orchestrator.
    Executes valid operations within a nested transaction to ensure safety.
    Returns a summary of successes, errors, and pending confirmations.
    """
    results = {
        "success": [],
        "pending_confirmation": [],
        "errors": []
    }
    
    for act in actions:
            module = act.get("module")
            action = act.get("action")
            entities = act.get("entities", {})
            if module == "task" and action in {"mark_done", "complete"}:
                # A deadline or future intention to submit is not evidence that
                # the work is finished. Require a completed-action statement.
                completion_pattern = re.compile(
                    r"\b(?:i\s+(?:have\s+)?(?:finished|completed|submitted|handed\s+in)|"
                    r"(?:the|my)\s+[\w\s'-]{1,60}\s+(?:is|was)\s+(?:done|finished|completed)|"
                    r"mark\s+(?:the\s+|my\s+)?[\w\s'-]{1,60}\s+as\s+(?:done|complete|completed))\b",
                    re.IGNORECASE,
                )
                task_clauses = re.split(r"\s+(?:and|but|then)\s+|[;.!?]", raw_user_text, flags=re.IGNORECASE)
                title_words = {
                    word for word in re.findall(r"[a-z0-9]+", str(entities.get("title") or entities.get("name") or "").lower())
                    if word not in {"a", "an", "the", "my", "task", "assignment", "homework", "project", "work", "submission"}
                }
                has_task_reference = lambda clause: bool(re.search(
                    r"\b(task|assignment|homework|project|submission|paper|thesis|exam|report)\b",
                    clause, re.IGNORECASE,
                ))
                completion = any(
                    completion_pattern.search(clause)
                    and (
                        title_words.intersection(re.findall(r"[a-z0-9]+", clause.lower()))
                        if title_words else has_task_reference(clause)
                    )
                    for clause in task_clauses
                )
                future_submission = bool(re.search(
                    r"\b(?:to\s+be\s+submitted|have\s+to\s+submit|need\s+to\s+submit|"
                    r"will\s+submit|must\s+submit|submit\s+(?:it\s+)?(?:by|on))\b",
                    raw_user_text, re.IGNORECASE,
                ))
                if not completion or future_submission:
                    results["errors"].append({
                        "module": module, "action": action,
                        "message": "I can mark that complete when you tell me it is finished. A deadline alone does not mean it is done.",
                    })
                    continue
            
            # Authoritative Date Override
            explicit_date = _extract_explicit_date(raw_user_text, datetime.utcnow()) if raw_user_text else None
            if explicit_date:
                if "date" in entities: entities["date"] = explicit_date
                if "due_date" in entities: entities["due_date"] = explicit_date
                if "start_time" in entities and "T" not in explicit_date:
                    entities["start_time"] = explicit_date # _safe_parse_dt will handle combining with time
            
            try:
                # Each action owns its savepoint. A failed medication write
                # must not roll back a task from the same message.
                async with db.begin_nested():
                    pre_mutation_id = None
                    if module in {"task", "medication"} and action == "delete":
                        target_id = entities.get("id")
                        if target_id:
                            pre_mutation_id = str(target_id)
                        else:
                            key = "title" if module == "task" else "name"
                            target_name = entities.get(key) or entities.get("medicine_name")
                            model = Task if module == "task" else Medication
                            column = model.title if module == "task" else model.name
                            if target_name:
                                target = (await db.execute(select(model).where(
                                    model.user_id == user_id,
                                    column.ilike(f"%{target_name}%"),
                                ).order_by(model.created_at.desc()))).scalars().first()
                                pre_mutation_id = target.id if target else None
                    res = await _dispatch_domain_action(
                        module, action, entities, user_id, db, skip_duplicate_check, raw_user_text=raw_user_text
                    )
                    if res.get("status") == "success":
                        if pre_mutation_id and isinstance(res.get("data"), dict):
                            res["data"]["id"] = pre_mutation_id
                        await db.flush()
                        await _verify_domain_action(
                            module, action, entities, user_id, db, res
                        )
                    elif res.get("status") == "error":
                        raise _DomainActionFailure(res.get("message", "Action failed"))

                if res["status"] == "success":
                    if action != "read":
                        data_dict = res.get("data") if isinstance(res.get("data"), dict) else (entities if isinstance(entities, dict) else {})
                        record_id = data_dict.get("id") or data_dict.get("record_id")
                        emit_domain_sync_event(module, action, record_id, {
                            **data_dict,
                            "user_id": user_id,
                        })
                    results["success"].append({
                        "module": module, "action": action,
                        "message": res["message"], "data": res.get("data")
                    })
                elif res["status"] == "pending_confirmation":
                    PENDING_CONFIRMATIONS[user_id] = {
                        "actions": [act], "timestamp": datetime.utcnow()
                    }
                    results["pending_confirmation"].append({
                        "module": module, "action": action,
                        "entities": entities, "message": res["message"]
                    })
            except _DomainActionFailure as e:
                results["errors"].append({"module": module, "action": action, "message": str(e)})
            except Exception as e:
                logger.error(f"[DOMAIN] Error processing {module} {action}: {e}")
                results["errors"].append({"module": module, "action": action, "message": str(e)})

    return results


class _DomainActionFailure(Exception):
    pass


async def _dispatch_domain_action(module, action, entities, user_id, db, skip_duplicate_check, raw_user_text=""):
    targeted = None
    if entities.get("id") and action in {"update", "delete", "mark_done", "complete", "mark_paid"}:
        targeted = await _mutate_targeted_record(module, action, entities, user_id, db)
    if targeted is not None:
        return targeted
    handlers = {
        "task": lambda: _process_task(action, entities, user_id, db, skip_duplicate_check),
        "expense": lambda: _process_expense(action, entities, user_id, db, raw_user_text=raw_user_text),
        "bill": lambda: _process_bill(action, entities, user_id, db, skip_duplicate_check, raw_user_text=raw_user_text),
        "medication": lambda: _process_medication(action, entities, user_id, db),
        "calendar": lambda: _process_calendar(action, entities, user_id, db),
        "timeline": lambda: _process_timeline(action, entities, user_id, db),
        "reminder": lambda: _process_reminder(action, entities, user_id, db),
        "inventory": lambda: _process_inventory(action, entities, user_id, db),
        "shopping": lambda: _process_shopping(action, entities, user_id, db),
        "memory": lambda: _process_memory(action, entities, user_id, db),
        "habit": lambda: _process_habit(action, entities, user_id, db),
    }
    handler = handlers.get(module)
    return await handler() if handler else {"status": "error", "message": f"Unknown module {module}"}


async def _verify_domain_action(module, action, entities, user_id, db, result):
    """Read task/medication writes back from their authoritative tables."""
    if action == "read" or module not in {"task", "medication"}:
        return
    model = Task if module == "task" else Medication
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    record_id = data.get("id") or data.get("record_id") or entities.get("id")
    if action == "delete":
        if not record_id:
            raise _DomainActionFailure(f"Could not verify deletion of {module}: record identity is missing.")
        row = (await db.execute(select(model).where(
            model.id == str(record_id), model.user_id == user_id
        ))).scalars().first()
        if row is not None:
            raise _DomainActionFailure(f"Could not verify deletion of {module}.")
        return
    if record_id:
        row = (await db.execute(select(model).where(
            model.id == str(record_id), model.user_id == user_id
        ))).scalars().first()
    else:
        key = "title" if module == "task" else "name"
        expected = data.get(key) or entities.get(key) or entities.get("medicine_name")
        if not expected:
            raise _DomainActionFailure(f"Could not verify saved {module}: missing record identity.")
        col = model.title if module == "task" else model.name
        row = (await db.execute(select(model).where(
            model.user_id == user_id, col.ilike(str(expected))
        ).order_by(model.created_at.desc()))).scalars().first()
    if row is None:
        raise _DomainActionFailure(f"The {module} write was not found when I checked the database.")
    result.setdefault("data", {})["id"] = row.id
    if module == "task":
        result["data"].update({"title": row.title, "status": row.status,
                               "deadline": row.deadline.isoformat() if row.deadline else None})
    else:
        result["data"].update({"name": row.name, "time": row.time,
                               "dosage": row.dosage, "frequency": row.frequency})


async def _mutate_targeted_record(module: str, action: str, entities: dict,
                                  user_id: str, db: AsyncSession) -> dict | None:
    """Apply AI CRUD to the exact resolved row, always scoped to its owner."""
    from models.database import CalendarEvent, Reminder, TimelineEvent

    models = {
        "task": Task, "expense": Expense, "bill": Bill,
        "medication": Medication, "calendar": CalendarEvent,
        "timeline": TimelineEvent, "reminder": Reminder,
        "inventory": InventoryItem, "shopping": ShoppingItem,
        "habit": Habit,
    }
    model = models.get(module)
    if model is None:
        return None
    row = (await db.execute(select(model).where(
        model.id == str(entities["id"]), model.user_id == user_id
    ))).scalars().first()
    if row is None:
        return {"status": "error", "message": "I couldn't find that item in your current records."}

    if action == "delete":
        title = getattr(row, "title", None) or getattr(row, "name", None) or module
        _cancel_record_reminders(module, str(entities["id"]))
        await db.delete(row)
        return {"status": "success", "message": f"Deleted {module} '{title}'.", "data": {"id": str(entities["id"]), "title": title}}

    if action in {"mark_done", "complete", "mark_paid"}:
        if module == "bill":
            # Delegate to full _process_bill handler so BillPayment + linked Expense are created.
            entities.setdefault("id", row.id)
            return await _process_bill(action, entities, user_id, db, skip_duplicate_check=True)
        elif hasattr(row, "status"):
            row.status = "completed"
            if hasattr(row, "completed_at"):
                row.completed_at = datetime.utcnow()
        _cancel_record_reminders(module, str(entities["id"]))
        return {"status": "success", "message": f"Marked {module} complete.", "data": {"id": row.id}}

    aliases = {
        "task": {"title": ("new_title", "title", "name"), "description": ("description",), "priority": ("priority",), "status": ("status",), "deadline": ("deadline", "due_date", "date")},
        "expense": {"amount": ("amount",), "category": ("category",), "description": ("description",), "date": ("spent_at", "date")},
        "bill": {"name": ("new_title", "name", "title"), "amount": ("amount",), "due_date": ("due_date", "date"), "frequency": ("frequency",), "is_paid": ("is_paid",)},
        "medication": {
            "name": ("new_title", "new_name", "name", "medicine_name"),
            "dosage": ("dosage",),
            "strength": ("strength",),
            "dosage_form": ("dosage_form", "form"),
            "dose_quantity": ("dose_quantity", "quantity"),
            "dose_unit": ("dose_unit", "unit"),
            "route": ("route",),
            "site": ("site",),
            "frequency": ("frequency",),
            "days": ("days",),
            "time": ("time",),
            "food_instruction": ("food_instruction",),
            "food_timing": ("food_timing",),
            "recurrence_rule": ("recurrence_rule",),
            "specific_dates": ("specific_dates",),
            "stock_quantity": ("stock_quantity",),
            "stock_unit": ("stock_unit",),
            "instructions": ("instructions", "notes"),
            "is_active": ("is_active",),
        },
        "calendar": {"title": ("new_title", "title", "name"), "date": ("date", "start_time"), "type": ("type", "event_type"), "notes": ("notes", "description")},
        "timeline": {"title": ("new_title", "title", "name"), "start_time": ("start_time", "date", "time"), "recurrence": ("recurrence",), "type": ("type",)},
        "reminder": {"title": ("new_title", "title", "name"), "time": ("time", "date", "start_time"), "status": ("status",)},
        "inventory": {"name": ("new_title", "name", "title"), "quantity": ("quantity",), "quantity_to_buy": ("quantity_to_buy",), "unit": ("unit",), "status": ("status",)},
        "shopping": {"title": ("new_title", "title", "name"), "status": ("status",), "deadline": ("deadline", "date")},
        "habit": {"name": ("new_title", "new_name", "title", "name"), "description": ("description",), "frequency": ("frequency",), "target_days": ("target_days",), "color": ("color",), "icon": ("icon",)},
    }
    changed = []
    for field, candidates in aliases[module].items():
        key = next((candidate for candidate in candidates if candidate in entities), None)
        if key is None:
            continue
        value = entities[key]
        if field in {"deadline", "due_date", "date", "start_time", "time"} and value:
            if field == "time" and isinstance(value, str) and len(value) <= 8 and ":" in value:
                # Medication's time column is deliberately a clock string.
                parsed = value
            else:
                parsed = _safe_parse_dt(str(value))
                if parsed is None:
                    try:
                        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                    except ValueError:
                        return {"status": "error", "message": f"I couldn't understand the updated {field}."}
            value = parsed
        setattr(row, field, value)
        changed.append(field)
    if not changed:
        return {"status": "error", "message": "Tell me what detail you want to change."}
    try:
        from core.scheduler.task_scheduler import scheduler
        if module == "medication":
            scheduler.schedule_medication_reminders(row.id, row.name, row.time, user_id)
        elif module != "expense":
            trigger = next((getattr(row, field, None) for field in
                            ("deadline", "start_time", "due_date", "date", "time")
                            if getattr(row, field, None) is not None), None)
            if trigger:
                scheduler.schedule_unified_reminders(
                    module=module, item_id=row.id,
                    title=getattr(row, "title", getattr(row, "name", "Scheduled item")),
                    trigger_time=trigger, user_id=user_id,
                    reminders_enabled=getattr(row, "reminders_enabled", True),
                    call_reminders=getattr(row, "call_reminders", True),
                    reminder_minutes=getattr(row, "reminder_minutes", 5),
                )
    except Exception:
        pass
    return {"status": "success", "message": f"Updated {module}: {', '.join(changed)}.", "data": {"id": row.id, **{field: getattr(row, field, None) for field in changed}}}


def _cancel_record_reminders(module: str, record_id: str) -> None:
    try:
        from core.scheduler.task_scheduler import scheduler
        scheduler.cancel_entity_jobs(module, record_id)
        prefixes = {module, f"{module}_event"}
        if module == "timeline":
            prefixes.update({"timeline_event", "routine"})
        for prefix in prefixes:
            for lead in (10080, 4320, 1440, 60, 30, 15, 5, 0):
                job_id = f"{prefix}_{record_id}_{lead}"
                if scheduler.scheduler.get_job(job_id):
                    scheduler.scheduler.remove_job(job_id)
    except Exception:
        pass

# ─── Title hygiene + fuzzy task lookup ───────────────────────────────────────

# Words that carry no identifying power when matching a task by name.
_TASK_STOPWORDS = {
    "the", "a", "an", "my", "our", "your", "his", "her", "and", "or", "of",
    "for", "to", "in", "on", "at", "by", "with", "from", "is", "are", "was",
    "be", "been", "this", "that", "these", "those", "it", "its", "i", "me",
    "we", "you", "please", "task", "tasks", "work", "thing", "things",
    "about", "into", "then", "than", "also", "just", "need", "needs", "want",
    "have", "has", "had", "will", "would", "can", "could", "should", "must",
}


def _clean_record_title(title: str | None) -> str:
    """Return a usable record title, or "" when the value is not one.

    A bare date/time expression ("Friday", "12th", "tomorrow at 5pm") is a
    DEADLINE, never a name. Writing it as a title is what created tasks called
    "Friday" — which then matched nothing when the user said
    "I have finished the DBMS assignment", so the timeline never showed it.
    """
    t = (title or "").strip()
    if not t:
        return ""
    try:
        from app.intelligence.canonical import is_temporal_phrase
    except Exception:  # pragma: no cover - defensive, canonical is stdlib-only
        return t
    try:
        return "" if is_temporal_phrase(t) else t
    except Exception:  # pragma: no cover
        return t


def normalize_domain_key(value: str | None) -> str:
    """Normalize a record name into a stable, user-scoped lookup key."""
    if value is None:
        return ""
    normalized = re.sub(r"[^a-z0-9]+", " ", str(value).strip().lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def find_duplicate_in_domain(module: str, name: str | None, rows: list[dict]) -> dict | None:
    """Shared duplicate lookup for AI and manual write paths."""
    if not module or not name:
        return None
    target_key = normalize_domain_key(name)
    if not target_key:
        return None
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_module = (row.get("module") or row.get("domain") or "").lower()
        if row_module and row_module != module.lower():
            continue
        for field in ("title", "name", "category", "item", "label"):
            if field in row and normalize_domain_key(str(row[field])) == target_key:
                return row
    return None


def emit_domain_sync_event(module: str, action: str, record_id: str | None = None, payload: dict | None = None) -> None:
    """Emit a normalized domain-change event AND push it to all open Flutter
    windows via the WebSocket broadcaster.

    This makes AI-driven mutations (chat/voice) behave identically to manual
    REST mutations: both now trigger an `extraction_complete` WebSocket event
    that the Flutter EventBusService converts into a ChatIntentBroadcaster
    emission → `_invalidateAll()` on every listening module screen.
    """
    import asyncio as _asyncio
    module_lower = (module or "unknown").lower()
    action_lower = (action or "update").lower()
    event = {
        "module": module_lower,
        "action": action_lower,
        "record_id": record_id,
        "payload": payload or {},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    logger.debug(f"[DOMAIN_SYNC] {event}")

    # ── Push to Flutter via existing WebSocket broadcaster ────────────────
    async def _push():
        try:
            from api.websocket import broadcast_domain_change
            user_id = (payload or {}).get("user_id")
            if not user_id and isinstance(payload, dict):
                user_id = payload.get("user_id")
            # broadcast_domain_change requires a user_id; fall back to
            # broadcasting to all connected clients when it is missing.
            if user_id:
                await broadcast_domain_change(
                    user_id, module_lower, action_lower, record_id,
                    (payload or {}).get("title") or (payload or {}).get("name")
                )
                if module_lower in ("bill", "bills"):
                    await broadcast_domain_change(
                        user_id, "expense", action_lower, record_id,
                        (payload or {}).get("title") or (payload or {}).get("name")
                    )
                elif module_lower in ("expense", "expenses"):
                    await broadcast_domain_change(
                        user_id, "bill", action_lower, record_id,
                        (payload or {}).get("title") or (payload or {}).get("name")
                    )
        except Exception as _e:
            logger.debug(f"[DOMAIN_SYNC] WebSocket push skipped: {_e}")

    try:
        try:
            loop = _asyncio.get_running_loop()
        except RuntimeError:
            loop = _asyncio.get_event_loop()
        if loop and loop.is_running():
            _asyncio.ensure_future(_push())
        elif loop:
            loop.run_until_complete(_push())
    except Exception as _e:
        logger.debug(f"[DOMAIN_SYNC] push loop error: {_e}")


async def purge_memory_for_record(
    user_id: str,
    domain: str,
    record_name: str,
    db: AsyncSession,
) -> None:
    """Remove stale AI memories that reference a deleted/updated record.

    Called from every REST endpoint that deletes or updates a structured
    record so the AI's long-term memory stays in sync with the database.

    Strategy:
    - Delete Memory rows whose `content` fuzzy-matches `<domain>+<name>`.
    - Remove the corresponding ChromaDB embedding so semantic search
      never resurfaces the stale fact.
    """
    if not record_name or not record_name.strip():
        return
    try:
        from sqlalchemy import or_ as _or
        name_lower = record_name.strip().lower()
        # Clean out generic filler words (tablet, pill, medicine, task, etc.) to get core entity token
        core_name = re.sub(
            r"\b(tablets?|pills?|capsules?|medicines?|medications?|reminders?|tasks?|bills?|expenses?|inventory|groceries)\b",
            "",
            name_lower,
            flags=re.IGNORECASE,
        ).strip(" ,.-")

        # Fetch candidate memory rows for this user
        rows = (
            await db.execute(
                select(Memory).where(
                    Memory.user_id == user_id,
                    Memory.type.in_(["medication", "task", "expense", "bill",
                                     "inventory", "shopping", "calendar",
                                     "habit", "fact", "pattern", domain]),
                )
            )
        ).scalars().all()

        stale_ids = []
        for mem in rows:
            content_lower = (mem.content or "").lower()
            matches = (name_lower in content_lower) or (len(core_name) >= 3 and core_name in content_lower)
            if matches:
                stale_ids.append(mem.id)
                await db.delete(mem)

        # Also clean any matching UserFact rows
        try:
            from models.database import UserFact
            uf_target = core_name if len(core_name) >= 3 else name_lower
            if len(uf_target) >= 3:
                uf_stmt = select(UserFact).where(
                    UserFact.user_id == user_id,
                    _or(
                        UserFact.fact_value.ilike(f"%{uf_target}%"),
                        UserFact.fact_key.ilike(f"%{uf_target}%"),
                    )
                )
                uf_rows = (await db.execute(uf_stmt)).scalars().all()
                for uf in uf_rows:
                    await db.delete(uf)
        except Exception as _ufe:
            logger.debug(f"[PURGE] UserFact cleanup skipped: {_ufe}")

        if stale_ids:
            await db.flush()
            # Also clean ChromaDB index references
            try:
                from models.database import SemanticMemoryIndex
                smi_rows = (
                    await db.execute(
                        select(SemanticMemoryIndex).where(
                            SemanticMemoryIndex.memory_id.in_(stale_ids)
                        )
                    )
                ).scalars().all()
                chroma_ids = [s.chroma_id for s in smi_rows]
                for s in smi_rows:
                    await db.delete(s)
                if chroma_ids:
                    try:
                        from core.memory.semantic_memory import get_chroma_collection
                        col = get_chroma_collection()
                        col.delete(ids=chroma_ids)
                    except Exception as _ce:
                        logger.debug(f"[PURGE] ChromaDB cleanup skipped: {_ce}")
            except Exception as _si:
                logger.debug(f"[PURGE] SemanticIndex cleanup skipped: {_si}")

            logger.info(
                f"[PURGE] Removed {len(stale_ids)} stale memory row(s) "
                f"for {domain}:'{record_name}' (user {user_id[:8]}...)"
            )
    except Exception as e:
        logger.warning(f"[PURGE] Memory purge failed (non-fatal): {e}")


async def _find_task_by_tokens(
    db: AsyncSession,
    user_id: str,
    title: str,
    open_only: bool = False,
):
    """Last-resort task lookup by significant words.

    Used only after the exact substring match failed, because the stored title
    often differs in wording from what the user says
    ("Submit DBMS assignment by Friday" vs "DBMS assignment").

    Returns a task ONLY when the search is unambiguous — an ambiguous lookup
    must never silently complete or edit an arbitrary row.
    """
    words = [
        w for w in re.findall(r"[a-z0-9]+", (title or "").lower())
        if len(w) >= 3 and w not in _TASK_STOPWORDS
    ]
    if not words:
        return None

    stmt = select(Task).where(Task.user_id == user_id)
    if open_only:
        stmt = stmt.where(Task.status != "completed")
    candidates = (await db.execute(stmt)).scalars().all()

    matches = [t for t in candidates if any(w in (t.title or "").lower() for w in words)]
    if len(matches) == 1:
        return matches[0]

    # Fall back to the most distinctive word (longest) — but only when it
    # narrows the field to exactly one row.
    for word in sorted(set(words), key=len, reverse=True):
        hits = [t for t in matches if word in (t.title or "").lower()]
        if len(hits) == 1:
            return hits[0]
    return None



# ─── Tasks ──────────────────────────────────────────────────────────────────
async def _process_task(action: str, entities: dict, user_id: str, db: AsyncSession, skip_duplicate_check: bool = False) -> dict:
    title = _clean_record_title(entities.get("title") or entities.get("name") or "")
    date_str = entities.get("date") or entities.get("due_date")
    time_str = entities.get("time")

    # 1. Extract embedded time from date_str if time_str was not explicitly passed
    extracted_t = None
    if date_str:
        from core.memory.task_manager import resolve_time_from_text
        extracted_t = resolve_time_from_text(str(date_str))
        if extracted_t and not time_str:
            time_str = extracted_t
            # Remove the time portion from date_str
            date_str = re.sub(r"\b\d{1,2}(?::\d{2})?\s*(?:[ap]\.?m\.?)\b", "", str(date_str), flags=re.I)
            date_str = re.sub(r"\b(?:by|at|before|due(?:\s+on)?|until)\s+", "", str(date_str), flags=re.I).strip(" ,.-")

    # 2. Normalize date if relative
    normalized_date = None
    if date_str:
        try:
            from app.intelligence.temporal_parser import normalize_date
            normalized_date = normalize_date(str(date_str))
            if normalized_date:
                date_str = normalized_date
        except Exception:
            pass

    # 3. Normalize time if present
    if time_str:
        try:
            from app.intelligence.temporal_parser import normalize_time
            norm_t = normalize_time(str(time_str))
            if norm_t:
                time_str = norm_t
        except Exception:
            pass
    elif action == "create":
        # Default to 06:00 only for create if no time is specified
        time_str = "06:00"

    datetime_str = None
    if date_str:
        t_component = time_str or "06:00"
        datetime_str = f"{date_str} {t_component}"
    else:
        # Default to 6:00 AM: today if before 6 AM local time, else tomorrow
        zone = ZoneInfo("Asia/Kolkata")
        now_local = datetime.now(zone)
        target_date = now_local.date()
        if now_local.hour >= 6:
            target_date += timedelta(days=1)
        target_local = datetime.combine(target_date, datetime.min.time().replace(hour=6, minute=0), tzinfo=zone)
        dt = target_local.astimezone(timezone.utc).replace(tzinfo=None)
        datetime_str = dt.strftime("%Y-%m-%d %H:%M:%S")

    dt = _safe_parse_dt(datetime_str) if datetime_str else None

    if action == "create":
        # A task without a real name is untrackable, and a date is not a name.
        # Ask instead of writing an unusable row (the old code happily stored
        # a task called "Friday").
        if not title:
            return {
                "status": "error",
                "message": "I need the task name to save that — what is the task?",
            }

        # Duplicate check: check if task with similar title exists for the same day
        if title and not skip_duplicate_check:
            stmt = select(Task).where(Task.user_id == user_id, Task.title.ilike(f"%{title}%"), Task.status != "completed")
            existing = (await db.execute(stmt)).scalars().first()
            if existing:
                return {
                    "status": "pending_confirmation",
                    "message": f"I already have a task similar to '{existing.title}'. Do you want me to update it instead of creating a new one?"
                }
        
        u_obj = await db.get(User, user_id)
        user_def_chan = getattr(u_obj, "default_reminder_channel", "both") or "both"
        explicit_chan = entities.get("channel") or entities.get("reminder_channel")
        if not explicit_chan and entities.get("call_reminders") is True:
            explicit_chan = "call"
        final_chan = explicit_chan or user_def_chan
        call_rem = final_chan in ("call", "both")

        is_rec = bool(entities.get("is_recurring") or entities.get("recurring"))
        rec_rule = entities.get("recurrence_rule") or entities.get("recurrence") or ("daily" if is_rec else None)
        task = Task(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=title,
            deadline=dt,
            priority=entities.get("priority", "medium"),
            status="pending",
            is_recurring=is_rec,
            recurrence_rule=rec_rule,
            reminders_enabled=True,
            call_reminders=call_rem,
            reminder_channel=final_chan,
            reminder_minutes=int(entities.get("reminder_minutes", 5)),
        )
        db.add(task)

        # If recurring, also create a routine TimelineEvent so it is guaranteed to show on the timeline
        if is_rec and dt:
            te = TimelineEvent(
                id=str(uuid.uuid4()),
                user_id=user_id,
                title=task.title,
                type="routine",
                recurrence=rec_rule or "daily",
                start_time=dt,
                related_task_id=task.id,
                reminders_enabled=task.reminders_enabled,
                call_reminders=task.call_reminders,
                reminder_channel=final_chan,
                reminder_minutes=task.reminder_minutes,
            )
            db.add(te)
        
        if dt:
            from core.scheduler.task_scheduler import scheduler
            scheduler.schedule_unified_reminders(
                module="task",
                item_id=task.id,
                title=task.title,
                trigger_time=dt,
                user_id=user_id,
                reminders_enabled=task.reminders_enabled,
                call_reminders=task.call_reminders,
                reminder_minutes=task.reminder_minutes,
                reminder_channel=final_chan,
            )
            first = dt - timedelta(hours=24)
            if first > datetime.utcnow():
                await _add_user_reminder_row(db, user_id, f"Task due: {task.title}", "reminder_calls", first)
                
        return {"status": "success", "message": f"Created task '{title}'", "data": {"title": task.title, "deadline": task.deadline.isoformat() if task.deadline else None, "status": task.status}}

    elif action == "update":
        task = None
        if title and title.lower() not in ("module", "that", "it", "this", "the task", "the record"):
            stmt = select(Task).where(Task.user_id == user_id, Task.title.ilike(f"%{title}%")).order_by(Task.created_at.desc())
            task = (await db.execute(stmt)).scalars().first()
            if not task:
                task = await _find_task_by_tokens(db, user_id, title)
        
        if not task:
            return {"status": "error", "message": f"Could not find a task matching '{title}' to update."}
        
        if "date" in entities or "due_date" in entities or "time" in entities:
            if date_str and not entities.get("time") and not extracted_t and task.deadline:
                # User changed only the date: preserve the task's existing deadline time
                existing_time_str = task.deadline.strftime("%H:%M")
                dt = _safe_parse_dt(f"{date_str} {existing_time_str}") or dt
            if dt:
                task.deadline = dt
                # Also keep any linked TimelineEvent synchronized
                try:
                    stmt_te = select(TimelineEvent).where(TimelineEvent.related_task_id == task.id)
                    linked_te = (await db.execute(stmt_te)).scalars().first()
                    if linked_te:
                        linked_te.start_time = dt
                except Exception:
                    pass
        if "reminder_minutes" in entities:
            task.reminder_minutes = max(0, int(entities["reminder_minutes"]))
        if dt or "reminder_minutes" in entities:
            if task.deadline:
                from core.scheduler.task_scheduler import scheduler
                scheduler.schedule_unified_reminders(
                    module="task",
                    item_id=task.id,
                    title=task.title,
                    trigger_time=task.deadline,
                    user_id=user_id,
                    reminders_enabled=task.reminders_enabled,
                    call_reminders=task.call_reminders,
                    reminder_minutes=task.reminder_minutes
                )
                first = task.deadline - timedelta(hours=24)
                if first > datetime.utcnow():
                    await _add_user_reminder_row(db, user_id, f"Task due: {task.title}", "reminder_calls", first)
                
        if "status" in entities: task.status = entities["status"]
        if "priority" in entities: task.priority = entities["priority"]
        if "new_title" in entities and entities["new_title"]:
            task.title = str(entities["new_title"]).strip()
        elif "new_name" in entities and entities["new_name"]:
            task.title = str(entities["new_name"]).strip()

        if not any(key in entities for key in ("date", "due_date", "time", "status", "priority", "new_title", "new_name", "name", "reminder_minutes")):
            return {"status": "error", "message": "I couldn't find a task change to apply."}
        
        return {"status": "success", "message": f"Updated task '{task.title}'", "data": {"title": task.title, "deadline": task.deadline.isoformat() if task.deadline else None, "status": task.status}}

    elif action == "delete":
        if not entities:
            from sqlalchemy import delete
            await db.execute(delete(Task).where(Task.user_id == user_id))
            try:
                await purge_memory_for_record(user_id, "task", "", db)
            except Exception:
                pass
            return {"status": "success", "message": "Deleted all tasks."}
            
        task = None
        if title and title.lower() not in ("module", "that", "it", "this", "delete that", "cancel that", "the record", "delete the record i just mentioned"):
            stmt = select(Task).where(Task.user_id == user_id, Task.title.ilike(f"%{title}%")).order_by(Task.created_at.desc())
            task = (await db.execute(stmt)).scalars().first()
            if not task:
                task = await _find_task_by_tokens(db, user_id, title)

        if not task:
            return {"status": "error", "message": f"Could not find a task matching '{title}' to delete."}
        del_id = task.id
        del_title = task.title
        await db.delete(task)
        try:
            await purge_memory_for_record(user_id, "task", del_title, db)
        except Exception as _pe:
            logger.debug(f"[DOMAIN] task delete memory purge skipped: {_pe}")
        return {"status": "success", "message": f"Deleted task '{del_title}'", "data": {"id": del_id, "title": del_title}}

    elif action == "read":
        stmt = select(Task).where(Task.user_id == user_id, Task.status != "completed")
        if title:
            filtered = stmt.where(Task.title.ilike(f"%{title}%"))
            found = (await db.execute(
                filtered.order_by(Task.deadline.asc().nulls_last()).limit(10)
            )).scalars().all()
            if found:
                data = [
                    {"title": t.title, "deadline": t.deadline.isoformat() if t.deadline else None,
                     "priority": t.priority, "status": t.status}
                    for t in found
                ]
                return {"status": "success", "data": data, "message": f"Found {len(found)} matching tasks."}
            # The filter matched nothing (e.g. "I have so many tasks to do
            # today" yields the synthesised name "Tasks for Today"). Answer with
            # the real open list instead of a dead end.
        stmt = stmt.order_by(Task.deadline.asc().nulls_last()).limit(10)
        tasks = (await db.execute(stmt)).scalars().all()
        if not tasks:
            return {"status": "success", "data": [], "message": "You have no pending tasks."}

        data = [{"title": t.title, "deadline": t.deadline.isoformat() if t.deadline else None, "priority": t.priority, "status": t.status} for t in tasks]
        return {"status": "success", "data": data, "message": f"You have {len(tasks)} pending task(s)."}

    elif action == "mark_done":
        # "I have finished the DBMS assignment" / "the homework is done".
        # Without this branch the whole completion path fell through to
        # "Unknown action", so finished work stayed active forever and the
        # timeline never reflected it.
        open_stmt = select(Task).where(Task.user_id == user_id, Task.status != "completed")

        if title:
            stmt = open_stmt.where(Task.title.ilike(f"%{title}%")).order_by(
                Task.deadline.asc().nulls_last(), Task.created_at.desc()
            )
            task = (await db.execute(stmt)).scalars().first()
            if not task:
                # The stored title rarely matches word-for-word
                # ("I finished the DBMS assignment"). Try the unambiguous
                # token match, which refuses to guess when >1 open task fits.
                task = await _find_task_by_tokens(db, user_id, title, open_only=True)
            if not task:
                return {
                    "status": "error",
                    "message": f"Could not find an open task matching '{title}' to mark as completed.",
                }
        else:
            # No task named. This is only safe to act on when EXACTLY ONE task
            # is open — otherwise ROSE would silently complete an arbitrary
            # item ("I finished it" with three open tasks). Ask instead.
            candidates = (await db.execute(
                open_stmt.order_by(Task.deadline.asc().nulls_last(), Task.created_at.desc())
            )).scalars().all()
            if not candidates:
                return {
                    "status": "error",
                    "message": "You have no open tasks to mark as completed.",
                }
            if len(candidates) > 1:
                names = ", ".join(t.title for t in candidates[:5])
                return {
                    "status": "error",
                    "message": f"Which task did you finish? You have: {names}",
                }
            task = candidates[0]

        task.status = "completed"
        task.completed_at = datetime.utcnow()
        task.progress = 100

        # Cancel the pending reminder calls for this task (24h / 1h / 5m jobs).
        try:
            from core.scheduler.task_scheduler import scheduler
            for minutes in (24 * 60, 60, 30, 15, 5):
                job_id = f"task_{task.id}_{minutes}"
                if scheduler.scheduler.get_job(job_id):
                    scheduler.scheduler.remove_job(job_id)
        except Exception as e:
            logger.debug(f"[DOMAIN] Could not cancel reminder jobs for task {task.id}: {e}")

        # Link the completion back to the timeline as a done entry, so the user
        # can SEE the finished work on the day's timeline instead of it
        # silently vanishing.
        try:
            done_evt = TimelineEvent(
                id=str(uuid.uuid4()),
                user_id=user_id,
                title=f"{task.title} (completed)",
                type="task_done",
                recurrence=None,
                start_time=task.completed_at,
                status="completed",
                related_task_id=task.id,
                reminders_enabled=False,
                call_reminders=False,
            )
            db.add(done_evt)
        except Exception as e:
            logger.debug(f"[DOMAIN] Could not write timeline completion entry: {e}")

        return {
            "status": "success",
            "message": f"Marked task '{task.title}' as completed.",
            "data": {
                "title": task.title,
                "status": task.status,
                "completed_at": task.completed_at.isoformat() if task.completed_at else None,
            },
        }

    return {"status": "error", "message": "Unknown action"}

# ─── Category and Date Helpers ──────────────────────────────────────────────

def _resolve_expense_category(name_or_text: str) -> str:
    if not name_or_text:
        return "Other"
    txt = name_or_text.strip().lower()
    mapping = {
        "Food and dining": ["lunch", "dinner", "breakfast", "meal", "food", "snacks", "snack", "coffee", "tea", "restaurant", "cafe", "pizza", "burger", "swiggy", "zomato", "eat", "biryani", "canteen"],
        "Groceries": ["grocery", "groceries", "vegetable", "vegetables", "fruit", "fruits", "milk", "oil", "rice", "dal", "flour", "egg", "eggs", "bread", "supermarket", "provision", "provisions"],
        "Transport": ["petrol", "fuel", "diesel", "auto", "cab", "taxi", "uber", "ola", "bus", "train", "metro", "flight", "transport", "travel", "fare", "ride", "parking", "toll"],
        "Electricity": ["electricity", "power", "current", "kseb", "electric"],
        "Water": ["water", "water authority", "water bill"],
        "Internet": ["internet", "wifi", "broadband", "fiber", "jio fiber", "airtel xstream", "act fiber"],
        "Mobile": ["mobile", "phone", "recharge", "phone bill", "jio", "airtel", "vi", "bsnl"],
        "Housing": ["rent", "house rent", "room rent", "flat", "apartment", "maintenance fee", "housing"],
        "Education": ["tuition", "school", "college", "course", "fees", "fee", "books", "stationery", "exam"],
        "Healthcare": ["medicine", "pharmacy", "medical", "doctor", "clinic", "hospital", "tablet", "test", "checkup", "health"],
        "Shopping": ["shopping", "clothes", "dress", "shirt", "pants", "shoes", "bag", "amazon", "flipkart", "bought"],
        "Entertainment": ["movie", "cinema", "theatre", "netflix", "prime", "spotify", "hotstar", "game", "party", "concert", "outing"],
        "Personal care": ["salon", "haircut", "spa", "cosmetics", "grooming", "barber"],
        "Household": ["repair", "plumber", "electrician", "appliance", "cleaning", "furnishing"],
        "Travel": ["hotel", "resort", "vacation", "trip", "flight ticket", "train ticket", "tour"],
        "Insurance": ["insurance", "lic", "premium", "policy"],
        "Loan": ["loan", "emi"],
    }
    for cat, kws in mapping.items():
        for kw in kws:
            if re.search(r"\b" + re.escape(kw) + r"\b", txt):
                return cat
    for cat in mapping.keys():
        if cat.lower() in txt or txt in cat.lower():
            return cat
    return "Other"


def _parse_expense_date(entities: dict, raw_user_text: str = "") -> datetime:
    """Parse transaction date with support for 'today', 'yesterday', 'last week', etc."""
    now = datetime.utcnow()
    explicit_date = entities.get("date") or entities.get("spent_at") or entities.get("transaction_date")
    if explicit_date:
        if isinstance(explicit_date, datetime):
            return explicit_date
        parsed = _safe_parse_dt(str(explicit_date))
        if parsed:
            return parsed

    text = f"{raw_user_text} {explicit_date or ''}".lower()
    if re.search(r"\byesterday\b|\binnale\b", text):
        return now - timedelta(days=1)
    if re.search(r"\bday before yesterday\b", text):
        return now - timedelta(days=2)
    if re.search(r"\blast\s+week\b", text):
        return now - timedelta(days=7)
    
    weekdays = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
    m_day = re.search(r"\blast\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", text)
    if m_day:
        target_wd = weekdays[m_day.group(1)]
        current_wd = now.weekday()
        days_back = (current_wd - target_wd) % 7
        if days_back == 0:
            days_back = 7
        return now - timedelta(days=days_back)
        
    return now


# ─── Expenses ───────────────────────────────────────────────────────────────
async def _process_expense(action: str, entities: dict, user_id: str, db: AsyncSession, raw_user_text: str = "") -> dict:
    if "budget" in entities or entities.get("is_budget"):
        return await _process_budget(action, entities, user_id, db)
        
    amount = float(entities.get("amount", 0))
    raw_cat = entities.get("category") or entities.get("description") or ""
    category = _resolve_expense_category(str(raw_cat))
    description = (entities.get("description") or entities.get("category") or category).strip()
    
    if action == "create":
        if amount <= 0:
            return {"status": "error", "message": "Please tell me the expense amount before I record it."}

        spent_at = _parse_expense_date(entities, raw_user_text)
        idempotency_key = entities.get("idempotency_key")
        linked_bill_id = entities.get("linked_bill_id")
        linked_payment_id = entities.get("linked_payment_id")
        payment_method = entities.get("payment_method")

        # Check duplicate resolution
        resolution = await RecordResolver.resolve_expense(
            db=db,
            user_id=user_id,
            amount=amount,
            description=description,
            category=category,
            idempotency_key=idempotency_key,
            linked_bill_id=linked_bill_id,
            linked_payment_id=linked_payment_id,
            date=spent_at,
        )

        if resolution.status == "duplicate" and resolution.existing_record:
            existing = resolution.existing_record
            return {
                "status": "success",
                "message": resolution.message or f"Expense of ₹{amount:,.0f} for {category} is already recorded.",
                "data": {
                    "id": existing.id,
                    "amount": existing.amount,
                    "category": existing.category,
                    "description": existing.description,
                    "date": existing.date.isoformat() if existing.date else None,
                    "status": "already_exists",
                }
            }

        expense = Expense(
            id=str(uuid.uuid4()),
            user_id=user_id,
            amount=round(amount, 2),
            currency="INR",
            category=category,
            description=description,
            date=spent_at,
            payment_method=payment_method,
            linked_bill_id=linked_bill_id,
            linked_payment_id=linked_payment_id,
            idempotency_key=idempotency_key,
            source="chat",
        )
        db.add(expense)

        # Check Daily Budget Limit
        daily_alert = ""
        now = datetime.utcnow()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today_str = now.strftime("%Y-%m-%d")
        d_stmt = select(DailyBudget).where(
            DailyBudget.user_id == user_id,
            or_(DailyBudget.date == today_str, DailyBudget.date == "DEFAULT")
        ).order_by(DailyBudget.date.desc())
        daily_b = (await db.execute(d_stmt)).scalars().first()

        if daily_b and daily_b.amount > 0:
            # Sum today's expenses
            todays_expenses_stmt = select(Expense).where(Expense.user_id == user_id, Expense.date >= today_start)
            todays_expenses = (await db.execute(todays_expenses_stmt)).scalars().all()
            today_spent = sum(e.amount for e in todays_expenses) + expense.amount
            if today_spent > daily_b.amount:
                daily_alert = f" ⚠️ [Warning: Today's spending has reached ₹{today_spent:,.0f}, exceeding your daily limit of ₹{daily_b.amount:,.0f}!]"
            elif today_spent >= daily_b.amount * (daily_b.warning_threshold or 0.8):
                daily_alert = f" ⚠️ [Alert: You have reached {int(today_spent/daily_b.amount*100)}% of today's spending limit (₹{today_spent:,.0f} / ₹{daily_b.amount:,.0f}).]"

        date_label = "today" if spent_at.date() == now.date() else spent_at.strftime("%d %b")
        return {
            "status": "success",
            "message": f"Recorded expense of ₹{amount:,.0f} for {category} ({date_label}).{daily_alert}",
            "warning": daily_alert.strip() if daily_alert else None,
            "data": {
                "id": expense.id,
                "category": expense.category,
                "amount": expense.amount,
                "description": expense.description,
                "date": expense.date.isoformat(),
                "warning": daily_alert.strip() if daily_alert else None,
            }
        }
        
    elif action == "update" or action == "delete":
        if action == "delete" and not entities:
            from sqlalchemy import delete
            await db.execute(delete(Expense).where(Expense.user_id == user_id))
            return {"status": "success", "message": "Deleted all expenses."}

        stmt = select(Expense).where(Expense.user_id == user_id)
        if entities.get("id"):
            stmt = stmt.where(Expense.id == entities["id"])
        elif category and category != "Other":
            stmt = stmt.where(or_(Expense.category.ilike(f"%{category}%"), Expense.description.ilike(f"%{category}%")))
        if amount > 0:
            stmt = stmt.where(Expense.amount == amount)
            
        stmt = stmt.order_by(Expense.date.desc())
        exp = (await db.execute(stmt)).scalars().first()
        if not exp:
            if action == "update":
                return {"status": "error", "message": f"Could not find an expense for '{category or 'that item'}' to update."}
            return {"status": "error", "message": f"Could not find matching expense for '{category}'."}
            
        if action == "delete":
            deleted_cat = exp.category
            deleted_amt = exp.amount
            await db.delete(exp)
            return {"status": "success", "message": f"Deleted expense of ₹{deleted_amt:,.0f} for {deleted_cat}."}
        else:
            changed = False
            new_amount = entities.get("new_amount") or entities.get("amount")
            if new_amount and float(new_amount) > 0:
                exp.amount = round(float(new_amount), 2)
                changed = True
            if entities.get("new_category"):
                exp.category = _resolve_expense_category(str(entities["new_category"]))
                changed = True
            elif entities.get("category") and entities.get("category") != exp.category:
                exp.category = _resolve_expense_category(str(entities["category"]))
                changed = True
            if "description" in entities:
                exp.description = str(entities["description"]).strip()
                changed = True
            if entities.get("date") or entities.get("spent_at"):
                exp.date = _parse_expense_date(entities, raw_user_text)
                changed = True

            exp.updated_at = datetime.utcnow()
            if not changed:
                return {"status": "error", "message": "I couldn't find an expense change to apply."}
            return {
                "status": "success",
                "message": f"Updated expense to ₹{exp.amount:,.0f} for {exp.category}.",
                "data": {"id": exp.id, "category": exp.category, "amount": exp.amount, "description": exp.description, "date": exp.date.isoformat()}
            }
            
    elif action == "read":
        stmt = select(Expense).where(Expense.user_id == user_id)
        now = datetime.utcnow()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        month_str = now.strftime("%Y-%m")
        month_start = today_start.replace(day=1)

        time_frame = entities.get("time_frame") or entities.get("filter")
        if time_frame == "today" or "today" in str(raw_user_text).lower():
            stmt = stmt.where(Expense.date >= today_start)
        elif time_frame == "yesterday" or "yesterday" in str(raw_user_text).lower():
            yesterday_start = today_start - timedelta(days=1)
            stmt = stmt.where(Expense.date >= yesterday_start, Expense.date < today_start)
        elif time_frame == "month" or "this month" in str(raw_user_text).lower():
            stmt = stmt.where(Expense.date >= month_start)
        elif entities.get("month"):
            target_month = str(entities["month"]).strip()
            # Handle "October" -> YYYY-10
            import calendar as _cal
            month_names = {name.lower(): num for num, name in enumerate(_cal.month_name) if name}
            if target_month.lower() in month_names:
                m_num = month_names[target_month.lower()]
                target_month = f"{now.year}-{m_num:02d}"
            stmt = stmt.where(Expense.date.like(f"{target_month}%"))

        if category and category != "Other":
            stmt = stmt.where(or_(Expense.category.ilike(f"%{category}%"), Expense.description.ilike(f"%{category}%")))
        if entities.get("min_amount"):
            stmt = stmt.where(Expense.amount >= float(entities["min_amount"]))
            
        if entities.get("biggest") or "biggest" in str(raw_user_text).lower() or "largest" in str(raw_user_text).lower():
            stmt = stmt.order_by(Expense.amount.desc()).limit(1)
        else:
            stmt = stmt.order_by(Expense.date.desc()).limit(50)

        exps = (await db.execute(stmt)).scalars().all()
        if not exps:
            return {"status": "success", "data": [], "message": "No matching expenses found."}
            
        total_sum = round(sum(e.amount for e in exps), 2)
        data = [{
            "id": e.id,
            "category": e.category,
            "amount": e.amount,
            "description": e.description,
            "date": e.date.isoformat(),
            "linked_bill_id": e.linked_bill_id,
        } for e in exps]

        if entities.get("biggest") or "biggest" in str(raw_user_text).lower():
            top = exps[0]
            return {
                "status": "success",
                "data": data,
                "message": f"Your biggest expense this month is ₹{top.amount:,.0f} on {top.category} ({top.description}) on {top.date.strftime('%d %b')}.",
            }

        return {
            "status": "success",
            "data": data,
            "message": f"Found {len(exps)} expense(s) totaling ₹{total_sum:,.0f}.",
        }

    return {"status": "error", "message": "Unknown action"}


# ─── Budgets (Monthly & Daily) ──────────────────────────────────────────────
async def _process_budget(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    now = datetime.utcnow()
    month_key = entities.get("month") or now.strftime("%Y-%m")
    # Resolve month names like "November" -> "2026-11"
    import calendar as _cal
    month_names = {name.lower(): num for num, name in enumerate(_cal.month_name) if name}
    if month_key.lower() in month_names:
        m_num = month_names[month_key.lower()]
        month_key = f"{now.year}-{m_num:02d}"

    category = entities.get("category") or "All"
    if category != "All":
        category = _resolve_expense_category(category)
        
    budget_type = entities.get("budget_type") or ("daily" if ("daily" in str(entities) or "day" in str(entities) or "limit" in str(entities)) else "monthly")
    amount = float(entities.get("budget") or entities.get("amount") or 0.0)
    is_relative = bool(entities.get("is_relative") or entities.get("delta"))

    if action in ("create", "update", "set"):
        if budget_type == "daily":
            target_date = entities.get("date") or "DEFAULT"
            if target_date == "today":
                target_date = now.strftime("%Y-%m-%d")
            elif target_date == "tomorrow":
                target_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")

            stmt = select(DailyBudget).where(
                DailyBudget.user_id == user_id,
                DailyBudget.date == target_date,
                DailyBudget.category == category
            )
            daily_b = (await db.execute(stmt)).scalars().first()
            if is_relative and daily_b:
                amount = daily_b.amount + amount

            if daily_b:
                daily_b.amount = round(amount, 2)
                daily_b.updated_at = now
                if entities.get("warning_threshold"):
                    daily_b.warning_threshold = float(entities["warning_threshold"])
                msg = f"Updated daily budget for {category} to ₹{amount:,.0f}."
            else:
                daily_b = DailyBudget(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    date=target_date,
                    category=category,
                    amount=round(amount, 2),
                    warning_threshold=float(entities.get("warning_threshold", 0.8)),
                )
                db.add(daily_b)
                msg = f"Set daily budget for {category} to ₹{amount:,.0f}."

            return {
                "status": "success",
                "message": msg,
                "data": {"category": daily_b.category, "amount": daily_b.amount, "type": "daily", "date": target_date}
            }

        else:
            # Monthly budget
            stmt = select(MonthlyBudget).where(
                MonthlyBudget.user_id == user_id,
                MonthlyBudget.month == month_key,
                MonthlyBudget.category == category
            )
            monthly_b = (await db.execute(stmt)).scalars().first()
            if is_relative and monthly_b:
                amount = monthly_b.amount + amount

            if monthly_b:
                monthly_b.amount = round(amount, 2)
                monthly_b.updated_at = now
                msg = f"Updated monthly budget for {category} ({month_key}) to ₹{amount:,.0f}."
            else:
                monthly_b = MonthlyBudget(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    month=month_key,
                    category=category,
                    amount=round(amount, 2),
                    warning_threshold=float(entities.get("warning_threshold", 0.8)),
                )
                db.add(monthly_b)
                msg = f"Set monthly budget for {category} ({month_key}) to ₹{amount:,.0f}."

            return {
                "status": "success",
                "message": msg,
                "data": {"category": monthly_b.category, "amount": monthly_b.amount, "type": "monthly", "month": month_key}
            }

    elif action == "read":
        # Query budget and compare against actual spending
        if budget_type == "daily":
            today_str = now.strftime("%Y-%m-%d")
            stmt = select(DailyBudget).where(
                DailyBudget.user_id == user_id,
                or_(DailyBudget.date == today_str, DailyBudget.date == "DEFAULT")
            ).order_by(DailyBudget.date.desc())
            daily_b = (await db.execute(stmt)).scalars().first()

            today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            exp_stmt = select(Expense).where(Expense.user_id == user_id, Expense.date >= today_start)
            if category != "All":
                exp_stmt = exp_stmt.where(Expense.category == category)
            todays_expenses = (await db.execute(exp_stmt)).scalars().all()
            today_spent = round(sum(e.amount for e in todays_expenses), 2)

            if not daily_b:
                # Derive from monthly budget if available
                m_stmt = select(MonthlyBudget).where(MonthlyBudget.user_id == user_id, MonthlyBudget.month == month_key, MonthlyBudget.category == category)
                m_b = (await db.execute(m_stmt)).scalars().first()
                if m_b and m_b.amount > 0:
                    _, days_in_m = _cal.monthrange(now.year, now.month)
                    daily_limit = round(m_b.amount / days_in_m, 2)
                else:
                    return {
                        "status": "success",
                        "data": {"today_spent": today_spent},
                        "message": f"You have spent ₹{today_spent:,.0f} today. No daily budget is currently set.",
                    }
            else:
                daily_limit = daily_b.amount

            remaining = round(daily_limit - today_spent, 2)
            pct = round((today_spent / daily_limit) * 100, 1) if daily_limit > 0 else 0.0

            if today_spent > daily_limit:
                msg = f"⚠️ You have exceeded today's spending limit! Spent: ₹{today_spent:,.0f}, Limit: ₹{daily_limit:,.0f} (₹{today_spent - daily_limit:,.0f} over budget, {pct}% used)."
            else:
                msg = f"Your daily budget is ₹{daily_limit:,.0f}. You have spent ₹{today_spent:,.0f} today and have ₹{remaining:,.0f} remaining ({pct}% used)."

            return {
                "status": "success",
                "data": {
                    "daily_budget": daily_limit,
                    "today_spent": today_spent,
                    "remaining": remaining,
                    "percentage_used": pct,
                    "over_budget": today_spent > daily_limit,
                },
                "message": msg,
            }

        else:
            # Query monthly budget vs actual spending
            stmt = select(MonthlyBudget).where(
                MonthlyBudget.user_id == user_id,
                MonthlyBudget.month == month_key,
                MonthlyBudget.category == category
            )
            monthly_b = (await db.execute(stmt)).scalars().first()

            month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            exp_stmt = select(Expense).where(Expense.user_id == user_id, Expense.date >= month_start)
            if category != "All":
                exp_stmt = exp_stmt.where(Expense.category == category)
            expenses = (await db.execute(exp_stmt)).scalars().all()
            actual_spent = round(sum(e.amount for e in expenses), 2)

            if not monthly_b:
                return {
                    "status": "success",
                    "data": {"actual_spent": actual_spent, "month": month_key},
                    "message": f"You have spent ₹{actual_spent:,.0f} in {month_key}. No monthly budget is set for {category}.",
                }

            remaining = round(monthly_b.amount - actual_spent, 2)
            pct = round((actual_spent / monthly_b.amount) * 100, 1) if monthly_b.amount > 0 else 0.0

            if actual_spent > monthly_b.amount:
                msg = f"⚠️ You have exceeded your {month_key} monthly budget! Budget: ₹{monthly_b.amount:,.0f}, Spent: ₹{actual_spent:,.0f} (₹{actual_spent - monthly_b.amount:,.0f} over budget, {pct}% used)."
            else:
                msg = f"Your monthly budget for {month_key} is ₹{monthly_b.amount:,.0f}. You have spent ₹{actual_spent:,.0f} and have ₹{remaining:,.0f} remaining ({pct}% used)."

            return {
                "status": "success",
                "data": {
                    "budget": monthly_b.amount,
                    "actual_spent": actual_spent,
                    "remaining": remaining,
                    "percentage_used": pct,
                    "over_budget": actual_spent > monthly_b.amount,
                },
                "message": msg,
            }

    elif action == "delete":
        if budget_type == "daily":
            stmt = select(DailyBudget).where(DailyBudget.user_id == user_id, DailyBudget.category == category)
            b = (await db.execute(stmt)).scalars().first()
            if b:
                await db.delete(b)
                return {"status": "success", "message": f"Deleted daily budget for {category}."}
        else:
            stmt = select(MonthlyBudget).where(MonthlyBudget.user_id == user_id, MonthlyBudget.month == month_key, MonthlyBudget.category == category)
            b = (await db.execute(stmt)).scalars().first()
            if b:
                await db.delete(b)
                return {"status": "success", "message": f"Deleted monthly budget for {category} ({month_key})."}
        return {"status": "error", "message": "No matching budget found."}

    return {"status": "error", "message": "Unknown budget action"}


# ─── Bills & Payments ───────────────────────────────────────────────────────
async def _process_bill(action: str, entities: dict, user_id: str, db: AsyncSession, skip_duplicate_check: bool = False, raw_user_text: str = "") -> dict:
    name = (entities.get("name") or str(entities.get("title") or "")).strip().title()
    _check_name = name.lower()

    # Guard: Birthdays, anniversaries, meetings, appointments are NEVER bills
    if any(k in _check_name for k in ("birthday", "anniversary", "wedding", "appointment", "meeting", "class", "exam", "party", "trip", "flight")):
        logger.warning(f"[BILL] Rerouting non-bill item '{name}' to calendar")
        cal_entities = dict(entities)
        cal_entities["title"] = name
        cal_entities["type"] = "birthday" if "birthday" in _check_name else "event"
        return await _process_calendar(action, cal_entities, user_id, db)

    amount_val = entities.get("amount") or entities.get("quantity") or 0.0
    try:
        amount = round(float(amount_val), 2)
    except Exception:
        amount = 0.0

    if action == "read":
        # Query bill payment history or bills list
        if "history" in str(raw_user_text).lower() or entities.get("history"):
            # Return payment history for this bill
            stmt = select(Bill).where(Bill.user_id == user_id)
            if name:
                stmt = stmt.where(Bill.name.ilike(f"%{name}%"))
            bills = (await db.execute(stmt)).scalars().all()
            if not bills:
                return {"status": "success", "data": [], "message": f"No bills found matching '{name}'."}

            b_ids = [b.id for b in bills]
            payments = (await db.execute(
                select(BillPayment).where(BillPayment.bill_id.in_(b_ids)).order_by(BillPayment.payment_date.desc())
            )).scalars().all()

            if not payments:
                return {"status": "success", "data": [], "message": f"No payment history recorded for '{bills[0].name}'."}

            data = [{
                "id": p.id,
                "bill_name": bills[0].name,
                "amount": p.amount,
                "payment_date": p.payment_date.isoformat(),
                "linked_expense_id": p.linked_expense_id,
                "status": p.status,
            } for p in payments]
            total_paid = sum(p.amount for p in payments)
            return {
                "status": "success",
                "data": data,
                "message": f"Found {len(payments)} payment(s) for '{bills[0].name}' totaling ₹{total_paid:,.0f}."
            }

        stmt = select(Bill).where(Bill.user_id == user_id)
        now = datetime.utcnow()
        due_filter = entities.get("due_filter") or entities.get("filter")
        
        if due_filter == "next_7_days" or "seven days" in str(raw_user_text).lower() or "this week" in str(raw_user_text).lower():
            in_7_days = now + timedelta(days=7)
            stmt = stmt.where(Bill.due_date >= now - timedelta(days=1), Bill.due_date <= in_7_days)
        elif due_filter == "next_month" or "next month" in str(raw_user_text).lower():
            import calendar as _cal
            next_m = now.month + 1
            next_y = now.year
            if next_m > 12:
                next_m = 1
                next_y += 1
            _, max_d = _cal.monthrange(next_y, next_m)
            m_start = datetime(next_y, next_m, 1)
            m_end = datetime(next_y, next_m, max_d, 23, 59, 59)
            stmt = stmt.where(Bill.due_date >= m_start, Bill.due_date <= m_end)
        elif entities.get("status") in ("pending", "unpaid") or "pending" in str(raw_user_text).lower() or "unpaid" in str(raw_user_text).lower():
            stmt = stmt.where(Bill.is_paid == False)
        elif entities.get("status") == "paid":
            stmt = stmt.where(Bill.is_paid == True)

        if name:
            stmt = stmt.where(Bill.name.ilike(f"%{name}%"))

        stmt = stmt.order_by(Bill.is_paid.asc(), Bill.due_date.asc().nulls_last()).limit(25)
        bills = (await db.execute(stmt)).scalars().all()

        if not bills:
            return {"status": "success", "data": [], "message": "You have no matching bills."}

        unpaid_bills = [b for b in bills if not b.is_paid]
        total_owed = sum(getattr(b, "remaining_balance", b.amount) for b in unpaid_bills)

        data = [{
            "id": b.id,
            "name": b.name,
            "provider": b.provider,
            "amount": b.amount,
            "amount_paid": getattr(b, "amount_paid", 0.0),
            "remaining_balance": getattr(b, "remaining_balance", b.amount),
            "due_date": b.due_date.isoformat() if b.due_date else None,
            "status": getattr(b, "status", "paid" if b.is_paid else "pending"),
            "is_paid": b.is_paid,
            "is_recurring": b.is_recurring,
            "is_estimated": getattr(b, "is_estimated", False),
        } for b in bills]

        return {
            "status": "success",
            "data": data,
            "message": f"Found {len(bills)} bill(s). Total outstanding balance: ₹{total_owed:,.0f}.",
        }

    elif action == "create":
        if not name.strip():
            return {"status": "error", "message": "Please provide the bill name before I save it."}

        is_already_paid = bool(entities.get("is_paid") or entities.get("status") == "paid" or (re.search(r"\b(?:i\s+)?(?:have\s+|already\s+)?paid\b", raw_user_text, re.IGNORECASE) and not re.search(r"\b(?:need\s+to|have\s+to|not\s+paid|unpaid)\b", raw_user_text, re.IGNORECASE)))
        if is_already_paid:
            return await _process_bill("mark_paid", entities, user_id, db, skip_duplicate_check=skip_duplicate_check, raw_user_text=raw_user_text)

        is_estimated = (amount <= 0) or ("don't know" in str(raw_user_text).lower() or "not sure" in str(raw_user_text).lower())
        
        # Parse due date
        raw_due = entities.get("due_date") or entities.get("date") or ""
        bill_due = None
        if raw_due:
            bill_due = _safe_parse_dt(str(raw_due))
            if bill_due is None:
                try:
                    from app.intelligence.temporal_parser import normalize_date
                    date_attrs = {}
                    if str(raw_due).strip().isdigit():
                        date_attrs = {"value": "DAY_OF_MONTH", "day": str(raw_due).strip()}
                    normalized = normalize_date(str(raw_due), date_attrs)
                    if normalized:
                        bill_due = _safe_parse_dt(normalized + "T06:00:00")
                except Exception as _tp_err:
                    logger.debug(f"[BILL] temporal_parser failed: {_tp_err}")

        # If user didn't specify any date, today's date should be set
        if bill_due is None:
            bill_due = datetime.utcnow()

        is_recurring_val = bool(entities.get("recurring") or entities.get("is_recurring") or "every month" in str(raw_user_text).lower())
        category = entities.get("category") or _resolve_expense_category(name)
        provider = entities.get("provider") or entities.get("merchant")
        billing_period = bill_due.strftime("%Y-%m") if bill_due else datetime.utcnow().strftime("%Y-%m")
        advance_days = int(entities.get("advance_reminder_days") or 7)

        bill = Bill(
            id=str(uuid.uuid4()),
            user_id=user_id,
            name=name,
            amount=amount,
            amount_paid=0.0,
            remaining_balance=amount,
            due_date=bill_due,
            billing_period=billing_period,
            frequency=entities.get("frequency", "monthly"),
            category=category,
            provider=provider,
            status="pending",
            is_paid=False,
            is_recurring=is_recurring_val,
            is_estimated=is_estimated,
            advance_reminder_days=advance_days,
            recurrence_rule=entities.get("recurrence_rule"),
            reminders_enabled=True,
            call_reminders=True,
            reminder_channel=entities.get("reminder_channel", "both"),
            reminder_minutes=5,
        )
        db.add(bill)

        # Schedule multi-tier reminders
        if bill.due_date:
            try:
                from core.scheduler.task_scheduler import scheduler
                scheduler.schedule_bill_reminders(
                    bill_id=bill.id,
                    name=bill.name,
                    amount=bill.amount,
                    due_date=bill.due_date,
                    user_id=user_id,
                )
            except Exception as _sch_err:
                logger.debug(f"[BILL] Reminder scheduling failed: {_sch_err}")

        amt_str = f"₹{amount:,.0f}" if amount > 0 else "(amount pending confirmation)"
        return {
            "status": "success",
            "message": f"Added bill '{name}' for {amt_str}, due {bill_due.strftime('%d %b %Y')}.",
            "data": {
                "id": bill.id,
                "name": bill.name,
                "amount": bill.amount,
                "due_date": bill_due.isoformat(),
                "status": bill.status,
            }
        }

    elif action in ("mark_paid", "pay"):
        # 1. Locate matching bill
        bill_id_direct = entities.get("id") or entities.get("bill_id")
        if bill_id_direct:
            stmt = select(Bill).where(Bill.id == bill_id_direct, Bill.user_id == user_id)
        elif name and name.lower() not in ("that", "it", "this", "the bill", "bill", "that bill"):
            # Match unpaid or partially paid bill first
            stmt = select(Bill).where(
                Bill.user_id == user_id,
                Bill.name.ilike(f"%{name}%"),
                Bill.is_paid == False
            ).order_by(Bill.due_date.asc().nulls_last())
        else:
            # Contextual fallback: find the most recently created or updated unpaid bill for this user
            stmt = select(Bill).where(
                Bill.user_id == user_id,
                Bill.is_paid == False
            ).order_by(Bill.updated_at.desc(), Bill.created_at.desc())

        bill = (await db.execute(stmt)).scalars().first()

        now_dt = datetime.utcnow()
        if not bill:
            # Check if this name matches routine words
            _non_bill_names = ("lunch", "dinner", "breakfast", "coffee", "tea", "sleep", "gym", "walk")
            if any(nb in (name or "").lower() for nb in _non_bill_names):
                return {"status": "error", "message": f"'{name}' is a daily routine, not a bill."}

            # Create bill directly as paid
            payment_amount = amount if amount > 0 else 0.0
            bill = Bill(
                id=str(uuid.uuid4()),
                user_id=user_id,
                name=name or "Bill",
                amount=payment_amount,
                amount_paid=payment_amount,
                remaining_balance=0.0,
                due_date=now_dt,
                billing_period=now_dt.strftime("%Y-%m"),
                is_paid=True,
                status="paid",
                paid_at=now_dt,
                is_recurring=bool(entities.get("recurring") or entities.get("is_recurring") or False),
            )
            db.add(bill)
        else:
            # Determine payment amount
            payment_amount = amount if amount > 0 else getattr(bill, "remaining_balance", bill.amount)
            if payment_amount <= 0:
                payment_amount = bill.amount

        # 2. Record BillPayment
        payment = BillPayment(
            id=str(uuid.uuid4()),
            bill_id=bill.id,
            user_id=user_id,
            amount=round(payment_amount, 2),
            payment_date=now_dt,
            payment_method=entities.get("payment_method"),
            payment_reference=entities.get("reference"),
            notes=entities.get("notes"),
            status="confirmed",
        )
        db.add(payment)

        # 3. Create ONE Linked Expense
        expense_cat = _resolve_expense_category(bill.category or bill.name)
        expense = Expense(
            id=str(uuid.uuid4()),
            user_id=user_id,
            amount=round(payment_amount, 2),
            currency="INR",
            category=expense_cat,
            description=f"Bill payment: {bill.name}",
            date=now_dt,
            merchant=getattr(bill, "provider", None) or bill.name,
            payment_method=entities.get("payment_method"),
            source="bill_payment",
            linked_bill_id=bill.id,
            linked_payment_id=payment.id,
            idempotency_key=f"bill_pay_{bill.id}_{payment.id}",
        )
        db.add(expense)
        payment.linked_expense_id = expense.id

        # 4. Update Bill Balances
        new_paid = round(getattr(bill, "amount_paid", 0.0) + payment_amount, 2)
        new_rem = round(max(0.0, bill.amount - new_paid), 2)
        bill.amount_paid = new_paid
        bill.remaining_balance = new_rem
        
        if new_rem <= 0:
            bill.is_paid = True
            bill.status = "paid"
            bill.paid_at = now_dt
            # Cancel upcoming reminders for this bill
            try:
                from core.scheduler.task_scheduler import scheduler
                scheduler.cancel_entity_jobs("bill", bill.id)
            except Exception:
                pass
            status_msg = f"Bill '{bill.name}' is now fully paid! Linked expense of ₹{payment_amount:,.0f} created."
        else:
            bill.is_paid = False
            bill.status = "partially_paid"
            status_msg = f"Recorded partial payment of ₹{payment_amount:,.0f} for '{bill.name}'. Remaining balance: ₹{new_rem:,.0f}. Linked expense of ₹{payment_amount:,.0f} created."

        # 5. Broadcast to both pages
        try:
            from api.websocket import broadcast_domain_change
            await broadcast_domain_change(user_id, "bill", "updated", bill.id, bill.name)
            await broadcast_domain_change(user_id, "expense", "created", expense.id, expense.description)
        except Exception as _ws_err:
            logger.debug(f"[BILL] WS broadcast skipped: {_ws_err}")

        return {
            "status": "success",
            "message": status_msg,
            "data": {
                "id": bill.id,
                "name": bill.name,
                "amount": bill.amount,
                "amount_paid": bill.amount_paid,
                "remaining_balance": bill.remaining_balance,
                "status": bill.status,
                "linked_expense_id": expense.id,
            }
        }

    elif action == "update":
        stmt = select(Bill).where(Bill.user_id == user_id)
        if entities.get("id"):
            stmt = stmt.where(Bill.id == entities["id"])
        elif name:
            stmt = stmt.where(Bill.name.ilike(f"%{name}%"))
        stmt = stmt.order_by(Bill.created_at.desc())
        bill = (await db.execute(stmt)).scalars().first()
        if not bill:
            return {"status": "error", "message": f"Could not find a bill named '{name}' to update."}

        # Corrections & updates
        if "status" in entities:
            new_st = str(entities["status"]).lower()
            if new_st in ("unpaid", "pending"):
                bill.is_paid = False
                bill.status = "pending"
            elif new_st == "paid":
                bill.is_paid = True
                bill.status = "paid"
            elif new_st == "cancelled":
                bill.status = "cancelled"
                bill.is_recurring = False

        if "adjustment" in entities:
            adj = float(entities["adjustment"])
            bill.amount = round(bill.amount + adj, 2)
            bill.remaining_balance = round(max(0.0, bill.amount - getattr(bill, "amount_paid", 0.0)), 2)

        if amount > 0:
            bill.amount = amount
            bill.remaining_balance = round(max(0.0, bill.amount - getattr(bill, "amount_paid", 0.0)), 2)

        if "due_date" in entities:
            parsed_due = _safe_parse_dt(str(entities["due_date"]))
            if parsed_due:
                bill.due_date = parsed_due

        if "advance_reminder_days" in entities:
            bill.advance_reminder_days = int(entities["advance_reminder_days"])

        bill.updated_at = datetime.utcnow()
        return {
            "status": "success",
            "message": f"Updated bill '{bill.name}' (Status: {bill.status}, Remaining: ₹{bill.remaining_balance:,.0f}).",
            "data": {"id": bill.id, "name": bill.name, "amount": bill.amount, "status": bill.status}
        }

    elif action == "delete":
        stmt = select(Bill).where(Bill.user_id == user_id)
        if entities.get("id"):
            stmt = stmt.where(Bill.id == entities["id"])
        elif name:
            stmt = stmt.where(Bill.name.ilike(f"%{name}%"))
        bill = (await db.execute(stmt)).scalars().first()
        if not bill:
            return {"status": "error", "message": f"Could not find bill '{name}' to delete."}

        deleted_name = bill.name
        # Cancel reminders
        try:
            from core.scheduler.task_scheduler import scheduler
            scheduler.cancel_entity_jobs("bill", bill.id)
        except Exception:
            pass
        await db.delete(bill)
        return {"status": "success", "message": f"Deleted bill '{deleted_name}'."}

    return {"status": "error", "message": "Unknown action"}


# ─── Advance 7-Day Recurring Bill Generator ─────────────────────────────────
async def generate_upcoming_recurring_bills(db: AsyncSession, user_id: str | None = None) -> list[Bill]:
    """
    Idempotent 7-day advance generator for recurring bills.
    Finds active recurring bills and generates the upcoming billing period bill
    7 days before its due date if it doesn't already exist.
    Safely handles month ends (28/29/30/31), leap years, and annual bills.
    """
    import calendar as _cal
    now = datetime.utcnow()
    query = select(Bill).where(Bill.is_recurring == True, Bill.status != "cancelled")
    if user_id:
        query = query.where(Bill.user_id == user_id)
    bills = (await db.execute(query)).scalars().all()
    created = []

    for b in bills:
        if not b.due_date:
            continue
        lead_days = getattr(b, "advance_reminder_days", 7) or 7
        cur_due = b.due_date
        freq = (b.frequency or "monthly").lower()

        if freq == "monthly":
            year = cur_due.year
            month = cur_due.month + 1
            if month > 12:
                year += 1
                month = 1
            _, max_days = _cal.monthrange(year, month)
            day = min(cur_due.day, max_days)
            next_due = cur_due.replace(year=year, month=month, day=day)
            next_period = f"{year}-{month:02d}"
        elif freq == "yearly":
            year = cur_due.year + 1
            month = cur_due.month
            _, max_days = _cal.monthrange(year, month)
            day = min(cur_due.day, max_days)
            next_due = cur_due.replace(year=year, month=month, day=day)
            next_period = f"{year}"
        else:
            continue

        advance_window_start = next_due - timedelta(days=lead_days)
        if now >= advance_window_start:
            # Check if bill for this period already exists for this user and bill name
            existing = (await db.execute(
                select(Bill).where(
                    Bill.user_id == b.user_id,
                    Bill.name == b.name,
                    Bill.billing_period == next_period
                )
            )).scalars().first()

            if not existing:
                new_bill = Bill(
                    id=str(uuid.uuid4()),
                    user_id=b.user_id,
                    name=b.name,
                    amount=b.amount,
                    amount_paid=0.0,
                    remaining_balance=b.amount,
                    due_date=next_due,
                    billing_period=next_period,
                    frequency=b.frequency,
                    category=b.category,
                    provider=b.provider,
                    status="pending",
                    is_paid=False,
                    is_recurring=True,
                    is_estimated=getattr(b, "is_estimated", False),
                    advance_reminder_days=lead_days,
                    recurrence_rule=b.recurrence_rule,
                    last_generated_period=next_period,
                    reminders_enabled=b.reminders_enabled,
                    call_reminders=b.call_reminders,
                    reminder_channel=b.reminder_channel,
                    reminder_minutes=b.reminder_minutes,
                )
                db.add(new_bill)
                created.append(new_bill)
                b.last_generated_period = next_period

                try:
                    from core.scheduler.task_scheduler import scheduler
                    scheduler.schedule_bill_reminders(
                        bill_id=new_bill.id,
                        name=new_bill.name,
                        amount=new_bill.amount,
                        due_date=next_due,
                        user_id=new_bill.user_id,
                    )
                except Exception as _sch_err:
                    logger.debug(f"[BILL] reminder schedule skipped: {_sch_err}")

    if created:
        await db.commit()
        for nb in created:
            try:
                from api.websocket import broadcast_domain_change
                await broadcast_domain_change(nb.user_id, "bill", "created", nb.id, nb.name)
            except Exception:
                pass
        logger.info(f"💳 Generated {len(created)} upcoming recurring bill(s) in 7-day advance window")

    return created

# ─── Placeholders for other modules ─────────────────────────────────────────
async def _process_reminder(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    from models.database import Reminder
    import uuid
    from datetime import datetime
    
    # "what reminders do I have" / "show my reminders" — a QUERY.
    if action == "read":
        stmt = select(Reminder).where(Reminder.user_id == user_id)
        if entities.get("title"):
            stmt = stmt.where(Reminder.title.ilike(f"%{entities['title']}%"))
        stmt = stmt.order_by(Reminder.time.asc().nulls_last()).limit(20)
        rems = (await db.execute(stmt)).scalars().all()
        data = [
            {
                "title": r.title,
                "time": r.time.isoformat() if r.time else None,
                "type": getattr(r, "type", None),
                "status": getattr(r, "status", None),
            }
            for r in rems
        ]
        if not data:
            return {"status": "success", "data": [], "message": "You have no reminders set."}
        return {"status": "success", "data": data, "message": f"You have {len(data)} reminder(s)."}


    if action == "delete" and not entities:
        from sqlalchemy import delete
        await db.execute(delete(Reminder).where(Reminder.user_id == user_id))
        return {"status": "success", "message": "Deleted all reminders."}
        
    title = str(entities.get("title") or entities.get("name") or "").strip()
    title = re.sub(r"\b(?:am|pm|a\.m\.?|p\.m\.?)\b", "", title, flags=re.IGNORECASE).strip(" ,.-")
    if title.lower() in {"module", "that", "it", "this", "reminder", "new reminder"}:
        title = ""
    
    if action in ("create", "update"):
        time_str = entities.get("time")
        date_str = entities.get("date")

        if not title:
            return {"status": "error", "message": "What should I remind you about?"}
        if not time_str:
            return {"status": "error", "message": f"What time should I remind you about '{title}'?"}

        try:
            from app.intelligence.temporal_parser import normalize_time
            normalized_time = normalize_time(str(time_str)) if time_str else "06:00"
            if not normalized_time:
                normalized_time = "06:00"
            hour, minute = map(int, normalized_time.split(":"))
            zone = ZoneInfo("Asia/Kolkata")
            if date_str:
                parsed_date = _safe_parse_dt(str(date_str))
                if parsed_date is None:
                    from app.intelligence.temporal_parser import normalize_date
                    normalized_date = normalize_date(str(date_str))
                    parsed_date = _safe_parse_dt(normalized_date) if normalized_date else None
                target_date = parsed_date.date() if parsed_date else None
            else:
                target_date = datetime.now(zone).date()
            if target_date is None:
                return {"status": "error", "message": "Please specify a valid reminder date."}
            local_dt = datetime.combine(
                target_date,
                datetime.min.time().replace(hour=hour, minute=minute),
                tzinfo=zone,
            )
            dt_utc = local_dt.astimezone(timezone.utc)
            dt = dt_utc.replace(tzinfo=None)
            if not date_str and dt <= datetime.utcnow():
                local_dt += timedelta(days=1)
                dt_utc = local_dt.astimezone(timezone.utc)
                dt = dt_utc.replace(tzinfo=None)
        except (TypeError, ValueError, OverflowError):
            return {"status": "error", "message": "Please specify a valid reminder date and time."}

        # Determine reminder type and channel — respect explicit channel or user preference
        rtype = entities.get("type", "reminder_calls")
        recurrence = entities.get("recurrence", "once")

        u_obj = await db.get(User, user_id)
        user_def_chan = getattr(u_obj, "default_reminder_channel", "both") or "both"
        explicit_chan = entities.get("channel") or entities.get("reminder_channel")
        if not explicit_chan and entities.get("call_reminders") is True:
            explicit_chan = "call"
        elif not explicit_chan and rtype == "call":
            explicit_chan = "call"
        final_chan = explicit_chan or user_def_chan
        call_rem = final_chan in ("call", "both")
            
        rem_mins = int(entities.get("reminder_minutes") if entities.get("reminder_minutes") is not None else 5)

        if action == "create":
            reminder = Reminder(
                id=str(uuid.uuid4()),
                user_id=user_id,
                title=title,
                type=rtype,
                time=dt,
                reminders_enabled=True,
                call_reminders=call_rem,
                reminder_channel=final_chan,
                reminder_minutes=rem_mins,
                status="scheduled"
            )
            db.add(reminder)

            # Also write to ReminderCall table so the Reminders page shows it
            await _add_user_reminder_row(db, user_id, title, rtype, dt)

            # Schedule the actual reminder via APScheduler (pass dt_utc with UTC tzinfo)
            try:
                from core.scheduler.task_scheduler import scheduler
                scheduler.schedule_unified_reminders(
                    module="reminder",
                    item_id=reminder.id,
                    title=title,
                    trigger_time=dt_utc,
                    user_id=user_id,
                    reminders_enabled=True,
                    call_reminders=call_rem,
                    reminder_minutes=rem_mins,
                    reminder_channel=final_chan,
                )
            except Exception as e:
                logger.warning(f"Failed to schedule reminder notification: {e}")

            local_display = dt_utc.astimezone(zone)
            return {
                "status": "success",
                "message": f"Reminder set: '{title}' at {local_display.strftime('%I:%M %p on %b %d')}",
                "data": {
                    "id": reminder.id,
                    "title": title,
                    "time": local_display.replace(tzinfo=None).isoformat(),
                    "recurrence": recurrence,
                }
            }
        
        else:  # update
            stmt = select(Reminder).where(Reminder.user_id == user_id, Reminder.title.ilike(f"%{title}%")).order_by(Reminder.created_at.desc())
            rem = (await db.execute(stmt)).scalars().first()
            if not rem:
                return {"status": "error", "message": f"Could not find reminder '{title}' to update."}
            if dt:
                rem.time = dt
                try:
                    from core.scheduler.task_scheduler import scheduler
                    scheduler.schedule_unified_reminders(
                        module="reminder",
                        item_id=rem.id,
                        title=rem.title,
                        trigger_time=dt_utc,
                        user_id=user_id,
                        reminders_enabled=rem.reminders_enabled,
                        call_reminders=rem.call_reminders,
                        reminder_minutes=rem.reminder_minutes,
                    )
                except Exception as e:
                    logger.warning(f"Failed to reschedule reminder: {e}")
            if "type" in entities:
                rem.type = entities["type"]
            local_display = dt_utc.astimezone(zone) if dt_utc else None
            return {
                "status": "success",
                "message": f"Updated reminder '{rem.title}'",
                "data": {
                    "id": rem.id,
                    "title": rem.title,
                    "time": local_display.replace(tzinfo=None).isoformat() if local_display else rem.time.isoformat(),
                }
            }
        
    elif action == "delete":
        if not title or title.lower() in ("that", "this", "it", "the reminder", "my reminder"):
            stmt = select(Reminder).where(Reminder.user_id == user_id).order_by(Reminder.created_at.desc())
        else:
            stmt = select(Reminder).where(Reminder.user_id == user_id, Reminder.title.ilike(f"%{title}%")).order_by(Reminder.created_at.desc())
        rem = (await db.execute(stmt)).scalars().first()
        if rem:
            _cancel_record_reminders("reminder", rem.id)
            title_del = rem.title
            await db.delete(rem)
            return {"status": "success", "message": f"Deleted reminder '{title_del}'", "data": {"id": rem.id, "title": title_del}}
        return {"status": "error", "message": f"Could not find reminder '{title or 'that'}'."}
            
    return {"status": "success", "message": f"Processed reminder {action}"}


def _slot_for_time(dose_time: str) -> str:
    try:
        hour = int(str(dose_time).split(":")[0])
    except (ValueError, IndexError):
        return "morning"
    if hour < 12:
        return "morning"
    elif hour < 17:
        return "afternoon"
    elif hour < 21:
        return "evening"
    return "night"


def _dose_label(name: str, dose_time: str) -> str:
    """Human slot label for a multi-dose medicine ("Paracetamol (morning)").

    Each dose is its own row so it gets its own reminder call and its own
    entry on the day's timeline.
    """
    slot = _slot_for_time(dose_time)
    clean_base = re.sub(r"\s*\((?:morning|afternoon|evening|night)\)$", "", str(name or "").strip(), flags=re.IGNORECASE).strip()
    return f"{clean_base} ({slot})" if clean_base else name



async def _process_medication(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    from models.database import Medication, MedicationLog, User
    from app.intelligence.medication_schedule import (
        is_medication_due_on,
        get_next_medication_occurrence,
        get_all_dose_times,
        parse_schedule_metadata,
        extract_medication_name,
    )

    name = entities.get("medicine_name", entities.get("name", ""))

    def _core_med_key(val: str) -> str:
        s = re.sub(r"^(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|half|oru|randu)\s+", "", str(val or "").strip(), flags=re.IGNORECASE)
        s = re.sub(r"\b(tablets?|pills?|capsules?|drops?|syrups?|injections?|gulika)\b", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*\((?:morning|afternoon|evening|night)\)$", "", s, flags=re.IGNORECASE)
        return s.strip(" ,.-").lower()

    if action == "create":
        clean_name = str(name or "").strip()
        # 1. Validate medication name — do not invent or store bare generic words
        if not clean_name:
            return {
                "status": "error",
                "message": "Please specify the name of the medication you would like me to schedule."
            }

        # 2. Sanitize and default the time field
        raw_time = (entities.get("time") or entities.get("normalized_time") or "").strip()
        entity_times = entities.get("times")
        if entity_times and isinstance(entity_times, list) and len(entity_times) > 0:
            dose_times = entity_times
            med_time = entity_times[0]
        else:
            if raw_time and ":" not in raw_time:
                try:
                    from app.intelligence.temporal_parser import normalize_time
                    raw_time = normalize_time(raw_time) or "08:00"
                except Exception:
                    raw_time = "08:00"
            med_time = raw_time if raw_time and ":" in raw_time else "08:00"

            # ── Multi-dose schedule support ("twice a day" -> 08:00 + 20:00) ─────
            try:
                from app.intelligence.temporal_parser import parse_dose_times
            except Exception:
                parse_dose_times = None
            _dose_source = " ".join(filter(None, [
                str(clean_name),
                str(entities.get("dosage") or ""),
                str(entities.get("frequency") or ""),
                str(entities.get("time") or ""),
                str(entities.get("instructions") or ""),
            ]))
            parsed_doses = parse_dose_times(_dose_source) if parse_dose_times else []
            if parsed_doses:
                dose_times = parsed_doses
                med_time = parsed_doses[0]
            else:
                dose_times = [med_time]

        # User preferences for notifications
        u_obj = await db.get(User, user_id)
        user_def_chan = getattr(u_obj, "default_reminder_channel", "both") or "both"
        explicit_chan = entities.get("channel") or entities.get("reminder_channel")
        if not explicit_chan and entities.get("call_reminders") is True:
            explicit_chan = "call"
        final_chan = explicit_chan or user_def_chan
        call_rem = final_chan in ("call", "both")

        # Fetch existing medications for this user
        core_name = _core_med_key(clean_name)
        stmt_all = select(Medication).where(Medication.user_id == user_id).order_by(Medication.created_at.desc())
        existing_meds = list((await db.execute(stmt_all)).scalars().all())

        processed_meds = []
        changed_summary = []
        is_multi = len(dose_times) > 1

        for d_time in dose_times:
            d_slot = _slot_for_time(d_time)
            d_target_name = _dose_label(clean_name, d_time) if is_multi else clean_name

            # Find matching existing dose specifically for this slot
            existing_match = None
            for m in existing_meds:
                m_core = _core_med_key(m.name)
                if not m_core or (m_core != core_name and m_core not in core_name and core_name not in m_core):
                    continue
                # If exact dose name matches
                if m.name.lower() == d_target_name.lower():
                    existing_match = m
                    break
                # If slot is in name (e.g. "(morning)" or "(evening)")
                if f"({d_slot})" in m.name.lower():
                    existing_match = m
                    break
                # If slot matches by current scheduled time
                if _slot_for_time(m.time) == d_slot:
                    existing_match = m
                    break
                # If single dose and m has no slot in name
                if not is_multi and not any(f"({s})" in m.name.lower() for s in ("morning", "afternoon", "evening", "night")):
                    existing_match = m
                    break

            if existing_match:
                # Update existing dose in place with correct time and details
                changed_fields: list[str] = []
                explicit_fields = set(entities.get("explicit") or entities.get("_explicit") or [])

                if is_multi and existing_match.name != d_target_name:
                    existing_match.name = d_target_name
                new_dosage = entities.get("dosage")
                if (not explicit_fields or "dosage" in explicit_fields) and new_dosage and str(new_dosage).strip() != str(existing_match.dosage or "").strip():
                    existing_match.dosage = str(new_dosage)
                    changed_fields.append(f"dosage -> {new_dosage}")
                if d_time != existing_match.time:
                    existing_match.time = d_time
                    changed_fields.append(f"time -> {d_time}")
                if (not explicit_fields or "frequency" in explicit_fields) and entities.get("frequency") and entities.get("frequency") != existing_match.frequency:
                    existing_match.frequency = entities["frequency"]
                if (not explicit_fields or "days" in explicit_fields) and entities.get("days") and entities.get("days") != existing_match.days:
                    existing_match.days = entities["days"]
                if (not explicit_fields or "strength" in explicit_fields) and entities.get("strength") and entities.get("strength") != existing_match.strength:
                    existing_match.strength = entities["strength"]
                if (not explicit_fields or "dosage_form" in explicit_fields) and entities.get("dosage_form") and entities.get("dosage_form") != existing_match.dosage_form:
                    existing_match.dosage_form = entities["dosage_form"]
                if (not explicit_fields or "dosage" in explicit_fields) and entities.get("dose_quantity") and entities.get("dose_quantity") != existing_match.dose_quantity:
                    existing_match.dose_quantity = str(entities["dose_quantity"])
                if (not explicit_fields or "dosage" in explicit_fields) and entities.get("dose_unit") and entities.get("dose_unit") != existing_match.dose_unit:
                    existing_match.dose_unit = entities["dose_unit"]
                if (not explicit_fields or "route" in explicit_fields) and entities.get("route") and entities.get("route") != existing_match.route:
                    existing_match.route = entities["route"]
                if entities.get("site") and entities.get("site") != existing_match.site:
                    existing_match.site = entities["site"]
                if (not explicit_fields or "food_instruction" in explicit_fields) and entities.get("food_instruction") and entities.get("food_instruction") != existing_match.food_instruction:
                    existing_match.food_instruction = entities["food_instruction"]
                if (not explicit_fields or "food_instruction" in explicit_fields) and entities.get("food_timing") and entities.get("food_timing") != existing_match.food_timing:
                    existing_match.food_timing = entities["food_timing"]
                if (not explicit_fields or "frequency" in explicit_fields) and entities.get("recurrence_rule") and entities.get("recurrence_rule") != existing_match.recurrence_rule:
                    existing_match.recurrence_rule = entities["recurrence_rule"]
                if entities.get("stock_quantity") is not None:
                    existing_match.stock_quantity = float(entities["stock_quantity"])
                existing_match.is_active = True

                # Reschedule reminder
                try:
                    from app.intelligence.medication_schedule import get_next_dose_occurrences
                    from core.scheduler.task_scheduler import scheduler
                    scheduler.cancel_entity_jobs("medication", existing_match.id)
                    occurrences = get_next_dose_occurrences(existing_match)
                    for t_str, next_dt in occurrences:
                        job_suffix = t_str.replace(":", "")
                        scheduler.schedule_unified_reminders(
                            module="medication",
                            item_id=f"{existing_match.id}_{job_suffix}",
                            title=f"{existing_match.name} ({t_str})",
                            trigger_time=next_dt,
                            user_id=user_id,
                            reminders_enabled=existing_match.notifications_enabled,
                            call_reminders=existing_match.call_reminders,
                            reminder_minutes=existing_match.reminder_minutes,
                            reminder_channel=existing_match.reminder_channel,
                        )
                except Exception as e:
                    logger.warning(f"Failed to reschedule medication reminders: {e}")

                processed_meds.append(existing_match)
                if changed_fields:
                    changed_summary.append(f"{existing_match.name}: {', '.join(changed_fields)}")
                existing_meds = [x for x in existing_meds if x.id != existing_match.id]
            else:
                # Create brand new medication record for this dose
                new_med = Medication(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    name=d_target_name,
                    dosage=entities.get("dosage", ""),
                    strength=entities.get("strength"),
                    dosage_form=entities.get("dosage_form"),
                    dose_quantity=str(entities.get("dose_quantity") or "1"),
                    dose_unit=entities.get("dose_unit"),
                    route=entities.get("route"),
                    site=entities.get("site"),
                    time=d_time,
                    frequency=entities.get("frequency", "daily"),
                    days=entities.get("days"),
                    food_instruction=entities.get("food_instruction"),
                    food_timing=entities.get("food_timing"),
                    recurrence_rule=entities.get("recurrence_rule", "daily"),
                    specific_dates=entities.get("specific_dates"),
                    stock_quantity=float(entities["stock_quantity"]) if entities.get("stock_quantity") is not None else None,
                    stock_unit=entities.get("stock_unit"),
                    instructions=entities.get("instructions"),
                    notifications_enabled=True,
                    call_reminders=call_rem,
                    reminder_channel=final_chan,
                    reminder_minutes=int(entities.get("reminder_minutes", 5)),
                    is_active=True,
                )
                db.add(new_med)
                try:
                    from app.intelligence.medication_schedule import get_next_dose_occurrences
                    from core.scheduler.task_scheduler import scheduler
                    occurrences = get_next_dose_occurrences(new_med)
                    for t_str, next_dt in occurrences:
                        job_suffix = t_str.replace(":", "")
                        scheduler.schedule_unified_reminders(
                            module="medication",
                            item_id=f"{new_med.id}_{job_suffix}",
                            title=f"{new_med.name} ({t_str})",
                            trigger_time=next_dt,
                            user_id=user_id,
                            reminders_enabled=new_med.notifications_enabled,
                            call_reminders=new_med.call_reminders,
                            reminder_minutes=new_med.reminder_minutes,
                            reminder_channel=final_chan,
                        )
                        await _add_user_reminder_row(
                            db, user_id, f"Take {new_med.name} ({t_str})", "daily_checkins", next_dt
                        )
                except Exception as e:
                    logger.warning(f"Failed to schedule medication reminders: {e}")

                processed_meds.append(new_med)

        primary_med = processed_meds[0] if processed_meds else None
        if changed_summary:
            msg = f"Updated medication: {'; '.join(changed_summary)}."
        elif len(processed_meds) > 1:
            msg = f"Scheduled {clean_name} for {' and '.join([f'{m.time}' for m in processed_meds])} ({primary_med.dosage if primary_med else ''})."
        else:
            msg = f"Added medication {primary_med.name} ({primary_med.dosage}) at {primary_med.time}."

        logger.info(f"[DOMAIN] Medication process result: {msg}")
        return {
            "status": "success",
            "message": msg,
            "data": {
                "id": primary_med.id if primary_med else "",
                "name": primary_med.name if primary_med else clean_name,
                "time": primary_med.time if primary_med else med_time,
                "dosage": primary_med.dosage if primary_med else "",
                "strength": primary_med.strength if primary_med else None,
                "frequency": primary_med.frequency if primary_med else "daily",
                "food_instruction": primary_med.food_instruction if primary_med else None,
                "doses": [{"name": m.name, "time": m.time} for m in processed_meds],
            }
        }

    elif action in ("complete_dose", "mark_taken", "log_taken", "take"):
        # Log that user took a specific dose
        target_name = entities.get("name") or entities.get("medicine_name") or name
        med = None
        if target_name:
            target_core = _core_med_key(target_name)
            stmt = select(Medication).where(Medication.user_id == user_id)
            for m in (await db.execute(stmt)).scalars().all():
                if target_core in _core_med_key(m.name) or _core_med_key(m.name) in target_core:
                    med = m
                    break
        if not med:
            # Pick first active medication for today
            now_d = datetime.utcnow().date()
            stmt = select(Medication).where(Medication.user_id == user_id, Medication.is_active == True)
            for m in (await db.execute(stmt)).scalars().all():
                if is_medication_due_on(m, now_d):
                    med = m
                    break
        if not med:
            return {"status": "error", "message": "No active medication found to log dose."}

        # Check if already logged today
        today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        stmt_log = select(MedicationLog).where(
            MedicationLog.medication_id == med.id,
            MedicationLog.status == "taken",
            MedicationLog.taken_at >= today_start
        )
        existing_log = (await db.execute(stmt_log)).scalars().first()
        if existing_log:
            return {
                "status": "success",
                "message": f"{med.name} dose was already recorded as taken for today.",
                "data": {"id": med.id, "name": med.name, "status": "already_taken", "remaining_stock": med.stock_quantity}
            }

        log_entry = MedicationLog(
            id=str(uuid.uuid4()),
            user_id=user_id,
            medication_id=med.id,
            scheduled_time=str(med.time or "09:00"),
            taken_at=datetime.utcnow(),
            status="taken",
            source=entities.get("source", "chat"),
            notes=f"Took {med.name} ({med.dosage or med.dose_quantity}) at {datetime.now().strftime('%H:%M on %d %b %Y')}",
        )
        db.add(log_entry)

        # Decrement stock if enabled
        if med.stock_quantity is not None and med.stock_quantity > 0:
            qty_val = 1.0
            try:
                qty_val = float(med.dose_quantity or 1.0)
            except (ValueError, TypeError):
                qty_val = 1.0
            med.stock_quantity = max(0.0, med.stock_quantity - qty_val)

        return {
            "status": "success",
            "message": f"Recorded that you took {med.name} ({med.dosage}).",
            "data": {"id": med.id, "name": med.name, "log_id": log_entry.id, "status": "taken", "remaining_stock": med.stock_quantity}
        }

    elif action in ("undo_dose", "undo_taken", "undo"):
        target_name = entities.get("name") or name
        stmt = select(Medication).where(Medication.user_id == user_id)
        if target_name:
            target_core = _core_med_key(target_name)
            med = None
            for m in (await db.execute(stmt)).scalars().all():
                if target_core in _core_med_key(m.name) or _core_med_key(m.name) in target_core:
                    med = m
                    break
        else:
            med = (await db.execute(stmt.limit(1))).scalars().first()
        if not med:
            return {"status": "error", "message": "No medication found to undo."}

        today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        stmt_log = select(MedicationLog).where(
            MedicationLog.medication_id == med.id,
            MedicationLog.status == "taken",
            MedicationLog.taken_at >= today_start
        ).order_by(MedicationLog.taken_at.desc())
        latest_log = (await db.execute(stmt_log)).scalars().first()
        if not latest_log:
            return {"status": "error", "message": f"No taken dose found for {med.name} today to undo."}

        # Restore stock if tracked
        if med.stock_quantity is not None:
            qty_val = 1.0
            try:
                qty_val = float(med.dose_quantity or 1.0)
            except (ValueError, TypeError):
                qty_val = 1.0
            med.stock_quantity += qty_val

        await db.delete(latest_log)
        return {
            "status": "success",
            "message": f"Undid taken dose for {med.name}.",
            "data": {"id": med.id, "name": med.name, "status": "undone", "remaining_stock": med.stock_quantity}
        }

    elif action in ("skip_dose", "skip"):
        target_name = entities.get("name") or name
        stmt = select(Medication).where(Medication.user_id == user_id)
        if target_name:
            target_core = _core_med_key(target_name)
            med = None
            for m in (await db.execute(stmt)).scalars().all():
                if target_core in _core_med_key(m.name) or _core_med_key(m.name) in target_core:
                    med = m
                    break
        else:
            med = (await db.execute(stmt.limit(1))).scalars().first()
        if not med:
            return {"status": "error", "message": "No medication found to skip."}

        log_entry = MedicationLog(
            id=str(uuid.uuid4()),
            user_id=user_id,
            medication_id=med.id,
            scheduled_time=str(med.time or "09:00"),
            taken_at=datetime.utcnow(),
            status="skipped",
            source=entities.get("source", "chat"),
            notes=f"Skipped {med.name} dose at {datetime.now().strftime('%H:%M on %d %b %Y')}",
        )
        db.add(log_entry)
        return {"status": "success", "message": f"Marked {med.name} dose as skipped.", "data": {"id": med.id, "name": med.name}}

    elif action == "update":
        med = None
        search_target = entities.get("target") or entities.get("original_name") or name
        if search_target:
            target_core = _core_med_key(search_target)
            stmt_all = select(Medication).where(Medication.user_id == user_id).order_by(Medication.created_at.desc())
            for m in (await db.execute(stmt_all)).scalars().all():
                if target_core and (_core_med_key(m.name) == target_core or target_core in _core_med_key(m.name)):
                    med = m
                    break

        if not med:
            stmt_recent = select(Medication).where(Medication.user_id == user_id).order_by(Medication.created_at.desc()).limit(1)
            med = (await db.execute(stmt_recent)).scalars().first()

        if not med:
            return {"status": "error", "message": f"Could not find medication '{name or 'that item'}' to update."}

        changed: list[str] = []
        new_name = entities.get("new_name") or entities.get("new_title")
        if new_name:
            med.name = str(new_name).strip()
            changed.append(f"name -> {med.name}")
        if "dosage" in entities:
            med.dosage = str(entities["dosage"])
            changed.append(f"dosage -> {entities['dosage']}")
        if "strength" in entities:
            med.strength = str(entities["strength"])
            changed.append(f"strength -> {entities['strength']}")
        if "time" in entities:
            med.time = str(entities["time"])
            changed.append(f"time -> {entities['time']}")
        if "frequency" in entities:
            med.frequency = str(entities["frequency"])
            changed.append(f"frequency -> {entities['frequency']}")
        if "days" in entities:
            med.days = str(entities["days"])
            changed.append(f"days -> {entities['days']}")
        if "food_instruction" in entities:
            med.food_instruction = str(entities["food_instruction"])
            changed.append(f"food instruction -> {entities['food_instruction']}")
        if "stock_quantity" in entities:
            med.stock_quantity = float(entities["stock_quantity"])
            changed.append(f"stock -> {entities['stock_quantity']}")
        if "is_active" in entities:
            med.is_active = bool(entities["is_active"])
            changed.append(f"active -> {entities['is_active']}")

        try:
            next_dt = get_next_medication_occurrence(med)
            if next_dt:
                from core.scheduler.task_scheduler import scheduler
                scheduler.schedule_unified_reminders(
                    module="medication",
                    item_id=med.id,
                    title=med.name,
                    trigger_time=next_dt,
                    user_id=user_id,
                    reminders_enabled=med.notifications_enabled,
                    call_reminders=med.call_reminders,
                    reminder_minutes=med.reminder_minutes,
                )
                await _add_user_reminder_row(db, user_id, f"Take {med.name}", "daily_checkins", next_dt)
        except Exception:
            pass

        return {
            "status": "success",
            "message": f"Updated {med.name}: {', '.join(changed) if changed else 'saved'}.",
            "data": {
                "id": med.id,
                "name": med.name,
                "time": med.time,
                "dosage": med.dosage,
                "strength": med.strength,
                "frequency": med.frequency,
                "days": med.days,
                "food_instruction": med.food_instruction,
                "stock_quantity": med.stock_quantity,
            }
        }

    elif action == "read":
        stmt = select(Medication).where(Medication.user_id == user_id, Medication.is_active == True)
        meds = (await db.execute(stmt.order_by(Medication.created_at.desc()))).scalars().all()
        if not meds:
            return {"status": "success", "data": [], "message": "You have no active medications."}

        target_slot = entities.get("slot", "").lower()
        now_d = datetime.utcnow().date()
        due_meds = [m for m in meds if is_medication_due_on(m, now_d)]

        if "tonight" in target_slot or "night" in target_slot or "rathri" in target_slot:
            due_meds = [m for m in due_meds if int(m.time.split(":")[0]) >= 18]
        elif "morning" in target_slot or "ravile" in target_slot:
            due_meds = [m for m in due_meds if int(m.time.split(":")[0]) < 12]

        data = [
            {
                "id": m.id,
                "name": m.name,
                "dosage": m.dosage,
                "strength": m.strength,
                "time": m.time,
                "frequency": m.frequency,
                "days": m.days,
                "food_instruction": m.food_instruction,
            }
            for m in due_meds
        ]
        summary_lines = [f"• {m['name']} ({m['dosage']}) at {m['time']}" for m in data]
        return {
            "status": "success",
            "data": data,
            "message": f"You have {len(data)} scheduled medication(s):\n" + "\n".join(summary_lines)
        }

    elif action == "delete":
        clean_name = str(name or "").strip()
        med = None
        if clean_name and clean_name.lower() not in ("that", "it", "this", "all", "everything"):
            core_target = _core_med_key(clean_name)
            stmt_all = select(Medication).where(Medication.user_id == user_id).order_by(Medication.created_at.desc())
            for m in (await db.execute(stmt_all)).scalars().all():
                m_core = _core_med_key(m.name)
                if core_target and m_core and (core_target == m_core or core_target in m_core or m_core in core_target):
                    med = m
                    break

        if not med and (not clean_name or clean_name.lower() in ("that", "it", "this")):
            stmt_recent = select(Medication).where(Medication.user_id == user_id).order_by(Medication.created_at.desc()).limit(1)
            med = (await db.execute(stmt_recent)).scalars().first()

        if med:
            del_name = med.name
            del_id = med.id
            await db.delete(med)
            try:
                from core.scheduler.task_scheduler import scheduler
                scheduler.cancel_reminders(f"medication_{del_id}")
                scheduler.cancel_entity_jobs("medication", del_id)
            except Exception:
                pass
            try:
                await purge_memory_for_record(user_id, "medication", del_name, db)
            except Exception as _pe:
                logger.debug(f"[DOMAIN] medication delete memory purge skipped: {_pe}")
            return {"status": "success", "message": f"Deleted medication '{del_name}'.", "data": {"id": del_id, "name": del_name}}

        if not entities or (clean_name and clean_name.lower() in ("all", "everything")):
            from sqlalchemy import delete
            await db.execute(delete(Medication).where(Medication.user_id == user_id))
            try:
                from core.scheduler.task_scheduler import scheduler
                for m in (await db.execute(select(Medication).where(Medication.user_id == user_id))).scalars().all():
                    scheduler.cancel_entity_jobs("medication", m.id)
            except Exception:
                pass
            return {"status": "success", "message": "Deleted all medications."}

        return {"status": "error", "message": f"Could not find medication '{clean_name}' to delete."}

    return {"status": "error", "message": "Unknown action"}

async def _process_calendar(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    from models.database import CalendarEvent
    title = entities.get("name", entities.get("title", ""))
    
    if action == "create":
        time_str = entities.get("time") or "06:00"
        date_str = entities.get("date")
        datetime_str = None
        if date_str:
            datetime_str = f"{date_str} {time_str}"
        else:
            zone = ZoneInfo("Asia/Kolkata")
            now_local = datetime.now(zone)
            target_date = now_local.date()
            if now_local.hour >= 6:
                target_date += timedelta(days=1)
            target_local = datetime.combine(target_date, datetime.min.time().replace(hour=6, minute=0), tzinfo=zone)
            dt_utc = target_local.astimezone(timezone.utc).replace(tzinfo=None)
            datetime_str = dt_utc.strftime("%Y-%m-%d %H:%M:%S")
            
        dt = _safe_parse_dt(datetime_str) or datetime.utcnow()
        
        u_obj = await db.get(User, user_id)
        user_def_chan = getattr(u_obj, "default_reminder_channel", "both") or "both"
        explicit_chan = entities.get("channel") or entities.get("reminder_channel")
        if not explicit_chan and entities.get("call_reminders") is True:
            explicit_chan = "call"
        final_chan = explicit_chan or user_def_chan
        call_rem = final_chan in ("call", "both")

        ev = CalendarEvent(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=title,
            type=entities.get("type", "other"),
            date=dt,
            notes=entities.get("notes"),
            reminders_enabled=True,
            call_reminders=call_rem,
            reminder_channel=final_chan,
            reminder_minutes=int(entities.get("reminder_minutes", 5)),
        )
        db.add(ev)

        if dt:
            from core.scheduler.task_scheduler import scheduler
            scheduler.schedule_unified_reminders(
                module="calendar_event",
                item_id=ev.id,
                title=ev.title,
                trigger_time=ev.date,
                user_id=user_id,
                reminders_enabled=ev.reminders_enabled,
                call_reminders=ev.call_reminders,
                reminder_minutes=ev.reminder_minutes,
                reminder_channel=final_chan,
            )
            await _add_user_reminder_row(db, user_id, f"Calendar: {ev.title}", "scheduled_calls", dt - timedelta(hours=24))
                    
        return {"status": "success", "message": f"Added calendar event '{title}'", "data": {"title": ev.title, "date": ev.date.isoformat()}}

    elif action == "update":
        stmt = select(CalendarEvent).where(CalendarEvent.user_id == user_id, CalendarEvent.title.ilike(f"%{title}%")).order_by(CalendarEvent.created_at.desc())
        ev = (await db.execute(stmt)).scalars().first()
        if not ev:
            return await _process_calendar("create", entities, user_id, db)
            
        time_str = entities.get("time")
        date_str = entities.get("date")
        if date_str or time_str:
            d_str = date_str or ev.date.strftime("%Y-%m-%d")
            t_str = time_str or ev.date.strftime("%H:%M")
            dt = _safe_parse_dt(f"{d_str} {t_str}")
            if dt: ev.date = dt
            
        if "type" in entities: ev.type = entities["type"]
        if "notes" in entities: ev.notes = entities["notes"]
        
        return {"status": "success", "message": f"Updated calendar event '{ev.title}'", "data": {"title": ev.title, "date": ev.date.isoformat()}}

    elif action == "read":
        stmt = select(CalendarEvent).where(CalendarEvent.user_id == user_id)
        if title: stmt = stmt.where(CalendarEvent.title.ilike(f"%{title}%"))
        events = (await db.execute(stmt)).scalars().all()
        if not events: return {"status": "success", "data": [], "message": "No matching calendar events."}
        data = [{"title": e.title, "date": e.date.isoformat(), "type": e.type} for e in events]
        return {"status": "success", "data": data, "message": f"Found {len(events)} calendar events."}

    elif action == "delete":
        if not entities or not title:
            from sqlalchemy import delete
            await db.execute(delete(CalendarEvent).where(CalendarEvent.user_id == user_id))
            return {"status": "success", "message": "Deleted all calendar events."}
            
        stmt = select(CalendarEvent).where(CalendarEvent.user_id == user_id, CalendarEvent.title.ilike(f"%{title}%"))
        ev = (await db.execute(stmt)).scalars().first()
        if ev:
            await db.delete(ev)
            return {"status": "success", "message": f"Deleted calendar event '{ev.title}'"}
        return {"status": "success", "message": f"Could not find calendar event {title}"}
        
    return {"status": "error", "message": "Unknown action"}

def _clean_inventory_specs(raw_name: str, raw_status: str | None = None, entities: dict | None = None) -> dict:
    import re
    text = (raw_name or "").strip()
    words_map = {
        "one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0, "five": 5.0,
        "six": 6.0, "seven": 7.0, "eight": 8.0, "nine": 9.0, "ten": 10.0,
        "half": 0.5, "dozen": 12.0
    }
    units = [
        "packets", "packet", "pkts", "pkt", "kgs", "kg", "kilos", "kilo",
        "grams", "gram", "gms", "gm", "g", "liters", "liter", "litres", "litre", "ltrs", "ltr", "l",
        "bottles", "bottle", "boxes", "box", "cans", "can", "bags", "bag",
        "pieces", "piece", "pcs"
    ]
    
    qty = None
    unit = (entities or {}).get("unit")
    status = raw_status or "in_stock"
    
    low_text = text.lower()
    if any(k in low_text for k in ["need to buy", "to buy", "buy", "want to buy", "get", "purchase"]):
        status = "to_buy"
    elif any(k in low_text for k in ["finished", "ran out", "out of stock", "empty", "over", "theernnu"]):
        status = "out_of_stock"
    elif any(k in low_text for k in ["low", "running low", "almost"]):
        status = "low"

    # Number + attached unit e.g. "5kg", "2L"
    m_att = re.search(r"\b(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?\b", text)
    if m_att:
        qty = float(m_att.group(1))
        att_u = (m_att.group(2) or "").lower()
        if att_u in units:
            unit = att_u

    if not qty:
        for w, val in words_map.items():
            if re.search(r"\b" + w + r"\b", text, re.IGNORECASE):
                qty = val
                break

    if not unit:
        for u in units:
            if re.search(r"\b" + u + r"\b", text, re.IGNORECASE):
                unit = u
                break

    clean = text
    clean = re.sub(
        r"\b(?:we\s+)?(?:i\s+)?(?:need\s+to\s+buy|want\s+to\s+buy|buy|to\s+buy|get|purchase|"
        r"we\s+have|i\s+have|have|is\s+finished|finished|ran\s+out\s+of|out\s+of\s+stock|"
        r"is\s+empty|empty|low\s+on|at\s+home)\b",
        "", clean, flags=re.IGNORECASE
    )
    for w in words_map:
        clean = re.sub(r"\b" + w + r"\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\b\d+(?:\.\d+)?\s*(?:" + "|".join(units) + r")?\b", "", clean, flags=re.IGNORECASE)
    for u in units:
        clean = re.sub(r"\b" + u + r"\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\b(?:we|i|our|of|more|some|a|an|the|is|are)\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\s+", " ", clean).strip(" ,.-")
    clean = clean.title() if clean else "Item"

    explicit_qty = (entities or {}).get("quantity_to_buy") if (entities or {}).get("quantity_to_buy") is not None else (entities or {}).get("quantity")
    if explicit_qty is not None and float(explicit_qty) > 0:
        final_qty = float(explicit_qty)
    else:
        final_qty = qty or 1.0

    return {
        "name": clean,
        "quantity": final_qty,
        "unit": unit,
        "status": status,
    }


async def _process_inventory(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    from models.database import InventoryItem
    from app.intelligence.inventory_parser import clean_canonical_item_name, resolve_category

    raw_item = (entities.get("name") or entities.get("item_name") or entities.get("item") or "").strip()
    item = clean_canonical_item_name(raw_item) if raw_item else ""
    unit = entities.get("unit")
    status = entities.get("status") or "to_buy"
    need_status = entities.get("need_status") or ("out_of_stock" if status == "out_of_stock" else ("running_low" if status == "low" else "normal"))
    purchase_status = entities.get("purchase_status") or ("needed" if status in ("to_buy", "low", "out_of_stock") else "not_needed")

    # Reject generic dummy query terms
    if item.lower() in ("products", "shopping", "groceries", "items", "things", "shopping with groceries", "shopping item", "something", "item"):
        if action != "read":
            return {"status": "success", "message": "Ignored generic term", "data": {}}

    is_increment = bool(entities.get("is_increment", False))
    inc_val = entities.get("increment_amount")

    # ── QUERY PURCHASE STATUS: "Have I bought the oil?" ──────────────────────
    if action == "query_purchase":
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item}%")).order_by(InventoryItem.created_at.desc())
        existing = (await db.execute(stmt)).scalars().first()
        if not existing:
            return {"status": "success", "message": f"'{item}' is not currently on your shopping list or inventory.", "data": {}}
        if existing.purchase_status == "purchased" or (existing.status == "in_stock" and (existing.quantity_to_buy or 0) == 0):
            return {"status": "success", "message": f"Yes, '{existing.name}' is already purchased and available at home.", "data": {"name": existing.name, "purchase_status": "purchased"}}
        else:
            qty_str = f" ({existing.quantity_to_buy:g} {existing.unit or ''})".strip() if existing.quantity_to_buy else ""
            return {"status": "success", "message": f"No, '{existing.name}'{qty_str} is still pending on your shopping list.", "data": {"name": existing.name, "purchase_status": "needed"}}

    # ── USE / CONSUME STOCK: "We used 1 kg of rice" ───────────────────────────
    if action == "use":
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item}%")).order_by(InventoryItem.created_at.desc())
        existing = (await db.execute(stmt)).scalars().first()
        use_qty = float(entities.get("quantity") or 1.0)
        if not existing:
            return {"status": "error", "message": f"Could not find inventory item '{item}' to use."}
        existing.quantity = max(0.0, (existing.quantity or 0.0) - use_qty)
        if existing.quantity == 0.0:
            existing.status = "out_of_stock"
            existing.need_status = "out_of_stock"
        existing.updated_at = datetime.utcnow()
        u_str = f" {existing.unit}" if existing.unit else ""
        return {
            "status": "success",
            "message": f"Used {use_qty:g}{u_str} of '{existing.name}'. Remaining home stock: {existing.quantity:g}{u_str}.",
            "data": {"name": existing.name, "quantity": existing.quantity, "status": existing.status}
        }

    # ── REOPEN PURCHASED ITEM: "I still need rice; add it back" ───────────────
    if action == "reopen":
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item}%")).order_by(InventoryItem.created_at.desc())
        existing = (await db.execute(stmt)).scalars().first()
        if existing:
            existing.purchase_status = "needed"
            existing.status = "to_buy"
            existing.updated_at = datetime.utcnow()
            return {
                "status": "success",
                "message": f"Restored '{existing.name}' to your shopping list.",
                "data": {"name": existing.name, "status": existing.status, "purchase_status": "needed"}
            }
        # If not existing, let it fall through to create below
        action = "create"

    # ── CREATE / ADD OR UPDATE IN PLACE ──────────────────────────────────────
    if action == "create":
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item}%")).order_by(InventoryItem.created_at.desc())
        existing = (await db.execute(stmt)).scalars().first()

        req_stock_qty = entities.get("quantity")
        req_tobuy_qty = entities.get("quantity_to_buy")
        qty_status = entities.get("quantity_status") or ("specified" if (req_tobuy_qty is not None or req_stock_qty is not None) else "unspecified")

        if existing:
            # Explicit increment
            if is_increment and inc_val:
                existing.quantity = (existing.quantity or 0.0) + float(inc_val)
                if existing.status in ("out_of_stock", "to_buy") and existing.quantity > 0:
                    existing.status = "in_stock"
                existing.updated_at = datetime.utcnow()
                u_str = f" {existing.unit}" if existing.unit else ""
                return {
                    "status": "success",
                    "message": f"Added {float(inc_val):g}{u_str} more '{existing.name}'. Total home stock is now {existing.quantity:g}{u_str}.",
                    "data": {"name": existing.name, "quantity": existing.quantity, "status": existing.status}
                }

            # Update existing record fields safely preserving dual state
            if req_stock_qty is not None:
                existing.quantity = float(req_stock_qty)
            if req_tobuy_qty is not None:
                existing.quantity_to_buy = float(req_tobuy_qty)
            elif status in ("to_buy", "out_of_stock", "low", "needed") and "quantity_to_buy" in entities:
                existing.quantity_to_buy = None

            if unit:
                existing.unit = unit
            if entities.get("package_size"):
                existing.package_size = entities["package_size"]
            if entities.get("notes"):
                existing.notes = entities["notes"]

            existing.status = status
            existing.need_status = need_status
            existing.purchase_status = purchase_status
            existing.quantity_status = qty_status
            existing.updated_at = datetime.utcnow()

            # Format descriptive response
            unit_disp = f" {existing.unit}" if existing.unit else ""
            if existing.quantity_to_buy is not None:
                qty_desc = f"{existing.quantity_to_buy:g}{unit_disp}"
            elif existing.quantity is not None and existing.quantity > 0:
                qty_desc = f"{existing.quantity:g}{unit_disp} in stock"
            else:
                qty_desc = "quantity unspecified"

            status_desc = "out of stock" if status == "out_of_stock" else ("running low" if status == "low" else "needed")
            return {
                "status": "success",
                "message": f"Updated '{existing.name}' ({qty_desc} - {status_desc}) on shopping list.",
                "data": {
                    "id": existing.id,
                    "name": existing.name,
                    "quantity": existing.quantity,
                    "quantity_to_buy": existing.quantity_to_buy,
                    "unit": existing.unit,
                    "status": existing.status,
                    "purchase_status": existing.purchase_status,
                }
            }

        # Brand-new record
        inv = InventoryItem(
            id=str(uuid.uuid4()),
            user_id=user_id,
            name=item,
            original_name=raw_item,
            category=entities.get("category") or resolve_category(item),
            status=status,
            need_status=need_status,
            purchase_status=purchase_status,
            quantity=float(req_stock_qty) if req_stock_qty is not None else None,
            quantity_to_buy=float(req_tobuy_qty) if req_tobuy_qty is not None else None,
            quantity_status=qty_status,
            unit=unit,
            package_size=entities.get("package_size"),
            priority=entities.get("priority", "normal"),
            notes=entities.get("notes"),
            source=entities.get("source", "ai_chat"),
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(inv)

        unit_disp = f" {inv.unit}" if inv.unit else ""
        if inv.quantity_to_buy is not None:
            qty_desc = f"{inv.quantity_to_buy:g}{unit_disp}"
        elif inv.quantity is not None and inv.quantity > 0:
            qty_desc = f"{inv.quantity:g}{unit_disp} at home"
        else:
            qty_desc = "unspecified quantity"

        if status == "out_of_stock":
            msg = f"Added '{inv.name}' to shopping list (out of stock, {qty_desc})."
        elif status == "low":
            msg = f"Recorded '{inv.name}' as running low ({qty_desc}) on shopping list."
        else:
            msg = f"Added '{inv.name}' ({qty_desc}) to your shopping list."

        return {
            "status": "success",
            "message": msg,
            "data": {
                "id": inv.id,
                "name": inv.name,
                "quantity": inv.quantity,
                "quantity_to_buy": inv.quantity_to_buy,
                "unit": inv.unit,
                "status": inv.status,
                "purchase_status": inv.purchase_status,
            }
        }

    # ── UPDATE RECORD: "Change the rice quantity to 5 kg" ────────────────────
    elif action == "update":
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item}%")).order_by(InventoryItem.created_at.desc())
        inv = (await db.execute(stmt)).scalars().first()
        if not inv:
            return {"status": "error", "message": f"Could not find inventory item '{item}' to update."}

        if is_increment and inc_val:
            inv.quantity = (inv.quantity or 0.0) + float(inc_val)
        else:
            if "quantity_to_buy" in entities:
                inv.quantity_to_buy = float(entities["quantity_to_buy"]) if entities["quantity_to_buy"] is not None else None
            elif "quantity" in entities and entities.get("quantity") is not None:
                inv.quantity_to_buy = float(entities["quantity"])
            if "status" in entities:
                inv.status = entities["status"]
            if "need_status" in entities:
                inv.need_status = entities["need_status"]
            if "purchase_status" in entities:
                inv.purchase_status = entities["purchase_status"]
            if "unit" in entities and entities["unit"]:
                inv.unit = entities["unit"]
            if "category" in entities and entities["category"]:
                inv.category = entities["category"]
            if "notes" in entities:
                inv.notes = entities["notes"]

        inv.updated_at = datetime.utcnow()
        u_str = f" {inv.unit}" if inv.unit else ""
        q_str = f"{inv.quantity_to_buy:g}{u_str}" if inv.quantity_to_buy is not None else "unspecified"
        return {
            "status": "success",
            "message": f"Updated '{inv.name}' quantity to {q_str}.",
            "data": {"id": inv.id, "name": inv.name, "quantity_to_buy": inv.quantity_to_buy, "status": inv.status}
        }

    # ── COMPLETE / MARK PURCHASED: "I bought the rice" ───────────────────────
    elif action in ("complete", "mark_purchased"):
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item}%")).order_by(InventoryItem.created_at.desc())
        inv = (await db.execute(stmt)).scalars().first()
        if not inv:
            c_name = clean_canonical_item_name(item)
            if c_name and c_name != item:
                stmt2 = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{c_name}%")).order_by(InventoryItem.created_at.desc())
                inv = (await db.execute(stmt2)).scalars().first()

        purchased_qty = float(entities.get("quantity") or (inv.quantity_to_buy if inv and inv.quantity_to_buy else 1.0) or 1.0)

        if not inv:
            # If not already on shopping list, create directly in home inventory as in_stock
            final_name = clean_canonical_item_name(item) or item
            inv = InventoryItem(
                id=str(uuid.uuid4()),
                user_id=user_id,
                name=final_name,
                original_name=raw_item,
                category=entities.get("category") or resolve_category(final_name),
                status="in_stock",
                need_status="normal",
                purchase_status="purchased",
                quantity=purchased_qty,
                quantity_to_buy=0.0,
                unit=entities.get("unit") or unit,
                source="ai_chat",
                last_restocked=datetime.utcnow(),
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
            db.add(inv)
        else:
            inv.quantity = (inv.quantity or 0.0) + purchased_qty
            inv.quantity_to_buy = 0.0
            inv.status = "in_stock"
            inv.purchase_status = "purchased"
            if entities.get("unit"):
                inv.unit = entities["unit"]
            inv.last_restocked = datetime.utcnow()
            inv.updated_at = datetime.utcnow()

        u_str = f" {inv.unit}" if inv.unit else ""
        return {
            "status": "success",
            "message": f"Marked '{inv.name}' as purchased. Home stock updated to {inv.quantity:g}{u_str}.",
            "data": {"id": inv.id, "name": inv.name, "quantity": inv.quantity, "status": inv.status, "purchase_status": "purchased"}
        }

    # ── READ / QUERY: "What do we need to buy?", "Show my shopping list" ─────
    elif action == "read":
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id)
        filter_status = str(entities.get("status") or "").lower()

        if filter_status in ("to_buy", "needed", "out_of_stock", "shopping"):
            stmt = stmt.where(
                (InventoryItem.purchase_status == "needed") |
                (InventoryItem.status.in_(("to_buy", "out_of_stock", "low", "needed"))) |
                ((InventoryItem.quantity_to_buy.is_not(None)) & (InventoryItem.quantity_to_buy > 0))
            )
        elif filter_status == "in_stock":
            stmt = stmt.where(InventoryItem.status == "in_stock")
        elif item:
            stmt = stmt.where(InventoryItem.name.ilike(f"%{item}%"))

        invs = (await db.execute(stmt.order_by(InventoryItem.created_at.desc()))).scalars().all()
        if not invs:
            if filter_status in ("to_buy", "needed", "shopping"):
                return {"status": "success", "data": [], "message": "Your shopping list is clear — nothing needs to be bought right now."}
            return {"status": "success", "data": [], "message": "No matching inventory items."}

        data = [
            {
                "id": i.id,
                "name": i.name,
                "category": i.category or "Groceries",
                "quantity": i.quantity,
                "quantity_to_buy": i.quantity_to_buy,
                "quantity_status": i.quantity_status,
                "unit": i.unit,
                "status": i.status,
                "need_status": i.need_status,
                "purchase_status": i.purchase_status,
            }
            for i in invs
        ]
        items_summary = []
        for i in invs:
            u = f" {i.unit}" if i.unit else ""
            if i.quantity_to_buy is not None:
                items_summary.append(f"{i.name} ({i.quantity_to_buy:g}{u})")
            elif i.quantity is not None and i.quantity > 0:
                items_summary.append(f"{i.name} ({i.quantity:g}{u} in stock)")
            else:
                items_summary.append(f"{i.name} (unspecified)")

        return {
            "status": "success",
            "data": data,
            "message": f"Shopping list ({len(invs)} items):\n• " + "\n• ".join(items_summary)
        }

    # ── DELETE / REMOVE: "Remove biscuits from my shopping list" ──────────────
    elif action == "delete":
        if not item or item.lower() in ("all", "everything"):
            from sqlalchemy import delete
            await db.execute(delete(InventoryItem).where(InventoryItem.user_id == user_id))
            return {"status": "success", "message": "Cleared all items from your shopping list and inventory."}

        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item}%"))
        inv = (await db.execute(stmt)).scalars().first()
        if inv:
            item_name = inv.name
            await db.delete(inv)
            return {"status": "success", "message": f"Removed '{item_name}' from your shopping list."}
        return {"status": "error", "message": f"Could not find shopping item '{item}' to remove."}

    return {"status": "error", "message": "Unknown action"}


async def _process_timeline(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    from models.database import TimelineEvent
    title = entities.get("title", entities.get("name", ""))
    
    if action == "create":
        time_str = entities.get("time") or "06:00"
        date_str = entities.get("date") or entities.get("start_time")
        if date_str:
            datetime_str = f"{date_str} {time_str}" if "T" not in str(date_str) else str(date_str)
        else:
            zone = ZoneInfo("Asia/Kolkata")
            now_local = datetime.now(zone)
            target_date = now_local.date()
            if now_local.hour >= 6:
                target_date += timedelta(days=1)
            target_local = datetime.combine(target_date, datetime.min.time().replace(hour=6, minute=0))
            datetime_str = target_local.strftime("%Y-%m-%d %H:%M:%S")

        dt = _safe_parse_dt(datetime_str) if datetime_str else datetime.utcnow()
        te_type = entities.get("type", "routine")
        
        u_obj = await db.get(User, user_id)
        user_def_chan = getattr(u_obj, "default_reminder_channel", "both") or "both"
        explicit_chan = entities.get("channel") or entities.get("reminder_channel")
        if not explicit_chan and entities.get("call_reminders") is True:
            explicit_chan = "call"
        final_chan = explicit_chan or user_def_chan
        call_rem = final_chan in ("call", "both")

        te = TimelineEvent(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=title,
            type=te_type,
            recurrence=entities.get("recurrence") or ("daily" if te_type == "routine" else None),
            start_time=dt,
            reminders_enabled=True,
            call_reminders=call_rem,
            reminder_channel=final_chan,
            reminder_minutes=int(entities.get("reminder_minutes", 5)),
        )
        db.add(te)

        if dt:
            from core.scheduler.task_scheduler import scheduler
            scheduler.schedule_unified_reminders(
                module="timeline_event",
                item_id=te.id,
                title=te.title,
                trigger_time=te.start_time,
                user_id=user_id,
                reminders_enabled=te.reminders_enabled,
                call_reminders=te.call_reminders,
                reminder_minutes=te.reminder_minutes,
                reminder_channel=final_chan,
            )
                
        return {"status": "success", "message": f"Added timeline event '{title}'", "data": {"title": te.title, "start_time": te.start_time.isoformat()}}

    elif action == "update":
        stmt = select(TimelineEvent).where(TimelineEvent.user_id == user_id, TimelineEvent.title.ilike(f"%{title}%")).order_by(TimelineEvent.created_at.desc())
        te = (await db.execute(stmt)).scalars().first()
        if not te: return await _process_timeline("create", entities, user_id, db)
        
        if "time" in entities or "start_time" in entities:
            dt = _safe_parse_dt(entities.get("time", entities.get("start_time")))
            if dt: te.start_time = dt
        if "recurrence" in entities: te.recurrence = entities["recurrence"]
        if "type" in entities: te.type = entities["type"]
        return {"status": "success", "message": f"Updated timeline event '{te.title}'", "data": {"title": te.title, "start_time": te.start_time.isoformat()}}

    elif action == "read":
        stmt = select(TimelineEvent).where(TimelineEvent.user_id == user_id)
        if title: stmt = stmt.where(TimelineEvent.title.ilike(f"%{title}%"))
        evs = (await db.execute(stmt)).scalars().all()
        if not evs: return {"status": "success", "data": [], "message": "No matching timeline events."}
        data = [{"title": e.title, "start_time": e.start_time.isoformat(), "recurrence": e.recurrence} for e in evs]
        return {"status": "success", "data": data, "message": f"Found {len(evs)} timeline events."}

    elif action == "delete":
        if not entities or not title:
            from sqlalchemy import delete
            await db.execute(delete(TimelineEvent).where(TimelineEvent.user_id == user_id))
            return {"status": "success", "message": "Deleted all timeline events."}
            
        stmt = select(TimelineEvent).where(TimelineEvent.user_id == user_id, TimelineEvent.title.ilike(f"%{title}%"))
        te = (await db.execute(stmt)).scalars().first()
        if te:
            await db.delete(te)
            return {"status": "success", "message": f"Deleted timeline event '{te.title}'"}
        return {"status": "success", "message": f"Could not find timeline event {title}"}
        
    return {"status": "error", "message": "Unknown action"}

async def _process_shopping(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    from models.database import ShoppingItem
    # Normalize entity keys — semantic pipeline sends 'name', legacy sent 'item'/'item_name'
    item_name = (entities.get("name") or entities.get("item_name") or entities.get("item") or "").strip()
    # Filter out generic dummy words that are not real shopping items
    if not item_name or item_name.lower() in ("products", "shopping", "groceries", "items", "things", "shopping with groceries", "shopping item", "something", "item", "stuff"):
        return {"status": "success", "message": "Ignored generic term", "data": {}}

    search_query = entities.get("search_query") or item_name or ""
    budget = entities.get("budget") or entities.get("amount", "")

    if action == "delete" and not entities:
        from sqlalchemy import delete
        await db.execute(delete(ShoppingItem).where(ShoppingItem.user_id == user_id))
        return {"status": "success", "message": "Cleared shopping list."}

    if action in ("create", "update"):
        # Fetch product results from SearXNG images category (returns image thumbnails)
        product_results = []
        try:
            import asyncio
            from core.llm.web_search import _search_searxng
            query = search_query + (f" under {budget}" if budget else "")
            # Try images first for rich product cards, fall back to general
            for category in ("images", "general"):
                res = await asyncio.to_thread(_search_searxng, query, 6, category)
                if res and res.get("structured"):
                    for r in res["structured"][:5]:
                        if r.get("title") and r.get("url"):
                            product_results.append({
                                "title": r["title"],
                                "url": r["url"],
                                "image_url": r.get("image_url", r.get("img_src", "")),
                                "snippet": r.get("snippet", ""),
                                "price": r.get("price", ""),
                            })
                if product_results:
                    break
        except Exception as e:
            logger.warning(f"[SHOPPING] SearXNG product search failed: {e}")

        # Persist the shopping item — use `title` column (correct schema)
        stmt = select(ShoppingItem).where(ShoppingItem.user_id == user_id, ShoppingItem.title.ilike(f"%{item_name}%"))
        existing = (await db.execute(stmt)).scalars().first()

        import json as _json
        results_json = _json.dumps(product_results)

        if existing and action == "update":
            # Store results in a column that actually exists (images or notes)
            if hasattr(existing, "images"): existing.images = results_json
            if hasattr(existing, "notes"): existing.notes = f"Search results updated"
            return {"status": "success", "message": f"Updated shopping results for '{item_name}'", "data": {"title": item_name, "results": product_results}}

        shop = ShoppingItem(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=item_name,   # correct column name
            status="wanted",
        )
        # Mirror this to the inventory list so it shows up on the Inventory page as "to_buy"
        from models.database import InventoryItem
        inv_stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item_name}%"))
        inv_existing = (await db.execute(inv_stmt)).scalars().first()
        if inv_existing:
            inv_existing.status = "to_buy"
            inv_existing.quantity_to_buy = max(getattr(inv_existing, "quantity_to_buy", 0.0) or 1.0, 1.0)
        else:
            db.add(InventoryItem(
                id=str(uuid.uuid4()),
                user_id=user_id,
                name=item_name,
                category="Groceries", # Default category for shopping
                status="to_buy",
                quantity=0.0,
                quantity_to_buy=1.0,
                purchase_status="pending"
            ))
            
        try:
            from api.websocket import manager as _ws_manager
            import asyncio as _aio
            _aio.ensure_future(_ws_manager.broadcast(
                {"type": "extraction_complete", "intent": "inventory",
                 "items": [{"category": "inventory", "title": item_name}]},
                target_user_id=user_id,
            ))
        except Exception:
            pass

        # Only write to columns that exist on the model
        if hasattr(shop, "images"): shop.images = results_json
        if hasattr(shop, "max_price") and budget: shop.max_price = float(str(budget).replace(",", "").replace("₹", "")) if budget else None
        if hasattr(shop, "search_query"): shop.search_query = search_query

        db.add(shop)
        return {
            "status": "success",
            "message": f"Added '{item_name}' to shopping list with {len(product_results)} product suggestions",
            "data": {"title": item_name, "results": product_results}
        }

    elif action == "read":
        stmt = select(ShoppingItem).where(ShoppingItem.user_id == user_id)
        items = (await db.execute(stmt)).scalars().all()
        if not items:
            return {"status": "success", "data": [], "message": "Shopping list is empty."}
        data = [{"title": i.title, "status": getattr(i, "status", "")} for i in items]
        return {"status": "success", "data": data, "message": f"Found {len(items)} shopping items."}

    elif action == "delete":
        stmt = select(ShoppingItem).where(ShoppingItem.user_id == user_id, ShoppingItem.title.ilike(f"%{item_name}%"))
        shop = (await db.execute(stmt)).scalars().first()
        if shop:
            await db.delete(shop)
            
            # Also remove or update from inventory if it exists there
            from models.database import InventoryItem
            inv_stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item_name}%"))
            inv_existing = (await db.execute(inv_stmt)).scalars().first()
            if inv_existing and inv_existing.status == "needed":
                await db.delete(inv_existing)
                try:
                    from api.websocket import manager as _ws_manager
                    import asyncio as _aio
                    _aio.ensure_future(_ws_manager.broadcast(
                        {"type": "extraction_complete", "intent": "inventory",
                         "items": [{"category": "inventory", "title": item_name}]},
                        target_user_id=user_id,
                    ))
                except Exception:
                    pass
                
            return {"status": "success", "message": f"Removed '{shop.title}' from shopping list."}
        return {"status": "error", "message": f"Could not find '{item_name}' in shopping list."}

    return {"status": "error", "message": "Unknown shopping action"}


async def _process_memory(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    # "what do you remember about me" — a QUERY. Must run BEFORE the content
    # check below (a read has no content to look for).
    if action == "read":
        stmt = (
            select(Memory)
            .where(Memory.user_id == user_id)
            .order_by(Memory.reinforce_count.desc(), Memory.saved_at.desc())
            .limit(30)
        )
        mems = (await db.execute(stmt)).scalars().all()
        data = [
            {"content": m.content, "type": m.type, "category": m.category}
            for m in mems
        ]
        if not data:
            return {"status": "success", "data": [], "message": "I have not learned anything about you yet."}
        return {
            "status": "success",
            "data": data,
            "message": f"I remember {len(data)} thing(s) about you.",
        }


    content = entities.get("content")
    if not content:
        return {"status": "error", "message": "Missing memory content"}
        
    mtype = entities.get("type", "fact")
    category = entities.get("category", "general")
    
    from core.memory.semantic_memory import search_memories, index_memory, delete_memory_from_index
    
    if action == "create":
        # Duplicate detection using ChromaDB semantic search
        hits = search_memories(user_id, content, limit=1)
        if hits and hits[0]["score"] > 0.85:
            existing_id = hits[0]["memory_id"]
            existing = (await db.execute(select(Memory).where(Memory.id == existing_id))).scalar_one_or_none()
            if existing:
                existing.reinforce_count += 1
                return {"status": "success", "message": f"Reinforced existing memory: '{existing.content}'"}
                
        # Create new
        mem_id = str(uuid.uuid4())
        obj = Memory(
            id=mem_id,
            user_id=user_id,
            content=content,
            type=mtype,
            category=category,
            source="chat"
        )
        db.add(obj)
        
        # Add to index table within the same transaction
        db.add(SemanticMemoryIndex(
            id=str(uuid.uuid4()),
            user_id=user_id,
            memory_id=mem_id,
            chroma_id=f"mem::{mem_id}",
            text=content
        ))
        
        # We can flush so that it's physically there before we tell ChromaDB
        await db.flush()
        
        # Safely index it in ChromaDB synchronously
        index_memory(
            memory_id=mem_id,
            user_id=user_id,
            text=content,
            metadata={"type": mtype, "category": category, "source": "chat"}
        )
        
        return {"status": "success", "message": f"Memory saved: '{content}'"}
        
    elif action == "update":
        # Usually handled by create's reinforcement, but if explicit update is passed:
        hits = search_memories(user_id, content, limit=1)
        if hits and hits[0]["score"] > 0.7:
            existing_id = hits[0]["memory_id"]
            existing = (await db.execute(select(Memory).where(Memory.id == existing_id))).scalar_one_or_none()
            if existing:
                existing.content = content
                existing.type = mtype
                # Note: To correctly update ChromaDB, we should re-index it.
                index_memory(
                    memory_id=existing.id,
                    user_id=user_id,
                    text=content,
                    metadata={"type": mtype, "category": category, "source": "chat"}
                )
                return {"status": "success", "message": f"Memory updated to: '{content}'"}
        return {"status": "error", "message": "No closely matching memory found to update"}
        
    elif action == "delete":
        if not entities or not content:
            from sqlalchemy import delete
            await db.execute(delete(Memory).where(Memory.user_id == user_id))
            await db.execute(delete(SemanticMemoryIndex).where(SemanticMemoryIndex.user_id == user_id))
            return {"status": "success", "message": "Deleted all memories."}
            
        hits = search_memories(user_id, content, limit=1)
        if hits and hits[0]["score"] > 0.7:
            existing_id = hits[0]["memory_id"]
            existing = (await db.execute(select(Memory).where(Memory.id == existing_id))).scalar_one_or_none()
            if existing:
                await db.execute(Memory.__table__.delete().where(Memory.id == existing_id))
                # Delete from SQLite index
                await db.execute(SemanticMemoryIndex.__table__.delete().where(SemanticMemoryIndex.memory_id == existing_id))
                # Delete from ChromaDB
                delete_memory_from_index(existing_id)
                return {"status": "success", "message": f"Forgot memory: '{existing.content}'"}
                
        # Fallback to lexical search if semantic failed
        existing = (await db.execute(
            select(Memory).where(and_(Memory.user_id == user_id, Memory.content.ilike(f"%{content[:50]}%")))
        )).scalars().first()
        if existing:
            await db.execute(Memory.__table__.delete().where(Memory.id == existing.id))
            await db.execute(SemanticMemoryIndex.__table__.delete().where(SemanticMemoryIndex.memory_id == existing.id))
            delete_memory_from_index(existing.id)
            return {"status": "success", "message": f"Forgot memory: '{existing.content}'"}
            
        return {"status": "error", "message": "Could not find a matching memory to forget."}
        
    return {"status": "error", "message": f"Unsupported memory action: {action}"}


async def _process_habit(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    from models.database import Habit, TimelineEvent
    title = (entities.get("title") or entities.get("name") or "").strip()
    if action == "create":
        if not title:
            return {"status": "error", "message": "Please specify the habit name."}
        time_str = entities.get("time") or "22:00"
        freq = entities.get("frequency") or entities.get("recurrence_rule") or "daily"
        days = entities.get("days")
        habit = Habit(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=title.title(),
            frequency=freq,
            time=time_str,
            days=days,
            is_active=True,
            reminders_enabled=True,
            call_reminders=True,
            reminder_channel="both",
        )
        db.add(habit)

        # Also add a corresponding TimelineEvent routine using user wall-clock local time
        zone = ZoneInfo("Asia/Kolkata")
        target_d = datetime.now(zone).date()
        hr, mn = 22, 0
        try:
            p_time = time_str.split(":")
            hr, mn = int(p_time[0]), int(p_time[1])
        except Exception:
            pass
        dt_local = datetime.combine(target_d, datetime.min.time().replace(hour=hr, minute=mn))
        te = TimelineEvent(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=habit.title,
            type="routine",
            recurrence=freq,
            start_time=dt_local,
            reminders_enabled=True,
            call_reminders=True,
            reminder_channel="both",
        )
        db.add(te)

        return {
            "status": "success",
            "message": f"Created habit '{habit.title}'",
            "data": {"id": habit.id, "title": habit.title, "frequency": habit.frequency, "time": habit.time}
        }
    elif action == "delete":
        stmt = select(Habit).where(Habit.user_id == user_id)
        if entities.get("id"):
            stmt = stmt.where(Habit.id == entities["id"])
        elif title:
            stmt = stmt.where(Habit.title.ilike(f"%{title}%"))
        h = (await db.execute(stmt)).scalars().first()
        if h:
            del_title = h.title
            await db.delete(h)
            # Also clean up mirrored TimelineEvent routines
            te_stmt = select(TimelineEvent).where(
                TimelineEvent.user_id == user_id,
                TimelineEvent.type == "routine",
                TimelineEvent.title.ilike(f"%{del_title}%")
            )
            for te in (await db.execute(te_stmt)).scalars().all():
                await db.delete(te)
            return {"status": "success", "message": f"Deleted habit '{del_title}'."}
        return {"status": "error", "message": f"Could not find habit '{title}'."}
    return {"status": "error", "message": "Unknown action"}

