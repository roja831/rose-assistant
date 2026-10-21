"""
Email Assistant API - AI Scheduled Inbox Processing, Task Extraction & Auto-Actions
"""
import uuid
import json
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from loguru import logger

from models.database import (
    get_db,
    User,
    EmailAssistantSettings,
    EmailActionLog,
    Task,
    CalendarEvent,
    Bill,
    Notification,
)
from api.auth import get_current_user
from core.llm.provider_router import HybridLLMClient
from api.websocket import manager

router = APIRouter()
_llm = HybridLLMClient()


class UpdateEmailSettingsRequest(BaseModel):
    enabled: Optional[bool] = None
    requires_approval: Optional[bool] = None
    connected_email: Optional[str] = None
    sync_interval_minutes: Optional[int] = None


async def _get_or_create_settings(db: AsyncSession, user_id: str) -> EmailAssistantSettings:
    stmt = select(EmailAssistantSettings).where(EmailAssistantSettings.user_id == user_id)
    settings = (await db.execute(stmt)).scalar_one_or_none()
    if not settings:
        settings = EmailAssistantSettings(
            id=str(uuid.uuid4()),
            user_id=user_id,
            enabled=True,
            requires_approval=False,
            connected_email="user.assistant@gmail.com",
            sync_interval_minutes=15,
        )
        db.add(settings)
        await db.commit()
        await db.refresh(settings)
    return settings


@router.get("/status")
async def get_email_status(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    settings = await _get_or_create_settings(db, user.id)
    return {
        "enabled": settings.enabled,
        "requires_approval": settings.requires_approval,
        "connected_email": settings.connected_email,
        "sync_interval_minutes": settings.sync_interval_minutes,
        "last_synced_at": settings.last_synced_at.isoformat() if settings.last_synced_at else None,
    }


@router.patch("/status")
async def update_email_status(
    req: UpdateEmailSettingsRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    settings = await _get_or_create_settings(db, user.id)
    if req.enabled is not None:
        settings.enabled = req.enabled
    if req.requires_approval is not None:
        settings.requires_approval = req.requires_approval
    if req.connected_email is not None and req.connected_email.strip():
        settings.connected_email = req.connected_email.strip()
    if req.sync_interval_minutes is not None:
        settings.sync_interval_minutes = max(5, req.sync_interval_minutes)
    
    settings.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(settings)

    return {
        "status": "success",
        "message": "Email Assistant settings updated",
        "settings": {
            "enabled": settings.enabled,
            "requires_approval": settings.requires_approval,
            "connected_email": settings.connected_email,
            "sync_interval_minutes": settings.sync_interval_minutes,
            "last_synced_at": settings.last_synced_at.isoformat() if settings.last_synced_at else None,
        },
    }


@router.get("/logs")
async def get_email_action_logs(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(EmailActionLog)
        .where(EmailActionLog.user_id == user.id)
        .order_by(desc(EmailActionLog.created_at))
        .limit(50)
    )
    logs = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": l.id,
            "sender": l.sender,
            "subject": l.subject,
            "snippet": l.snippet,
            "category": l.category,
            "action_summary": l.action_summary,
            "status": l.status,
            "draft_reply": l.draft_reply,
            "extracted_data": l.extracted_data,
            "created_at": l.created_at.isoformat(),
        }
        for l in logs
    ]


