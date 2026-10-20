"""Inventory API — full CRUD: list, add, edit, delete with dual-state tracking."""
import uuid
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from models.database import get_db, InventoryItem, User
from api.auth import get_current_user
from api.websocket import broadcast_domain_change
from core.services.record_resolver import RecordResolver  # type: ignore
from core.services.domain_services import purge_memory_for_record

router = APIRouter()


def _item_dict(i: InventoryItem) -> dict:
    return {
        "id": i.id,
        "name": i.name,
        "category": i.category or "General",
        "status": i.status,
        "quantity": i.quantity,
        "quantity_to_buy": getattr(i, "quantity_to_buy", 0.0),
        "min_stock_threshold": getattr(i, "min_stock_threshold", 0.0),
        "purchase_status": getattr(i, "purchase_status", "none"),
        "unit": i.unit,
        "created_at": i.created_at.isoformat() if i.created_at else None,
        "updated_at": i.updated_at.isoformat() if getattr(i, "updated_at", None) else None,
    }


@router.get("")
async def get_inventory(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(InventoryItem).where(InventoryItem.user_id == user.id).order_by(InventoryItem.created_at)
    )
    items = result.scalars().all()
    return [_item_dict(i) for i in items]


@router.get("/{item_id}")
async def get_inventory_item(
    item_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(InventoryItem).where(InventoryItem.id == item_id, InventoryItem.user_id == user.id)
    item = (await db.execute(stmt)).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return _item_dict(item)


@router.post("", status_code=201)
async def add_inventory(
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    name = (data.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Item name is required")

    unit = (data.get("unit") or "").strip() or None
    is_increment = bool(data.get("is_increment", False))
    qty_val = float(data.get("quantity", 1.0))
    increment_amount = float(data.get("increment_amount", qty_val if is_increment else 0.0))

    # Resolve duplicates or explicit increments
    resolution = await RecordResolver.resolve_inventory(
        db=db,
        user_id=user.id,
        name=name,
        unit=unit,
        is_increment=is_increment,
        increment_amount=increment_amount,
    )

    if resolution.status == "duplicate" and resolution.existing_record:
        existing = resolution.existing_record
        if resolution.suggested_action == "increment":
            existing.quantity = (existing.quantity or 0.0) + increment_amount
            if existing.status == "out_of_stock" and existing.quantity > 0:
                existing.status = "in_stock"
            existing.updated_at = datetime.utcnow()
            await db.commit()
            await db.refresh(existing)
            await _broadcast_inventory_change(user.id, "updated", existing)
            return _item_dict(existing)
        else:
            # Update existing status/quantity if provided, without creating duplicates
            if "status" in data:
                existing.status = data["status"]
            if "quantity" in data and not is_increment:
                existing.quantity = float(data["quantity"])
            if "quantity_to_buy" in data:
                existing.quantity_to_buy = float(data["quantity_to_buy"])
            if "purchase_status" in data:
                existing.purchase_status = data["purchase_status"]
            existing.updated_at = datetime.utcnow()
            await db.commit()
            await db.refresh(existing)
            await _broadcast_inventory_change(user.id, "updated", existing)
            return _item_dict(existing)

    item = InventoryItem(
        id=str(uuid.uuid4()),
        user_id=user.id,
        name=name,
        category=data.get("category", "General"),
        quantity=qty_val,
        quantity_to_buy=float(data.get("quantity_to_buy", 0.0)),
        min_stock_threshold=float(data.get("min_stock_threshold", 0.0)),
        purchase_status=data.get("purchase_status", "none"),
        unit=unit,
        status=data.get("status", "in_stock"),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)

    await _broadcast_inventory_change(user.id, "created", item)
    return _item_dict(item)


@router.put("/{item_id}")
async def update_inventory(
    item_id: str,
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(InventoryItem).where(InventoryItem.id == item_id, InventoryItem.user_id == user.id)
    item = (await db.execute(stmt)).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    old_name = item.name
    if "name" in data:
        item.name = data["name"].strip()
    if "category" in data:
        item.category = data["category"]
    if "quantity" in data:
        item.quantity = float(data["quantity"])
    if "quantity_to_buy" in data:
        item.quantity_to_buy = float(data["quantity_to_buy"])
    if "min_stock_threshold" in data:
        item.min_stock_threshold = float(data["min_stock_threshold"])
    if "purchase_status" in data:
        item.purchase_status = data["purchase_status"]
    if "unit" in data:
        item.unit = data["unit"]
    if "status" in data:
        item.status = data["status"]

    item.updated_at = datetime.utcnow()
    # Purge stale AI memory before commit
    await purge_memory_for_record(user.id, "inventory", old_name, db)
    if item.name != old_name:
        await purge_memory_for_record(user.id, "inventory", item.name, db)
    await db.commit()
    await db.refresh(item)

    await _broadcast_inventory_change(user.id, "updated", item)
    return _item_dict(item)


@router.delete("/{item_id}")
async def delete_inventory(
    item_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(InventoryItem).where(InventoryItem.id == item_id, InventoryItem.user_id == user.id)
    item = (await db.execute(stmt)).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    item_name = item.name
    # Purge stale AI memory before commit so both changes are atomic
    await purge_memory_for_record(user.id, "inventory", item_name, db)
    await db.delete(item)
    await db.commit()

    try:
        await broadcast_domain_change(user.id, "inventory", "deleted", item_id, item_name)
    except Exception:
        pass

    return {"status": "success", "message": f"Deleted '{item_name}'"}


async def _broadcast_inventory_change(user_id: str, action: str, item: InventoryItem):
    try:
        await broadcast_domain_change(user_id, "inventory", action, item.id, item.name)
    except Exception:
        pass


