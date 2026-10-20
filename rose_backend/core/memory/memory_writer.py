"""Memory writer — the only place that persists long-term memory.

Fact writes follow the spec exactly:

    IF the fact_key already exists for this user:
        UPDATE fact_value / confidence / updated_at
    ELSE:
        INSERT

so "I moved my office to Cyberpark Kozhikode" *updates* `office_location` and
there is never a second `office_location` row. The uniqueness is also enforced at
the database level (`uq_user_fact_key`).

Every function here is non-fatal: memory must never break a conversation.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.database import ConversationCache, UserFact


async def upsert_fact(
    db: AsyncSession,
    user_id: str,
    fact_key: str,
    fact_value: str,
    fact_type: str,
    confidence: float = 1.0,
    source: str = "chat",
) -> tuple[str, UserFact | None]:
    """Insert or update ONE fact. Returns ("created"|"updated"|"error", row)."""
    key = (fact_key or "").strip()
    value = (fact_value or "").strip()
    if not key or not value:
        return "error", None

    try:
        existing = (
            await db.execute(
                select(UserFact).where(
                    UserFact.user_id == user_id, UserFact.fact_key == key
                )
            )
        ).scalars().first()

        if existing:
            # Same value → no write; just refresh confidence/time.
            if (existing.fact_value or "").strip().lower() == value.lower():
                existing.confidence = max(existing.confidence or 0.0, confidence)
                existing.updated_at = datetime.utcnow()
                await db.commit()
                await db.refresh(existing)
                logger.info(f"[FACTS] reinforced {key} = {value!r}")
                return "reinforced", existing

            previous = existing.fact_value
            existing.fact_value = value
            existing.fact_type = fact_type or existing.fact_type
            existing.confidence = confidence
            existing.source = source
            existing.updated_at = datetime.utcnow()
            await db.commit()
            await db.refresh(existing)
            logger.info(f"[FACTS] UPDATED {key}: {previous!r} -> {value!r}")
            return "updated", existing

        row = UserFact(
            id=str(uuid.uuid4()),
            user_id=user_id,
            fact_key=key,
            fact_value=value,
            fact_type=fact_type,
            confidence=confidence,
            source=source,
        )
        db.add(row)
        await db.commit()
        await db.refresh(row)
        logger.info(f"[FACTS] created {key} = {value!r}")
        return "created", row

    except Exception as e:  # noqa: BLE001
        logger.warning(f"[FACTS] write failed for {key}: {e}")
        try:
            await db.rollback()
        except Exception:
            pass
        return "error", None


async def get_fact(db: AsyncSession, user_id: str, fact_key: str) -> UserFact | None:
    try:
        return (
            await db.execute(
                select(UserFact).where(
                    UserFact.user_id == user_id, UserFact.fact_key == fact_key
                )
            )
        ).scalars().first()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[FACTS] get_fact failed: {e}")
        return None




# ─── Conversation cache (short-term, expiring) ────────────────────────────────

async def cache_message(
    db: AsyncSession,
    user_id: str,
    message: str,
    message_type: str = "user",
    ttl_minutes: int = 180,
) -> None:
    """Store a short-term context line. Never raises."""
    text = " ".join((message or "").split())
    if not text or len(text) < 2:
        return
    try:
        db.add(ConversationCache(
            id=str(uuid.uuid4()),
            user_id=user_id,
            message=text[:2000],
            message_type=message_type,
            created_at=datetime.utcnow(),
            expires_at=datetime.utcnow() + timedelta(minutes=ttl_minutes),
        ))
        await db.commit()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[CACHE] write failed (non-fatal): {e}")
        try:
            await db.rollback()
        except Exception:
            pass


async def recent_cache(
    db: AsyncSession, user_id: str, limit: int = 6
) -> list[ConversationCache]:
    """Unexpired cache lines, newest last (natural reading order)."""
    try:
        rows = list(
            (await db.execute(
                select(ConversationCache)
                .where(ConversationCache.user_id == user_id)
                .order_by(ConversationCache.created_at.desc())
                .limit(limit)
            )).scalars().all()
        )
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[CACHE] read failed: {e}")
        return []

    now = datetime.utcnow()
    live = [r for r in rows if not r.expires_at or r.expires_at > now]
    return list(reversed(live))


async def purge_expired_cache(db: AsyncSession, user_id: str | None = None) -> int:
    """Drop expired cache rows. Returns how many were removed."""
    try:
        stmt = select(ConversationCache).where(
            ConversationCache.expires_at.isnot(None),
            ConversationCache.expires_at < datetime.utcnow(),
        )
        if user_id:
            stmt = stmt.where(ConversationCache.user_id == user_id)
        rows = list((await db.execute(stmt)).scalars().all())
        for r in rows:
            await db.delete(r)
        if rows:
            await db.commit()
        return len(rows)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[CACHE] purge failed (non-fatal): {e}")
        return 0

async def all_facts(db: AsyncSession, user_id: str, limit: int = 100) -> list[UserFact]:
    try:
        return list(
            (await db.execute(
                select(UserFact)
                .where(UserFact.user_id == user_id)
                .order_by(UserFact.updated_at.desc())
                .limit(limit)
            )).scalars().all()
        )
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[FACTS] all_facts failed: {e}")
        return []
