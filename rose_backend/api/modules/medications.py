"""Medications API module."""
import uuid
from datetime import datetime, date
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from models.database import get_db, Medication, User
from api.auth import get_current_user
from api.websocket import broadcast_domain_change
from core.services.domain_services import purge_memory_for_record

router = APIRouter()


def _med_dict(m: Medication) -> dict:
    return {
        "id": m.id,
        "name": m.name,
        "dosage": m.dosage,
        "time": m.time,
        "frequency": m.frequency,
        "days": getattr(m, "days", None),
        "instructions": m.instructions,
        "notifications_enabled": m.notifications_enabled,
        "call_reminders": m.call_reminders,
        "reminder_minutes": m.reminder_minutes,
        "start_date": m.start_date.isoformat() if m.start_date else None,
        "end_date": m.end_date.isoformat() if m.end_date else None,
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


@router.get("/adherence")
async def get_adherence(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return adherence statistics from medication log entries in MedicationLog."""
    try:
        from models.database import MedicationLog
        from datetime import timedelta
        week_ago = datetime.utcnow() - timedelta(days=7)

        result = await db.execute(
            select(MedicationLog).where(
                MedicationLog.user_id == user.id,
                MedicationLog.status == "taken",
                MedicationLog.taken_at >= week_ago,
            )
        )
        logs = result.scalars().all()

        med_result = await db.execute(
            select(Medication).where(
                Medication.user_id == user.id,
                Medication.notifications_enabled == True,  # noqa: E712
            )
        )
        meds = med_result.scalars().all()
        total_expected = len(meds) * 7  # one dose/day per med over 7 days
        taken = len(logs)
        missed = max(0, total_expected - taken)
        rate = (taken / total_expected * 100) if total_expected > 0 else 0.0

        return {
            "adherence_rate": round(rate, 1),
            "streak": taken,
            "taken": taken,
            "missed": missed,
            "pending": 0,
            "total_doses": total_expected,
            "logs": [{"content": l.notes, "at": l.taken_at.isoformat()} for l in logs[:20]],
        }
    except Exception:
        return {"adherence_rate": 0.0, "streak": 0, "taken": 0, "missed": 0,
                "pending": 0, "total_doses": 0, "logs": []}


@router.get("")
async def get_medications(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Medication)
        .where(Medication.user_id == user.id)
        .order_by(Medication.created_at.desc())
    )
    return [_med_dict(m) for m in result.scalars().all()]


@router.post("", status_code=201)
async def add_medication(
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a medication from a manual form or AI extraction."""
    times_list = data.get("times")
    raw_time = (times_list[0] if isinstance(times_list, list) and times_list
                else data.get("time", "08:00"))
    med = Medication(
        id=str(uuid.uuid4()),
        user_id=user.id,
        name=data.get("name", "Unknown"),
        dosage=data.get("dosage", ""),
        time=str(raw_time)[:10],
        frequency=data.get("frequency", "once daily"),
        instructions=data.get("instructions"),
        notifications_enabled=data.get("notifications_enabled", True),
        call_reminders=data.get("call_reminders", True),
        reminder_minutes=int(data.get("reminder_minutes", 5)),
    )
    db.add(med)
    await db.commit()
    await db.refresh(med)

    # Schedule daily reminder
    try:
        from core.scheduler.task_scheduler import scheduler as _sched
        _schedule_med_reminder(med, user.id, _sched)
    except Exception:
        pass

    await broadcast_domain_change(user.id, "medication", "created", med.id, med.name)
    return _med_dict(med)


@router.patch("/{med_id}")
async def update_medication(
    med_id: str,
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Medication).where(Medication.id == med_id, Medication.user_id == user.id)
    )
    med = result.scalar_one_or_none()
    if not med:
        raise HTTPException(status_code=404, detail="Medication not found")

    old_name = med.name  # capture before update
    allowed = {"name", "dosage", "time", "frequency", "days", "instructions",
               "notifications_enabled", "call_reminders", "reminder_minutes"}
    for k, v in data.items():
        if k in allowed and hasattr(med, k):
            setattr(med, k, v)
    # Purge stale AI memory INSIDE this transaction (before commit)
    # so both the field update and the memory purge land in one atomic commit.
    await purge_memory_for_record(user.id, "medication", old_name, db)
    if med.name != old_name:
        await purge_memory_for_record(user.id, "medication", med.name, db)
    await db.commit()
    try:
        from core.scheduler.task_scheduler import scheduler as _sched
        _schedule_med_reminder(med, user.id, _sched)
    except Exception:
        pass
    await broadcast_domain_change(user.id, "medication", "updated", med.id, med.name)
    return _med_dict(med)


@router.delete("/{med_id}")
async def delete_medication(
    med_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a medication. Returns 404 if not found or not owned by user."""
    result = await db.execute(
        select(Medication).where(Medication.id == med_id, Medication.user_id == user.id)
    )
    med = result.scalar_one_or_none()
    if not med:
        raise HTTPException(status_code=404, detail="Medication not found")

    try:
        from core.scheduler.task_scheduler import scheduler as _sched
        if _sched:
            try:
                _sched.scheduler.remove_job(f"med_{med_id}")
            except Exception:
                pass
    except Exception:
        pass

    med_name = med.name  # capture before delete
    # Purge stale AI memory INSIDE this transaction so delete + memory clean
    # land in one atomic commit. This is the fix for the "deleted from UI but
    # AI still knows about it" bug.
    await db.delete(med)
    await purge_memory_for_record(user.id, "medication", med_name, db)
    await db.commit()
    await broadcast_domain_change(user.id, "medication", "deleted", med_id, med_name)
    return {"ok": True}


@router.post("/{med_id}/log")
async def log_medication_taken(
    med_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Log that the user has taken this medication dose right now."""
    result = await db.execute(
        select(Medication).where(Medication.id == med_id, Medication.user_id == user.id)
    )
    med = result.scalar_one_or_none()
    if not med:
        raise HTTPException(status_code=404, detail="Medication not found")

    try:
        from models.database import MedicationLog
        log_entry = MedicationLog(
            id=str(uuid.uuid4()),
            user_id=user.id,
            medication_id=med_id,
            status="taken",
            notes=f"Took {med.name} ({med.dosage}) at {datetime.now().strftime('%H:%M on %d %b %Y')}"
        )
        db.add(log_entry)
        await db.commit()
    except Exception:
        pass

    await broadcast_domain_change(user.id, "medication", "dose_logged", med.id, med.name)
    return {"ok": True, "medication": med.name, "logged_at": datetime.now().isoformat()}


def _schedule_med_reminder(med: Medication, user_id: str, scheduler) -> None:
    """Schedule a daily reminder call/notification for a medication."""
    if not scheduler or not getattr(med, "call_reminders", True):
        return
    try:
        import re as _re
        match = _re.match(r"(\d{1,2}):(\d{2})", str(med.time or ""))
        if not match:
            return
        hh, mm = int(match.group(1)), int(match.group(2))
        remind_min = max(0, int(med.reminder_minutes or 5))
        total_min = hh * 60 + mm - remind_min
        if total_min < 0:
            total_min += 1440
        r_hh, r_mm = divmod(total_min, 60)
        scheduler.schedule_cron(
            f"med_{med.id}",
            hour=r_hh,
            minute=r_mm,
            payload={
                "type": "medication_reminder",
                "user_id": user_id,
                "title": f"Medicine Reminder: Take {med.name}",
                "body": f"Time to take {med.name} ({med.dosage})",
                "channel": "call",
                "call_type": "reminder",
                "item_id": med.id,
                "med_id": med.id,
                "medication_id": med.id,
            },
        )
    except Exception:
        pass

