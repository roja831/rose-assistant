"""Calendar API module — full CRUD with 12:00 PM default time, reminders, and UI broadcasts."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from models.database import get_db, CalendarEvent, User
from api.auth import get_current_user
from api.websocket import manager
from core.services.record_resolver import RecordResolver  # type: ignore
from core.scheduler.task_scheduler import scheduler
from core.services.domain_services import purge_memory_for_record
import uuid
from datetime import datetime, time

router = APIRouter()


def _normalize_event_datetime(dt_str: str | None) -> datetime:
    """Normalize date string to datetime. If date-only or 00:00:00 time, defaults to 12:00 PM noon."""
    if not dt_str:
        now = datetime.utcnow()
        return datetime(now.year, now.month, now.day, 12, 0, 0)
    try:
        clean_str = str(dt_str).replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean_str)
        # If the input was date-only (e.g. 2026-10-25) or midnight 00:00:00 with no minute/sec
        if "T" not in clean_str and " " not in clean_str:
            dt = dt.replace(hour=12, minute=0, second=0, microsecond=0)
        elif dt.hour == 0 and dt.minute == 0 and dt.second == 0:
            # Default midnight to 12:00 PM noon per spec
            dt = dt.replace(hour=12, minute=0, second=0, microsecond=0)
        return dt
    except Exception:
        now = datetime.utcnow()
        return datetime(now.year, now.month, now.day, 12, 0, 0)


def _event_dict(e: CalendarEvent) -> dict:
    return {
        "id": e.id,
        "title": e.title,
        "type": e.type,
        "date": e.date.isoformat() if e.date else None,
        "notes": e.notes,
        "recurrence": getattr(e, "recurrence", "none"),
        "status": getattr(e, "status", "scheduled"),
        "timezone": getattr(e, "timezone", None),
        "remind_day_before": getattr(e, "remind_day_before", True),
        "remind_on_day": getattr(e, "remind_on_day", True),
        "reminders_enabled": getattr(e, "reminders_enabled", True),
        "reminder_minutes": getattr(e, "reminder_minutes", 5),
    }


@router.get("")
async def get_calendar(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(CalendarEvent).where(CalendarEvent.user_id == user.id).order_by(CalendarEvent.date)
    )
    events = result.scalars().all()
    return [_event_dict(e) for e in events]


@router.get("/{event_id}")
async def get_event(
    event_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(CalendarEvent).where(CalendarEvent.id == event_id, CalendarEvent.user_id == user.id)
    event = (await db.execute(stmt)).scalars().first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    return _event_dict(event)


@router.post("", status_code=201)
async def add_event(
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    title = (data.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Event title is required")
    event_type = (data.get("type") or "other").strip().lower()
    event_date = _normalize_event_datetime(data.get("date"))

    # Duplicate resolution
    resolution = await RecordResolver.resolve_calendar_event(
        db, user_id=user.id, title=title, event_date=event_date, event_type=event_type
    )

    if resolution.status == "duplicate" and resolution.existing_record:
        existing = resolution.existing_record
        return {
            "id": existing.id,
            "title": existing.title,
            "status": "already_exists",
            "message": resolution.message,
            "data": _event_dict(existing),
        }

    reminders_enabled = bool(data.get("reminders_enabled", True))
    rem_mins = int(data.get("reminder_minutes", 5))

    event = CalendarEvent(
        id=str(uuid.uuid4()),
        user_id=user.id,
        title=title,
        type=event_type,
        date=event_date,
        notes=data.get("notes"),
        recurrence=data.get("recurrence", "none"),
        status=data.get("status", "scheduled"),
        reminders_enabled=reminders_enabled,
        reminder_minutes=rem_mins,
        remind_day_before=bool(data.get("remind_day_before", True)),
        remind_on_day=bool(data.get("remind_on_day", True)),
    )
    db.add(event)
    await db.commit()
    await db.refresh(event)

    # Schedule unified reminder
    if reminders_enabled and event_date > datetime.utcnow():
        try:
            scheduler.schedule_unified_reminders(
                module="calendar",
                item_id=event.id,
                title=event.title,
                trigger_time=event.date,
                user_id=user.id,
                reminders_enabled=reminders_enabled,
                reminder_minutes=rem_mins,
            )
        except Exception:
            pass

    # Broadcast websocket update
    try:
        await manager.broadcast(
            {
                "type": "extraction_complete",
                "intent": "calendar",
                "action": "created",
                "items": [{"category": "calendar", "title": event.title, "id": event.id}],
            },
            target_user_id=user.id,
        )
    except Exception:
        pass

    return _event_dict(event)


@router.put("/{event_id}")
async def update_event(
    event_id: str,
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(CalendarEvent).where(CalendarEvent.id == event_id, CalendarEvent.user_id == user.id)
    event = (await db.execute(stmt)).scalars().first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")

    if "title" in data:
        event.title = data["title"].strip()
    if "type" in data:
        event.type = data["type"].strip().lower()
    if "date" in data:
        event.date = _normalize_event_datetime(data["date"])
    if "notes" in data:
        event.notes = data["notes"]
    if "recurrence" in data:
        event.recurrence = data["recurrence"]
    if "status" in data:
        event.status = data["status"]
    if "reminders_enabled" in data:
        event.reminders_enabled = bool(data["reminders_enabled"])
    if "reminder_minutes" in data:
        event.reminder_minutes = int(data["reminder_minutes"])
    if "remind_day_before" in data:
        event.remind_day_before = bool(data["remind_day_before"])
    if "remind_on_day" in data:
        event.remind_on_day = bool(data["remind_on_day"])

    event.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(event)

    # Reschedule reminders
    if event.reminders_enabled and event.date > datetime.utcnow() and event.status != "cancelled":
        try:
            scheduler.schedule_unified_reminders(
                module="calendar",
                item_id=event.id,
                title=event.title,
                trigger_time=event.date,
                user_id=user.id,
                reminders_enabled=event.reminders_enabled,
                reminder_minutes=event.reminder_minutes,
            )
        except Exception:
            pass

    try:
        await manager.broadcast(
            {
                "type": "extraction_complete",
                "intent": "calendar",
                "action": "updated",
                "items": [{"category": "calendar", "title": event.title, "id": event.id}],
            },
            target_user_id=user.id,
        )
    except Exception:
        pass

    return _event_dict(event)


@router.delete("/{event_id}")
async def delete_event(
    event_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    stmt = select(CalendarEvent).where(CalendarEvent.id == event_id, CalendarEvent.user_id == user.id)
    event = (await db.execute(stmt)).scalars().first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")

    # Cancel scheduled reminder jobs
    try:
        scheduler.cancel_entity_jobs("calendar", event_id)
    except Exception:
        pass

    event_title = event.title
    # Purge stale AI memory INSIDE this transaction (before commit)
    await purge_memory_for_record(user.id, "calendar", event_title, db)
    await db.delete(event)
    await db.commit()

    try:
        await manager.broadcast(
            {
                "type": "extraction_complete",
                "intent": "calendar",
                "action": "deleted",
                "items": [{"category": "calendar", "title": event_title, "id": event_id}],
            },
            target_user_id=user.id,
        )
    except Exception:
        pass

    return {"status": "success", "message": f"Deleted event '{event_title}'"}

