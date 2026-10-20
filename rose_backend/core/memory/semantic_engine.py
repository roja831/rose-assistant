"""
Semantic Engine — unified, fast, fact-verified pipeline for chat & voice.

Responsibilities:
1. Detect whether the user message needs web search (factual / current).
2. Run extraction (LangExtract when available, else rose_extractor) ASYNCHRONOUSLY
   so it never delays the user-visible reply.
3. Build a semantic memory block from the user's stored Memory rows for the
   system prompt — only items that actually exist.
4. Validate extracted facts against the original text so the small Ollama
   model can't slip fabricated memories into long-term storage.

This module is the single source of truth for: what the AI knows about the
user, what to search, and what to store.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime
from typing import Any

from loguru import logger
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from models.database import Memory, User, SemanticMemoryIndex


# ─── Memory retrieval ─────────────────────────────────────────────────────────

async def fetch_relevant_memories(
    db: AsyncSession,
    user_id: str,
    user_text: str | None = None,
    limit: int = 30,
) -> list[Memory]:
    """Return the user's stored memories, ordered by relevance.

    If `user_text` is provided, we boost memories whose content shares tokens
    with the current message — but we never return memories that aren't
    actually stored in the DB.
    """
    base = await db.execute(
        select(Memory)
        .where(Memory.user_id == user_id)
        .order_by(Memory.reinforce_count.desc(), Memory.saved_at.desc())
        .limit(limit * 2)
    )
    rows = list(base.scalars().all())
    if not rows:
        return []

    if not user_text:
        return rows[:limit]

    tokens = {t for t in re.findall(r"[a-zA-Z]{3,}", user_text.lower())}
    def score(m: Memory) -> tuple[int, int]:
        mem_tokens = {t for t in re.findall(r"[a-zA-Z]{3,}", (m.content or "").lower())}
        overlap = len(tokens & mem_tokens)
        return (overlap, m.reinforce_count)

    rows.sort(key=score, reverse=True)
    return rows[:limit]


# ─── Extraction: intent + fact verification ───────────────────────────────────

async def extract_and_verify_memories(
    text: str,
    user_id: str,
    db: AsyncSession,
    source: str = "chat",
) -> list[dict]:
    """
    Extract memorable facts from `text`, verify each one is grounded in the
    original sentence, then persist any new ones (incrementing reinforce_count
    on duplicates). Returns the list of newly saved memories.
    """
    candidates = await _extract_candidates(text)
    if not candidates:
        return []
    candidates = [c for c in candidates if isinstance(c, dict)]
    if not candidates:
        return []

    # Verify each candidate appears verbatim (case-insensitive) in the source
    text_lower = text.lower()
    verified = []
    for c in candidates:
        content = (c.get("content") or "").strip()
        if not content or len(content) < 4:
            continue
        if content.lower() in text_lower:
            verified.append(c)
        else:
            logger.debug(f"[SEMANTIC] Dropped ungrounded memory: {content!r}")

    if not verified:
        return []

    saved: list[dict] = []
    import uuid
    _pending_index: list[tuple] = []
    for mem in verified:
        content = mem["content"]
        mtype = mem.get("type", "fact")

        existing = (
            await db.execute(
                select(Memory).where(
                    and_(Memory.user_id == user_id, Memory.content.ilike(f"%{content[:80]}%"))
                )
            )
        ).scalars().first()

        if existing:
            existing.reinforce_count += 1
            saved.append({"content": existing.content, "type": existing.type, "id": existing.id})
        else:
            obj = Memory(
                id=str(uuid.uuid4()),
                user_id=user_id,
                content=content,
                type=mtype,
                category=mem.get("category"),
                source=source,
            )
            db.add(obj)
            await db.flush()
            saved.append({"content": obj.content, "type": obj.type, "id": obj.id})
            _pending_index.append((obj, user_id))

    try:
        await db.commit()
    except Exception as e:
        logger.warning(f"[SEMANTIC] commit failed: {e}")
        await db.rollback()
        return saved

    # After a successful commit, index into ChromaDB (best-effort + reference
    # row). SQLite remains the authoritative store either way.
    for obj, uid in _pending_index:
        await _index_memory_after_commit(
            obj.id, uid, obj.content, obj.type, obj.category, obj.source, db
        )

    if saved:
        logger.info(f"[SEMANTIC] Persisted {len(saved)} memories for user {user_id} (source={source})")
    return saved


async def _index_memory_after_commit(memory_id: str, user_id: str, content: str, mtype: str, category: str | None, source: str | None, db: AsyncSession | None = None) -> bool:
    """Best-effort ChromaDB indexing + SQLite reference row for a memory that
    is already committed. Non-fatal on any failure — `memories` table is the
    authoritative store and remains fully functional without the vector index.

    `db` (the caller's session) is used for the reference row when provided, so
    tests with an isolated DB never touch the production store.
    """
    try:
        from core.memory.semantic_memory import index_memory as _index
        ok = _index(
            memory_id=memory_id,
            user_id=user_id,
            text=content,
            metadata={"type": mtype, "category": category, "source": source},
        )
        if ok:
            from models.database import AsyncSessionLocal
            import uuid as _uuid

            async def _add_ref(s: AsyncSession):
                existing = (
                    await s.execute(
                        select(SemanticMemoryIndex).where(
                            SemanticMemoryIndex.memory_id == memory_id
                        )
                    )
                ).scalar_one_or_none()
                if not existing:
                    s.add(SemanticMemoryIndex(
                        id=str(_uuid.uuid4()), user_id=user_id,
                        memory_id=memory_id,
                        chroma_id=f"mem::{memory_id}",
                        text=content,
                    ))
                    await s.commit()

            if db is not None:
                # Uses the caller's (committed) session for the reference row.
                await _add_ref(db)
            else:
                async with AsyncSessionLocal() as s:
                    await _add_ref(s)
        return ok
    except Exception as e:
        logger.debug(f"[SEMANTIC] ChromaDB index skipped (non-fatal): {e}")
        return False


async def _extract_candidates(text: str) -> list[dict]:
    """Always use rose_extractor - it's more reliable than LangExtract."""
    try:
        from core.extractor.rose_extractor import extract_memory_items
        return await extract_memory_items(text)
    except Exception as e:
        logger.warning(f"[SEMANTIC] rose_extractor failed: {e}")
        return []


# ─── Structured-data extraction (tasks, expenses, meds…) ─────────────────────

async def extract_structured(text: str, user_context: dict) -> dict:
    """
    Return {intent, is_read_only, data} using rose_extractor (LangExtract has
    no high-coverage dispatcher yet, so we use the proven local pipeline).
    Runs in <100 ms for most inputs.
    """
    try:
        from core.extractor.rose_extractor import extract_all
        return await extract_all(text, user_context)
    except Exception as e:
        logger.warning(f"[SEMANTIC] extract_structured failed: {e}")
        return {"intent": "general_qa", "is_read_only": True, "data": None}


# ─── Time helpers ─────────────────────────────────────────────────────────────

def now_iso() -> str:
    return datetime.utcnow().isoformat()


def format_memory_block(memories: list[Memory]) -> str:
    """Format memories for the system prompt. Empty list → explicit empty marker."""
    if not memories:
        return "  (none yet — still getting to know them)"
    lines = []
    for m in memories:
        lines.append(f"  [{m.type.upper()}] {m.content}")
    return "\n".join(lines)
async def retrieve_combined_memory_context(
    db: AsyncSession,
    user_id: str,
    user_text: str,
    limit: int = 12,
) -> list[Memory]:
    """Targeted memory retrieval for a user message.

    Strategy (never loads the whole DB):
    1. If ChromaDB is available and has results → semantic candidates.
    2. Otherwise → lexical SQLite ranking (existing `fetch_relevant_memories`).
    3. Always return authoritative Memory rows (SQLite is the source of truth)
       so a stale embedding can never surface deleted content.

    Used by chat/voice/hurry so "I'm going to college" can retrieve the
    semantically-related "forgets her wallet when leaving for college" memory.
    """
    if not user_text or not user_text.strip():
        return await fetch_relevant_memories(db, user_id, None, limit=limit)

    ids: list[str] = []
    try:
        from core.memory.semantic_memory import semantic_memory_available, search_memories
        if semantic_memory_available():
            hits = search_memories(user_id, user_text, limit=limit)
            ids = [h["memory_id"] for h in hits]
    except Exception as e:
        logger.debug(f"[SEMANTIC] semantic retrieval unavailable: {e}")
        ids = []

    if ids:
        from sqlalchemy import and_
        rows = list((await db.execute(
            select(Memory).where(and_(Memory.user_id == user_id, Memory.id.in_(ids)))
        )).scalars().all())
        if rows:
            by_id = {m.id: m for m in rows}
            ordered = [by_id[i] for i in ids if i in by_id]
            return ordered

    # Fallback (offline / ChromaDB missing / no semantic hits)
    return await fetch_relevant_memories(db, user_id, user_text, limit=limit)