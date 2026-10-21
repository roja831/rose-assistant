"""Timeline API module — Consolidated schedule across all modules."""
import uuid
from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_
from models.database import (
    get_db, TimelineEvent, Task, Medication, Bill, CalendarEvent, Reminder,
    ShoppingItem, User, Expense
)
from api.auth import get_current_user
from api.websocket import broadcast_domain_change

router = APIRouter()


@router.get("/daily")
async def get_daily_timeline(
    date: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch unified timeline for a specific date (YYYY-MM-DD).
    Aggregates:
    - Timeline Events (12:00 PM default for date-only)
    - Tasks (due date with 6:00 AM default reminder time)
    - Shopping Items with deadline (6:00 AM default reminder time)
    - Medications (configured schedules & days)
    - Bills (due dates & 7-day/3-day/due-day reminder context)
    - Calendar Events & Birthdays (12:00 PM default, annual birthday recurrence)
    - Reminders (exact times)
    """
    try:
        target_date = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    today_d = datetime.now().date()
    unified_items = []
    weekday_name = target_date.strftime("%a").lower()  # mon, tue, etc.

    def _channel_of(obj, call_default=True, enabled_attr="reminders_enabled"):
        chan = getattr(obj, "reminder_channel", None)
        if chan:
            return chan
        enabled = getattr(obj, enabled_attr, True)
        if not enabled:
            return "none"
        calls = getattr(obj, "call_reminders", call_default)
        return "both" if calls else "notification"

    # 1. Timeline Events
    stmt = select(TimelineEvent).where(
        TimelineEvent.user_id == user.id,
        TimelineEvent.status != "cancelled",
    )
    events = (await db.execute(stmt)).scalars().all()
    for e in events:
        if not e.start_time:
            continue

        is_today = e.start_time.date() == target_date
        is_routine = (e.type or "").lower() == "routine" or getattr(e, "recurrence", "") == "daily"
        is_weekly = getattr(e, "recurrence", "") == "weekly" and e.start_time.weekday() == target_date.weekday()

        if is_today or is_routine or is_weekly:
            dt = e.start_time
            if not is_today:
                dt = datetime(target_date.year, target_date.month, target_date.day, e.start_time.hour, e.start_time.minute)

            unified_items.append({
                "id": e.id,
                "title": e.title,
                "subtitle": "Routine" if is_routine else "Event",
                "time": dt.isoformat(),
                "source": "routine" if is_routine else "timeline_event",
                "reminders_enabled": getattr(e, "reminders_enabled", True),
                "call_reminders": getattr(e, "call_reminders", True),
                "reminder_minutes": getattr(e, "reminder_minutes", 5),
                "reminder_channel": _channel_of(e),
                "done": (e.status or "").lower() == "completed",
            })

    # 1b. Routines from Routine model (if any exist)
    try:
        from models.database import Routine
        r_stmt = select(Routine).where(Routine.user_id == user.id, Routine.active != False)
        routines = (await db.execute(r_stmt)).scalars().all()
        for r in routines:
            hr, mn = 7, 30
            if r.start_time:
                hr, mn = r.start_time.hour, r.start_time.minute
            dt = datetime(target_date.year, target_date.month, target_date.day, hr, mn)
            unified_items.append({
                "id": r.id,
                "title": r.title,
                "subtitle": "Daily Routine",
                "time": dt.isoformat(),
                "source": "routine",
                "reminders_enabled": True,
                "call_reminders": False,
                "reminder_minutes": 5,
                "done": False,
            })
    except Exception:
        pass

    # 2. Tasks with scheduled deadline on target_date (including scheduled shopping trips / outings)
    stmt = select(Task).where(Task.user_id == user.id)
    tasks = (await db.execute(stmt)).scalars().all()
    for t in tasks:
        is_done = (t.status or "").lower() == "completed"
        if is_done:
            when = t.completed_at
            if when and when.date() == target_date:
                unified_items.append({
                    "id": t.id,
                    "title": t.title,
                    "subtitle": "Completed",
                    "time": when.isoformat(),
                    "source": "task",
                    "done": True,
                    "reminders_enabled": False,
                    "call_reminders": False,
                    "reminder_minutes": 0,
                })
            continue

        if t.deadline and t.deadline.date() == target_date:
            dt = t.deadline
            if dt.hour == 0 and dt.minute == 0:
                dt = datetime(target_date.year, target_date.month, target_date.day, 0, 0)

            is_shopping_trip = "shopping" in (t.title or "").lower()
            unified_items.append({
                "id": t.id,
                "title": t.title,
                "subtitle": "Shopping Trip" if is_shopping_trip else f"Task ({t.priority or 'normal'})",
                "time": dt.isoformat(),
                "source": "shopping" if is_shopping_trip else "task",
                "done": False,
                "reminders_enabled": getattr(t, "reminders_enabled", True),
                "call_reminders": getattr(t, "call_reminders", True),
                "reminder_minutes": getattr(t, "reminder_minutes", 5),
                "reminder_channel": _channel_of(t),
            })

    # Shopping list entries with a deadline are part of the daily timeline too.
    shopping_stmt = select(ShoppingItem).where(
        ShoppingItem.user_id == user.id,
        ShoppingItem.status == "pending",
        ShoppingItem.deadline.is_not(None),
    )
    shopping_items = (await db.execute(shopping_stmt)).scalars().all()
    for item in shopping_items:
        if item.deadline.date() != target_date:
            continue
        unified_items.append({
            "id": item.id,
            "title": item.title,
            "subtitle": f"Shopping ({item.category or 'Shopping'})",
            "time": item.deadline.isoformat(),
            "source": "shopping",
            "done": False,
            "reminders_enabled": True,
            "call_reminders": False,
            "reminder_minutes": 5,
        })

    # 3. Medications
    stmt = select(Medication).where(
        Medication.user_id == user.id,
        Medication.notifications_enabled == True,
    )
    meds = (await db.execute(stmt)).scalars().all()
    for m in meds:
        if m.start_date and m.start_date.date() > target_date:
            continue
        if m.end_date and m.end_date.date() < target_date:
            continue

        # Day filter if specific days configured (e.g. "Mon, Wed, Fri")
        if m.days and m.days.strip():
            days_lower = m.days.lower()
            if weekday_name not in days_lower:
                continue

        try:
            time_parts = (m.time or "08:00").split(":")
            hour = int(time_parts[0])
            minute = int(time_parts[1]) if len(time_parts) > 1 else 0
            dt = datetime(target_date.year, target_date.month, target_date.day, hour, minute)
            unified_items.append({
                "id": m.id,
                "title": m.name,
                "subtitle": f"Medication ({m.dosage})",
                "time": dt.isoformat(),
                "source": "medication",
                "reminders_enabled": getattr(m, "notifications_enabled", True),
                "call_reminders": getattr(m, "call_reminders", True),
                "reminder_minutes": getattr(m, "reminder_minutes", 5),
                "reminder_channel": _channel_of(m, enabled_attr="notifications_enabled"),
                "done": False,
            })
        except Exception:
            pass

    # 5. Bills (unpaid due on target_date, with reminder lead time)
    stmt = select(Bill).where(Bill.user_id == user.id, Bill.is_paid == False)
    bills = (await db.execute(stmt)).scalars().all()
    for b in bills:
        if b.due_date and b.due_date.date() == target_date:
            dt = b.due_date
            if dt.hour == 0 and dt.minute == 0:
                dt = datetime(target_date.year, target_date.month, target_date.day, 0, 0)
            unified_items.append({
                "id": b.id,
                "title": b.name,
                "subtitle": f"Bill Due (₹{b.amount:,.2f})",
                "time": dt.isoformat(),
                "source": "bill",
                "reminders_enabled": getattr(b, "reminders_enabled", True),
                "call_reminders": getattr(b, "call_reminders", True),
                "reminder_minutes": getattr(b, "reminder_minutes", 5),
                "reminder_channel": _channel_of(b),
                "done": False,
            })

    # 6. Calendar Events & Birthdays (12:00 AM default, annual birthday matching)
    stmt = select(CalendarEvent).where(
        CalendarEvent.user_id == user.id,
        CalendarEvent.status != "cancelled",
    )
    cevs = (await db.execute(stmt)).scalars().all()
    for c in cevs:
        if not c.date:
            continue

        is_bday = (c.type or "").lower() == "birthday" or "birthday" in (c.title or "").lower()
        is_anniversary = (c.type or "").lower() == "anniversary"

        # Annual recurrence for birthdays & anniversaries (default time 12:00 AM)
        if is_bday or is_anniversary:
            if c.date.month == target_date.month and c.date.day == target_date.day:
                dt = datetime(target_date.year, target_date.month, target_date.day, 0, 0)
                unified_items.append({
                    "id": c.id,
                    "title": c.title,
                    "subtitle": "Birthday" if is_bday else "Anniversary",
                    "time": dt.isoformat(),
                    "source": "birthday" if is_bday else "calendar_event",
                    "reminders_enabled": getattr(c, "reminders_enabled", True),
                    "call_reminders": getattr(c, "call_reminders", True),
                    "reminder_minutes": getattr(c, "reminder_minutes", 5),
                    "done": False,
                })
            continue

        # Standard events
        is_today = c.date.date() == target_date
        is_daily = getattr(c, "recurrence", None) == "daily"
        is_weekly = getattr(c, "recurrence", None) == "weekly" and c.date.weekday() == target_date.weekday()

        if is_today or is_daily or is_weekly:
            dt = c.date
            # Default to 12:00 AM if time was not explicitly given (00:00:00)
            if dt.hour == 0 and dt.minute == 0:
                dt = datetime(target_date.year, target_date.month, target_date.day, 0, 0)
            elif not is_today:
                dt = datetime(target_date.year, target_date.month, target_date.day, dt.hour, dt.minute)

            unified_items.append({
                "id": c.id,
                "title": c.title,
                "subtitle": f"Calendar ({c.type or 'event'})",
                "time": dt.isoformat(),
                "source": "calendar_event",
                "reminders_enabled": getattr(c, "reminders_enabled", True),
                "call_reminders": getattr(c, "call_reminders", True),
                "reminder_minutes": getattr(c, "reminder_minutes", 5),
                "reminder_channel": _channel_of(c),
                "done": False,
            })

    # 7. Reminders
    stmt = select(Reminder).where(Reminder.user_id == user.id, Reminder.status != "completed")
    rems = (await db.execute(stmt)).scalars().all()
    user_tz = ZoneInfo("Asia/Kolkata")
    for r in rems:
        if not r.time:
            continue
        # Reminder.time is stored in UTC naive datetime. Convert to local time (Asia/Kolkata)
        # so target_date matching and frontend display are in the user's local timezone.
        r_local = r.time.replace(tzinfo=timezone.utc).astimezone(user_tz)
        if r_local.date() == target_date:
            unified_items.append({
                "id": r.id,
                "title": r.title,
                "subtitle": "Reminder",
                "time": r_local.replace(tzinfo=None).isoformat(),
                "source": "reminder",
                "reminders_enabled": getattr(r, "reminders_enabled", True),
                "call_reminders": getattr(r, "call_reminders", True),
                "reminder_minutes": getattr(r, "reminder_minutes", 5),
                "reminder_channel": _channel_of(r),
                "done": False,
            })

    # Sort chronologically by time, with logical order on tie:
    # 0: Medication, 1: Routine, 2: Task / Shopping, 3: Bill, 4: Others
    def _sort_key(item):
        src = item.get("source", "")
        prio = 4
        if src == "medication": prio = 0
        elif src == "routine": prio = 1
        elif src in ["task", "shopping"]: prio = 2
        elif src == "bill": prio = 3
        return (item["time"], prio)

    unified_items.sort(key=_sort_key)
    return unified_items


@router.put("/preferences")
async def update_timeline_preferences(
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update reminder preferences and time for an item and reschedule."""
    item_id = data.get("id")
    source = data.get("source")

    if not item_id or not source:
        raise HTTPException(status_code=400, detail="Missing id or source")

    model_map = {
        "task": Task,
        "timeline_event": TimelineEvent,
        "routine": TimelineEvent,
        "medication": Medication,
        "bill": Bill,
        "calendar_event": CalendarEvent,
        "birthday": CalendarEvent,
        "reminder": Reminder,
        "shopping": ShoppingItem,
        "expense": Expense,
    }

    if source not in model_map:
        raise HTTPException(status_code=400, detail=f"Unknown source '{source}'")

    model = model_map[source]
    stmt = select(model).where(model.id == item_id, model.user_id == user.id)
    item = (await db.execute(stmt)).scalars().first()

    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    if "title" in data:
        title_val = str(data["title"]).strip()
        if title_val:
            if hasattr(item, "title"):
                item.title = title_val
            elif hasattr(item, "name"):
                item.name = title_val

    # Parse reminder_channel (notification / call / both / none)
    channel = data.get("reminder_channel")
    if channel:
        if hasattr(item, "reminder_channel"):
            item.reminder_channel = channel
        if channel == "none":
            if source == "medication":
                item.notifications_enabled = False
            else:
                setattr(item, "reminders_enabled", False)
            if hasattr(item, "call_reminders"):
                item.call_reminders = False
        elif channel == "notification":
            if source == "medication":
                item.notifications_enabled = True
            else:
                setattr(item, "reminders_enabled", True)
            if hasattr(item, "call_reminders"):
                item.call_reminders = False
        elif channel in ("call", "both"):
            if source == "medication":
                item.notifications_enabled = True
            else:
                setattr(item, "reminders_enabled", True)
            if hasattr(item, "call_reminders"):
                item.call_reminders = True

    if "reminders_enabled" in data and not channel:
        if source == "medication":
            item.notifications_enabled = data["reminders_enabled"]
        elif source != "expense":
            setattr(item, "reminders_enabled", data["reminders_enabled"])

    if "call_reminders" in data and hasattr(item, "call_reminders") and not channel:
        item.call_reminders = data["call_reminders"]

    if "reminder_minutes" in data and hasattr(item, "reminder_minutes"):
        item.reminder_minutes = int(data["reminder_minutes"])

    dt_new = None
    if "time" in data:
        try:
            dt_new = datetime.fromisoformat(data["time"].replace("Z", "+00:00"))
            if source == "task":
                item.deadline = dt_new
            elif source == "timeline_event":
                item.start_time = dt_new
            elif source == "medication":
                item.time = f"{dt_new.hour:02d}:{dt_new.minute:02d}"
            elif source == "bill":
                item.due_date = dt_new
            elif source == "calendar_event":
                item.date = dt_new
            elif source == "reminder":
                # Frontend sends local time (Asia/Kolkata). Reminder.time must be stored in UTC!
                user_tz = ZoneInfo("Asia/Kolkata")
                if dt_new.tzinfo is None:
                    local_dt = dt_new.replace(tzinfo=user_tz)
                else:
                    local_dt = dt_new.astimezone(user_tz)
                item.time = local_dt.astimezone(timezone.utc).replace(tzinfo=None)
            elif source == "shopping":
                item.deadline = dt_new
        except ValueError:
            pass

    await db.commit()
    await db.refresh(item)

    # Reschedule reminders with TaskScheduler
    try:
        from core.scheduler.task_scheduler import scheduler

        title = getattr(item, "title", getattr(item, "name", "Scheduled Item"))
        if source == "reminder":
            dt = item.time.replace(tzinfo=timezone.utc)
        else:
            dt = dt_new or getattr(item, "deadline", getattr(item, "start_time", getattr(item, "date", getattr(item, "due_date", None))))
        rem_channel = getattr(item, "reminder_channel", None) or channel

        if source != "medication" and dt:
            scheduler.schedule_unified_reminders(
                module=source,
                item_id=item.id,
                title=title,
                trigger_time=dt,
                user_id=user.id,
                reminders_enabled=getattr(item, "reminders_enabled", True),
                call_reminders=getattr(item, "call_reminders", True),
                reminder_minutes=getattr(item, "reminder_minutes", 5),
                reminder_channel=rem_channel,
            )
        elif source == "medication":
            scheduler.schedule_medication_reminders(
                med_id=item.id,
                name=item.name,
                trigger_time=dt or item.time,
                user_id=user.id,
                reminders_enabled=getattr(item, "notifications_enabled", True),
                call_reminders=getattr(item, "call_reminders", True),
                reminder_minutes=getattr(item, "reminder_minutes", 5),
                reminder_channel=rem_channel,
            )
    except Exception as e:
        logger.error(f"Error rescheduling timeline preferences: {e}")

    await broadcast_domain_change(
        user.id,
        "timeline",
        "updated",
        item.id,
        getattr(item, "title", getattr(item, "name", None)),
    )

    return {"status": "success", "message": "Updated preferences"}


@router.get("")
async def get_timeline(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(TimelineEvent).where(TimelineEvent.user_id == user.id).order_by(TimelineEvent.start_time)
    )
    events = result.scalars().all()
    return [
        {
            "id": e.id,
            "title": e.title,
            "type": e.type,
            "recurrence": e.recurrence,
            "start_time": e.start_time.isoformat() if e.start_time else None,
            "muted": e.muted,
            "reminders_enabled": e.reminders_enabled,
            "reminder_minutes": e.reminder_minutes,
        }
        for e in events
    ]


@router.post("", status_code=201)
async def create_event(data: dict, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    event = TimelineEvent(
        id=str(uuid.uuid4()),
        user_id=user.id,
        title=data.get("title", ""),
        type=data.get("type", "one_time"),
        recurrence=data.get("recurrence"),
        start_time=datetime.fromisoformat(data["start_time"]) if data.get("start_time") else None,
    )
    db.add(event)
    await db.commit()
    await db.refresh(event)
    await broadcast_domain_change(user.id, "timeline", "created", event.id, event.title)
    return {"id": event.id, "title": event.title}


@router.patch("/{source}/{item_id}")
async def update_timeline_item(
    source: str,
    item_id: str,
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Edit a timeline row in its owning domain table."""
    model_map = {
        "task": Task, "medication": Medication, "bill": Bill,
        "expense": Expense, "calendar_event": CalendarEvent,
        "birthday": CalendarEvent, "reminder": Reminder,
        "shopping": ShoppingItem, "timeline_event": TimelineEvent,
        "routine": TimelineEvent,
    }
    model = model_map.get(source)
    if model is None:
        raise HTTPException(status_code=400, detail="Unknown timeline source")
    row = (await db.execute(select(model).where(
        model.id == item_id, model.user_id == user.id
    ))).scalars().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Timeline item not found")

    fields = {
        Task: {"title", "description", "priority", "status", "deadline"},
        Medication: {"name", "dosage", "time", "frequency", "instructions"},
        Bill: {"name", "amount", "due_date"},
        Expense: {"amount", "category", "description", "date"},
        CalendarEvent: {"title", "type", "date", "notes"},
        Reminder: {"title", "time", "status"},
        ShoppingItem: {"title", "status", "deadline"},
        TimelineEvent: {"title", "type", "recurrence", "start_time"},
    }[model]
    date_fields = {"deadline", "due_date", "date", "time", "start_time"}
    for key, value in data.items():
        if key not in fields:
            continue
        if key == "time" and model is Medication:
            value = str(value)
        elif key in date_fields and value:
            try:
                value = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid {key}")
        setattr(row, key, value)
    try:
        from core.scheduler.task_scheduler import scheduler
        if model is Medication:
            scheduler.schedule_medication_reminders(row.id, row.name, row.time, user.id)
        elif source != "expense":
            trigger = next((getattr(row, field, None) for field in
                            ("deadline", "start_time", "due_date", "date", "time")
                            if getattr(row, field, None) is not None), None)
            if trigger:
                scheduler.schedule_unified_reminders(
                    module=source,
                    item_id=row.id,
                    title=getattr(row, "title", getattr(row, "name", "Scheduled item")),
                    trigger_time=trigger,
                    user_id=user.id,
                    reminders_enabled=getattr(row, "reminders_enabled", True),
                    call_reminders=getattr(row, "call_reminders", True),
                    reminder_minutes=getattr(row, "reminder_minutes", 5),
                )
    except Exception:
        pass
    await db.commit()
    await broadcast_domain_change(
        user.id,
        "calendar" if source in {"calendar_event", "birthday"} else source,
        "updated",
        row.id,
        getattr(row, "title", getattr(row, "name", None)),
    )
    return {"id": row.id, "source": source, "status": "success"}


@router.delete("/{source}/{item_id}")
async def delete_timeline_item_by_source(
    source: str,
    item_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Polymorphic deletion from timeline by specifying owning source module."""
    return await _delete_underlying_timeline_record(db, user.id, item_id, source)


@router.delete("/{item_id}")
async def delete_timeline_event(
    item_id: str,
    source: str | None = Query(None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete an item from the unified timeline.
    If source is not provided, discovers the owning table automatically.
    """
    return await _delete_underlying_timeline_record(db, user.id, item_id, source)


async def _delete_underlying_timeline_record(
    db: AsyncSession,
    user_id: str,
    item_id: str,
    source: str | None = None,
) -> dict:
    model_map = {
        "timeline_event": TimelineEvent,
        "routine": TimelineEvent,
        "task": Task,
        "medication": Medication,
        "bill": Bill,
        "calendar_event": CalendarEvent,
        "birthday": CalendarEvent,
        "reminder": Reminder,
        "shopping": ShoppingItem,
        "expense": Expense,
    }

    target_models = [model_map[source]] if (source and source in model_map) else list(model_map.values())

    deleted_record = None
    found_source = source or "item"
    for m in target_models:
        stmt = select(m).where(m.id == item_id, m.user_id == user_id)
        record = (await db.execute(stmt)).scalars().first()
        if record:
            deleted_record = record
            for k, v in model_map.items():
                if v == m:
                    found_source = k
                    break
            break

    if not deleted_record:
        raise HTTPException(status_code=404, detail="Timeline item not found in any module")

    await db.delete(deleted_record)
    await db.commit()
    await broadcast_domain_change(
        user_id,
        "calendar" if found_source in {"calendar_event", "birthday"} else found_source,
        "deleted",
        item_id,
        getattr(deleted_record, "title", getattr(deleted_record, "name", None)),
    )

    # Cancel scheduled reminders for this item
    try:
        from core.scheduler.task_scheduler import scheduler
        for prefix in [found_source, f"{found_source}_event"]:
            for lead in [10080, 4320, 1440, 60, 30, 5, 0]:
                job_id = f"{prefix}_{item_id}_{lead}"
                if scheduler.scheduler.get_job(job_id):
                    scheduler.scheduler.remove_job(job_id)
    except Exception:
        pass

    return {"status": "success", "message": f"Deleted {found_source} item from timeline", "id": item_id}


@router.post("/complete/{source}/{item_id}")
async def mark_timeline_item_complete(
    source: str,
    item_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark a timeline item as completed (single-tap from timeline)."""
    now = datetime.utcnow()
    model_map = {
        "task": Task,
        "timeline_event": TimelineEvent,
        "routine": TimelineEvent,
        "medication": Medication,
        "bill": Bill,
        "calendar_event": CalendarEvent,
        "birthday": CalendarEvent,
        "reminder": Reminder,
        "shopping": ShoppingItem,
        "expense": Expense,
    }
    if source not in model_map:
        raise HTTPException(status_code=400, detail="Unknown source")

    model = model_map[source]
    stmt = select(model).where(model.id == item_id, model.user_id == user.id)
    item = (await db.execute(stmt)).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    if source == "task":
        item.status = "completed"
        item.completed_at = now
    elif source == "reminder":
        item.status = "completed"
    elif source == "bill":
        item.is_paid = True
        item.paid_at = now
    elif source == "shopping":
        item.status = "purchased"
        item.purchased_at = now
    elif hasattr(item, "status"):
        item.status = "completed"

    await db.commit()
    await broadcast_domain_change(
        user.id,
        "calendar" if source in {"calendar_event", "birthday"} else source,
        "completed",
        item.id,
        getattr(item, "title", getattr(item, "name", None)),
    )
    return {"status": "success", "message": f"{source} marked as completed"}

