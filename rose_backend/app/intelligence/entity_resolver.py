"""
Entity Resolver — resolves references ("it", "that") and finds existing DB records.
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger


async def resolve_target(
    canonical,
    context: dict,
    db: AsyncSession,
    user_id: str,
) -> dict | None:
    """
    Try to find an existing DB record that the canonical understanding refers to.
    Returns a minimal dict with {id, name, domain} if found, else None.
    """
    if canonical.has_reference:
        active = context.get("active_entity")
        if active:
            logger.debug(f"[RESOLVER] Resolved reference \'it\' to: {active[:60]}")
            return {"hint": active}

    if not canonical.entity_name or not canonical.primary_domain:
        return None

    domain = canonical.primary_domain.lower()
    name = canonical.entity_name

    try:
        if domain == "task":
            from models.database import Task
            stmt = select(Task).where(Task.user_id == user_id, Task.title.ilike(f"%{name}%"))
            matches = (await db.execute(stmt)).scalars().all()
            if len(matches) == 1:
                return {"id": matches[0].id, "name": matches[0].title, "domain": "task"}
            if len(matches) > 1:
                canonical.ambiguous = True

        elif domain == "bill":
            from models.database import Bill
            stmt = select(Bill).where(Bill.user_id == user_id, Bill.name.ilike(f"%{name}%"))
            matches = (await db.execute(stmt)).scalars().all()
            if len(matches) == 1:
                return {"id": matches[0].id, "name": matches[0].name, "domain": "bill"}

        elif domain == "medication":
            from models.database import Medication
            stmt = select(Medication).where(Medication.user_id == user_id, Medication.name.ilike(f"%{name}%"))
            matches = (await db.execute(stmt)).scalars().all()
            if len(matches) == 1:
                return {"id": matches[0].id, "name": matches[0].name, "domain": "medication"}

        elif domain == "inventory":
            from models.database import InventoryItem
            stmt = select(InventoryItem).where(InventoryItem.user_id == user_id, InventoryItem.name.ilike(f"%{name}%"))
            matches = (await db.execute(stmt)).scalars().all()
            if len(matches) == 1:
                return {"id": matches[0].id, "name": matches[0].name, "domain": "inventory"}

    except Exception as e:
        logger.debug(f"[RESOLVER] Could not resolve entity: {e}")

    return None
