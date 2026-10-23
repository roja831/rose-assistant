"""
Email Assistant API - Real IMAP Inbox Sync, AI Email Analysis & User Action Approvals
"""
import os
import re
import uuid
import json
import imaplib
import email
from email.header import decode_header
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, delete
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
from core.llm.provider_router import route_generate
from api.websocket import manager

router = APIRouter()


class UpdateEmailSettingsRequest(BaseModel):
    enabled: Optional[bool] = None
    requires_approval: Optional[bool] = None
    connected_email: Optional[str] = None
    app_password: Optional[str] = None
    imap_host: Optional[str] = None
    imap_port: Optional[int] = None
    sync_interval_minutes: Optional[int] = None


def _decode_mime_header(header_val: Optional[str]) -> str:
    """Decode MIME encoded headers (UTF-8, Base64, QP, etc.)."""
    if not header_val:
        return ""
    try:
        decoded_parts = decode_header(header_val)
        res = []
        for part, enc in decoded_parts:
            if isinstance(part, bytes):
                res.append(part.decode(enc or "utf-8", errors="ignore"))
            else:
                res.append(str(part))
        return "".join(res).strip()
    except Exception:
        return str(header_val)


def _strip_html_tags(html_text: str) -> str:
    """Convert raw HTML email to clean readable plain text."""
    # Remove script and style elements
    text = re.sub(r"<(script|style).*?</\1>", " ", html_text, flags=re.DOTALL | re.IGNORECASE)
    # Replace breaks and paragraphs with newlines
    text = re.sub(r"<(br|p|div|tr|li)[^>]*>", "\n", text, flags=re.IGNORECASE)
    # Remove remaining HTML tags
    text = re.sub(r"<[^>]+>", " ", text)
    # Replace non-breaking spaces and clean whitespace
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines)


def _extract_email_body(msg: email.message.Message) -> str:
    """Extract plain text or cleaned HTML body from an email message."""
    plain_text = ""
    html_text = ""

    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            cdispo = str(part.get("Content-Disposition", ""))
            if "attachment" in cdispo:
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="ignore")
            if ctype == "text/plain" and not plain_text:
                plain_text = decoded
            elif ctype == "text/html" and not html_text:
                html_text = decoded
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            decoded = payload.decode(charset, errors="ignore")
            if msg.get_content_type() == "text/html":
                html_text = decoded
            else:
                plain_text = decoded

    if plain_text.strip():
        return plain_text.strip()
    if html_text.strip():
        return _strip_html_tags(html_text)
    return ""


def _fetch_real_emails_sync(
    email_user: str,
    email_pass: str,
    host: str = "imap.gmail.com",
    port: int = 993,
    limit: int = 15,
) -> List[Dict[str, Any]]:
    """Connect via IMAP SSL and fetch real emails from the user's inbox."""
    logger.info(f"[EMAIL_ASSISTANT] Connecting to {host}:{port} for {email_user}...")
    mail = imaplib.IMAP4_SSL(host, port)
    mail.login(email_user, email_pass)
    mail.select("INBOX", readonly=True)

    status, search_data = mail.search(None, "ALL")
    if status != "OK" or not search_data or not search_data[0]:
        mail.logout()
        return []

    mail_ids = search_data[0].split()
    # Fetch the latest N emails
    target_ids = mail_ids[-limit:]
    target_ids.reverse()  # Newest first

    results = []
    for mid in target_ids:
        try:
            res, msg_data = mail.fetch(mid, "(BODY.PEEK[])")
            if res != "OK" or not msg_data:
                continue
            raw_email = msg_data[0][1]
            if not isinstance(raw_email, bytes):
                continue
            msg = email.message_from_bytes(raw_email)

            subject = _decode_mime_header(msg.get("Subject")) or "(No Subject)"
            sender = _decode_mime_header(msg.get("From")) or "Unknown Sender"
            date_str = msg.get("Date") or ""
            message_id = msg.get("Message-ID") or f"{email_user}_{mid.decode()}"
            body = _extract_email_body(msg)

            results.append({
                "message_id": message_id,
                "mid": mid.decode(),
                "sender": sender,
                "subject": subject,
                "date_str": date_str,
                "body": body,
            })
        except Exception as e:
            logger.warning(f"[EMAIL_ASSISTANT] Failed to parse message #{mid}: {e}")
            continue

    mail.logout()
    logger.info(f"[EMAIL_ASSISTANT] Successfully fetched {len(results)} real emails from {host}")
    return results


