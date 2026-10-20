"""Memory API module."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete as sqldelete
from models.database import get_db, Memory, User, SemanticMemoryIndex
from api.auth import get_current_user

router = APIRouter()


@router.get("")
async def get_memories(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Memory).where(Memory.user_id == user.id).order_by(Memory.reinforce_count.desc()))
    mems = result.scalars().all()
    return [{"id": m.id, "content": m.content, "type": m.type,
             "reinforce_count": m.reinforce_count, "saved_at": m.saved_at.isoformat()} for m in mems]


@router.post("")
async def create_memory(
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    import uuid
    from core.memory.memory_engine import save_memories_from_extraction
    
    content = data.get("content")
    if not content:
        return {"error": "content is required"}
    
    type_ = data.get("type", "fact")
    category = data.get("category")
    
    mem_item = {
        "content": content,
        "type": type_,
        "category": category
    }
    
    await save_memories_from_extraction(user.id, [mem_item], db, source="manual")
    await db.commit()
    
    return {"status": "success", "message": "Memory saved"}


@router.get("/semantic-search")
async def semantic_search_memories(
    q: str = Query(..., description="Natural-language query"),
    limit: int = Query(10, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Semantic memory retrieval via ChromaDB (best effort).

    Falls back to lexical SQLite keyword matching when ChromaDB is unavailable,
    so this endpoint is always functional offline.
    """
    from core.memory.semantic_memory import search_memories, semantic_memory_available

    if not q or not q.strip():
        return {"results": []}

    if semantic_memory_available():
        hits = search_memories(user.id, q, limit=limit)
        if hits:
            # Enrich with the authoritative SQLite rows (source of truth).
            ids = [h["memory_id"] for h in hits]
            rows = (await db.execute(
                select(Memory).where(Memory.id.in_(ids), Memory.user_id == user.id)
            )).scalars().all()
            by_id = {m.id: m for m in rows}
            enriched = []
            for h in hits:
                m = by_id.get(h["memory_id"])
                if m is None:
                    continue  # stale embedding — never return removed memories
                enriched.append({
                    "id": m.id,
                    "content": m.content,
                    "type": m.type,
                    "category": m.category,
                    "reinforce_count": m.reinforce_count,
                    "score": round(h["score"], 4),
                })
            return {"results": enriched, "source": "chroma"}

    # Fallback: lexical keyword ranking over SQLite (no semantic index needed).
    text = q.strip().lower()
    from core.memory.semantic_engine import fetch_relevant_memories
    mems = await fetch_relevant_memories(db, user.id, text, limit=limit)
    return {
        "results": [{
            "id": m.id, "content": m.content, "type": m.type,
            "category": m.category, "reinforce_count": m.reinforce_count,
            "score": None,
        } for m in mems],
        "source": "sqlite",
    }


@router.post("/{mem_id}/reindex")
async def reindex_memory(mem_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """(Re)build the semantic embedding for one memory row."""
    import uuid
    from core.memory.semantic_memory import index_memory, delete_memory_from_index, semantic_memory_available

    result = await db.execute(select(Memory).where(Memory.id == mem_id, Memory.user_id == user.id))
    mem = result.scalar_one_or_none()
    if not mem:
        return {"ok": False, "error": "Not found"}
    if not semantic_memory_available():
        return {"ok": False, "error": "Semantic memory unavailable"}

    # Remove any stale embedding then re-index (dedupes by stable chroma id).
    delete_memory_from_index(mem.id)
    indexed = index_memory(
        memory_id=mem.id, user_id=user.id, text=mem.content,
        metadata={"type": mem.type, "category": mem.category},
    )
    if indexed:
        existing = (await db.execute(
            select(SemanticMemoryIndex).where(SemanticMemoryIndex.memory_id == mem.id)
        )).scalar_one_or_none()
        if not existing:
            db.add(SemanticMemoryIndex(
                id=str(uuid.uuid4()), user_id=user.id, memory_id=mem.id,
                chroma_id=f"mem::{mem.id}", text=mem.content,
            ))
            await db.commit()
    return {"ok": indexed}


@router.delete("/{mem_id}")
async def delete_memory(mem_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    # Delete the authoritative SQLite row first, then synchronize the
    # semantic index (ChromaDB embedding + SQLite semantic_memory_index row).
    await db.execute(sqldelete(Memory).where(Memory.id == mem_id, Memory.user_id == user.id))
    await db.execute(sqldelete(SemanticMemoryIndex).where(SemanticMemoryIndex.memory_id == mem_id))
    await db.commit()
    from core.memory.semantic_memory import delete_memory_from_index
    delete_memory_from_index(mem_id)
    return {"ok": True}