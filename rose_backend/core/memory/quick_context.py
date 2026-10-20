"""Quick context — the reply-side half of the memory architecture.

Two jobs:

1. `build_quick_context` — the *relevant-only* context block injected into the
   existing reply prompt (priority: current message > relevant facts > relevant
   tasks > recent cache). No full history, no whole database.

2. `fast_memory_answer` — a deterministic answer for a direct question about a
   stored fact ("Where is my office?"). No model call at all, so the reply is
   instant and can never hallucinate the value.

Both are non-fatal: if memory is unavailable, reply generation proceeds exactly
as before.
"""
from __future__ import annotations

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from core.memory.memory_retriever import (
    build_memory_block,
    is_fact_question,
    referenced_fact_key,
    relevant_domain_records,
    relevant_facts,
    relevant_tasks,
)
from core.memory.memory_writer import get_fact, recent_cache


async def build_quick_context(
    db: AsyncSession, user_id: str, message: str,
) -> str:
    """Compact, relevance-selected context block. "" when nothing is relevant."""
    try:
        facts = await relevant_facts(db, user_id, message)
        tasks = await relevant_tasks(db, user_id, message)
        domain_records = await relevant_domain_records(db, user_id, message)
        cache_lines = [c.message for c in await recent_cache(db, user_id, limit=4)]
        block = build_memory_block(facts, tasks, cache_lines)
        if domain_records:
            block = (block + "\n" if block else "") + (
                "CURRENT DOMAIN RECORDS (live database state; use these as the "
                "source of truth, including current edits and deletions):\n"
                + "\n".join(domain_records)
            )
        if block:
            logger.debug(
                f"[QUICK_CTX] {len(facts)} fact(s), {len(tasks)} task(s), "
                f"{len(domain_records)} domain record line(s), "
                f"{len(cache_lines)} cache line(s)"
            )
        return block
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[QUICK_CTX] unavailable (non-fatal): {e}")
        return ""


async def fast_memory_answer(
    db: AsyncSession, user_id: str, message: str,
) -> str | None:
    """Instant answer for a direct question about a stored fact.

    "Where is my office?" -> "Your office is Infopark Kakkanad."

    Returns None when this is not a fact question or the fact is not stored —
    the normal reply path then handles it (and can say it doesn't know yet).
    """
    try:
        if not is_fact_question(message):
            return None
        key = referenced_fact_key(message)
        if not key:
            return None
        fact = await get_fact(db, user_id, key)
        if not fact or not (fact.fact_value or "").strip():
            logger.debug(f"[QUICK_CTX] fact question for {key!r} but nothing stored")
            return None

        label = {
            "office_location": "Your office",
            "home_location": "Your home",
            "college_location": "Your college",
        }.get(key, "That")
        answer = f"{label} is {fact.fact_value.strip()}."
        logger.info(f"[QUICK_CTX] instant memory answer for {key!r}")
        return answer
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[QUICK_CTX] fast answer failed (non-fatal): {e}")
        return None