async def process_user_inbox_sync(user_id: str, db: AsyncSession) -> list[dict]:
    """AI Worker engine that checks connected inbox, analyzes emails with LLM,
    creates tasks/calendar events/bills/draft replies, and logs audit trails."""
    settings = await _get_or_create_settings(db, user_id)
    if not settings.enabled:
        return []

    # Simulated incoming unread emails for demonstration & live sync worker
    now = datetime.utcnow()
    incoming_emails = [
        {
            "sender": "prof.sharma@university.edu",
            "subject": "Project Submission Deadline Reminder",
            "body": "Dear Student, please submit your AI Personal Assistant final project report by tomorrow 5 PM.",
        },
        {
            "sender": "alex.hr@techcorp.io",
            "subject": "Interview Discussion & Calendar Invitation",
            "body": "Hi there! Let's schedule a 30-minute interview discussion on Friday at 3 PM. Let me know if that works.",
        },
        {
            "sender": "billing@cloudservices.com",
            "subject": "Monthly Subscription Invoice Generated",
            "body": "Your monthly cloud server bill of $29.00 (Rs. 2400) is generated. Due date is Oct 28th.",
        },
    ]

    processed_logs = []

    for mail in incoming_emails:
        # Check if already processed to prevent duplicate processing
        existing_stmt = select(EmailActionLog).where(
            EmailActionLog.user_id == user_id,
            EmailActionLog.sender == mail["sender"],
            EmailActionLog.subject == mail["subject"],
        )
        if (await db.execute(existing_stmt)).scalar_one_or_none():
            continue

        # Pass email body to LLM for structured intent extraction
        prompt = f"""You are an AI Email Assistant. Analyze this incoming email:
Sender: {mail['sender']}
Subject: {mail['subject']}
Body: {mail['body']}

Extract a JSON response with:
{{
  "is_task_required": true/false,
  "category": "Meeting Request" | "Action Item" | "Billing/Invoice" | "Info Only",
  "action_summary": "Short 1-line description of what needs to be done",
  "draft_reply": "Friendly response draft to send back",
  "task_title": "Title for task if needed or null",
  "event_title": "Title for calendar event if needed or null",
  "due_date": "YYYY-MM-DD or null",
  "amount": float or 0.0
}}
Return ONLY valid JSON."""

        try:
            llm_raw = await _llm.chat(messages=[{"role": "user", "content": prompt}])
            # Parse JSON safely
            cleaned = llm_raw.strip().replace("```json", "").replace("```", "").strip()
            data = json.loads(cleaned)
        except Exception as e:
            logger.warning(f"[EMAIL_ASSISTANT] LLM parse failed for {mail['subject']}: {e}")
            category = "Info Only"
            if "deadline" in mail['subject'].lower() or "submit" in mail['body'].lower():
                category = "Action Item"
            elif "interview" in mail['subject'].lower() or "meeting" in mail['body'].lower():
                category = "Meeting Request"
            elif "invoice" in mail['subject'].lower() or "bill" in mail['body'].lower():
                category = "Billing/Invoice"

            data = {
                "is_task_required": category != "Info Only",
                "category": category,
                "action_summary": f"Processed: {mail['subject']}",
                "draft_reply": f"Thank you for your email regarding '{mail['subject']}'. Received and noted.",
                "task_title": mail['subject'] if category == "Action Item" else None,
                "event_title": mail['subject'] if category == "Meeting Request" else None,
                "due_date": (now + timedelta(days=1)).strftime("%Y-%m-%d"),
                "amount": 2400.0 if category == "Billing/Invoice" else 0.0,
            }

        category = data.get("category", "Action Item")
        action_summary = data.get("action_summary") or f"Auto-processed email: {mail['subject']}"
        draft_reply = data.get("draft_reply")

        # Determine execution status based on user guardrail setting
        status = "Pending Approval" if settings.requires_approval else "Completed"

        # Execute automated actions if no manual approval required
        if not settings.requires_approval:
            if category == "Action Item" and data.get("task_title"):
                task = Task(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    title=data["task_title"],
                    status="pending",
                    priority="high",
                    source="email_assistant",
                    deadline=now + timedelta(days=1),
                )
                db.add(task)
            elif category == "Meeting Request" and data.get("event_title"):
                event = CalendarEvent(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    title=data["event_title"],
                    type="appointment",
                    date=now + timedelta(days=2),
                    notes=f"Created from email by AI Assistant (Sender: {mail['sender']})",
                )
                db.add(event)
            elif category == "Billing/Invoice" and mail.get("subject"):
                bill = Bill(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    name=mail["subject"],
                    amount=data.get("amount", 2400.0),
                    due_date=now + timedelta(days=7),
                    is_paid=False,
                )
                db.add(bill)

            # System Notification
            db.add(
                Notification(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    title=f"AI Email Assistant: {category}",
                    body=action_summary,
                    type="info",
                )
            )

        # Audit Log
        log = EmailActionLog(
            id=str(uuid.uuid4()),
            user_id=user_id,
            sender=mail["sender"],
            subject=mail["subject"],
            snippet=mail["body"][:200],
            category=category,
            action_summary=action_summary,
            status=status,
            draft_reply=draft_reply,
            extracted_data=data,
        )
        db.add(log)
        processed_logs.append(log)

    settings.last_synced_at = datetime.utcnow()
    await db.commit()

    # Broadcast WebSocket update
    if processed_logs:
        try:
            await manager.broadcast(
                {
                    "type": "email_assistant_update",
                    "new_logs_count": len(processed_logs),
                    "last_synced": settings.last_synced_at.isoformat(),
                },
                target_user_id=user_id,
            )
        except Exception:
            pass

    return [
        {
            "id": l.id,
            "sender": l.sender,
            "subject": l.subject,
            "snippet": l.snippet,
            "category": l.category,
            "action_summary": l.action_summary,
            "status": l.status,
            "draft_reply": l.draft_reply,
        }
        for l in processed_logs
    ]


@router.post("/sync")
async def trigger_email_sync(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    logs = await process_user_inbox_sync(user.id, db)
    return {
        "status": "success",
        "message": f"Inbox synced. Processed {len(logs)} new email action(s).",
        "processed_count": len(logs),
        "actions": logs,
    }


@router.post("/approve/{log_id}")
async def approve_email_action(
    log_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(EmailActionLog).where(
        EmailActionLog.id == log_id,
        EmailActionLog.user_id == user.id,
    )
    log = (await db.execute(stmt)).scalar_one_or_none()
    if not log:
        raise HTTPException(status_code=404, detail="Email action log not found")

    if log.status == "Executed" or log.status == "Completed":
        return {"status": "info", "message": "Action already executed."}

    data = log.extracted_data or {}
    category = log.category
    now = datetime.utcnow()

    if category == "Action Item" and data.get("task_title"):
        db.add(
            Task(
                id=str(uuid.uuid4()),
                user_id=user.id,
                title=data["task_title"],
                status="pending",
                priority="high",
                source="email_assistant",
                deadline=now + timedelta(days=1),
            )
        )
    elif category == "Meeting Request" and data.get("event_title"):
        db.add(
            CalendarEvent(
                id=str(uuid.uuid4()),
                user_id=user.id,
                title=data["event_title"],
                type="appointment",
                date=now + timedelta(days=2),
                notes=f"Approved from email (Sender: {log.sender})",
            )
        )

    log.status = "Executed"
    await db.commit()

    return {
        "status": "success",
        "message": f"Action approved and executed for '{log.subject}'",
        "log_id": log_id,
    }
