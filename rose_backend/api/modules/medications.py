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
        "strength": getattr(m, "strength", None),
        "dosage_form": getattr(m, "dosage_form", None),
        "dose_quantity": getattr(m, "dose_quantity", None),
        "dose_unit": getattr(m, "dose_unit", None),
        "route": getattr(m, "route", None),
        "site": getattr(m, "site", None),
        "time": m.time,
        "frequency": m.frequency,
        "days": getattr(m, "days", None),
        "food_instruction": getattr(m, "food_instruction", None),
        "food_timing": getattr(m, "food_timing", None),
        "recurrence_rule": getattr(m, "recurrence_rule", "daily"),
        "specific_dates": getattr(m, "specific_dates", None),
        "stock_quantity": getattr(m, "stock_quantity", None),
        "stock_unit": getattr(m, "stock_unit", None),
        "is_active": getattr(m, "is_active", True),
        "instructions": m.instructions,
        "notifications_enabled": m.notifications_enabled,
        "call_reminders": m.call_reminders,
        "reminder_minutes": m.reminder_minutes,
        "reminder_channel": getattr(m, "reminder_channel", "both"),
        "start_date": m.start_date.isoformat() if m.start_date else None,
        "end_date": m.end_date.isoformat() if m.end_date else None,
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


@router.get("/today")
async def get_today_medications(
    target_date: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return all scheduled medication doses for today with pending/taken status."""
    try:
        from app.intelligence.medication_schedule import is_medication_due_on, get_all_dose_times
        from models.database import MedicationLog
        from datetime import date as d_date
        if target_date:
            try:
                now_d = d_date.fromisoformat(target_date)
            except Exception:
                now_d = datetime.now().date()
        else:
            now_d = datetime.now().date()

        today_start = datetime(now_d.year, now_d.month, now_d.day, 0, 0, 0)

        result = await db.execute(
            select(Medication).where(Medication.user_id == user.id, Medication.is_active == True)
        )
        meds = result.scalars().all()

        log_res = await db.execute(
            select(MedicationLog).where(
                MedicationLog.user_id == user.id,
                MedicationLog.taken_at >= today_start
            )
        )
        logs = log_res.scalars().all()
        logs_by_med = {l.medication_id: l for l in logs}
        logs_by_med_and_time = {(l.medication_id, str(l.scheduled_time or "").strip()): l for l in logs}

        today_doses = []
        for m in meds:
            if is_medication_due_on(m, now_d):
                times = get_all_dose_times(m)
                for t in times:
                    log = logs_by_med_and_time.get((m.id, t))
                    if not log and len(times) == 1:
                        log = logs_by_med.get(m.id)
                    is_taken = log is not None and log.status == "taken"
                    today_doses.append({
                        "id": m.id,
                        "name": m.name,
                        "dosage": m.dosage,
                        "strength": m.strength,
                        "dose_quantity": m.dose_quantity,
                        "dose_unit": m.dose_unit,
                        "dosage_form": m.dosage_form,
                        "route": m.route,
                        "site": m.site,
                        "time": t,
                        "frequency": m.frequency,
                        "food_instruction": m.food_instruction,
                        "food_timing": m.food_timing,
                        "status": "taken" if is_taken else "pending",
                        "log_id": log.id if log else None,
                        "taken_at": log.taken_at.isoformat() if log and log.taken_at else None,
                    })
        return sorted(today_doses, key=lambda x: x["time"])
    except Exception as e:
        return []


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
            "logs": [{"id": l.id, "medication_id": l.medication_id, "content": l.notes, "status": l.status, "at": l.taken_at.isoformat()} for l in logs[:50]],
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
    from app.intelligence.medication_schedule import get_next_medication_occurrence
    times_list = data.get("times")
    raw_time = (times_list[0] if isinstance(times_list, list) and times_list
                else data.get("time", "09:00"))

    # Compute formatted dosage if not provided
    dosage_str = data.get("dosage", "")
    if not dosage_str:
        d_parts = []
        if data.get("strength"):
            d_parts.append(str(data["strength"]))
        qty = str(data.get("dose_quantity") or "1")
        unit = str(data.get("dose_unit") or "tablet")
        d_parts.append(f"{qty} {unit}")
        dosage_str = ", ".join(d_parts)

    med = Medication(
        id=str(uuid.uuid4()),
        user_id=user.id,
        name=data.get("name", "Medication"),
        dosage=dosage_str,
        strength=data.get("strength"),
        dosage_form=data.get("dosage_form"),
        dose_quantity=str(data.get("dose_quantity") or "1"),
        dose_unit=data.get("dose_unit"),
        route=data.get("route"),
        site=data.get("site"),
        time=str(raw_time)[:10],
        frequency=data.get("frequency", "once daily"),
        days=data.get("days"),
        food_instruction=data.get("food_instruction"),
        food_timing=data.get("food_timing"),
        recurrence_rule=data.get("recurrence_rule", "daily"),
        specific_dates=data.get("specific_dates"),
        stock_quantity=float(data["stock_quantity"]) if data.get("stock_quantity") is not None else None,
        stock_unit=data.get("stock_unit"),
        instructions=data.get("instructions"),
        notifications_enabled=data.get("notifications_enabled", True),
        call_reminders=data.get("call_reminders", True),
        reminder_minutes=int(data.get("reminder_minutes", 5)),
        reminder_channel=data.get("reminder_channel", "both"),
        is_active=True,
    )
    db.add(med)
    await db.commit()
    await db.refresh(med)

    # Schedule reminder to the exact next occurrence
    try:
        from core.scheduler.task_scheduler import scheduler as _sched
        next_dt = get_next_medication_occurrence(med)
        if next_dt and _sched:
            _sched.schedule_unified_reminders(
                module="medication",
                item_id=med.id,
                title=med.name,
                trigger_time=next_dt,
                user_id=user.id,
                reminders_enabled=med.notifications_enabled,
                call_reminders=med.call_reminders,
                reminder_minutes=med.reminder_minutes,
                reminder_channel=med.reminder_channel,
            )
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
    from app.intelligence.medication_schedule import get_next_medication_occurrence
    result = await db.execute(
        select(Medication).where(Medication.id == med_id, Medication.user_id == user.id)
    )
    med = result.scalar_one_or_none()
    if not med:
        raise HTTPException(status_code=404, detail="Medication not found")

    old_name = med.name
    allowed = {
        "name", "dosage", "strength", "dosage_form", "dose_quantity", "dose_unit",
        "route", "site", "time", "frequency", "days", "food_instruction", "food_timing",
        "recurrence_rule", "specific_dates", "stock_quantity", "stock_unit", "instructions",
        "notifications_enabled", "call_reminders", "reminder_minutes", "reminder_channel", "is_active",
    }
    for k, v in data.items():
        if k in allowed and hasattr(med, k):
            if k == "stock_quantity" and v is not None:
                v = float(v)
            setattr(med, k, v)

    await purge_memory_for_record(user.id, "medication", old_name, db)
    if med.name != old_name:
        await purge_memory_for_record(user.id, "medication", med.name, db)
    await db.commit()

    try:
        from core.scheduler.task_scheduler import scheduler as _sched
        next_dt = get_next_medication_occurrence(med)
        if next_dt and _sched:
            _sched.schedule_unified_reminders(
                module="medication",
                item_id=med.id,
                title=med.name,
                trigger_time=next_dt,
                user_id=user.id,
                reminders_enabled=med.notifications_enabled,
                call_reminders=med.call_reminders,
                reminder_minutes=med.reminder_minutes,
                reminder_channel=med.reminder_channel,
            )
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
    payload: dict = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Log that the user has taken this medication dose right now (idempotent for today)."""
    result = await db.execute(
        select(Medication).where(Medication.id == med_id, Medication.user_id == user.id)
    )
    med = result.scalar_one_or_none()
    if not med:
        raise HTTPException(status_code=404, detail="Medication not found")

    from models.database import MedicationLog
    req = payload or {}
    status = req.get("status", "taken")
    raw_sched_time = req.get("scheduled_time", med.time)
    scheduled_time = str(raw_sched_time) if raw_sched_time is not None else None
    source = req.get("source", "manual_ui")

    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    existing_res = await db.execute(
        select(MedicationLog).where(
            MedicationLog.medication_id == med_id,
            MedicationLog.user_id == user.id,
            MedicationLog.status == "taken",
            MedicationLog.taken_at >= today_start,
        )
    )
    existing_log = existing_res.scalar_one_or_none()
    if existing_log and status == "taken":
        # Idempotent return - avoid double decrement and duplicate history
        return {
            "ok": True,
            "medication": med.name,
            "status": "already_taken",
            "log_id": existing_log.id,
            "logged_at": existing_log.taken_at.isoformat(),
        }

    # Decrement stock if enabled
    if status == "taken" and med.stock_quantity is not None and med.stock_quantity > 0:
        qty_deduct = 1.0
        if med.dose_quantity:
            try:
                qty_deduct = float(med.dose_quantity)
            except ValueError:
                qty_deduct = 1.0
        med.stock_quantity = max(0.0, med.stock_quantity - qty_deduct)

    log_entry = MedicationLog(
        id=str(uuid.uuid4()),
        user_id=user.id,
        medication_id=med_id,
        status=status,
        scheduled_time=scheduled_time,
        source=source,
        taken_at=datetime.utcnow(),
        notes=f"{status.capitalize()} {med.name} ({med.dosage}) at {datetime.now().strftime('%H:%M on %d %b %Y')}",
    )
    db.add(log_entry)
    await db.commit()

    await broadcast_domain_change(user.id, "medication", "dose_logged", med.id, med.name)
    await broadcast_domain_change(user.id, "timeline", "completed", med.id, med.name)
    return {
        "ok": True,
        "medication": med.name,
        "status": status,
        "log_id": log_entry.id,
        "remaining_stock": med.stock_quantity,
        "logged_at": log_entry.taken_at.isoformat(),
    }


@router.post("/{med_id}/undo")
async def undo_medication_dose(
    med_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Undo the most recent taken dose for today and restore inventory."""
    result = await db.execute(
        select(Medication).where(Medication.id == med_id, Medication.user_id == user.id)
    )
    med = result.scalar_one_or_none()
    if not med:
        raise HTTPException(status_code=404, detail="Medication not found")

    from models.database import MedicationLog
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    existing_res = await db.execute(
        select(MedicationLog)
        .where(
            MedicationLog.medication_id == med_id,
            MedicationLog.user_id == user.id,
            MedicationLog.status == "taken",
            MedicationLog.taken_at >= today_start,
        )
        .order_by(MedicationLog.taken_at.desc())
    )
    latest_log = existing_res.scalar_one_or_none()
    if not latest_log:
        raise HTTPException(status_code=400, detail="No taken dose found for today to undo")

    # Restore stock if tracked
    if med.stock_quantity is not None:
        qty_restore = 1.0
        if med.dose_quantity:
            try:
                qty_restore = float(med.dose_quantity)
            except ValueError:
                qty_restore = 1.0
        med.stock_quantity += qty_restore

    await db.delete(latest_log)
    await db.commit()

    await broadcast_domain_change(user.id, "medication", "dose_undone", med.id, med.name)
    await broadcast_domain_change(user.id, "timeline", "updated", med.id, med.name)
    return {
        "ok": True,
        "medication": med.name,
        "remaining_stock": med.stock_quantity,
        "message": f"Undid taken dose for {med.name}",
    }


@router.post("/{med_id}/skip")
async def skip_medication_dose(
    med_id: str,
    payload: dict = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Explicitly mark today's dose as skipped (preserves stock)."""
    result = await db.execute(
        select(Medication).where(Medication.id == med_id, Medication.user_id == user.id)
    )
    med = result.scalar_one_or_none()
    if not med:
        raise HTTPException(status_code=404, detail="Medication not found")

    from models.database import MedicationLog
    req = payload or {}
    raw_sched_time = req.get("scheduled_time", med.time)
    scheduled_time = str(raw_sched_time) if raw_sched_time is not None else None
    log_entry = MedicationLog(
        id=str(uuid.uuid4()),
        user_id=user.id,
        medication_id=med_id,
        status="skipped",
        scheduled_time=scheduled_time,
        source=req.get("source", "manual_ui"),
        taken_at=datetime.utcnow(),
        notes=f"Skipped {med.name} ({med.dosage}) at {datetime.now().strftime('%H:%M on %d %b %Y')}",
    )
    db.add(log_entry)
    await db.commit()

    await broadcast_domain_change(user.id, "medication", "dose_skipped", med.id, med.name)
    return {"ok": True, "medication": med.name, "status": "skipped"}


def _schedule_med_reminder(med: Medication, user_id: str, scheduler) -> None:
    """Schedule reminder call/notification for a medication matching its schedule pattern."""
    if not scheduler or not getattr(med, "is_active", True):
        return
    channel = getattr(med, "reminder_channel", None)
    call_on = getattr(med, "call_reminders", True)
    notif_on = getattr(med, "notifications_enabled", True)
    if not channel:
        if call_on and notif_on:
            channel = "both"
        elif call_on:
            channel = "call"
        elif notif_on:
            channel = "notification"
        else:
            channel = "none"
    if channel == "none":
        scheduler.cancel_job(f"med_{med.id}")
        return
    try:
        import re as _re
        from app.intelligence.medication_schedule import DAY_ABBRS
        match = _re.match(r"(\d{1,2}):(\d{2})", str(med.time or ""))
        if not match:
            return
        hh, mm = int(match.group(1)), int(match.group(2))
        remind_min = max(0, int(med.reminder_minutes or 5))
        total_min = hh * 60 + mm - remind_min
        if total_min < 0:
            total_min += 1440
        r_hh, r_mm = divmod(total_min, 60)

        # Build day_of_week string if specific weekdays configured
        day_of_week = None
        if med.days and med.days.strip():
            matched_days = []
            for d in med.days.split(","):
                d_clean = d.strip().capitalize()
                if d_clean in DAY_ABBRS:
                    matched_days.append(DAY_ABBRS[d_clean])
            if matched_days:
                day_of_week = ",".join(matched_days)

        payload = {
            "type": "medication_reminder",
            "user_id": user_id,
            "title": f"Medicine Reminder: Take {med.name}",
            "body": f"Time to take {med.name} ({med.dosage})",
            "channel": channel,
            "reminders_enabled": notif_on,
            "call_reminders": call_on,
            "call_type": "reminder",
            "item_id": med.id,
            "med_id": med.id,
            "medication_id": med.id,
            "strength": med.strength,
            "dosage_form": med.dosage_form,
            "dose_quantity": med.dose_quantity,
            "dose_unit": med.dose_unit,
            "route": med.route,
            "site": med.site,
            "food_instruction": med.food_instruction,
            "food_timing": med.food_timing,
        }

        cron_kwargs = {"hour": r_hh, "minute": r_mm, "payload": payload}
        if day_of_week:
            cron_kwargs["day_of_week"] = day_of_week

        scheduler.schedule_cron(
            f"med_{med.id}",
            **cron_kwargs
        )
    except Exception:
        pass

