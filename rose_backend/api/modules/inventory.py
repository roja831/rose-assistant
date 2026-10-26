"""Inventory API — full CRUD: list, add, edit, delete, purchase, reopen with dual-state tracking."""
import uuid
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from models.database import get_db, InventoryItem, User
from api.auth import get_current_user
from api.websocket import broadcast_domain_change
from core.services.record_resolver import RecordResolver  # type: ignore
from core.services.domain_services import purge_memory_for_record
from app.intelligence.inventory_parser import resolve_category

router = APIRouter()


def _item_dict(i: InventoryItem) -> dict:
    return {
        "id": i.id,
        "name": i.name,
        "original_name": getattr(i, "original_name", None),
        "category": i.category or "Groceries",
        "status": i.status,
        "quantity": i.quantity,
        "quantity_to_buy": getattr(i, "quantity_to_buy", None),
        "quantity_status": getattr(i, "quantity_status", "specified"),
        "need_status": getattr(i, "need_status", "normal"),
        "min_stock_threshold": getattr(i, "min_stock_threshold", 0.0),
        "purchase_status": getattr(i, "purchase_status", "needed"),
        "unit": i.unit,
        "package_size": getattr(i, "package_size", None),
        "priority": getattr(i, "priority", "normal"),
        "notes": getattr(i, "notes", None),
        "source": getattr(i, "source", "manual"),
        "created_at": i.created_at.isoformat() if i.created_at else None,
        "updated_at": i.updated_at.isoformat() if getattr(i, "updated_at", None) else None,
    }


@router.get("")
async def get_inventory(
    type: str | None = Query(None),
    status: str | None = Query(None),
    category: str | None = Query(None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(InventoryItem).where(InventoryItem.user_id == user.id)

    if type == "shopping":
        stmt = stmt.where(
            (InventoryItem.purchase_status == "needed") |
            (InventoryItem.status.in_(("to_buy", "out_of_stock", "low", "needed"))) |
            ((InventoryItem.quantity_to_buy.is_not(None)) & (InventoryItem.quantity_to_buy > 0))
        )
    elif type == "stock":
        stmt = stmt.where(InventoryItem.status.in_(("in_stock", "low", "out_of_stock")))
    elif type == "purchased":
        stmt = stmt.where(InventoryItem.purchase_status == "purchased")

    if status:
        stmt = stmt.where(InventoryItem.status == status)
    if category and category.lower() != "all":
        stmt = stmt.where(InventoryItem.category.ilike(category))

    result = await db.execute(stmt.order_by(InventoryItem.created_at.desc()))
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
    raw_qty = data.get("quantity")
    raw_to_buy = data.get("quantity_to_buy")

    qty_val = float(raw_qty) if raw_qty is not None else None
    to_buy_val = float(raw_to_buy) if raw_to_buy is not None else None
    increment_amount = float(data.get("increment_amount", (qty_val or 1.0) if is_increment else 0.0))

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
            if "need_status" in data:
                existing.need_status = data["need_status"]
            if "purchase_status" in data:
                existing.purchase_status = data["purchase_status"]
            if "quantity" in data and not is_increment:
                existing.quantity = qty_val
            if "quantity_to_buy" in data:
                existing.quantity_to_buy = to_buy_val
            if "quantity_status" in data:
                existing.quantity_status = data["quantity_status"]
            if unit:
                existing.unit = unit
            if "category" in data and data["category"]:
                existing.category = data["category"]
            if "notes" in data:
                existing.notes = data["notes"]
            existing.updated_at = datetime.utcnow()
            await db.commit()
            await db.refresh(existing)
            await _broadcast_inventory_change(user.id, "updated", existing)
            return _item_dict(existing)

    item = InventoryItem(
        id=str(uuid.uuid4()),
        user_id=user.id,
        name=name,
        original_name=data.get("original_name") or name,
        category=data.get("category") or resolve_category(name),
        quantity=qty_val,
        quantity_to_buy=to_buy_val,
        quantity_status=data.get("quantity_status", "specified" if (to_buy_val is not None or qty_val is not None) else "unspecified"),
        need_status=data.get("need_status", "normal"),
        min_stock_threshold=float(data.get("min_stock_threshold", 0.0)),
        purchase_status=data.get("purchase_status", "needed" if (to_buy_val is not None or data.get("status") in ("to_buy", "out_of_stock", "low")) else "not_needed"),
        unit=unit,
        package_size=data.get("package_size"),
        priority=data.get("priority", "normal"),
        notes=data.get("notes"),
        source=data.get("source", "manual"),
        status=data.get("status", "to_buy" if to_buy_val is not None else "in_stock"),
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
        item.quantity = float(data["quantity"]) if data["quantity"] is not None else None
    if "quantity_to_buy" in data:
        item.quantity_to_buy = float(data["quantity_to_buy"]) if data["quantity_to_buy"] is not None else None
    if "quantity_status" in data:
        item.quantity_status = data["quantity_status"]
    if "need_status" in data:
        item.need_status = data["need_status"]
    if "min_stock_threshold" in data:
        item.min_stock_threshold = float(data["min_stock_threshold"])
    if "purchase_status" in data:
        item.purchase_status = data["purchase_status"]
    if "unit" in data:
        item.unit = data["unit"]
    if "package_size" in data:
        item.package_size = data["package_size"]
    if "priority" in data:
        item.priority = data["priority"]
    if "notes" in data:
        item.notes = data["notes"]
    if "status" in data:
        item.status = data["status"]

    item.updated_at = datetime.utcnow()
    await purge_memory_for_record(user.id, "inventory", old_name, db)
    if item.name != old_name:
        await purge_memory_for_record(user.id, "inventory", item.name, db)
    await db.commit()
    await db.refresh(item)

    await _broadcast_inventory_change(user.id, "updated", item)
    return _item_dict(item)


@router.patch("/{item_id}/purchase")
async def mark_item_purchased(
    item_id: str,
    data: dict | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(InventoryItem).where(InventoryItem.id == item_id, InventoryItem.user_id == user.id)
    item = (await db.execute(stmt)).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    purchased_qty = float((data or {}).get("quantity") or item.quantity_to_buy or 1.0)
    item.quantity = (item.quantity or 0.0) + purchased_qty
    item.quantity_to_buy = 0.0
    item.status = "in_stock"
    item.need_status = "normal"
    item.purchase_status = "purchased"
    item.last_restocked = datetime.utcnow()
    item.updated_at = datetime.utcnow()

    await db.commit()
    await db.refresh(item)
    await _broadcast_inventory_change(user.id, "updated", item)
    return _item_dict(item)


@router.patch("/{item_id}/reopen")
async def reopen_item(
    item_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(InventoryItem).where(InventoryItem.id == item_id, InventoryItem.user_id == user.id)
    item = (await db.execute(stmt)).scalars().first()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    item.purchase_status = "needed"
    item.status = "to_buy"
    item.updated_at = datetime.utcnow()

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
