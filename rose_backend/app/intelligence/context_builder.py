"""
Context Builder — assembles the dynamic context injected into every LLM call.
Includes recent conversation, active entity, user memories, and active records.
Does NOT do full DB dumps — loads only what is needed.
"""
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger


async def build_context(
    user_id: str,
    conversation_id: str,
    current_message: str,
    db: AsyncSession,
) -> dict:
    ctx = {
        "current_message": current_message,
        "recent_messages": [],
        "active_entity": None,
        "memories": [],
    }

    try:
        from models.database import Message
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(desc(Message.created_at))
            .limit(12)
        )
        msgs = (await db.execute(stmt)).scalars().all()
        ctx["recent_messages"] = [
            {"role": m.role, "content": m.content}
            for m in reversed(msgs)
        ]
    except Exception as e:
        logger.debug(f"[CONTEXT] Could not load messages: {e}")

    try:
        from models.database import Memory
        stmt = select(Memory).where(Memory.user_id == user_id).order_by(desc(Memory.saved_at)).limit(10)
        mems = (await db.execute(stmt)).scalars().all()
        ctx["memories"] = [m.content for m in mems]
    except Exception as e:
        logger.debug(f"[CONTEXT] Could not load memories: {e}")

    # Determine active entity from last assistant message
    try:
        if ctx["recent_messages"]:
            for msg in reversed(ctx["recent_messages"]):
                if msg["role"] == "assistant" and msg["content"]:
                    ctx["active_entity"] = _extract_active_entity_hint(msg["content"])
                    break
    except Exception:
        pass

    return ctx


def _extract_active_entity_hint(assistant_message: str) -> str | None:
    """Extract a brief hint about what entity was last created/updated."""
    msg = assistant_message[:300]
    for keyword in ["task", "reminder", "medicine", "bill", "expense", "item", "event"]:
        if keyword in msg.lower():
            return msg[:120]
    return None
