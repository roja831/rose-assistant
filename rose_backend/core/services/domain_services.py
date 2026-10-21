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
    User, Task, Expense, Bill, Medication, CalendarEvent,
    InventoryItem, ShoppingItem, MonthlyBudget, Memory, SemanticMemoryIndex, ReminderCall
)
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
                        module, action, entities, user_id, db, skip_duplicate_check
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


async def _dispatch_domain_action(module, action, entities, user_id, db, skip_duplicate_check):
    targeted = None
    if entities.get("id") and action in {"update", "delete", "mark_done", "complete", "mark_paid"}:
        targeted = await _mutate_targeted_record(module, action, entities, user_id, db)
    if targeted is not None:
        return targeted
    handlers = {
        "task": lambda: _process_task(action, entities, user_id, db, skip_duplicate_check),
        "expense": lambda: _process_expense(action, entities, user_id, db),
        "bill": lambda: _process_bill(action, entities, user_id, db, skip_duplicate_check),
        "medication": lambda: _process_medication(action, entities, user_id, db),
        "calendar": lambda: _process_calendar(action, entities, user_id, db),
        "timeline": lambda: _process_timeline(action, entities, user_id, db),
        "reminder": lambda: _process_reminder(action, entities, user_id, db),
        "inventory": lambda: _process_inventory(action, entities, user_id, db),
        "shopping": lambda: _process_shopping(action, entities, user_id, db),
        "memory": lambda: _process_memory(action, entities, user_id, db),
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
            row.is_paid = True
            row.paid_at = datetime.utcnow()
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
        "medication": {"name": ("new_title", "name", "medicine_name"), "dosage": ("dosage",), "frequency": ("frequency",), "time": ("time",), "instructions": ("instructions",)},
        "calendar": {"title": ("new_title", "title", "name"), "date": ("date", "start_time"), "type": ("type", "event_type"), "notes": ("notes", "description")},
        "timeline": {"title": ("new_title", "title", "name"), "start_time": ("start_time", "date", "time"), "recurrence": ("recurrence",), "type": ("type",)},
        "reminder": {"title": ("new_title", "title", "name"), "time": ("time", "date", "start_time"), "status": ("status",)},
        "inventory": {"name": ("new_title", "name", "title"), "quantity": ("quantity",), "quantity_to_buy": ("quantity_to_buy",), "unit": ("unit",), "status": ("status",)},
        "shopping": {"title": ("new_title", "title", "name"), "status": ("status",), "deadline": ("deadline", "date")},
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
        except Exception as _e:
            logger.debug(f"[DOMAIN_SYNC] WebSocket push skipped: {_e}")

    try:
        loop = _asyncio.get_event_loop()
        if loop.is_running():
            _asyncio.ensure_future(_push())
        else:
            loop.run_until_complete(_push())
    except Exception:
        pass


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
    
    # Combine date and time to parse deadline (default 12:00 AM if no time specified)
    datetime_str = None
    if date_str and time_str:
        datetime_str = f"{date_str} {time_str}"
    elif date_str:
        datetime_str = f"{date_str} 00:00:00"
    elif time_str:
        today_str = datetime.utcnow().strftime("%Y-%m-%d")
        datetime_str = f"{today_str} {time_str}"
        
    dt = _safe_parse_dt(datetime_str) if datetime_str else None
    if date_str and not dt:
        try:
            from app.intelligence.temporal_parser import normalize_date
            normalized_date = normalize_date(str(date_str))
            if normalized_date:
                dt = _safe_parse_dt(f"{normalized_date} {time_str or '00:00'}")
        except Exception:
            pass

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

        task = Task(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=title,
            deadline=dt,
            priority=entities.get("priority", "medium"),
            status="pending",
            reminders_enabled=True,
            call_reminders=call_rem,
            reminder_channel=final_chan,
            reminder_minutes=int(entities.get("reminder_minutes", 5)),
        )
        db.add(task)
        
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
            if dt:
                task.deadline = dt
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
            from models.database import TimelineEvent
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

# ─── Expenses & Budgets ─────────────────────────────────────────────────────
async def _process_expense(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    if "budget" in entities:
        return await _process_budget(action, entities, user_id, db)
        
    amount = float(entities.get("amount", 0))
    category = entities.get("category")
    if str(category or "").strip().lower() in {"expense", "expenses", "spending", "total spending", "all expenses"}:
        category = None
    
    if action == "create":
        if amount <= 0:
            return {"status": "error", "message": "Please tell me the expense amount before I record it."}
        category = category or "General"
        expense = Expense(
            id=str(uuid.uuid4()),
            user_id=user_id,
            amount=amount,
            category=category,
            description=entities.get("description", ""),
            date=datetime.utcnow()
        )
        db.add(expense)
        return {"status": "success", "message": f"Recorded expense of {amount} for {category}", "data": {"category": expense.category, "amount": expense.amount, "description": expense.description, "date": expense.date.isoformat()}}
        
    elif action == "update" or action == "delete":
        if action == "delete" and not entities:
            from sqlalchemy import delete
            await db.execute(delete(Expense).where(Expense.user_id == user_id))
            return {"status": "success", "message": "Deleted all expenses."}

        stmt = select(Expense).where(Expense.user_id == user_id)
        if category:
            stmt = stmt.where(Expense.category.ilike(f"%{category}%"))
        if action == "delete" and amount > 0:
            stmt = stmt.where(Expense.amount == amount)
        stmt = stmt.order_by(Expense.date.desc())
        exp = (await db.execute(stmt)).scalars().first()
        if not exp:
            if action == "update":
                return {"status": "error", "message": f"Could not find an expense for '{category or 'that item'}' to update."}
            return {"status": "error", "message": f"Could not find recent expense for '{category}'."}
            
        if action == "delete":
            await db.delete(exp)
            return {"status": "success", "message": f"Deleted expense of {exp.amount} for {exp.category}"}
        else:
            changed = False
            if amount > 0:
                exp.amount = amount
                changed = True
            if "description" in entities: exp.description = entities["description"]
            changed = changed or "description" in entities
            if not changed:
                return {"status": "error", "message": "I couldn't find an expense change to apply."}
            return {"status": "success", "message": f"Updated expense for {exp.category} to {amount}", "data": {"category": exp.category, "amount": exp.amount, "description": exp.description}}
            
    elif action == "read":
        stmt = select(Expense).where(Expense.user_id == user_id)
        if category: stmt = stmt.where(Expense.category.ilike(f"%{category}%"))
        exps = (await db.execute(stmt)).scalars().all()
        if not exps: return {"status": "success", "data": [], "message": "No matching expenses."}
        data = [{"category": e.category, "amount": e.amount, "description": e.description, "date": e.date.isoformat()} for e in exps]
        return {"status": "success", "data": data, "message": f"Found {len(exps)} expenses."}

    return {"status": "error", "message": "Unknown action"}

async def _process_budget(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    amount = float(entities.get("budget", 0))
    category = entities.get("category", "General")
    
    stmt = select(MonthlyBudget).where(MonthlyBudget.user_id == user_id, MonthlyBudget.category.ilike(f"%{category}%"))
    budget = (await db.execute(stmt)).scalars().first()
    
    if action == "delete":
        if not budget: return {"status": "error", "message": f"No budget found for {category}"}
        await db.delete(budget)
        return {"status": "success", "message": f"Deleted budget for {category}"}
        
    if budget:
        if amount > 0: budget.amount = amount
        return {"status": "success", "message": f"Updated {category} budget to {budget.amount}", "data": {"category": budget.category, "amount": budget.amount}}
    else:
        budget = MonthlyBudget(
            id=str(uuid.uuid4()),
            user_id=user_id,
            category=category,
            amount=amount,
            month=datetime.utcnow().strftime("%Y-%m")
        )
        db.add(budget)
        return {"status": "success", "message": f"Set {category} budget to {amount}", "data": {"category": budget.category, "amount": budget.amount}}

# ─── Bills ──────────────────────────────────────────────────────────────────
async def _process_bill(action: str, entities: dict, user_id: str, db: AsyncSession, skip_duplicate_check: bool = False) -> dict:
    name = entities.get("name", "")
    _check_name = (name or str(entities.get("title") or "")).lower()
    # Guard: Birthdays, anniversaries, meetings, appointments are NEVER bills!
    if any(k in _check_name for k in ("birthday", "anniversary", "wedding", "appointment", "meeting", "class", "exam", "party", "trip", "flight")):
        logger.warning(f"[BILL] Rerouting non-bill item '{name}' to calendar")
        cal_entities = dict(entities)
        cal_entities["title"] = name
        cal_entities["type"] = "birthday" if "birthday" in _check_name else "event"
        return await _process_calendar(action, cal_entities, user_id, db)

    amount_val = entities.get("amount")
    if not amount_val or float(amount_val) == 0:
        amount_val = entities.get("quantity", 0)
    try:
        amount = float(amount_val)
    except:
        amount = 0.0
    
    # "show my bills" / "what bills are due" — a QUERY, not a creation.
    if action == "read":
        stmt = select(Bill).where(Bill.user_id == user_id)
        
        status_filter = str(entities.get("status") or "").lower()
        if status_filter == "paid":
            stmt = stmt.where(Bill.is_paid == True)
        elif status_filter in ("unpaid", "pending", "due"):
            stmt = stmt.where(Bill.is_paid == False)
        # If no explicit status, we can return both, or default to unpaid. 
        # But if the user just asks "what are my bills", we probably want to see unpaid ones, 
        # or all of them so the LLM can decide. Let's return all, ordered by due_date.
        
        if name:
            stmt = stmt.where(Bill.name.ilike(f"%{name}%"))
        stmt = stmt.order_by(Bill.is_paid.asc(), Bill.due_date.asc().nulls_last()).limit(20)
        bills = (await db.execute(stmt)).scalars().all()
        
        if not bills:
            return {"status": "success", "data": [], "message": "You have no matching bills."}
            
        data = []
        for b in bills:
            data.append({
                "name": b.name,
                "amount": b.amount,
                "due_date": b.due_date.isoformat() if b.due_date else None,
                "is_paid": b.is_paid,
                "is_recurring": b.is_recurring
            })
            
        return {
            "status": "success",
            "data": data,
            "message": f"Found {len(bills)} bill(s).",
        }


    if action == "create":
        if not name.strip() or amount <= 0:
            return {"status": "error", "message": "Please provide the bill name and amount before I save it."}
        stmt = select(Bill).where(Bill.user_id == user_id, Bill.name.ilike(f"%{name}%"))
        existing = (await db.execute(stmt)).scalars().first()
        if existing and not skip_duplicate_check:
            return {
                "status": "pending_confirmation",
                "message": f"I found an existing bill for '{existing.name}'. Do you want me to update it?"
            }

        # ── Parse due_date robustly ───────────────────────────────────────────
        # Handles: ISO datetime, "25" (day of month), "September 25", "today"
        raw_due = entities.get("due_date") or entities.get("date") or ""
        bill_due = None

        if raw_due:
            # Try standard ISO parse first
            bill_due = _safe_parse_dt(str(raw_due))

            if bill_due is None:
                # Try temporal_parser (handles "25", "September 25", "Friday", etc.)
                try:
                    from app.intelligence.temporal_parser import normalize_date
                    date_attrs = {}
                    # If it's a plain number like "25" treat as day-of-month
                    if str(raw_due).strip().isdigit():
                        date_attrs = {"value": "DAY_OF_MONTH", "day": str(raw_due).strip()}
                    normalized = normalize_date(str(raw_due), date_attrs)
                    if normalized:
                        bill_due = _safe_parse_dt(normalized + "T06:00:00")
                except Exception as _tp_err:
                    logger.debug(f"[BILL] temporal_parser failed: {_tp_err}")

        if bill_due is None:
            # Default: 25th of next month at 06:00 if no date provided
            now = datetime.utcnow()
            try:
                bill_due = now.replace(day=25, hour=6, minute=0, second=0, microsecond=0)
                if bill_due < now:
                    if now.month == 12:
                        bill_due = bill_due.replace(year=now.year + 1, month=1)
                    else:
                        bill_due = bill_due.replace(month=now.month + 1)
            except ValueError:
                bill_due = now

        # Map recurring entity from semantic pipeline
        is_recurring_val = entities.get("recurring") or entities.get("is_recurring") or False
        if isinstance(is_recurring_val, str):
            is_recurring_val = is_recurring_val.lower() in ("true", "yes", "1", "monthly", "weekly")

        u_obj = await db.get(User, user_id)
        user_def_chan = getattr(u_obj, "default_reminder_channel", "both") or "both"
        explicit_chan = entities.get("channel") or entities.get("reminder_channel")
        if not explicit_chan and entities.get("call_reminders") is True:
            explicit_chan = "call"
        final_chan = explicit_chan or user_def_chan
        call_rem = final_chan in ("call", "both")

        bill = Bill(
            id=str(uuid.uuid4()),
            user_id=user_id,
            name=name,
            amount=amount,
            due_date=bill_due,
            is_paid=False,
            is_recurring=bool(is_recurring_val),
            reminders_enabled=True,
            call_reminders=call_rem,
            reminder_channel=final_chan,
            reminder_minutes=0 if (bill_due.hour == 6 and bill_due.minute == 0) else 5,
        )
        db.add(bill)
        if getattr(bill, 'due_date', None):
            rem_mins = bill.reminder_minutes
            from core.scheduler.task_scheduler import scheduler
            scheduler.schedule_unified_reminders(
                module="bill",
                item_id=bill.id,
                title=bill.name,
                trigger_time=bill.due_date,
                user_id=user_id,
                reminders_enabled=bill.reminders_enabled,
                call_reminders=bill.call_reminders,
                reminder_minutes=rem_mins,
                reminder_channel=final_chan,
            )
        return {"status": "success", "message": f"Added bill '{name}' due {bill_due.strftime('%d %b %Y')}", "data": {"name": bill.name, "amount": bill.amount, "due_date": bill_due.isoformat()}}
        
    elif action == "mark_paid":
        # ── Find the bill by name ──────────────────────────────────────────────
        bill_id_direct = entities.get("id")
        if bill_id_direct:
            stmt = select(Bill).where(Bill.id == bill_id_direct, Bill.user_id == user_id)
        elif name:
            stmt = select(Bill).where(Bill.user_id == user_id, Bill.name.ilike(f"%{name}%"), Bill.is_paid == False).order_by(Bill.due_date.asc().nulls_last())
        else:
            return {"status": "error", "message": "Please tell me which bill you've paid."}
        
        bill = (await db.execute(stmt)).scalars().first()
        
        if not bill:
            # Guard against meal routines or non-bill names accidentally triggering bill creation
            _non_bill_names = ("lunch", "dinner", "breakfast", "coffee", "tea", "sleep", "gym", "walk")
            if any(nb in (name or "").lower() for nb in _non_bill_names):
                logger.warning(f"[BILL] mark_paid rejected for non-bill item: '{name}'")
                return {"status": "error", "message": f"'{name}' is a routine, not a bill."}

            # Bill doesn't exist yet — create it as paid (user is reporting a payment)
            logger.info(f"[BILL] mark_paid: no existing bill found for '{name}', creating as paid record")
            # Allow zero-amount: user may just say "I paid the electricity bill" without the amount
            now_dt = datetime.utcnow()
            bill = Bill(
                id=str(uuid.uuid4()),
                user_id=user_id,
                name=name or "Unknown Bill",
                amount=amount if amount > 0 else 0.0,
                due_date=now_dt,
                is_paid=True,
                paid_at=now_dt,
                is_recurring=bool(entities.get("recurring") or entities.get("is_recurring") or False),
            )
            db.add(bill)
        else:
            # Update the amount if the user specified one
            if amount > 0:
                bill.amount = amount
            if not bill.is_paid:
                bill.is_paid = True
                bill.paid_at = datetime.utcnow()
        
        paid_amount = bill.amount
        paid_name = bill.name
        
        # ── Auto-create an Expense entry ──────────────────────────────────────
        try:
            from models.database import Expense
            # Bill category → expense category mapping
            _bill_cat_map = {
                "electricity": "Utilities", "electric": "Utilities",
                "water": "Utilities", "gas": "Utilities", "internet": "Utilities",
                "wifi": "Utilities", "broadband": "Utilities",
                "phone": "Utilities", "mobile": "Utilities", "recharge": "Utilities",
                "rent": "Housing", "house": "Housing",
                "insurance": "Insurance",
                "emi": "Loan", "loan": "Loan",
                "school": "Education", "college": "Education", "fees": "Education",
                "tv": "Entertainment", "streaming": "Entertainment",
            }
            bill_name_lower = paid_name.lower()
            expense_category = next(
                (v for k, v in _bill_cat_map.items() if k in bill_name_lower),
                "Bills"
            )
            
            expense = Expense(
                id=str(uuid.uuid4()),
                user_id=user_id,
                amount=paid_amount,
                currency="INR",
                category=expense_category,
                description=f"Bill payment: {paid_name}",
                date=datetime.utcnow(),
                merchant=getattr(bill, "provider", None) or paid_name,
                payment_method=None,
                source="chat",
            )
            db.add(expense)
            logger.info(f"[BILL] Auto-created expense entry for '{paid_name}' Rs. {paid_amount}")
        except Exception as _exp_err:
            logger.warning(f"[BILL] Could not auto-create expense: {_exp_err}")
        
        # ── Auto-generate next recurring bill ─────────────────────────────────
        next_due_msg = ""
        if bill.is_recurring and bill.due_date:
            next_due = bill.due_date
            if next_due.month == 12:
                next_due = next_due.replace(year=next_due.year + 1, month=1)
            else:
                import calendar as _cal
                _, last_day = _cal.monthrange(next_due.year, next_due.month + 1)
                next_due = next_due.replace(month=next_due.month + 1, day=min(next_due.day, last_day))
            
            new_bill = Bill(
                id=str(uuid.uuid4()),
                user_id=user_id,
                name=bill.name,
                amount=bill.amount,
                due_date=next_due,
                is_paid=False,
                is_recurring=True,
            )
            db.add(new_bill)
            
            try:
                from core.scheduler.task_scheduler import scheduler
                rem_mins = 0 if (next_due.hour == 6 and next_due.minute == 0) else 5
                scheduler.schedule_unified_reminders(
                    module="bill",
                    item_id=new_bill.id,
                    title=new_bill.name,
                    trigger_time=next_due,
                    user_id=user_id,
                    reminder_minutes=rem_mins,
                )
            except Exception as _sch_err:
                logger.warning(f"[BILL] Could not schedule next recurring reminder: {_sch_err}")
            
            next_due_msg = f" Next payment due on {next_due.strftime('%d %B %Y')}."
        
        # ── Broadcast so the Bills & Expenses pages refresh immediately ─────────
        try:
            from api.websocket import manager as _ws_manager
            import asyncio as _aio
            _aio.ensure_future(_ws_manager.broadcast(
                {"type": "extraction_complete", "intent": "bill",
                 "items": [{"category": "bill", "title": paid_name}]},
                target_user_id=user_id,
            ))
            _aio.ensure_future(_ws_manager.broadcast(
                {"type": "extraction_complete", "intent": "expense",
                 "items": [{"category": "expense", "title": paid_name}]},
                target_user_id=user_id,
            ))
        except Exception as _ws_err:
            logger.debug(f"[BILL] WS broadcast skipped: {_ws_err}")

        amount_str = f"Rs. {paid_amount:,.0f}" if paid_amount > 0 else "(amount not recorded)"
        return {
            "status": "success",
            "message": f"Marked '{paid_name}' as paid {amount_str} and added to expenses.{next_due_msg}",
            "data": {"name": paid_name, "amount": paid_amount, "is_paid": True},
        }

    elif action == "update" or action == "delete":
        if action == "delete" and not entities:
            from sqlalchemy import delete
            await db.execute(delete(Bill).where(Bill.user_id == user_id))
            return {"status": "success", "message": "Deleted all bills."}

        stmt = select(Bill).where(Bill.user_id == user_id, Bill.name.ilike(f"%{name}%")).order_by(Bill.created_at.desc())
        bill = (await db.execute(stmt)).scalars().first()
        if not bill:
            if action == "update":
                return {"status": "error", "message": f"Could not find a bill named '{name}' to update."}
            return {"status": "error", "message": f"Could not find a bill named '{name}'."}
            
        if action == "delete":
            await db.delete(bill)
            return {"status": "success", "message": f"Deleted bill '{bill.name}'"}
        else:
            if amount > 0: 
                bill.amount = amount
                # Try to update associated expense if it exists
                try:
                    from models.database import Expense
                    stmt_exp = select(Expense).where(Expense.user_id == user_id, Expense.description.ilike(f"Bill payment: %{bill.name}%")).order_by(Expense.date.desc())
                    expense = (await db.execute(stmt_exp)).scalars().first()
                    if expense:
                        expense.amount = amount
                except Exception as _e:
                    logger.warning(f"Could not update associated expense: {_e}")
            # Handle due date updates
            raw_due = entities.get("due_date") or entities.get("date") or ""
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
                    except Exception:
                        pass
                if bill_due:
                    bill.due_date = bill_due
                    from core.scheduler.task_scheduler import scheduler
                    rem_mins = 0 if (bill_due.hour == 6 and bill_due.minute == 0) else 5
                    scheduler.schedule_unified_reminders(
                        module="bill",
                        item_id=bill.id,
                        title=bill.name,
                        trigger_time=bill_due,
                        user_id=user_id,
                        reminder_minutes=rem_mins
                    )

            if not any(key in entities for key in ("amount", "due_date", "date", "status")):
                return {"status": "error", "message": "I couldn't find a bill change to apply."}
            msg = f"Updated bill '{bill.name}'"
            if "status" in entities:
                is_paid_val = str(entities["status"]).lower() == "paid"
                if is_paid_val and not bill.is_paid:
                    bill.is_paid = True
                    msg = f"Marked '{bill.name}' as paid."
                    if bill.is_recurring and bill.due_date:
                        # Calculate next month's due date
                        next_due = bill.due_date
                        if next_due.month == 12:
                            next_due = next_due.replace(year=next_due.year + 1, month=1)
                        else:
                            # Handle month lengths (e.g., Jan 31 -> Feb 28)
                            import calendar
                            _, last_day = calendar.monthrange(next_due.year, next_due.month + 1)
                            new_day = min(next_due.day, last_day)
                            next_due = next_due.replace(month=next_due.month + 1, day=new_day)
                        
                        new_bill = Bill(
                            id=str(uuid.uuid4()),
                            user_id=user_id,
                            name=bill.name,
                            amount=bill.amount,
                            due_date=next_due,
                            is_paid=False,
                            is_recurring=True
                        )
                        db.add(new_bill)
                        from core.scheduler.task_scheduler import scheduler
                        rem_mins = 0 if (next_due.hour == 6 and next_due.minute == 0) else 5
                        scheduler.schedule_unified_reminders(
                            module="bill",
                            item_id=new_bill.id,
                            title=new_bill.name,
                            trigger_time=next_due,
                            user_id=user_id,
                            reminder_minutes=rem_mins
                        )
                        msg += f" The next bill is scheduled for {next_due.strftime('%B %d, %Y')}."
                elif not is_paid_val:
                    bill.is_paid = False
            return {"status": "success", "message": msg}
            
    return {"status": "error", "message": "Unknown action"}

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
            normalized_time = normalize_time(str(time_str))
            if not normalized_time:
                return {"status": "error", "message": "Please specify a valid reminder time."}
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


def _dose_label(name: str, dose_time: str) -> str:
    """Human slot label for a multi-dose medicine ("Paracetamol (morning)").

    Each dose is its own row so it gets its own reminder call and its own
    entry on the day's timeline.
    """
    try:
        hour = int(str(dose_time).split(":")[0])
    except (ValueError, IndexError):
        return name
    if hour < 12:
        slot = "morning"
    elif hour < 17:
        slot = "afternoon"
    elif hour < 21:
        slot = "evening"
    else:
        slot = "night"
    return f"{name} ({slot})" if name else name



async def _process_medication(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    from models.database import Medication
    name = entities.get("medicine_name", entities.get("name", ""))
    
    if action == "create":
        # Sanitize and default the time field — prevents int("") crash
        raw_time = (entities.get("time") or entities.get("normalized_time") or "").strip()
        # Try temporal_parser normalization
        if raw_time and ":" not in raw_time:
            try:
                from app.intelligence.temporal_parser import normalize_time
                raw_time = normalize_time(raw_time) or "08:00"
            except Exception:
                raw_time = "08:00"
        med_time = raw_time if raw_time and ":" in raw_time else "08:00"

        # ── Dose schedule ("twice a day" -> 08:00 + 20:00) ────────────────────
        try:
            from app.intelligence.temporal_parser import parse_dose_times
        except Exception:
            parse_dose_times = None
        _dose_source = " ".join(filter(None, [
            str(entities.get("name") or entities.get("medicine_name") or ""),
            str(entities.get("dosage") or ""),
            str(entities.get("frequency") or ""),
            str(entities.get("time") or ""),
            str(entities.get("instructions") or ""),
        ]))
        dose_times = parse_dose_times(_dose_source) if parse_dose_times else []
        
        if dose_times:
            # If parse_dose_times found explicit slots (e.g. from "at 9 PM" or "twice a day"),
            # trust it completely instead of merging a potentially fallback raw_time.
            med_time = dose_times[0]
        else:
            # Otherwise, use whatever we got from the 'time' entity (or default to 08:00).
            dose_times = [med_time]

        name = (entities.get("name") or entities.get("medicine_name") or "").strip()

        # ── Smart Medication Deduplication & In-Place Update ─────────────────
        def _core_med_key(val: str) -> str:
            s = re.sub(r"^(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|half)\s+", "", str(val or "").strip(), flags=re.IGNORECASE)
            s = re.sub(r"\b(tablets?|pills?|capsules?|drops?|syrups?|injections?)\b", "", s, flags=re.IGNORECASE)
            return s.strip(" ,.-").lower()

        core_name = _core_med_key(name)
        existing = None
        if core_name:
            stmt_all = select(Medication).where(Medication.user_id == user_id).order_by(Medication.created_at.desc())
            for m in (await db.execute(stmt_all)).scalars().all():
                m_core = _core_med_key(m.name)
                if m_core and (m_core == core_name or m_core in core_name or core_name in m_core):
                    existing = m
                    break

        if existing:
            # Update existing medication row instead of creating duplicate!
            changed_fields: list[str] = []
            new_dosage = entities.get("dosage")
            if new_dosage and str(new_dosage).strip() != str(existing.dosage or "").strip():
                existing.dosage = str(new_dosage)
                changed_fields.append(f"dosage -> {new_dosage}")
            if med_time and med_time != existing.time:
                existing.time = med_time
                changed_fields.append(f"time -> {med_time}")
            if entities.get("frequency") and entities.get("frequency") != existing.frequency:
                existing.frequency = entities["frequency"]
                changed_fields.append(f"frequency -> {entities['frequency']}")

            # Reschedule reminder if time changed
            try:
                hour, minute = map(int, existing.time.split(':'))
                now = datetime.utcnow()
                trigger_time = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
                if trigger_time < now:
                    trigger_time += timedelta(days=1)
                from core.scheduler.task_scheduler import scheduler
                scheduler.schedule_unified_reminders(
                    module="medication",
                    item_id=existing.id,
                    title=existing.name,
                    trigger_time=trigger_time,
                    user_id=user_id,
                    reminders_enabled=existing.notifications_enabled,
                    call_reminders=existing.call_reminders,
                    reminder_minutes=existing.reminder_minutes,
                )
            except Exception:
                pass

            if changed_fields:
                msg = f"Updated medication \"{existing.name}\": {', '.join(changed_fields)}."
            else:
                msg = f"Medication \"{existing.name}\" is already scheduled at {existing.time} ({existing.dosage})."

            logger.info(f"[DOMAIN] Deduplication matched '{existing.name}' -> updated in place: {changed_fields}")
            return {
                "status": "success",
                "message": msg,
                "data": {"name": existing.name, "time": existing.time, "dosage": existing.dosage, "frequency": existing.frequency}
            }

        u_obj = await db.get(User, user_id)
        user_def_chan = getattr(u_obj, "default_reminder_channel", "both") or "both"
        explicit_chan = entities.get("channel") or entities.get("reminder_channel")
        if not explicit_chan and entities.get("call_reminders") is True:
            explicit_chan = "call"
        final_chan = explicit_chan or user_def_chan
        call_rem = final_chan in ("call", "both")

        med = Medication(
            id=str(uuid.uuid4()),
            user_id=user_id,
            name=name,
            dosage=entities.get("dosage", ""),
            time=med_time,
            frequency=entities.get("frequency", "daily"),
            days=entities.get("days"),
            instructions=entities.get("instructions"),
            notifications_enabled=True,
            call_reminders=call_rem,
            reminder_channel=final_chan,
            reminder_minutes=int(entities.get("reminder_minutes", 5)),
        )
        db.add(med)

        try:
            hour, minute = map(int, med.time.split(':'))
            now = datetime.utcnow()
            trigger_time = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if trigger_time < now:
                trigger_time += timedelta(days=1) # Next occurrence
                
            from core.scheduler.task_scheduler import scheduler
            scheduler.schedule_unified_reminders(
                module="medication",
                item_id=med.id,
                title=med.name,
                trigger_time=trigger_time,
                user_id=user_id,
                reminders_enabled=med.notifications_enabled,
                call_reminders=med.call_reminders,
                reminder_minutes=med.reminder_minutes,
                reminder_channel=final_chan,
            )
            await _add_user_reminder_row(
                db, user_id, f"Take {med.name}", "daily_checkins", trigger_time
            )
        except Exception as e:
            logger.warning(f"Failed to schedule medication reminder: {e}")

        # ── Remaining doses of a multi-dose schedule ─────────────────────────
        # The block above created the FIRST dose. Without this a twice-daily
        # medicine had no second dose, so no second reminder call ever fired.
        for extra_time in dose_times[1:]:
            if extra_time == med.time:
                continue
                
            extra_name = _dose_label(name, extra_time)
            extra_existing = (await db.execute(
                select(Medication).where(
                    Medication.user_id == user_id,
                    Medication.name == extra_name,
                    Medication.time == extra_time
                )
            )).scalars().first()
            if extra_existing:
                continue
                
            extra = Medication(
                id=str(uuid.uuid4()),
                user_id=user_id,
                name=extra_name,
                dosage=med.dosage,
                time=extra_time,
                frequency=med.frequency,
                days=med.days,
                instructions=med.instructions,
            )
            db.add(extra)
            try:
                hour, minute = map(int, extra.time.split(':'))
                now = datetime.utcnow()
                trigger_time = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
                if trigger_time < now:
                    trigger_time += timedelta(days=1)

                from core.scheduler.task_scheduler import scheduler
                scheduler.schedule_unified_reminders(
                    module="medication",
                    item_id=extra.id,
                    title=extra.name,
                    trigger_time=trigger_time,
                    user_id=user_id,
                    reminders_enabled=extra.notifications_enabled,
                    call_reminders=extra.call_reminders,
                    reminder_minutes=extra.reminder_minutes
                )
                await _add_user_reminder_row(
                    db, user_id, f"Take {extra.name}", "daily_checkins", trigger_time
                )
            except Exception as e:
                logger.warning(f"Failed to schedule extra medication reminder: {e}")

        return {"status": "success", "message": f"Added medication {name}", "data": {"name": med.name, "time": med.time, "dosage": med.dosage, "frequency": med.frequency}}

    elif action == "update":
        def _core_med_key(val: str) -> str:
            s = re.sub(r"^(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|half)\s+", "", str(val or "").strip(), flags=re.IGNORECASE)
            s = re.sub(r"\b(tablets?|pills?|capsules?|drops?|syrups?|injections?)\b", "", s, flags=re.IGNORECASE)
            return s.strip(" ,.-").lower()

        med = None
        search_target = entities.get("target") or entities.get("original_name") or name
        if search_target:
            stmt = select(Medication).where(
                Medication.user_id == user_id,
                Medication.name.ilike(f"%{search_target}%")
            ).order_by(Medication.created_at.desc()).limit(1)
            med = (await db.execute(stmt)).scalars().first()

            if not med:
                target_core = _core_med_key(search_target)
                stmt_all = select(Medication).where(Medication.user_id == user_id).order_by(Medication.created_at.desc())
                for m in (await db.execute(stmt_all)).scalars().all():
                    if target_core and _core_med_key(m.name) == target_core:
                        med = m
                        break

        # Fallback to most recent medication if user is correcting/amending recent entry
        if not med:
            stmt_recent = select(Medication).where(Medication.user_id == user_id).order_by(Medication.created_at.desc()).limit(1)
            med = (await db.execute(stmt_recent)).scalars().first()
            if med and not entities.get("new_name") and name and _core_med_key(name) != _core_med_key(med.name):
                entities["new_name"] = name

        if not med:
            return {"status": "error", "message": f"Could not find medication '{name or 'that item'}' to update."}

        changed: list[str] = []

        new_name = entities.get("new_name")
        if not new_name and "name" in entities:
            cand = str(entities["name"]).strip()
            if cand and _core_med_key(cand) and _core_med_key(cand) != _core_med_key(med.name):
                new_name = cand

        if new_name:
            old_name = med.name
            med.name = new_name
            changed.append(f"name -> {new_name}")

        if "dosage" in entities:
            med.dosage = str(entities["dosage"])
            changed.append(f"dosage -> {entities['dosage']}")
        if "time" in entities:
            med.time = str(entities["time"])
            changed.append(f"time -> {entities['time']}")
        if "frequency" in entities:
            med.frequency = str(entities["frequency"])
            changed.append(f"frequency -> {entities['frequency']}")

        # Reschedule if time was changed
        try:
            hour, minute = map(int, med.time.split(':'))
            now = datetime.utcnow()
            trigger_time = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if trigger_time < now:
                trigger_time += timedelta(days=1)
            from core.scheduler.task_scheduler import scheduler
            scheduler.schedule_unified_reminders(
                module="medication",
                item_id=med.id,
                title=med.name,
                trigger_time=trigger_time,
                user_id=user_id,
                reminders_enabled=med.notifications_enabled,
                call_reminders=med.call_reminders,
                reminder_minutes=med.reminder_minutes
            )
            await _add_user_reminder_row(db, user_id, f"Take {med.name}", "daily_checkins", trigger_time)
        except Exception:
            pass

        change_summary = ", ".join(changed) if changed else "no fields changed"
        logger.info(f"[DOMAIN] Updated medication '{med.name}': {change_summary} for {user_id}")

        if changed:
            say_msg = f"Got it - updated \"{med.name}\": {', '.join(changed)}."
        else:
            say_msg = f"Medication \"{med.name}\" is already up to date."

        return {
            "status": "success",
            "message": say_msg,
            "data": {"name": med.name, "time": med.time, "dosage": med.dosage, "frequency": med.frequency}
        }


        
    elif action == "read":
        stmt = select(Medication).where(Medication.user_id == user_id)
        if name: stmt = stmt.where(Medication.name.ilike(f"%{name}%"))
        meds = (await db.execute(stmt)).scalars().all()
        if not meds: return {"status": "success", "data": [], "message": "No matching medications."}
        data = [{"name": m.name, "dosage": m.dosage, "time": m.time, "frequency": m.frequency} for m in meds]
        return {"status": "success", "data": data, "message": f"Found {len(meds)} medications."}

    elif action == "delete":
        med = None
        clean_name = str(name or "").strip()

        def _core_med_key(val: str) -> str:
            s = re.sub(r"^(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|half)\s+", "", str(val or "").strip(), flags=re.IGNORECASE)
            s = re.sub(r"\b(tablets?|pills?|capsules?|drops?|syrups?|injections?)\b", "", s, flags=re.IGNORECASE)
            return s.strip(" ,.-").lower()

        if clean_name and clean_name.lower() not in ("that", "it", "this", "all", "everything"):
            # Try exact / partial match
            stmt = select(Medication).where(
                Medication.user_id == user_id,
                Medication.name.ilike(f"%{clean_name}%")
            ).order_by(Medication.created_at.desc())
            med = (await db.execute(stmt)).scalars().first()
            if not med:
                # Try core name match
                core_target = _core_med_key(clean_name)
                stmt_all = select(Medication).where(Medication.user_id == user_id).order_by(Medication.created_at.desc())
                for m in (await db.execute(stmt_all)).scalars().all():
                    m_core = _core_med_key(m.name)
                    if core_target and m_core and (core_target == m_core or core_target in m_core or m_core in core_target):
                        med = m
                        break

        if not med and (not clean_name or clean_name.lower() in ("that", "it", "this")):
            # Contextual delete: target latest medication
            stmt = select(Medication).where(Medication.user_id == user_id).order_by(Medication.created_at.desc()).limit(1)
            med = (await db.execute(stmt)).scalars().first()

        if med:
            del_name = med.name
            await db.delete(med)
            try:
                from core.scheduler.task_scheduler import scheduler
                scheduler.cancel_reminders(f"medication_{med.id}")
            except Exception:
                pass
            # Purge stale Memory rows so "what are my meds?" never resurfaces
            # a medication the AI just deleted (same fix as UI delete path).
            try:
                await purge_memory_for_record(user_id, "medication", del_name, db)
            except Exception as _pe:
                logger.debug(f"[DOMAIN] medication delete memory purge skipped: {_pe}")
            return {"status": "success", "message": f"Deleted medication '{del_name}', id={med.id if med else None}", "data": {"id": med.id if med else None, "name": del_name}}

        if not entities or (clean_name and clean_name.lower() in ("all", "everything")):
            from sqlalchemy import delete
            await db.execute(delete(Medication).where(Medication.user_id == user_id))
            return {"status": "success", "message": "Deleted all medications."}

        return {"status": "error", "message": f"Could not find medication '{clean_name}' to delete."}

    return {"status": "error", "message": "Unknown action"}

async def _process_calendar(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    from models.database import CalendarEvent
    title = entities.get("name", entities.get("title", ""))
    
    if action == "create":
        time_str = entities.get("time")
        date_str = entities.get("date")
        datetime_str = None
        if date_str and time_str:
            datetime_str = f"{date_str} {time_str}"
        elif date_str:
            datetime_str = f"{date_str} 00:00:00"
        elif time_str:
            today_str = datetime.utcnow().strftime("%Y-%m-%d")
            datetime_str = f"{today_str} {time_str}"
            
        dt = _safe_parse_dt(datetime_str) or datetime.utcnow() if datetime_str else datetime.utcnow()
        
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
    raw_item = (entities.get("name") or entities.get("item_name") or entities.get("item") or "").strip()
    raw_status = entities.get("status")

    parsed_info = _clean_inventory_specs(raw_item, raw_status, entities)
    item = parsed_info["name"]
    unit = parsed_info["unit"]
    status = parsed_info["status"]
    parsed_qty = parsed_info["quantity"]

    # Reject generic dummy query terms
    if item.lower() in ("products", "shopping", "groceries", "items", "things", "shopping with groceries", "shopping item", "something", "item"):
        return {"status": "success", "message": "Ignored generic term", "data": {}}

    is_increment = bool(entities.get("is_increment", False))
    inc_val = entities.get("increment_amount") or parsed_qty or 1.0

    if action == "create":
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item}%"))
        existing = (await db.execute(stmt)).scalars().first()
        if existing:
            if is_increment:
                existing.quantity = (existing.quantity or 0.0) + float(inc_val)
                if existing.status in ("out_of_stock", "to_buy") and existing.quantity > 0:
                    existing.status = "in_stock"
                existing.updated_at = datetime.utcnow()
                return {"status": "success", "message": f"Added {inc_val:g} more '{item}'. Total is now {existing.quantity:g} {existing.unit or ''}".strip(), "data": {"name": existing.name, "quantity": existing.quantity, "status": existing.status}}

            existing.status = status
            if status in ("to_buy", "out_of_stock", "needed"):
                existing.quantity_to_buy = parsed_qty
            else:
                existing.quantity = parsed_qty
                existing.quantity_to_buy = 0.0
            if unit:
                existing.unit = unit
            existing.updated_at = datetime.utcnow()
            return {"status": "success", "message": f"Updated inventory: '{item}' ({parsed_qty:g} {unit or ''}) is now {status}".strip(), "data": {"name": existing.name, "quantity": existing.quantity, "status": existing.status}}

        # For brand-new item
        if status in ("to_buy", "out_of_stock", "needed"):
            stock_qty = 0.0
            to_buy_qty = parsed_qty
        else:
            stock_qty = parsed_qty
            to_buy_qty = 0.0

        inv = InventoryItem(
            id=str(uuid.uuid4()),
            user_id=user_id,
            name=item,
            category=entities.get("category", "Groceries"),
            status=status,
            quantity=stock_qty,
            quantity_to_buy=to_buy_qty,
            min_stock_threshold=float(entities.get("min_stock_threshold") or 0.0),
            purchase_status="pending" if to_buy_qty > 0 else "none",
            unit=unit,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(inv)
        qty_display = f"{to_buy_qty:g} {unit or ''}" if to_buy_qty > 0 else f"{stock_qty:g} {unit or ''}"
        return {"status": "success", "message": f"Added '{item}' ({qty_display.strip()} - {status}) to inventory", "data": {"name": inv.name, "quantity": inv.quantity, "quantity_to_buy": inv.quantity_to_buy, "status": inv.status}}

    elif action == "update":
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item}%")).order_by(InventoryItem.created_at.desc())
        inv = (await db.execute(stmt)).scalars().first()
        if not inv:
            return {"status": "error", "message": f"Could not find inventory item '{item}' to update."}

        if is_increment:
            inv.quantity = (inv.quantity or 0.0) + float(inc_val)
        elif status in ("to_buy", "out_of_stock", "needed"):
            inv.quantity_to_buy = parsed_qty
            inv.status = status
        else:
            inv.quantity = parsed_qty
            inv.status = status
        if unit:
            inv.unit = unit
        inv.updated_at = datetime.utcnow()
        return {"status": "success", "message": f"Updated inventory item '{inv.name}'", "data": {"name": inv.name, "quantity": inv.quantity, "status": inv.status}}

    elif action == "complete":
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item}%")).order_by(InventoryItem.created_at.desc())
        inv = (await db.execute(stmt)).scalars().first()
        if not inv:
            return {"status": "error", "message": f"Could not find inventory item '{item}' to mark purchased."}
        purchased_quantity = inv.quantity_to_buy or parsed_qty or 1.0
        inv.quantity = (inv.quantity or 0.0) + purchased_quantity
        inv.quantity_to_buy = 0.0
        inv.status = "in_stock"
        inv.purchase_status = "purchased"
        inv.last_restocked = datetime.utcnow()
        inv.updated_at = datetime.utcnow()
        return {"status": "success", "message": f"Marked '{inv.name}' as purchased and restocked.", "data": {"name": inv.name, "quantity": inv.quantity, "status": inv.status}}

    elif action == "read":
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id)
        # If user specifically asked for shopping / what to buy
        filter_status = str(entities.get("status") or "").lower()
        if filter_status in ("to_buy", "needed", "out_of_stock", "shopping"):
            stmt = stmt.where((InventoryItem.status.in_(("to_buy", "out_of_stock", "low", "needed"))) | (InventoryItem.quantity_to_buy > 0))
        elif item:
            stmt = stmt.where(InventoryItem.name.ilike(f"%{item}%"))

        invs = (await db.execute(stmt)).scalars().all()
        if not invs:
            if filter_status in ("to_buy", "needed", "shopping"):
                return {"status": "success", "data": [], "message": "Your shopping list is clear — nothing needs to be bought right now."}
            return {"status": "success", "data": [], "message": "No matching inventory items."}

        data = [
            {
                "name": i.name,
                "quantity": i.quantity,
                "quantity_to_buy": getattr(i, "quantity_to_buy", 0.0),
                "unit": i.unit,
                "status": i.status
            }
            for i in invs
        ]
        items_summary = ", ".join([f"{i.name} ({i.quantity_to_buy or i.quantity:g} {i.unit or ''})".strip() for i in invs])
        return {"status": "success", "data": data, "message": f"Items to buy / restock: {items_summary}"}

    elif action == "delete":
        if not item:
            from sqlalchemy import delete
            await db.execute(delete(InventoryItem).where(InventoryItem.user_id == user_id))
            return {"status": "success", "message": "Cleared inventory."}

        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{item}%"))
        inv = (await db.execute(stmt)).scalars().first()
        if inv:
            await db.delete(inv)
            return {"status": "success", "message": f"Removed '{inv.name}' from inventory"}
        return {"status": "error", "message": f"Could not find inventory item '{item}'."}
        
    return {"status": "error", "message": "Unknown action"}


async def _process_timeline(action: str, entities: dict, user_id: str, db: AsyncSession) -> dict:
    from models.database import TimelineEvent
    title = entities.get("title", entities.get("name", ""))
    
    if action == "create":
        time_str = entities.get("time")
        date_str = entities.get("date") or entities.get("start_time")
        if date_str and time_str:
            datetime_str = f"{date_str} {time_str}" if "T" not in str(date_str) else str(date_str)
        elif date_str:
            datetime_str = f"{date_str} 00:00:00" if "T" not in str(date_str) else str(date_str)
        elif time_str:
            today_str = datetime.utcnow().strftime("%Y-%m-%d")
            datetime_str = f"{today_str} {time_str}"
        else:
            datetime_str = None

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
