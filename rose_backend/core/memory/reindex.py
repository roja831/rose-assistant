"""
Safe re-indexing script for ChromaDB.
This script reads all authoritative Memory rows from SQLite, embeds them,
and inserts them into ChromaDB using deterministic IDs. It also ensures the
SemanticMemoryIndex table in SQLite is up-to-date.
"""
import asyncio
import os
import sys

# Ensure backend root is in PYTHONPATH
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from dotenv import load_dotenv
load_dotenv(override=True)

from sqlalchemy import select
from loguru import logger
import uuid

from models.database import AsyncSessionLocal, Memory, SemanticMemoryIndex
from core.memory.semantic_memory import rebuild_from_sqlite, semantic_memory_available

async def main():
    if not semantic_memory_available():
        logger.error("ChromaDB is not available. Please check dependencies and configuration.")
        return

    logger.info("Fetching all Memory records from SQLite...")
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Memory))
        memories = result.scalars().all()

        if not memories:
            logger.info("No memories found in SQLite database.")
            return
            
        logger.info(f"Found {len(memories)} memories. Starting re-index...")
        
        db_rows = []
        for m in memories:
            db_rows.append({
                "id": m.id,
                "user_id": m.user_id,
                "content": m.content,
                "type": m.type,
                "category": m.category,
                "source": m.source
            })
            
        # Rebuild ChromaDB
        stats = rebuild_from_sqlite(db_rows)
        logger.info(f"ChromaDB rebuild complete: {stats}")
        
        # Ensure SemanticMemoryIndex is synced
        logger.info("Syncing SemanticMemoryIndex in SQLite...")
        index_result = await session.execute(select(SemanticMemoryIndex))
        existing_indices = {idx.memory_id: idx for idx in index_result.scalars().all()}
        
        added = 0
        for row in db_rows:
            mem_id = row["id"]
            if mem_id not in existing_indices:
                session.add(SemanticMemoryIndex(
                    id=str(uuid.uuid4()),
                    user_id=row["user_id"],
                    memory_id=mem_id,
                    chroma_id=f"mem::{mem_id}",
                    text=row["content"]
                ))
                added += 1
                
        if added > 0:
            try:
                await session.commit()
                logger.info(f"Added {added} missing SemanticMemoryIndex rows to SQLite.")
            except Exception as e:
                await session.rollback()
                logger.error(f"Failed to commit SemanticMemoryIndex rows: {e}")
        else:
            logger.info("SemanticMemoryIndex is already up-to-date.")
            
    logger.info("Re-indexing completed successfully.")

if __name__ == "__main__":
    asyncio.run(main())
