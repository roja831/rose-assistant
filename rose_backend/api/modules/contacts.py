"""Contacts API module.

Provides full CRUD for contacts and aliases:
- GET: list all contacts
- POST: add new contact with duplicate name detection and suggestions
- PUT: update contact details
- DELETE: delete contact
"""
import uuid
import re
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from models.database import get_db, Contact, User, Memory
from api.auth import get_current_user
from core.services.record_resolver import RecordResolver  # type: ignore
from api.websocket import manager

router = APIRouter()


def _contact_dict(c: Contact) -> dict:
    return {
        "id": c.id,
        "name": c.name,
        "relationship_type": c.relationship_type,
        "phone": c.phone,
        "email": c.email,
        "organization": c.organization,
        "notes": c.notes,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


@router.get("")
async def list_contacts(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all contacts ROSE has saved for this user."""
    result = await db.execute(
        select(Contact)
        .where(Contact.user_id == user.id)
        .order_by(Contact.name.asc())
    )
    contacts = result.scalars().all()
    return [_contact_dict(c) for c in contacts]


@router.get("/{contact_id}")
async def get_contact(
    contact_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetch single contact by ID."""
    result = await db.execute(
        select(Contact).where(Contact.id == contact_id, Contact.user_id == user.id)
    )
    c = result.scalar_one_or_none()
    if not c:
        raise HTTPException(status_code=404, detail="Contact not found")
    return _contact_dict(c)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_contact(
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Create a new contact.
    If name already exists with a different number, returns a conflict alert
    with a suggested name unless 'allow_conflict' is True.
    """
    name = (data.get("name") or "").strip()
    phone = (data.get("phone") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Contact name is required")

    allow_conflict = bool(data.get("allow_conflict", False))
    resolution = await RecordResolver.resolve_contact(db, user.id, name, phone)

    if resolution.status == "conflict" and not allow_conflict:
        return {
            "status": "conflict",
            "message": resolution.message,
            "existing_contact": resolution.metadata,
            "suggested_name": resolution.suggested_name,
        }

    phone_clean = re.sub(r"[^\+0-9]", "", phone) if phone else None
    contact = Contact(
        id=str(uuid.uuid4()),
        user_id=user.id,
        name=name,
        phone=phone_clean,
        relationship_type=data.get("relationship_type", "contact"),
        email=data.get("email"),
        organization=data.get("organization"),
        notes=data.get("notes"),
    )
    db.add(contact)

    # Sync to memory so AI also knows it semantically
    if phone_clean:
        memory = Memory(
            id=str(uuid.uuid4()),
            user_id=user.id,
            content=f"{name}'s phone number is {phone_clean}.",
            type="person",
            category="contact",
            reinforce_count=1,
            source="manual",
        )
        db.add(memory)

    await db.commit()
    await db.refresh(contact)

    await manager.broadcast(
        {"type": "contact_created", "contact": _contact_dict(contact)},
        target_user_id=user.id,
    )
    return _contact_dict(contact)


@router.put("/{contact_id}")
async def update_contact(
    contact_id: str,
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update contact attributes."""
    result = await db.execute(
        select(Contact).where(Contact.id == contact_id, Contact.user_id == user.id)
    )
    contact = result.scalar_one_or_none()
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    if "name" in data:
        contact.name = data["name"].strip()
    if "phone" in data:
        contact.phone = re.sub(r"[^\+0-9]", "", data["phone"]) if data["phone"] else ""
    if "relationship_type" in data:
        contact.relationship_type = data["relationship_type"]
    if "email" in data:
        contact.email = data["email"]
    if "organization" in data:
        contact.organization = data["organization"]
    if "notes" in data:
        contact.notes = data["notes"]

    await db.commit()
    await db.refresh(contact)
    return _contact_dict(contact)


@router.delete("/{contact_id}")
async def delete_contact(
    contact_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a saved contact."""
    result = await db.execute(
        select(Contact).where(
            Contact.id == contact_id,
            Contact.user_id == user.id,
        )
    )
    contact = result.scalars().one_or_none()
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    await db.delete(contact)
    await db.commit()
    return {"deleted": contact_id}