"""Background memory pipeline — "Reply first. Remember in parallel."

This is the ONLY entry point the chat/voice layer calls for learning, and it is
always invoked from a background task so the user never waits for it:

    reply_task  = asyncio.create_task(generate_reply(...))
    memory_task = asyncio.create_task(process_memory(...))   <-- this file
    reply = await reply_task
    send_to_tts(reply)          # memory_task keeps running

Every step is individually guarded: if fact extraction or task handling fails,
the conversation is unaffected (spec §21).
"""
from __future__ import annotations

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from core.memory import task_manager
from core.memory.fact_extractor import extract_fact, looks_like_fact
from core.memory.memory_writer import cache_message, purge_expired_cache, upsert_fact


async def process_memory(
    user_id: str,
    message: str,
    db: AsyncSession,
    source: str = "chat",
) -> dict:
    """Learn from one user message. Returns a small report (for tests/logs).

    Never raises. Safe to run on every single message.
    """
    report: dict = {"fact": None, "task": None, "cache": False}

    text = (message or "").strip()
    if not text:
        return report

    # 0. Short-term context (expiring) — cheap and always useful.
    try:
        await cache_message(db, user_id, text, "user")
        report["cache"] = True
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[MEMORY_PIPE] cache step skipped: {e}")

    # 1. Permanent fact — only when the message could plausibly contain one.
    #    The deterministic pre-filter keeps the model call out of the common
    #    case, so chit-chat never becomes long-term memory.
    if looks_like_fact(text):
        try:
            fact = await extract_fact(text)
            if fact:
                action, _row = await upsert_fact(
                    db,
                    user_id=user_id,
                    fact_key=fact["fact_key"],
                    fact_value=fact["fact_value"],
                    fact_type=fact["fact_type"],
                    confidence=fact["confidence"],
                    source=source,
                )
                report["fact"] = {**fact, "action": action}
                logger.info(
                    f"[MEMORY_PIPE] fact {action}: "
                    f"{fact['fact_key']} = {fact['fact_value']!r}"
                )
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[MEMORY_PIPE] fact step failed (non-fatal): {e}")

    # 2. Tasks — CREATE/UPDATE/ASK through the existing task service.
    # Never run task extraction per voice turn (avoid competing with live voice stream).
    if source != "voice_call" and task_manager.looks_like_task_message(text):
        try:
            report["task"] = await task_manager.process(text, user_id, db)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[MEMORY_PIPE] task step failed (non-fatal): {e}")

    # 3. Housekeeping — drop expired cache rows occasionally.
    try:
        await purge_expired_cache(db, user_id)
    except Exception:  # noqa: BLE001
        pass

    return report
