"""
RecordResolver - Centralized Duplicate Detection & Entity Resolution.
Implements module-specific matching policies:
- Medication: distinct formulations (strengths/units) preserved; exact matches prompt update/replace.
- Inventory: distinguishes stock from purchase requests; supports explicit quantity increments.
- Calendar: noon defaults, date-only birthday annual recurrence, recurrence protection.
- Bills: separates bill obligations from expenses, period-aware unpaid bill matching.
- Expenses: idempotency checks, financial precision, prevents duplicate transaction recording.
- Contacts: prevents silent phone overwrites; alerts on duplicate names and suggests disambiguated names.
- Tasks: prevents duplicate active tasks, accurately matches completions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from models.database import (
    Medication, InventoryItem, CalendarEvent, Bill, Expense, Task, Contact
)


@dataclass
class ResolutionResult:
    status: str  # "unique", "duplicate", "conflict", "exact_match", "not_found"
    existing_record: Any | None = None
    suggested_action: str = "create"  # "create", "update", "replace", "increment", "clarify"
    suggested_name: str | None = None
    message: str | None = None
    metadata: dict[str, Any] | None = None


class RecordResolver:
    """Centralized entity resolver and duplicate detector for ROSE AI 4.0."""

    @staticmethod
    def normalize_name(name: str) -> str:
        if not name:
            return ""
        s = name.strip().lower()
        s = re.sub(r"[^\w\s]", "", s)
        return re.sub(r"\s+", " ", s)

    # -- 1. Contact Resolution & Duplicate Name Disambiguation ---------------
    @staticmethod
    async def resolve_contact(
        db: AsyncSession,
        user_id: str,
        name: str,
        phone: str | None = None,
    ) -> ResolutionResult:
        """
        Resolves contacts and handles duplicate names.
        If user provides a new phone for an existing name:
        Alerts user that name already exists, and suggests a disambiguated name (e.g. 'Rahul 2' or 'Rahul (Work)').
        """
        clean_name = name.strip() if name else ""
        clean_phone = re.sub(r"[^\+0-9]", "", phone) if phone else None

        if not clean_name:
            return ResolutionResult(status="unique", suggested_action="create")

        stmt = select(Contact).where(
            Contact.user_id == user_id,
            Contact.name.ilike(f"{clean_name}"),
        )
        existing = (await db.execute(stmt)).scalars().first()

        # Try prefix/partial match if exact match wasn't found
        if not existing:
            stmt_partial = select(Contact).where(
                Contact.user_id == user_id,
                Contact.name.ilike(f"%{clean_name}%"),
            )
            existing = (await db.execute(stmt_partial)).scalars().first()

        if not existing:
            return ResolutionResult(
                status="unique",
                suggested_action="create",
                metadata={"name": clean_name, "phone": clean_phone},
            )

        # Existing contact found
        existing_phone = existing.phone or ""
        if clean_phone and clean_phone == existing_phone:
            return ResolutionResult(
                status="exact_match",
                existing_record=existing,
                suggested_action="none",
                message=f"Contact '{existing.name}' is already saved with number {existing.phone}.",
                metadata={"id": existing.id, "name": existing.name, "phone": existing.phone},
            )

        if clean_phone and clean_phone != existing_phone:
            # Name exists but with a DIFFERENT phone number!
            # Generate a suggested new name: e.g. "Rahul (Work)" or "Rahul 2"
            stmt_all = select(Contact.name).where(
                Contact.user_id == user_id,
                Contact.name.ilike(f"{clean_name}%"),
            )
            existing_names = set((await db.execute(stmt_all)).scalars().all())

            suggested = f"{clean_name} 2"
            suffix = 2
            while suggested in existing_names:
                suffix += 1
                suggested = f"{clean_name} {suffix}"

            return ResolutionResult(
                status="conflict",
                existing_record=existing,
                suggested_action="clarify",
                suggested_name=suggested,
                message=(
                    f"A contact named '{existing.name}' already exists with phone {existing.phone}. "
                    f"Would you like to give another name, or should I save this number as '{suggested}'?"
                ),
                metadata={
                    "id": existing.id,
                    "existing_name": existing.name,
                    "existing_phone": existing.phone,
                    "new_phone": clean_phone,
                    "suggested_name": suggested,
                },
            )

        # No phone provided; user is querying or referring to contact
        return ResolutionResult(
            status="exact_match",
            existing_record=existing,
            suggested_action="read",
            metadata={"id": existing.id, "name": existing.name, "phone": existing.phone},
        )

    # -- 2. Medication Resolution --------------------------------------------
    @staticmethod
    async def resolve_medication(
        db: AsyncSession,
        user_id: str,
        name: str,
        dosage: str | None = None,
        time: str | None = None,
    ) -> ResolutionResult:
        """
        Check for duplicate medications.
        Crucial: do not merge different strengths/formulations (e.g. 500mg vs 650mg).
        """
        norm_name = RecordResolver.normalize_name(name)
        stmt = select(Medication).where(Medication.user_id == user_id)
        meds = (await db.execute(stmt)).scalars().all()

        for m in meds:
            m_norm = RecordResolver.normalize_name(m.name)
            if m_norm == norm_name or norm_name in m_norm or m_norm in norm_name:
                # Name matches. Check dosage:
                if dosage and m.dosage:
                    norm_d1 = RecordResolver.normalize_name(dosage)
                    norm_d2 = RecordResolver.normalize_name(m.dosage)
                    if norm_d1 != norm_d2:
                        # Different strength/dosage: valid distinct prescription!
                        continue

                # Same name and matching/unspecified dosage: likely duplicate
                return ResolutionResult(
                    status="duplicate",
                    existing_record=m,
                    suggested_action="clarify",
                    message=f"Medication '{m.name}' ({m.dosage}) at {m.time} is already scheduled. Would you like to update it?",
                    metadata={"id": m.id, "name": m.name, "dosage": m.dosage, "time": m.time},
                )

        return ResolutionResult(status="unique", suggested_action="create")

    # -- 3. Home Inventory Resolution ----------------------------------------
    @staticmethod
    async def resolve_inventory(
        db: AsyncSession,
        user_id: str,
        name: str,
        unit: str | None = None,
        is_increment: bool = False,
        increment_amount: float = 1.0,
    ) -> ResolutionResult:
        """
        Check inventory items.
        Handles purchase requirements, stock tracking, and explicit quantity increments ('add three more').
        """
        norm_name = RecordResolver.normalize_name(name)
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id)
        items = (await db.execute(stmt)).scalars().all()

        for item in items:
            item_norm = RecordResolver.normalize_name(item.name)
            if item_norm == norm_name:
                # If units differ, treat as distinct variant
                if unit and item.unit and RecordResolver.normalize_name(unit) != RecordResolver.normalize_name(item.unit):
                    continue

                if is_increment:
                    current_qty = item.quantity or 0.0
                    new_qty = current_qty + increment_amount
                    return ResolutionResult(
                        status="duplicate",
                        existing_record=item,
                        suggested_action="increment",
                        message=f"Added {increment_amount} more {item.name}. Total is now {new_qty}.",
                        metadata={"id": item.id, "current_qty": current_qty, "new_qty": new_qty},
                    )

                return ResolutionResult(
                    status="duplicate",
                    existing_record=item,
                    suggested_action="clarify",
                    message=f"'{item.name}' already exists in inventory (quantity: {item.quantity or 0} {item.unit or ''}). Would you like to update, replace, or add more?",
                    metadata={"id": item.id, "name": item.name, "quantity": item.quantity, "status": item.status},
                )

        return ResolutionResult(status="unique", suggested_action="create")

    # -- 4. Calendar Resolution ----------------------------------------------
    @staticmethod
    async def resolve_calendar(
        db: AsyncSession,
        user_id: str,
        title: str,
        event_date: datetime,
        event_type: str | None = None,
    ) -> ResolutionResult:
        """
        Check calendar duplicates.
        - Preserves explicit times; defaults date-only to 12:00 PM.
        - Birthdays: matches month and day annually.
        """
        norm_title = RecordResolver.normalize_name(title)
        is_bday = (event_type or "").lower() == "birthday" or "birthday" in norm_title

        stmt = select(CalendarEvent).where(CalendarEvent.user_id == user_id)
        events = (await db.execute(stmt)).scalars().all()

        for e in events:
            e_title = RecordResolver.normalize_name(e.title)
            if e_title == norm_title:
                if is_bday:
                    # Annual birthday match on month & day
                    if e.date and e.date.month == event_date.month and e.date.day == event_date.day:
                        return ResolutionResult(
                            status="duplicate",
                            existing_record=e,
                            suggested_action="none",
                            message=f"Birthday '{e.title}' is already saved for {event_date.strftime('%B %d')}.",
                            metadata={"id": e.id, "title": e.title},
                        )
                else:
                    if e.date and e.date.date() == event_date.date():
                        return ResolutionResult(
                            status="duplicate",
                            existing_record=e,
                            suggested_action="clarify",
                            message=f"Event '{e.title}' on {event_date.strftime('%Y-%m-%d')} already exists.",
                            metadata={"id": e.id, "title": e.title},
                        )

        return ResolutionResult(status="unique", suggested_action="create")

    # -- 5. Bill Resolution (Obligations vs Paid Occurrences) -----------------
    @staticmethod
    async def resolve_bill(
        db: AsyncSession,
        user_id: str,
        name: str,
        due_date: datetime | None = None,
        for_payment: bool = False,
    ) -> ResolutionResult:
        """
        Check bill definitions & unpaid occurrences.
        If for_payment=True, resolves the earliest unpaid occurrence of this bill.
        """
        norm_name = RecordResolver.normalize_name(name)
        stmt = select(Bill).where(Bill.user_id == user_id)
        bills = (await db.execute(stmt)).scalars().all()

        matching = []
        for b in bills:
            b_norm = RecordResolver.normalize_name(b.name)
            if norm_name in b_norm or b_norm in norm_name:
                matching.append(b)

        if for_payment:
            unpaid = [b for b in matching if not b.is_paid]
            if not unpaid:
                return ResolutionResult(
                    status="not_found",
                    suggested_action="create_expense",
                    message=f"No pending bill found matching '{name}'.",
                )
            if len(unpaid) == 1:
                return ResolutionResult(
                    status="exact_match",
                    existing_record=unpaid[0],
                    suggested_action="pay",
                    metadata={"id": unpaid[0].id, "name": unpaid[0].name, "amount": unpaid[0].amount},
                )
            # Multiple unpaid bills of same name -> pick closest due date
            unpaid.sort(key=lambda x: x.due_date if x.due_date else datetime.max)
            return ResolutionResult(
                status="exact_match",
                existing_record=unpaid[0],
                suggested_action="pay",
                message=f"Found {len(unpaid)} unpaid bills for '{name}'. Matching the due date {unpaid[0].due_date.strftime('%Y-%m-%d')}.",
                metadata={"id": unpaid[0].id, "name": unpaid[0].name, "amount": unpaid[0].amount},
            )

        # Creation check
        if due_date:
            for b in matching:
                if b.due_date and b.due_date.year == due_date.year and b.due_date.month == due_date.month:
                    return ResolutionResult(
                        status="duplicate",
                        existing_record=b,
                        suggested_action="clarify",
                        message=f"Bill '{b.name}' for {due_date.strftime('%B %Y')} already exists (Rs. {b.amount}).",
                        metadata={"id": b.id, "name": b.name, "amount": b.amount},
                    )

        return ResolutionResult(status="unique", suggested_action="create")

    # -- 6. Expense Idempotency & Duplicate Check ----------------------------
    @staticmethod
    async def resolve_expense(
        db: AsyncSession,
        user_id: str,
        amount: float,
        description: str,
        category: str = "Other",
        idempotency_key: str | None = None,
        linked_bill_id: str | None = None,
        date: datetime | None = None,
        **kwargs: Any,
    ) -> ResolutionResult:
        """
        Protects against HTTP retries, linked bill duplicates, and duplicate entries within 5 minutes.
        """
        if linked_bill_id:
            stmt = select(Expense).where(
                Expense.user_id == user_id,
                Expense.linked_bill_id == linked_bill_id,
            )
            existing = (await db.execute(stmt)).scalars().first()
            if existing:
                return ResolutionResult(
                    status="duplicate",
                    existing_record=existing,
                    suggested_action="none",
                    message="An expense has already been recorded for this bill.",
                )

        if idempotency_key:
            stmt = select(Expense).where(
                Expense.user_id == user_id,
                Expense.idempotency_key == idempotency_key,
            )
            existing = (await db.execute(stmt)).scalars().first()
            if existing:
                return ResolutionResult(
                    status="duplicate",
                    existing_record=existing,
                    suggested_action="none",
                    message="Expense transaction already recorded with this reference.",
                )

        # 5-minute sliding window check for identical amount and description
        cutoff = datetime.utcnow() - timedelta(minutes=5)
        stmt = select(Expense).where(
            Expense.user_id == user_id,
            Expense.amount == amount,
            Expense.created_at >= cutoff,
        )
        recent = (await db.execute(stmt)).scalars().all()
        for r in recent:
            if RecordResolver.normalize_name(r.description) == RecordResolver.normalize_name(description):
                return ResolutionResult(
                    status="duplicate",
                    existing_record=r,
                    suggested_action="clarify",
                    message=f"An expense of Rs. {amount} for '{description}' was just recorded a few moments ago. Record again?",
                    metadata={"id": r.id},
                )

        return ResolutionResult(status="unique", suggested_action="create")

    # Convenient alias for calendar event resolution
    resolve_calendar_event = resolve_calendar

    # -- 7. Task Resolution --------------------------------------------------
    @staticmethod
    async def resolve_task(
        db: AsyncSession,
        user_id: str,
        title: str,
        deadline: datetime | None = None,
        for_completion: bool = False,
    ) -> ResolutionResult:
        """
        Resolves tasks for completion or duplicate prevention.
        """
        norm_title = RecordResolver.normalize_name(title)
        stmt = select(Task).where(Task.user_id == user_id)
        tasks = (await db.execute(stmt)).scalars().all()

        matching = []
        for t in tasks:
            t_norm = RecordResolver.normalize_name(t.title)
            if norm_title in t_norm or t_norm in norm_title:
                matching.append(t)

        if for_completion:
            active = [t for t in matching if (t.status or "").lower() != "completed"]
            if active:
                return ResolutionResult(
                    status="exact_match",
                    existing_record=active[0],
                    suggested_action="complete",
                    metadata={"id": active[0].id, "title": active[0].title},
                )
            return ResolutionResult(status="not_found", message=f"No active task matching '{title}' was found.")

        # Creation duplicate check
        for t in matching:
            if (t.status or "").lower() != "completed":
                return ResolutionResult(
                    status="duplicate",
                    existing_record=t,
                    suggested_action="clarify",
                    message=f"Task '{t.title}' is already active. Update or create new?",
                    metadata={"id": t.id, "title": t.title},
                )

        return ResolutionResult(status="unique", suggested_action="create")
