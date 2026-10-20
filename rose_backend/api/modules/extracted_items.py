from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, desc

from models.database import get_db, ExtractedItem, User
from api.auth import get_current_user

# NOTE: the URL prefix is supplied once by main.py
# (include_router(..., prefix="/api/modules/extractions")). Declaring it here as
# well produced the duplicated path /api/modules/extractions/extractions, which
# is why the app's GET /api/modules/extractions returned 404.
router = APIRouter(tags=["extractions"])


@router.get("")
async def list_extractions(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    category: str = None,
    status: str = "pending",
):
    """
    List extractions, optionally filtered by category and status.
    Categories: task, habit, medication, expense, timeline, calendar, etc.
    Statuses: pending, confirmed, dismissed
    """
    query = select(ExtractedItem).where(ExtractedItem.user_id == user.id)

    if status != "all":
        query = query.where(ExtractedItem.status == status)

    if category:
        query = query.where(ExtractedItem.category == category)

    query = query.order_by(desc(ExtractedItem.created_at)).limit(20)

    result = await db.execute(query)
    items = result.scalars().all()

    return {
        "extractions": [
            {
                "id": i.id,
                "category": i.category,
                "content": i.title,
                "raw_data": i.extracted_data,
                "confidence": 1.0,
                "status": i.status,
                "source": i.source,
                "created_at": i.created_at.isoformat(),
            }
            for i in items
        ]
    }


@router.post("/{item_id}/dismiss")
async def dismiss_extraction(
    item_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Dismiss a pending extraction so it stops showing in the UI."""
    result = await db.execute(
        select(ExtractedItem).where(
            and_(ExtractedItem.id == item_id, ExtractedItem.user_id == user.id)
        )
    )
    item = result.scalar_one_or_none()
    
    if not item:
        raise HTTPException(status_code=404, detail="Extraction not found")

    item.status = "dismissed"
    await db.commit()
    
    return {"status": "success"}


@router.post("/{item_id}/confirm")
async def confirm_extraction(
    item_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Confirm a pending extraction. (The actual data is already in the main tables, this just hides the notification badge)."""
    result = await db.execute(
        select(ExtractedItem).where(
            and_(ExtractedItem.id == item_id, ExtractedItem.user_id == user.id)
        )
    )
    item = result.scalar_one_or_none()
    
    if not item:
        raise HTTPException(status_code=404, detail="Extraction not found")

    item.status = "confirmed"
    await db.commit()
    
    return {"status": "success"}
