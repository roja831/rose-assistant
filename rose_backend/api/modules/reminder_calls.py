from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, desc, asc
from datetime import datetime, date, timedelta
from typing import List, Dict, Any

from models.database import get_db, ReminderCall, User
from api.auth import get_current_user

# NOTE: the URL prefix is supplied once by main.py
# (include_router(..., prefix="/api/modules/reminder_calls")). Declaring it here
# as well produced the duplicated path
# /api/modules/reminder_calls/reminder-calls.
router = APIRouter(tags=["reminder_calls"])


@router.get("")
async def list_reminder_calls(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    status: str = "all", # scheduled, completed, cancelled, all
    start_date: str = None,
    end_date: str = None,
):
    """
    List reminder calls, with optional filtering by status and date range.
    Useful for the timeline map / daily view.
    """
    query = select(ReminderCall).where(ReminderCall.user_id == user.id)

    if status != "all":
        query = query.where(ReminderCall.status == status)

    if start_date:
        try:
            start_dt = datetime.fromisoformat(start_date)
            query = query.where(ReminderCall.scheduled_time >= start_dt)
        except ValueError:
            pass

    if end_date:
        try:
            end_dt = datetime.fromisoformat(end_date)
            query = query.where(ReminderCall.scheduled_time <= end_dt)
        except ValueError:
            pass

    # Sort upcoming ones first if status is scheduled, otherwise by scheduled_time
    if status == "scheduled":
        query = query.order_by(asc(ReminderCall.scheduled_time))
    else:
        query = query.order_by(desc(ReminderCall.scheduled_time))

    result = await db.execute(query)
    calls = result.scalars().all()

    return {
        "reminder_calls": [
            {
                "id": c.id,
                "scheduled_time": c.scheduled_time.isoformat(),
                "reason": c.reason,
                "status": c.status,
                "created_at": c.created_at.isoformat(),
                "completed_at": c.completed_at.isoformat() if c.completed_at else None,
                "duration_seconds": c.duration_seconds
            }
            for c in calls
        ]
    }


@router.post("/{call_id}/cancel")
async def cancel_reminder_call(
    call_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Cancel a scheduled reminder call."""
    result = await db.execute(
        select(ReminderCall).where(
            and_(ReminderCall.id == call_id, ReminderCall.user_id == user.id)
        )
    )
    call = result.scalar_one_or_none()
    
    if not call:
        raise HTTPException(status_code=404, detail="Reminder call not found")
        
    if call.status != "scheduled":
        raise HTTPException(status_code=400, detail="Only scheduled calls can be cancelled")

    call.status = "cancelled"
    
    # In a real app we'd also unschedule the APScheduler job here using task_scheduler
    from core.scheduler.task_scheduler import scheduler
    if scheduler:
        scheduler.cancel_job(f"call_{call_id}")
        scheduler.cancel_job(f"manual_call_{call_id}") # fallback
        
    await db.commit()
    
    return {"status": "success", "message": "Call cancelled"}


@router.delete("/{call_id}")
async def delete_reminder_call(
    call_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a reminder call record entirely."""
    result = await db.execute(
        select(ReminderCall).where(
            and_(ReminderCall.id == call_id, ReminderCall.user_id == user.id)
        )
    )
    call = result.scalar_one_or_none()
    
    if not call:
        raise HTTPException(status_code=404, detail="Reminder call not found")
        
    if call.status == "scheduled":
        from core.scheduler.task_scheduler import scheduler
        if scheduler:
            scheduler.cancel_job(f"call_{call_id}")
            scheduler.cancel_job(f"manual_call_{call_id}")
            
    await db.delete(call)
    await db.commit()
    
    return {"status": "success", "message": "Call deleted"}
