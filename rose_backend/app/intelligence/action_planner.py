"""
Action Planner — converts CanonicalUnderstanding into an executable action plan.
Applies entity resolution, date/time normalization, and clarification detection.
"""
from datetime import datetime
from loguru import logger
from app.intelligence.temporal_parser import normalize_date, normalize_time
from app.intelligence.entity_resolver import resolve_target


async def create_action_plan(
    canonical,
    context: dict,
    db,
    user_id: str,
) -> dict:
    """
    Returns a plan dict:
    {
        "status": "READY" | "NEEDS_CLARIFICATION",
        "domain": str,
        "intent": str,
        "action": str,
        "module": str,
        "entities": dict,
        "target": dict | None,
        "reason": str | None,
    }
    """
    # ── Normalize dates/times deterministically ────────────────────────────────
    date_attrs = canonical.attributes.get("date_attrs")
    date_text = canonical.date_text or (date_attrs.get("relative") or date_attrs.get("day") if date_attrs else None)
    canonical.normalized_date = normalize_date(date_text, date_attrs)
    canonical.normalized_time = canonical.normalized_time or normalize_time(canonical.time_text)

    # ── Resolve references ─────────────────────────────────────────────────────
    target = None
    if canonical.has_reference or canonical.is_correction:
        target = await resolve_target(canonical, context, db, user_id)
        if not target:
            logger.debug("[PLANNER] Reference found but could not resolve target.")

    elif canonical.action in ("update", "delete", "mark_paid"):
        target = await resolve_target(canonical, context, db, user_id)

    # ── Ambiguity check ───────────────────────────────────────────────────────
    if canonical.ambiguous:
        return {
            "status": "NEEDS_CLARIFICATION",
            "reason": f"Multiple {canonical.primary_domain} records match \'{ canonical.entity_name}\'. Which one did you mean?",
        }

    # ── Correction with no resolved entity ───────────────────────────────────
    if canonical.is_correction and not target:
        return {
            "status": "NEEDS_CLARIFICATION",
            "reason": "I couldn\'t find what you want to update. Could you tell me which item?",
        }

    # ── Build module action entities ──────────────────────────────────────────
    module_action = canonical.to_module_action()
    if target:
        module_action["entities"]["id"] = target.get("id")
        canonical.target_id = target.get("id")

    # ── Map domain to module key ──────────────────────────────────────────────
    domain = canonical.primary_domain.lower()
    DOMAIN_INTENT_TO_ROSE_INTENT = {
        "task": "MODULE_ACTION",
        "medication": "MODULE_ACTION",
        "expense": "MODULE_ACTION",
        "bill": "MODULE_ACTION",
        "calendar": "MODULE_ACTION",
        "shopping": "MODULE_ACTION" if module_action["action"] == "create" else "SHOPPING_SEARCH",
        "inventory": "MODULE_ACTION",
        "reminder": "MODULE_ACTION",
        "memory": "MODULE_ACTION",
        "communication": "PROACTIVE_ACTION",
        "web_search": "WEB_SEARCH",
        "conversation": "CHAT",
    }
    rose_intent = DOMAIN_INTENT_TO_ROSE_INTENT.get(domain, "MODULE_ACTION")

    # A reminder intent ("remind me to call Arya at 6pm") arrives with NO domain
    # span, so primary_domain defaults to CONVERSATION and the action was
    # silently downgraded to plain chat — the reminder was never created and
    # never appeared on the reminder page. When the intent is actionable and a
    # real module resolved, run the action.
    if canonical.domain is None and module_action["module"]:
        rose_intent = "MODULE_ACTION"

    return {
        "status": "READY",
        "rose_intent": rose_intent,
        "domain": canonical.primary_domain,
        "intent": canonical.intent,
        "action": module_action["action"],
        "module": module_action["module"],
        "entities": module_action["entities"],
        "target": target,
        "person": canonical.person,
        "channel": canonical.channel,
        "amount": canonical.amount,
        "date": canonical.normalized_date,
        "time": canonical.normalized_time,
    }
