"""Tasks API module."""
import uuid
from datetime import datetime
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from models.database import get_db, Task, User
from api.auth import get_current_user
from core.extractor.rose_extractor import extract_task
from api.websocket import broadcast_domain_change
from core.services.domain_services import purge_memory_for_record

router = APIRouter()

@router.get("")
async def get_tasks(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Task).where(Task.user_id == user.id).order_by(Task.created_at.desc()))
    tasks = result.scalars().all()
    return [{"id": t.id, "title": t.title, "description": t.description, "priority": t.priority,
             "status": t.status, "category": t.category,
             "deadline": t.deadline.isoformat() if t.deadline else None,
             "subtasks": t.subtasks or [], "progress": t.progress,
             "reminders_enabled": t.reminders_enabled,
             "reminder_minutes": t.reminder_minutes} for t in tasks]

@router.post("", status_code=201)
async def create_task(data: dict, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    desc = data.get("description", data.get("title", ""))
    user_context = {"user_name": user.user_nickname or user.full_name}
    extracted = await extract_task(desc, user_context)
    deadline = None
    raw_deadline = data.get("deadline") or (extracted.get("deadline") if extracted else None)
    if raw_deadline:
        try:
            deadline = datetime.fromisoformat(str(raw_deadline).replace("Z", "+00:00"))
            if deadline.hour == 0 and deadline.minute == 0:
                deadline = deadline.replace(hour=6, minute=0)
        except Exception:
            pass
    if not deadline:
        from zoneinfo import ZoneInfo
        from datetime import timedelta, timezone
        zone = ZoneInfo("Asia/Kolkata")
        now_local = datetime.now(zone)
        target_date = now_local.date()
        if now_local.hour >= 6:
            target_date += timedelta(days=1)
        target_local = datetime.combine(target_date, datetime.min.time().replace(hour=6, minute=0), tzinfo=zone)
        deadline = target_local.astimezone(timezone.utc).replace(tzinfo=None)
    task = Task(id=str(uuid.uuid4()), user_id=user.id,
        title=(data.get("title") or extracted.get("title") or desc[:200])[:500],
        description=data.get("description", extracted.get("description")),
        priority=data.get("priority", extracted.get("priority", "medium")),
        category=data.get("category", extracted.get("category", "Personal")),
        deadline=deadline, subtasks=data.get("subtasks", extracted.get("subtasks", [])))
    db.add(task); await db.commit(); await db.refresh(task)
    await broadcast_domain_change(user.id, "task", "created", task.id, task.title)
    return {"id": task.id, "title": task.title, "priority": task.priority, "status": task.status}

@router.patch("/{task_id}")
async def update_task(task_id: str, data: dict, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Task).where(Task.id == task_id, Task.user_id == user.id))
    task = result.scalar_one_or_none()
    old_title = task.title
    allowed = {"title", "description", "priority", "status", "category", "deadline", "subtasks", "progress", "reminders_enabled", "reminder_minutes"}
    for k, v in data.items():
        if k not in allowed or not hasattr(task, k):
            continue
        if k == "deadline" and v:
            try:
                setattr(task, k, datetime.fromisoformat(v))
            except (ValueError, TypeError):
                pass
        elif k != "deadline":
            setattr(task, k, v)
    # Purge before commit so both land in the same transaction
    await purge_memory_for_record(user.id, "task", old_title, db)
    if task.title != old_title:
        await purge_memory_for_record(user.id, "task", task.title, db)
    await db.commit()
    await broadcast_domain_change(user.id, "task", "updated", task.id, task.title)
    return {"ok": True}

@router.delete("/{task_id}")
async def delete_task(task_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    from sqlalchemy import delete as sqldelete
    result = await db.execute(select(Task).where(Task.id == task_id, Task.user_id == user.id))
    task = result.scalar_one_or_none()
    task_title = task.title if task else None
    if task:
        # Purge before commit so both land in the same transaction
        await purge_memory_for_record(user.id, "task", task_title, db)
    await db.execute(sqldelete(Task).where(Task.id == task_id, Task.user_id == user.id))
    await db.commit()
    if task:
        await broadcast_domain_change(user.id, "task", "deleted", task_id, task_title)
    return {"ok": True}
