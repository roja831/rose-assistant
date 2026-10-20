"""
ROSE Proactive Agent - API Router

Endpoints for managing proactive rules and executing proactive actions.
"""
import json
import uuid
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from api.auth import get_current_user
from models.database import User, Expense, get_db
from core.proactive.rule_engine import get_rule_engine
from core.extractor.proactive_extractor import parse_proactive_command, generate_proactive_response_text
from core.extractor.sms_parser import is_bank_sms, parse_bank_sms_with_llm_fallback, SMS_APP_ALIASES

router = APIRouter()


class CreateRuleRequest(BaseModel):
    intent_type: str
    trigger: dict | None = None
    action: dict
    permissions_needed: list[str] = []
    rule_name: str | None = None
    channel_preference: str | None = None
    repeat_interval: int | None = None
    one_shot: bool = False


class UpdateRuleRequest(BaseModel):
    rule_name: str | None = None
    is_active: bool | None = None
    action_contact: str | None = None
    action_message: str | None = None
    action_tts_message: str | None = None
    trigger_keyword: str | None = None
    trigger_app: str | None = None


class TriggerNotificationRequest(BaseModel):
    app: str
    title: str
    text: str
    sender: Optional[str] = None  # SMS sender ID (e.g. HDFCBK, AD-SBIPSG)


class ExecuteActionRequest(BaseModel):
    action_type: str
    contact: str | None = None
    message: str | None = None
    tts_message: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class CheckPermissionRequest(BaseModel):
    permission_type: str


@router.post("/rules")
async def create_rule(
    data: CreateRuleRequest,
    user: User = Depends(get_current_user),
):
    """Create a new proactive rule."""
    engine = get_rule_engine()
    rule_id = engine.create_rule(
        user_id=user.id,
        intent_type=data.intent_type,
        trigger=data.trigger,
        action=data.action,
        permissions_needed=data.permissions_needed,
        rule_name=data.rule_name,
    )
    return {"id": rule_id, "status": "created"}


@router.get("/rules")
async def list_rules(
    active_only: bool = True,
    user: User = Depends(get_current_user),
):
    """List all proactive rules for current user."""
    engine = get_rule_engine()
    rules = engine.get_user_rules(user.id, active_only=active_only)
    return {"rules": [r.to_dict() for r in rules]}


