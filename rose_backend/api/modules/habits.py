"""Habits API module — tracking recurring lifestyle habits."""
import uuid
from datetime import datetime, date
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete as sqldelete
from models.database import get_db, Habit, User, TimelineEvent
from api.auth import get_current_user
from api.websocket import broadcast_domain_change
from core.services.domain_services import purge_memory_for_record
from core.scheduler.task_scheduler import scheduler

router = APIRouter()

def _serialize_habit(h: Habit) -> dict:
    return {
        "id": h.id,
        "title": h.title,
        "description": h.description,
        "frequency": h.frequency or "daily",
        "time": h.time,
        "days": h.days,
        "target_count": h.target_count,
        "is_flexible": h.is_flexible,
        "is_active": h.is_active,
        "context": h.context,
        "reminders_enabled": h.reminders_enabled,
        "reminder_minutes": h.reminder_minutes,
        "reminder_channel": h.reminder_channel,
        "call_reminders": h.call_reminders,
        "skipped_dates": h.skipped_dates or [],
        "completed_dates": h.completed_dates or [],
        "created_at": h.created_at.isoformat() if h.created_at else None,
        "updated_at": h.updated_at.isoformat() if h.updated_at else None,
    }

@router.get("")
async def get_habits(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Habit).where(Habit.user_id == user.id).order_by(Habit.created_at.desc())
    )
    habits = result.scalars().all()
    return [_serialize_habit(h) for h in habits]

@router.post("", status_code=201)
async def create_habit(data: dict, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    title = str(data.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail="Habit title is required")

    habit = Habit(
        id=str(uuid.uuid4()),
        user_id=user.id,
        title=title,
        description=data.get("description"),
        frequency=data.get("frequency", "daily"),
        time=data.get("time"),
        days=data.get("days"),
        target_count=data.get("target_count"),
        is_flexible=bool(data.get("is_flexible", False)),
        is_active=bool(data.get("is_active", True)),
        context=data.get("context"),
        reminders_enabled=bool(data.get("reminders_enabled", True)),
        reminder_minutes=int(data.get("reminder_minutes", 5)),
        reminder_channel=data.get("reminder_channel", "both"),
        call_reminders=bool(data.get("call_reminders", True)),
        skipped_dates=data.get("skipped_dates", []),
        completed_dates=data.get("completed_dates", []),
    )
    db.add(habit)
    await db.commit()
    await db.refresh(habit)

    # Schedule reminder if time is provided
    if habit.time and habit.is_active and habit.reminders_enabled:
        scheduler.schedule_habit_reminders(
            habit_id=habit.id,
            title=habit.title,
            time_str=habit.time,
            days=habit.days,
            user_id=user.id,
            reminders_enabled=habit.reminders_enabled,
            call_reminders=habit.call_reminders,
            reminder_minutes=habit.reminder_minutes,
            reminder_channel=habit.reminder_channel,
        )

    await broadcast_domain_change(user.id, "habit", "created", habit.id, habit.title)
    return _serialize_habit(habit)

@router.patch("/{habit_id}")
async def update_habit(habit_id: str, data: dict, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Habit).where(Habit.id == habit_id, Habit.user_id == user.id))
    habit = result.scalar_one_or_none()
    if not habit:
        raise HTTPException(status_code=404, detail="Habit not found")

    old_title = habit.title
    allowed = {
        "title", "description", "frequency", "time", "days", "target_count",
        "is_flexible", "is_active", "context", "reminders_enabled",
        "reminder_minutes", "reminder_channel", "call_reminders",
        "skipped_dates", "completed_dates"
    }
    for k, v in data.items():
        if k in allowed and hasattr(habit, k):
            setattr(habit, k, v)

    habit.updated_at = datetime.utcnow()
    await purge_memory_for_record(user.id, "habit", old_title, db)
    if habit.title != old_title:
        await purge_memory_for_record(user.id, "habit", habit.title, db)

    await db.commit()
    await db.refresh(habit)

    # Reschedule reminders
    if habit.time and habit.is_active and habit.reminders_enabled:
        scheduler.schedule_habit_reminders(
            habit_id=habit.id,
            title=habit.title,
            time_str=habit.time,
            days=habit.days,
            user_id=user.id,
            reminders_enabled=habit.reminders_enabled,
            call_reminders=habit.call_reminders,
            reminder_minutes=habit.reminder_minutes,
            reminder_channel=habit.reminder_channel,
        )
    else:
        scheduler.cancel_entity_jobs("habit", habit.id)

    await broadcast_domain_change(user.id, "habit", "updated", habit.id, habit.title)
    return _serialize_habit(habit)

@router.post("/{habit_id}/skip")
async def skip_habit_today(habit_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Habit).where(Habit.id == habit_id, Habit.user_id == user.id))
    habit = result.scalar_one_or_none()
    if not habit:
        raise HTTPException(status_code=404, detail="Habit not found")

    today_str = datetime.now().strftime("%Y-%m-%d")
    current_skipped = list(habit.skipped_dates or [])
    if today_str not in current_skipped:
        current_skipped.append(today_str)
        habit.skipped_dates = current_skipped
        habit.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(habit)

    await broadcast_domain_change(user.id, "habit", "skipped", habit.id, habit.title)
    return {"ok": True, "message": f"Skipped habit '{habit.title}' for today ({today_str})"}

@router.post("/{habit_id}/complete")
async def complete_habit_today(habit_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Habit).where(Habit.id == habit_id, Habit.user_id == user.id))
    habit = result.scalar_one_or_none()
    if not habit:
        raise HTTPException(status_code=404, detail="Habit not found")

    today_str = datetime.now().strftime("%Y-%m-%d")
    current_completed = list(habit.completed_dates or [])
    if today_str not in current_completed:
        current_completed.append(today_str)
        habit.completed_dates = current_completed
        habit.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(habit)

    await broadcast_domain_change(user.id, "habit", "completed", habit.id, habit.title)
    return {"ok": True, "message": f"Marked habit '{habit.title}' completed for today ({today_str})"}

@router.delete("/{habit_id}")
async def delete_habit(habit_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Habit).where(Habit.id == habit_id, Habit.user_id == user.id))
    habit = result.scalar_one_or_none()
    if not habit:
        raise HTTPException(status_code=404, detail="Habit not found")

    habit_title = habit.title
    await purge_memory_for_record(user.id, "habit", habit_title, db)
    scheduler.cancel_entity_jobs("habit", habit.id)
    await db.execute(sqldelete(Habit).where(Habit.id == habit_id, Habit.user_id == user.id))
    await db.commit()

    await broadcast_domain_change(user.id, "habit", "deleted", habit_id, habit_title)
    return {"ok": True}
