"""Reminders API module."""
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete as sqldelete
from models.database import get_db, Reminder, User
from api.auth import get_current_user
from api.websocket import broadcast_domain_change
from core.services.domain_services import purge_memory_for_record

router = APIRouter()


def _parse_reminder_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="A valid reminder time is required")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo("Asia/Kolkata"))
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


def _serialize_reminder_time(value: datetime | None) -> str | None:
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None

@router.get("")
async def get_reminders(filter: str = "all", user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    query = select(Reminder).where(Reminder.user_id == user.id)
    
    # Apply filter
    if filter == "overdue_calls":
        query = query.where(
            (Reminder.status == "overdue") | 
            ((Reminder.status == "scheduled") & (Reminder.time < datetime.utcnow()))
        )
    elif filter != "all":
        query = query.where(Reminder.type == filter)
        
    query = query.order_by(Reminder.time.asc())
    result = await db.execute(query)
    reminders = result.scalars().all()
    
    return [
        {
            "id": r.id,
            "title": r.title,
            "type": r.type,
            "time": _serialize_reminder_time(r.time),
            "muted": r.muted,
            "status": r.status
        }
        for r in reminders
    ]

@router.post("", status_code=201)
async def create_reminder(data: dict, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    title = str(data.get("title") or "").strip()
    if not title or title.lower() in {"module", "that", "it", "this", "reminder", "new reminder"}:
        raise HTTPException(status_code=422, detail="A reminder title is required")
    if not data.get("time"):
        raise HTTPException(status_code=422, detail="A reminder time is required")
    reminder_id = str(uuid.uuid4())
    time_val = _parse_reminder_time(data["time"])
    
    reminder = Reminder(
        id=reminder_id,
        user_id=user.id,
        title=title,
        type=data.get("type", "reminder_calls"),
        time=time_val,
        muted=data.get("muted", False),
        status=data.get("status", "scheduled")
    )
    db.add(reminder)
    await db.commit()
    await db.refresh(reminder)
    await broadcast_domain_change(user.id, "reminder", "created", reminder.id, reminder.title)
    
    return {
        "id": reminder.id,
        "title": reminder.title,
        "type": reminder.type,
        "time": _serialize_reminder_time(reminder.time)
    }

@router.patch("/{reminder_id}")
async def update_reminder(reminder_id: str, data: dict, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Reminder).where(Reminder.id == reminder_id, Reminder.user_id == user.id))
    reminder = result.scalar_one_or_none()
    if not reminder:
        return {"error": "Not found"}

    old_title = reminder.title
    # Whitelist editable fields (mass-assignment protection)
    allowed = {"title", "type", "time", "muted", "status"}
    for k, v in data.items():
        if k not in allowed or not hasattr(reminder, k):
            continue
        if k == "time" and v:
            setattr(reminder, k, _parse_reminder_time(v))
        elif k != "time":
            setattr(reminder, k, v)

    # Purge stale AI memory before commit
    await purge_memory_for_record(user.id, "reminder", old_title, db)
    await db.commit()
    await broadcast_domain_change(user.id, "reminder", "updated", reminder.id, reminder.title)
    return {"ok": True}

@router.delete("/{reminder_id}")
async def delete_reminder(reminder_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Reminder).where(Reminder.id == reminder_id, Reminder.user_id == user.id))
    reminder = result.scalar_one_or_none()
    title = reminder.title if reminder else None
    if reminder:
        # Purge stale AI memory before commit so changes are atomic
        await purge_memory_for_record(user.id, "reminder", title, db)
    await db.execute(sqldelete(Reminder).where(Reminder.id == reminder_id, Reminder.user_id == user.id))
    await db.commit()
    if reminder:
        await broadcast_domain_change(user.id, "reminder", "deleted", reminder_id, title)
    return {"ok": True}