async def _get_or_create_settings(db: AsyncSession, user_id: str) -> EmailAssistantSettings:
    stmt = select(EmailAssistantSettings).where(EmailAssistantSettings.user_id == user_id)
    settings = (await db.execute(stmt)).scalar_one_or_none()
    default_email = os.environ.get("ROSE_SMTP_USER", "roja.seb.2004@gmail.com")
    if not settings:
        settings = EmailAssistantSettings(
            id=str(uuid.uuid4()),
            user_id=user_id,
            enabled=True,
            requires_approval=True,  # Default to True so user approves execution
            connected_email=default_email,
            imap_host="imap.gmail.com",
            imap_port=993,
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
    default_email = os.environ.get("ROSE_SMTP_USER", "roja.seb.2004@gmail.com")
    connected = settings.connected_email if settings.connected_email else default_email
    has_app_pass = bool(settings.app_password or os.environ.get("ROSE_SMTP_PASSWORD"))

    return {
        "enabled": settings.enabled,
        "requires_approval": settings.requires_approval,
        "connected_email": connected,
        "imap_host": settings.imap_host or "imap.gmail.com",
        "imap_port": settings.imap_port or 993,
        "has_credentials": has_app_pass,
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
    if req.app_password is not None and req.app_password.strip():
        settings.app_password = req.app_password.strip()
    if req.imap_host is not None and req.imap_host.strip():
        settings.imap_host = req.imap_host.strip()
    if req.imap_port is not None:
        settings.imap_port = req.imap_port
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
            "imap_host": settings.imap_host,
            "imap_port": settings.imap_port,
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
        .limit(60)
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


def _generate_deliverable_pdf(title: str, text_content: str, sender: str = "") -> str:
    """Generate a publication-grade PDF deliverable using ReportLab."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import cm
        from reportlab.lib import colors

        os.makedirs("static/exports", exist_ok=True)
        filename = f"deliverable_{uuid.uuid4().hex[:8]}.pdf"
        file_path = os.path.join("static", "exports", filename)

        doc = SimpleDocTemplate(
            file_path,
            pagesize=A4,
            leftMargin=2*cm,
            rightMargin=2*cm,
            topMargin=2*cm,
            bottomMargin=2*cm,
        )
        styles = getSampleStyleSheet()

        title_style = ParagraphStyle(
            "DocTitle",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=18,
            leading=22,
            textColor=colors.HexColor("#0F172A"),
            spaceAfter=6,
        )
        meta_style = ParagraphStyle(
            "DocMeta",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=14,
            textColor=colors.HexColor("#64748B"),
            spaceAfter=12,
        )
        h2_style = ParagraphStyle(
            "DocH2",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=13,
            leading=17,
            textColor=colors.HexColor("#0284C7"),
            spaceBefore=12,
            spaceAfter=6,
        )
        body_style = ParagraphStyle(
            "DocBody",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=15,
            textColor=colors.HexColor("#334155"),
            spaceAfter=6,
        )

        story = []
        clean_title = (title or "Work Deliverable").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        story.append(Paragraph(clean_title, title_style))

        date_str = datetime.now().strftime("%B %d, %Y")
        meta_text = f"Generated by ROSE AI &bull; {date_str}"
        if sender:
            meta_text += f" &bull; Requested by: {sender.replace('<', '&lt;').replace('>', '&gt;')}"
        story.append(Paragraph(meta_text, meta_style))
        story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor("#0284C7"), spaceAfter=12))

        for line in text_content.splitlines():
            line = line.strip()
            if not line:
                story.append(Spacer(1, 0.2*cm))
                continue
            safe_line = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            if line.startswith("# ") or line.startswith("## ") or line.startswith("### ") or (line.isupper() and len(line) < 45 and not line.endswith(".")):
                heading = safe_line.lstrip("#").strip()
                story.append(Paragraph(heading, h2_style))
            elif line.startswith("- ") or line.startswith("* ") or line.startswith("&bull; "):
                bullet_text = safe_line.lstrip("-*&bull;").strip()
                story.append(Paragraph(f"&bull; {bullet_text}", body_style))
            else:
                story.append(Paragraph(safe_line, body_style))

        doc.build(story)
        logger.info(f"[EMAIL_ASSISTANT] Generated deliverable PDF at {file_path}")
        return f"/static/exports/{filename}"
    except Exception as e:
        logger.warning(f"[EMAIL_ASSISTANT] PDF generation failed: {e}")
        return ""


async def _analyze_email_with_ai(
    sender: str,
    subject: str,
    body: str,
    account_holder_name: str = "Roja Sebastian",
) -> Dict[str, Any]:
    """Feed the real incoming email to the AI for structured analysis and actual work execution."""
    body_snippet = body[:1500] if body else "(Empty body)"
    prompt = f"""You are the intelligent proactive Email Assistant for ROSE AI.
Analyze this real incoming email received in the user's inbox:
Sender: {sender}
Subject: {subject}
Body content:
{body_snippet}

CRITICAL RULES FOR WORK REQUESTS:
If the sender is asking for work to be done, creation of a document, a documentary, a script, a proposal, guidelines, or research (e.g. 'create a documentary on proactive ai', 'draft a proposal', 'write guidelines'):
- DO NOT just write a placeholder acknowledging the email or asking for more details!
- YOU MUST EXECUTE AND DELIVER THE COMPLETE WORK RIGHT HERE in `draft_reply`.
- Provide a comprehensive, professional deliverable (e.g. for a documentary: full title, logline, multi-act script breakdowns, scene directions, narration, visual guidelines, and production takeaways).
- Set "is_work_deliverable": true.
- Set "deliverable_title": Title of the work created.

SIGN-OFF REQUIREMENT (MANDATORY):
The email is sent by the account holder: '{account_holder_name}'.
The reply MUST end with:
Best regards,
{account_holder_name}
DO NOT sign off with 'Rose', 'ROSE AI', or 'Rose AI Assistant'. Use '{account_holder_name}'.

Return a valid JSON object strictly matching this schema:
{{
  "category": "Action Item" | "Security Alert" | "Meeting Request" | "Billing/Invoice" | "Information",
  "action_summary": "1-2 sentence AI summary explaining clearly what this email is and what the user needs to know or do",
  "is_action_required": true or false,
  "is_work_deliverable": true or false,
  "deliverable_title": "Title of deliverable or null",
  "task_title": "Clear actionable task title if task is needed, else null",
  "event_title": "Meeting or appointment title if meeting is proposed, else null",
  "due_date": "YYYY-MM-DD or null",
  "amount": float value of bill/invoice or 0.0,
  "priority": "high" | "medium" | "low",
  "draft_reply": "The complete, detailed reply to the sender containing the full deliverable/work done or answer."
}}
Return ONLY valid JSON."""

    try:
        raw_res = await route_generate(prompt, task="chat", timeout=25.0)
        if raw_res:
            cleaned = raw_res.strip()
            # Extract JSON block if wrapped in ```json
            if "```" in cleaned:
                match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
                if match:
                    cleaned = match.group(1)
                else:
                    cleaned = cleaned.replace("```json", "").replace("```", "").strip()
            data = json.loads(cleaned)
            if data.get("draft_reply"):
                reply = data["draft_reply"]
                for bad in ["ROSE AI Assistant", "Rose AI Assistant", "ROSE AI", "Rose AI", "Your AI Assistant"]:
                    reply = reply.replace(bad, account_holder_name)
                data["draft_reply"] = reply
            return data
    except Exception as e:
        logger.warning(f"[EMAIL_ASSISTANT] AI parsing fallback for '{subject}': {e}")

    # Fallback heuristic if LLM call is unavailable
    category = "Information"
    is_action = False
    task_title = None
    sub_lower = subject.lower()
    body_lower = body.lower()

    if any(k in sub_lower or k in body_lower for k in ["security", "recovery email", "alert", "warning", "unauthorized"]):
        category = "Security Alert"
        is_action = True
        task_title = f"Review security notice: {subject[:60]}"
    elif any(k in sub_lower or k in body_lower for k in ["due", "deadline", "submit", "action required", "urgent", "task"]):
        category = "Action Item"
        is_action = True
        task_title = f"Follow up: {subject[:60]}"
    elif any(k in sub_lower or k in body_lower for k in ["meeting", "interview", "discussion", "invitation", "schedule"]):
        category = "Meeting Request"
        is_action = True
    elif any(k in sub_lower or k in body_lower for k in ["invoice", "bill", "payment", "receipt", "charge"]):
        category = "Billing/Invoice"
        is_action = True
        task_title = f"Pay / review bill: {subject[:60]}"

    return {
        "category": category,
        "action_summary": f"Email from {sender}: {subject}. AI scanned the content.",
        "is_action_required": is_action,
        "task_title": task_title,
        "event_title": subject if category == "Meeting Request" else None,
        "due_date": (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%d") if is_action else None,
        "amount": 0.0,
        "priority": "high" if category in ("Security Alert", "Action Item") else "medium",
        "draft_reply": f"Thank you for contacting me regarding '{subject}'. I have received your message.\n\nBest regards,\n{account_holder_name}",
    }


async def process_user_inbox_sync(user_id: str, db: AsyncSession, limit: int = 15) -> List[Dict[str, Any]]:
    """Fetch real emails from IMAP inbox, analyze them with AI, and stage actions for approval."""
    settings = await _get_or_create_settings(db, user_id)
    if not settings.enabled:
        return []

    # Credentials: prefer user settings, fallback to .env
    email_user = settings.connected_email or os.environ.get("ROSE_SMTP_USER", "")
    email_pass = settings.app_password or os.environ.get("ROSE_SMTP_PASSWORD", "")
    host = settings.imap_host or "imap.gmail.com"
    port = settings.imap_port or 993

    if not email_user or not email_pass:
        raise HTTPException(
            status_code=400,
            detail="No email credentials configured. Please set your email address and Google App Password.",
        )

    # Fetch real emails via IMAP
    try:
        import asyncio
        loop = asyncio.get_running_loop()
        real_emails = await loop.run_in_executor(
            None,
            _fetch_real_emails_sync,
            email_user,
            email_pass,
            host,
            port,
            limit,
        )
    except Exception as e:
        logger.error(f"[EMAIL_ASSISTANT] IMAP Fetch failed: {e}")
        raise HTTPException(
            status_code=502,
            detail=f"Failed to connect to email inbox ({host}): {str(e)}. Please check your email credentials and App Password.",
        )

    processed_logs = []
    now = datetime.utcnow()

    user = await db.get(User, user_id)
    account_holder_name = "Roja Sebastian"
    if user:
        if user.full_name and "test" not in user.full_name.lower():
            account_holder_name = user.full_name
        elif user.user_nickname:
            account_holder_name = user.user_nickname
    if settings.connected_email and ("rojasebastian" in settings.connected_email.lower() or "roja.seb" in settings.connected_email.lower()):
        account_holder_name = "Roja Sebastian"

    for mail in real_emails:
        message_id = mail.get("message_id")
        subject = mail.get("subject", "")
        sender = mail.get("sender", "")
        body = mail.get("body", "")

        # Check if already processed
        stmt = select(EmailActionLog).where(
            EmailActionLog.user_id == user_id,
            (EmailActionLog.message_id == message_id) |
            ((EmailActionLog.subject == subject) & (EmailActionLog.sender == sender)),
        )
        existing = (await db.execute(stmt)).scalar_one_or_none()
        if existing:
            continue

        # AI Analysis on real email
        ai_data = await _analyze_email_with_ai(
            sender, subject, body, account_holder_name=account_holder_name
        )
        category = ai_data.get("category", "Information")
        action_summary = ai_data.get("action_summary") or f"Analyzed email: {subject}"
        is_action_required = ai_data.get("is_action_required", False)
        draft_reply = ai_data.get("draft_reply")

        # Determine status:
        # If action is required and requires_approval is enabled -> "Pending Approval"
        # If no action is required -> "Information"
        # If auto-execute without approval -> "Completed"
        if is_action_required:
            status = "Pending Approval" if settings.requires_approval else "Completed"
        else:
            status = "Information"

        # Execute automated actions if user disabled approval requirement
        if not settings.requires_approval and is_action_required:
            if category in ("Action Item", "Security Alert") and ai_data.get("task_title"):
                task = Task(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    title=ai_data["task_title"],
                    status="pending",
                    priority=ai_data.get("priority", "high"),
                    source="email_assistant",
                    deadline=now + timedelta(days=2),
                )
                db.add(task)
            elif category == "Meeting Request" and ai_data.get("event_title"):
                event = CalendarEvent(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    title=ai_data["event_title"],
                    type="appointment",
                    date=now + timedelta(days=2),
                    notes=f"Created from email by ROSE AI (Sender: {sender})",
                )
                db.add(event)
            elif category == "Billing/Invoice":
                bill = Bill(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    name=ai_data.get("task_title") or subject,
                    amount=ai_data.get("amount", 0.0),
                    due_date=now + timedelta(days=7),
                    is_paid=False,
                )
                db.add(bill)

        # If work was delivered or draft is detailed, automatically generate PDF deliverable
        if ai_data.get("is_work_deliverable") or (draft_reply and len(draft_reply) > 200):
            deliv_title = ai_data.get("deliverable_title") or ai_data.get("task_title") or subject or "Work Deliverable"
            pdf_url = _generate_deliverable_pdf(deliv_title, draft_reply, sender=sender)
            ai_data["pdf_url"] = pdf_url
            ai_data["is_work_deliverable"] = True

        # Create audit & action log
        clean_snippet = " ".join(body.split())[:350] if body else "(No body text)"
        log = EmailActionLog(
            id=str(uuid.uuid4()),
            user_id=user_id,
            message_id=message_id,
            sender=sender,
            subject=subject,
            snippet=clean_snippet,
            category=category,
            action_summary=action_summary,
            status=status,
            draft_reply=draft_reply,
            extracted_data=ai_data,
            created_at=now,
        )
        db.add(log)
        processed_logs.append(log)

    settings.last_synced_at = now
    await db.commit()

    # WebSocket update notification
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
    """Trigger a real-time sync with user's actual email inbox."""
    logs = await process_user_inbox_sync(user.id, db, limit=15)
    return {
        "status": "success",
        "message": f"Inbox synced. Analyzed {len(logs)} new email(s).",
        "processed_count": len(logs),
        "actions": logs,
    }


@router.post("/approve/{log_id}")
async def approve_email_action(
    log_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """User approval action: Executes the AI recommended task/meeting/bill."""
    stmt = select(EmailActionLog).where(
        EmailActionLog.id == log_id,
        EmailActionLog.user_id == user.id,
    )
    log = (await db.execute(stmt)).scalar_one_or_none()
    if not log:
        raise HTTPException(status_code=404, detail="Email action not found")

    if log.status in ("Executed", "Completed"):
        return {"status": "info", "message": "Action already executed."}

    data = log.extracted_data or {}
    category = log.category
    now = datetime.utcnow()

    executed_item = ""
    if category in ("Action Item", "Security Alert"):
        task_title = data.get("task_title") or f"Action on email: {log.subject}"
        db.add(
            Task(
                id=str(uuid.uuid4()),
                user_id=user.id,
                title=task_title,
                status="pending",
                priority=data.get("priority", "high"),
                source="email_assistant",
                deadline=now + timedelta(days=2),
            )
        )
        executed_item = f"Created Task '{task_title}'"

    elif category == "Meeting Request":
        event_title = data.get("event_title") or log.subject
        db.add(
            CalendarEvent(
                id=str(uuid.uuid4()),
                user_id=user.id,
                title=event_title,
                type="appointment",
                date=now + timedelta(days=2),
                notes=f"Approved from email (Sender: {log.sender})",
            )
        )
        executed_item = f"Scheduled Calendar Event '{event_title}'"

    elif category == "Billing/Invoice":
        bill_title = data.get("task_title") or log.subject
        amount = float(data.get("amount") or 0.0)
        db.add(
            Bill(
                id=str(uuid.uuid4()),
                user_id=user.id,
                name=bill_title,
                amount=amount,
                due_date=now + timedelta(days=7),
                is_paid=False,
            )
        )
        executed_item = f"Added Bill '{bill_title}'"

    else:
        executed_item = f"Noted email action '{log.subject}'"

    # Notification
    db.add(
        Notification(
            id=str(uuid.uuid4()),
            user_id=user.id,
            title=f"Approved: {log.category}",
            body=f"{executed_item} from {log.sender}",
            type="info",
        )
    )

    log.status = "Executed"
    await db.commit()

    return {
        "status": "success",
        "message": f"Approved & Executed: {executed_item}",
        "log_id": log_id,
    }


@router.post("/dismiss/{log_id}")
async def dismiss_email_action(
    log_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """User dismisses the action recommendation."""
    stmt = select(EmailActionLog).where(
        EmailActionLog.id == log_id,
        EmailActionLog.user_id == user.id,
    )
    log = (await db.execute(stmt)).scalar_one_or_none()
    if not log:
        raise HTTPException(status_code=404, detail="Email action not found")

    log.status = "Dismissed"
    await db.commit()

    return {
        "status": "success",
        "message": f"Action dismissed for '{log.subject}'",
        "log_id": log_id,
    }


@router.delete("/logs")
async def clear_email_logs(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Clear action logs so user can start fresh."""
    stmt = delete(EmailActionLog).where(EmailActionLog.user_id == user.id)
    await db.execute(stmt)
    await db.commit()
    return {"status": "success", "message": "All email action logs cleared."}


@router.post("/generate-pdf/{log_id}")
async def generate_pdf_for_log(
    log_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Generate or retrieve a PDF deliverable for an email action log."""
    stmt = select(EmailActionLog).where(
        EmailActionLog.id == log_id,
        EmailActionLog.user_id == user.id,
    )
    log = (await db.execute(stmt)).scalar_one_or_none()
    if not log:
        raise HTTPException(status_code=404, detail="Email action log not found")

    data = dict(log.extracted_data or {})
    draft = log.draft_reply or log.action_summary
    title = data.get("deliverable_title") or data.get("task_title") or log.subject or "Work Deliverable"

    pdf_url = _generate_deliverable_pdf(title, draft, sender=log.sender)
    data["pdf_url"] = pdf_url
    data["is_work_deliverable"] = True
    log.extracted_data = data
    await db.commit()

    return {
        "status": "success",
        "pdf_url": pdf_url,
        "title": title,
    }