@router.get("/rules/{rule_id}")
async def get_rule(
    rule_id: int,
    user: User = Depends(get_current_user),
):
    """Get a specific rule."""
    engine = get_rule_engine()
    rule = engine.get_rule(rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    if rule.user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return rule.to_dict()


@router.patch("/rules/{rule_id}")
async def update_rule(
    rule_id: int,
    data: UpdateRuleRequest,
    user: User = Depends(get_current_user),
):
    """Update a rule."""
    engine = get_rule_engine()
    rule = engine.get_rule(rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    if rule.user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied")

    updates = data.model_dump(exclude_none=True)
    success = engine.update_rule(rule_id, updates)
    return {"status": "updated" if success else "no_changes"}


@router.delete("/rules/{rule_id}")
async def delete_rule(
    rule_id: int,
    user: User = Depends(get_current_user),
):
    """Delete a rule."""
    engine = get_rule_engine()
    rule = engine.get_rule(rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    if rule.user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied")

    success = engine.delete_rule(rule_id)
    return {"status": "deleted" if success else "failed"}


@router.post("/rules/{rule_id}/trigger")
async def trigger_rule(
    rule_id: int,
    user: User = Depends(get_current_user),
):
    """Manually trigger a rule's action."""
    engine = get_rule_engine()
    rule = engine.get_rule(rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    if rule.user_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied")

    triggered_rule = engine.trigger_rule(rule_id)
    engine.log_action(
        rule_id=rule_id,
        user_id=user.id,
        action_type=rule.action_type,
        result="triggered",
        details={"triggered_by": "manual"},
    )

    return {
        "status": "triggered",
        "rule": triggered_rule,
        "action_type": rule.action_type,
        "action": {
            "type": rule.action_type,
            "contact": rule.action_contact,
            "message": rule.action_message,
            "tts_message": rule.action_tts_message,
        },
    }


@router.post("/parse")
async def parse_proactive(
    request: Request,
    user: User = Depends(get_current_user),
):
    """Parse a proactive command from user text."""
    try:
        data = await request.json()
        text = data.get("text", "")
    except Exception:
        text = ""

    if not text:
        raise HTTPException(status_code=400, detail="Text is required")

    intent_data = await parse_proactive_command(text)

    if not intent_data or not intent_data.get("is_proactive"):
        return {
            "is_proactive": False,
            "message": "No proactive intent detected",
        }

    response_text = await generate_proactive_response_text(intent_data)

    return {
        "is_proactive": True,
        "intent": intent_data,
        "response_text": response_text,
        "permissions_needed": intent_data.get("permissions_needed", []),
    }


@router.post("/rules/from-parsed")
async def create_rule_from_parsed(
    request: Request,
    user: User = Depends(get_current_user),
):
    """Create a rule directly from parsed proactive intent data."""
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    intent_data = data.get("intent")
    if not intent_data:
        raise HTTPException(status_code=400, detail="Intent data required")

    engine = get_rule_engine()
    rule_id = engine.create_rule(
        user_id=user.id,
        intent_type=intent_data.get("intent_type"),
        trigger=intent_data.get("trigger"),
        action=intent_data.get("action"),
        permissions_needed=intent_data.get("permissions_needed", []),
        rule_name=intent_data.get("rule_name"),
        channel_preference=intent_data.get("channel_preference"),
        repeat_interval=intent_data.get("repeat_interval"),
        one_shot=intent_data.get("one_shot", False),
    )

    return {"id": rule_id, "status": "created"}


@router.post("/trigger-notification")
async def trigger_notification(
    data: TriggerNotificationRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Called by Flutter when a notification is received.

    1. Checks all active proactive rules and triggers matching ones.
    2. If the notification is from an SMS/email app and looks like a bank
       transaction, auto-parses it and saves the expense to the database.
    """
    logger.info(f"[PROACTIVE] Received trigger-notification: app={data.app}, title={data.title}, text={data.text}")
    engine = get_rule_engine()
    matching_rules = []
    bank_expense_saved = False

    # ── Rule matching ──────────────────────────────────────────────────────────
    search_app = data.app.lower()
    if search_app in ("outlook", "email", "mail"):
        search_app = "gmail"
        
    rules = engine.get_rules_for_notification(user.id, search_app)
    for rule in rules:
        if engine.check_keyword_match(rule, data.title, data.text):
            triggered = engine.trigger_rule(rule.id)
            matching_rules.append(triggered)
            engine.log_action(
                rule_id=rule.id,
                user_id=user.id,
                action_type=rule.action_type,
                result="matched",
                details={
                    "notification_app": data.app,
                    "notification_title": data.title,
                    "notification_text": data.text[:200],
                },
            )

    if matching_rules:
        logger.info(f"[PROACTIVE] {len(matching_rules)} rule(s) matched for notification from {data.app}")

    # ── Bank SMS Auto-Expense Logging ──────────────────────────────────────────
    # Only process SMS / email notification channels (not all apps).
    if data.app.lower() in SMS_APP_ALIASES or data.app.lower() in ('sms', 'messages', 'gmail', 'outlook'):
        sender = data.sender or data.title
        if is_bank_sms(data.title, data.text, sender=sender):
            try:
                parsed = await parse_bank_sms_with_llm_fallback(
                    data.text, sender=sender, title=data.title
                )
                if parsed and parsed.get('type') == 'debit' and parsed.get('amount', 0) > 0:
                    expense = Expense(
                        id=str(uuid.uuid4()),
                        user_id=user.id,
                        amount=parsed['amount'],
                        category=parsed.get('category', 'Other'),
                        description=(
                            "Auto-logged from bank SMS"
                            + (f" at {parsed['merchant']}" if parsed.get('merchant') else "")
                        ),
                        merchant=parsed.get('merchant'),
                        payment_method='bank',
                        source='bank_sms',
                    )
                    db.add(expense)
                    await db.commit()
                    bank_expense_saved = True

                    # Notify the frontend so the ExtractionBanner refreshes.
                    try:
                        from api.websocket import manager
                        await manager.broadcast(
                            {
                                "type": "extraction_complete",
                                "intent": "expense",
                                "source": "bank_sms",
                                "amount": parsed['amount'],
                                "merchant": parsed.get('merchant'),
                                "balance": parsed.get('balance'),
                            },
                            target_user_id=user.id,
                        )
                    except Exception:
                        pass

                    logger.info(
                        f"[PROACTIVE] Bank SMS expense saved: ₹{parsed['amount']}"
                        f"{' at ' + parsed['merchant'] if parsed.get('merchant') else ''}"
                    )
            except Exception as e:
                logger.warning(f"[PROACTIVE] Bank SMS parse/save failed (non-fatal): {e}")

    return {
        "matched_count": len(matching_rules),
        "rules": matching_rules,
        "bank_expense_saved": bank_expense_saved,
    }


@router.post("/execute")
async def execute_action(
    data: ExecuteActionRequest,
    user: User = Depends(get_current_user),
):
    """Execute a proactive action (call, SMS, WhatsApp, location share).

    Note: The actual execution happens on Flutter. This endpoint:
    1. Validates the action
    2. Returns the action details for Flutter to execute
    3. Logs the action attempt
    """
    engine = get_rule_engine()

    if data.action_type == "call":
        if not data.contact:
            raise HTTPException(status_code=400, detail="Contact required for call action")
        result = {
            "type": "call",
            "contact": data.contact,
            "tts_message": data.tts_message,
        }
        engine.log_action(
            rule_id=None,
            user_id=user.id,
            action_type="call",
            result="executed",
            details={"contact": data.contact},
        )

    elif data.action_type == "sms":
        if not data.contact or not data.message:
            raise HTTPException(status_code=400, detail="Contact and message required for SMS")
        result = {
            "type": "sms",
            "contact": data.contact,
            "message": data.message,
        }
        engine.log_action(
            rule_id=None,
            user_id=user.id,
            action_type="sms",
            result="executed",
            details={"contact": data.contact},
        )

    elif data.action_type == "whatsapp":
        if not data.contact:
            raise HTTPException(status_code=400, detail="Contact required for WhatsApp action")
        result = {
            "type": "whatsapp",
            "contact": data.contact,
            "message": data.message,
            "latitude": data.latitude,
            "longitude": data.longitude,
        }
        engine.log_action(
            rule_id=None,
            user_id=user.id,
            action_type="whatsapp",
            result="executed",
            details={"contact": data.contact},
        )

    elif data.action_type == "location":
        if data.latitude is None or data.longitude is None:
            raise HTTPException(status_code=400, detail="Latitude and longitude required for location action")
        result = {
            "type": "location",
            "latitude": data.latitude,
            "longitude": data.longitude,
            "message": data.message,
        }
        engine.log_action(
            rule_id=None,
            user_id=user.id,
            action_type="location",
            result="executed",
            details={"lat": data.latitude, "lng": data.longitude},
        )

    else:
        raise HTTPException(status_code=400, detail=f"Unknown action type: {data.action_type}")

    return {
        "status": "ready_to_execute",
        "action": result,
    }


@router.get("/permissions")
async def get_permissions(
    user: User = Depends(get_current_user),
):
    """Get current permission status for proactive features."""
    engine = get_rule_engine()
    permissions = engine.get_permissions(user.id)
    return {"permissions": permissions}


@router.post("/permissions/check")
async def check_permission(
    data: CheckPermissionRequest,
    user: User = Depends(get_current_user),
):
    """Check if user has granted a specific permission."""
    engine = get_rule_engine()
    permissions = engine.get_permissions(user.id)
    granted = permissions.get(data.permission_type, False)

    return {
        "permission_type": data.permission_type,
        "granted": granted,
        "requires_request": not granted,
    }


@router.post("/permissions/{permission_type}")
async def set_permission(
    permission_type: str,
    granted: bool | None = Query(default=None),
    body: dict | None = Body(default=None),
    user: User = Depends(get_current_user),
):
    """Record that user has granted/denied a permission.

    Accepts `granted` as either a query parameter (`?granted=true`) or a JSON
    body (`{"granted": true}`) so both web and Flutter clients work.
    """
    if granted is None and isinstance(body, dict):
        granted = body.get("granted")
    if granted is None:
        raise HTTPException(status_code=422, detail="'granted' is required (query or body)")
    engine = get_rule_engine()
    engine.set_permission(user.id, permission_type, bool(granted))
    return {"permission_type": permission_type, "granted": bool(granted)}


@router.get("/logs")
async def get_action_logs(
    limit: int = 50,
    user: User = Depends(get_current_user),
):
    """Get recent action execution logs."""
    engine = get_rule_engine()
    logs = engine.get_action_logs(user.id, limit=limit)
    return {"logs": logs}
