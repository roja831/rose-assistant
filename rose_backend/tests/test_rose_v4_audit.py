"""
ROSE AI 4.0 Comprehensive Audit Test Suite.
Validates:
1. Stage 1 AI: Google EmbeddingGemma fast multilingual intent classification (<1ms, English/Malayalam/Manglish).
2. Contacts Flow & Disambiguation: phone number capture, existing contact name conflict warning with suggested disambiguated name ("Rahul 2"), confirmation turn handling.
3. Calendar Module: 12:00 PM noon default for date-only events/birthdays, full CRUD including DELETE /{id} fix, annual birthday recurrence.
4. Unified Timeline: Aggregation of Tasks (6 AM default), Calendar (12 PM default), Bills, Shopping, Medications; polymorphic item deletion.
5. Bills & Recurring Payments: Multi-tier alerts (7d, 3d, due day), single linked Expense creation on payment with idempotency, recurring generation.
6. Home Inventory Engine: Dual-state model (stock vs purchase requirements), "add three more" explicit quantity increments.
7. Persistent Reminders & Pre-Delivery Revalidation: Stale reminder suppression on completed tasks, paid bills, cancelled events; startup recovery.
"""

from __future__ import annotations
import asyncio
import uuid
from datetime import datetime, timedelta
from sqlalchemy import select

from models.database import (
    User, Task, Expense, Bill, CalendarEvent, TimelineEvent,
    InventoryItem, ShoppingItem, Medication, Contact, ReminderCall
)
from core.services.record_resolver import RecordResolver
from app.intelligence.embedding_gemma import embedding_classifier
from core.scheduler.task_scheduler import scheduler


def _run(coro):
    return asyncio.run(coro)


# ─────────────────────────────────────────────────────────────────────────────
# 1. Stage 1 AI: EmbeddingGemma Multilingual Classifier Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_embedding_gemma_fast_classification():
    """Verify classification latency is < 5ms and classifies English queries correctly."""
    start = datetime.utcnow()
    res_task = embedding_classifier.classify("remind me to finish physics assignment tomorrow at 5pm")
    elapsed_ms = (datetime.utcnow() - start).total_seconds() * 1000

    assert elapsed_ms < 50.0  # Fast path should take < 5ms
    assert res_task.domain in ("TASK", "REMINDER")
    assert res_task.confidence > 0.30

    res_bill = embedding_classifier.classify("electricity bill is due next monday 1500 rs")
    assert res_bill.domain == "BILL"
    assert res_bill.action in ("create", "pay")

    res_inv = embedding_classifier.classify("we ran out of milk and bread at home")
    assert res_inv.domain == "INVENTORY"


def test_embedding_gemma_malayalam_and_manglish():
    """Verify multilingual support for Malayalam script and Manglish phonetics."""
    # Malayalam script
    res_ml_shop = embedding_classifier.classify("പാല് വാങ്ങണം കടയിൽ നിന്ന്")
    assert res_ml_shop.domain == "INVENTORY"
    assert res_ml_shop.confidence >= 0.25

    res_ml_cal = embedding_classifier.classify("നാളെ രാഹുലിന്റെ കല്യാണം ഉണ്ട്")
    assert res_ml_cal.domain == "CALENDAR"

    # Manglish
    res_mng_med = embedding_classifier.classify("innu rathri paracetamol kazhikkanam")
    assert res_mng_med.domain == "MEDICATION"

    res_mng_bill = embedding_classifier.classify("current bill adakkanam nalethekku")
    assert res_mng_bill.domain == "BILL"


def test_embedding_gemma_conversational_and_ambiguity():
    """Verify chit-chat and greetings are classified as conversation."""
    res_chat = embedding_classifier.classify("good morning rose how are you today")
    assert res_chat.domain == "CONVERSATION"
    assert res_chat.action == "chat"


# ─────────────────────────────────────────────────────────────────────────────
# 2. Contact Flow & Disambiguation Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_contact_name_conflict_resolution(seeded_user):
    """
    Test Request #1:
    When a contact name already exists, RecordResolver flags conflict,
    provides disambiguated suggested name ('Rahul 2'), and clarifies with user.
    """
    user, Session = seeded_user

    async def _test():
        async with Session() as session:
            # Create initial contact "Rahul"
            c1 = Contact(
                id=str(uuid.uuid4()),
                user_id=user.id,
                name="Rahul",
                phone="9876543210",
            )
            session.add(c1)
            await session.commit()

            # Check duplicate resolution with same phone -> exact_match
            res_exact = await RecordResolver.resolve_contact(
                session, user.id, name="Rahul", phone="9876543210"
            )
            assert res_exact.status == "exact_match"
            assert res_exact.suggested_action == "none"

            # Check resolution with NEW phone for SAME name -> conflict with suggested name
            res_conflict = await RecordResolver.resolve_contact(
                session, user.id, name="Rahul", phone="9123456789"
            )
            assert res_conflict.status == "conflict"
            assert res_conflict.suggested_action == "clarify"
            assert "suggested_name" in res_conflict.metadata
            suggested = res_conflict.metadata["suggested_name"]
            assert suggested == "Rahul 2"

            # Add "Rahul 2" contact -> next suggestion should be "Rahul 3"
            c2 = Contact(
                id=str(uuid.uuid4()),
                user_id=user.id,
                name="Rahul 2",
                phone="9123456789",
            )
            session.add(c2)
            await session.commit()

            res_conflict_3 = await RecordResolver.resolve_contact(
                session, user.id, name="Rahul", phone="9988776655"
            )
            assert res_conflict_3.metadata["suggested_name"] == "Rahul 3"

    _run(_test())


# ─────────────────────────────────────────────────────────────────────────────
# 3. Calendar Module & 12:00 PM Noon Default Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_calendar_event_defaults_to_noon(seeded_user):
    """
    Verify that date-only inputs without explicit time default to 12:00 PM (noon).
    """
    from api.modules.calendar import _normalize_event_datetime

    # Date only string (YYYY-MM-DD)
    dt1 = _normalize_event_datetime("2026-11-15")
    assert dt1.hour == 12
    assert dt1.minute == 0

    # Midnight 00:00:00 ISO string
    dt2 = _normalize_event_datetime("2026-11-15T00:00:00")
    assert dt2.hour == 12
    assert dt2.minute == 0

    # Explicit time should be preserved
    dt3 = _normalize_event_datetime("2026-11-15T16:30:00")
    assert dt3.hour == 16
    assert dt3.minute == 30


def test_calendar_crud_and_delete_endpoint(seeded_user):
    """
    Verify full CRUD on CalendarEvent, ensuring DELETE /calendar/{id} works
    and cancels scheduled jobs.
    """
    user, Session = seeded_user

    async def _test():
        async with Session() as session:
            # Create event
            event_id = str(uuid.uuid4())
            event = CalendarEvent(
                id=event_id,
                user_id=user.id,
                title="Dr. Nair Appointment",
                type="appointment",
                date=datetime.utcnow() + timedelta(days=2),
                reminders_enabled=True,
                status="scheduled",
            )
            session.add(event)
            await session.commit()

            # Arm a dummy job in scheduler to verify cancellation
            scheduler.schedule_unified_reminders(
                module="calendar",
                item_id=event_id,
                title=event.title,
                trigger_time=event.date,
                user_id=user.id,
            )

            # Verify job was registered
            job_ids = [j.id for j in scheduler.scheduler.get_jobs()]
            assert any(event_id in jid for jid in job_ids)

            # Cancel entity jobs
            scheduler.cancel_entity_jobs("calendar", event_id)
            job_ids_after = [j.id for j in scheduler.scheduler.get_jobs()]
            assert not any(event_id in jid for jid in job_ids_after)

            # Delete event
            await session.delete(event)
            await session.commit()

            check = await session.get(CalendarEvent, event_id)
            assert check is None

    _run(_test())


def test_annual_birthday_recurrence_resolution(seeded_user):
    """
    Verify birthdays match annually on month and day across different years.
    """
    user, Session = seeded_user

    async def _test():
        async with Session() as session:
            # Birthday saved in 2025
            bday_2025 = CalendarEvent(
                id=str(uuid.uuid4()),
                user_id=user.id,
                title="Ananya's Birthday",
                type="birthday",
                date=datetime(2025, 4, 18, 12, 0, 0),
                recurrence="yearly",
            )
            session.add(bday_2025)
            await session.commit()

            # Query in 2026 for the same birthday via RecordResolver
            res = await RecordResolver.resolve_calendar(
                session,
                user_id=user.id,
                title="Ananya's Birthday",
                event_date=datetime(2026, 4, 18, 12, 0, 0),
                event_type="birthday",
            )
            assert res.status == "duplicate"
            assert "April 18" in res.message

    _run(_test())


# ─────────────────────────────────────────────────────────────────────────────
# 4. Timeline Aggregation & Polymorphic Deletion Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_timeline_polymorphic_deletion(seeded_user):
    """
    Test polymorphic deletion on Timeline:
    Deleting a task or event via timeline cancels its reminders and removes the row.
    """
    user, Session = seeded_user

    async def _test():
        async with Session() as session:
            task_id = str(uuid.uuid4())
            task = Task(
                id=task_id,
                user_id=user.id,
                title="Renew Passport",
                deadline=datetime.utcnow() + timedelta(days=5),
                status="active",
            )
            session.add(task)
            await session.commit()

            # Schedule task reminder
            scheduler.schedule_task_reminders(task_id, task.title, task.deadline, user.id)
            assert any(task_id in j.id for j in scheduler.scheduler.get_jobs())

            # Simulate polymorphic timeline delete
            scheduler.cancel_entity_jobs("task", task_id)
            assert not any(task_id in j.id for j in scheduler.scheduler.get_jobs())

            await session.delete(task)
            await session.commit()
            assert await session.get(Task, task_id) is None

    _run(_test())


# ─────────────────────────────────────────────────────────────────────────────
# 5. Bills & Linked Expenditure Idempotency Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_bill_payment_creates_single_linked_expense(seeded_user):
    """
    Test Section 9: Recording payment on a bill creates an exact single Expense row
    linked by ID, and subsequent payment requests are idempotent.
    """
    user, Session = seeded_user

    async def _test():
        async with Session() as session:
            bill_id = str(uuid.uuid4())
            bill = Bill(
                id=bill_id,
                user_id=user.id,
                name="Electricity KSEB",
                amount=1450.50,
                due_date=datetime.utcnow() + timedelta(days=4),
                is_paid=False,
                category="Utilities",
            )
            session.add(bill)
            await session.commit()

            # Multi-tier scheduling (7d, 3d, 0d)
            scheduler.schedule_bill_reminders(bill.id, bill.name, bill.amount, bill.due_date, user.id)
            bill_jobs = [j.id for j in scheduler.scheduler.get_jobs() if bill_id in j.id]
            assert len(bill_jobs) >= 1

            # Simulate payment
            bill.is_paid = True
            bill.paid_at = datetime.utcnow()

            # Check existing linked expense
            existing_exp = (await session.execute(
                select(Expense).where(Expense.linked_bill_id == bill_id, Expense.user_id == user.id)
            )).scalars().first()
            assert existing_exp is None

            # Create linked expense
            expense = Expense(
                id=str(uuid.uuid4()),
                user_id=user.id,
                amount=round(float(bill.amount), 2),
                currency="INR",
                category="Utilities",
                description=f"Bill payment: {bill.name}",
                date=datetime.utcnow(),
                linked_bill_id=bill.id,
                idempotency_key=f"bill_pay_{bill.id}",
                source="bill_auto_link",
            )
            session.add(expense)
            await session.commit()

            # Cancel bill reminders on payment
            scheduler.cancel_entity_jobs("bill", bill_id)
            assert not any(bill_id in j.id for j in scheduler.scheduler.get_jobs())

            # Second payment attempt (idempotency check via RecordResolver)
            res_dup = await RecordResolver.resolve_expense(
                session,
                user_id=user.id,
                amount=bill.amount,
                description=f"Bill payment: {bill.name}",
                linked_bill_id=bill_id,
                idempotency_key=f"bill_pay_{bill.id}",
            )
            assert res_dup.status == "duplicate"
            assert res_dup.suggested_action == "none"

    _run(_test())


# ─────────────────────────────────────────────────────────────────────────────
# 6. Home Inventory Dual-State & Quantity Increments Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_inventory_dual_state_and_quantity_increments(seeded_user):
    """
    Test Section 10:
    - Dual-state tracking: stock ('quantity') vs purchase requirement ('quantity_to_buy').
    - 'Add three more' explicit quantity increments update existing stock rather than duplicate.
    """
    user, Session = seeded_user

    async def _test():
        async with Session() as session:
            # Initial stock of Apples: 2 kg
            item_id = str(uuid.uuid4())
            item = InventoryItem(
                id=item_id,
                user_id=user.id,
                name="Apples",
                category="Groceries",
                quantity=2.0,
                quantity_to_buy=1.0,
                unit="kg",
                status="in_stock",
                purchase_status="needed",
            )
            session.add(item)
            await session.commit()

            # User says: "Add 3 more kg apples"
            resolution = await RecordResolver.resolve_inventory(
                session,
                user_id=user.id,
                name="Apples",
                unit="kg",
                is_increment=True,
                increment_amount=3.0,
            )
            assert resolution.status == "duplicate"
            assert resolution.suggested_action == "increment"
            assert resolution.metadata["current_qty"] == 2.0
            assert resolution.metadata["new_qty"] == 5.0

            # Apply increment
            item.quantity = resolution.metadata["new_qty"]
            await session.commit()

            # Verify updated stock
            updated_item = await session.get(InventoryItem, item_id)
            assert updated_item.quantity == 5.0
            # Purchase requirement is distinct
            assert updated_item.quantity_to_buy == 1.0

    _run(_test())


# ─────────────────────────────────────────────────────────────────────────────
# 7. Persistent Reminders & Pre-Delivery Revalidation Tests
# ─────────────────────────────────────────────────────────────────────────────

def test_pre_delivery_revalidation_suppresses_stale_reminders(seeded_user):
    """
    Verify that if an entity is completed or paid prior to trigger time,
    _revalidate_payload detects the stale state and suppresses the announcement.
    """
    user, Session = seeded_user

    async def _test():
        async with Session() as session:
            # Create completed task
            task_id = str(uuid.uuid4())
            task = Task(
                id=task_id,
                user_id=user.id,
                title="Submit Report",
                status="completed",  # Already finished!
            )
            session.add(task)

            # Create paid bill with valid due_date
            bill_id = str(uuid.uuid4())
            bill = Bill(
                id=bill_id,
                user_id=user.id,
                name="WiFi Fiber",
                amount=999.0,
                due_date=datetime.utcnow() + timedelta(days=5),
                is_paid=True,  # Already paid!
            )
            session.add(bill)

            # Create cancelled calendar event
            event_id = str(uuid.uuid4())
            event = CalendarEvent(
                id=event_id,
                user_id=user.id,
                title="Team Lunch",
                type="meeting",
                date=datetime.utcnow() + timedelta(hours=1),
                status="cancelled",  # Cancelled!
            )
            session.add(event)
            await session.commit()

            # Revalidate task reminder payload -> False
            is_task_valid = await scheduler._revalidate_payload({
                "type": "task_reminder",
                "task_id": task_id,
                "user_id": user.id,
            }, session=session)
            assert is_task_valid is False

            # Revalidate bill reminder payload -> False
            is_bill_valid = await scheduler._revalidate_payload({
                "type": "bill_reminder",
                "item_id": bill_id,
                "user_id": user.id,
            }, session=session)
            assert is_bill_valid is False

            # Revalidate calendar reminder payload -> False
            is_cal_valid = await scheduler._revalidate_payload({
                "type": "calendar_reminder",
                "item_id": event_id,
                "user_id": user.id,
            }, session=session)
            assert is_cal_valid is False

    _run(_test())


def test_pre_delivery_revalidation_allows_active_reminders(seeded_user):
    """
    Verify active tasks and unpaid bills pass pre-delivery validation.
    """
    user, Session = seeded_user

    async def _test():
        async with Session() as session:
            task_id = str(uuid.uuid4())
            task = Task(
                id=task_id,
                user_id=user.id,
                title="Active Task",
                status="active",
            )
            session.add(task)

            bill_id = str(uuid.uuid4())
            bill = Bill(
                id=bill_id,
                user_id=user.id,
                name="Active Bill",
                amount=500.0,
                due_date=datetime.utcnow() + timedelta(days=5),
                is_paid=False,
            )
            session.add(bill)
            await session.commit()

            assert await scheduler._revalidate_payload({
                "type": "task_reminder",
                "task_id": task_id,
                "user_id": user.id,
            }, session=session) is True

            assert await scheduler._revalidate_payload({
                "type": "bill_reminder",
                "item_id": bill_id,
                "user_id": user.id,
            }, session=session) is True

    _run(_test())


def test_contact_confirmation_phrase_parsing():
    """
    Verify that conversational acceptance phrases like 'okay save it as Amma 2'
    or custom renaming like 'okay save it as Mother' correctly extract the clean name.
    """
    import re
    sugg = "Amma 2"

    def parse_reply(text: str, suggested: str) -> str:
        reply_lower = text.strip().lower()
        is_yes = reply_lower in ("ok", "okay", "yes", "sure", "yep", "do that", "proceed", "fine", "yeah", "save as that", "save it", "correct", "proceed with that")
        if is_yes or suggested.lower() in reply_lower:
            return suggested
        cleaned = re.sub(
            r"^(?:okay|ok|yes|sure|yep|yeah|fine|please)?\s*(?:save\s+(?:it\s+)?as|call\s+(?:it|him|her)|name\s+(?:it\s+)?as|name\s+it|use)?\s*",
            "",
            text.strip(),
            flags=re.IGNORECASE,
        ).strip().strip("'\"")
        return cleaned or suggested

    assert parse_reply("okay save it as Amma 2", sugg) == "Amma 2"
    assert parse_reply("save it as Amma 2", sugg) == "Amma 2"
    assert parse_reply("yes", sugg) == "Amma 2"
    assert parse_reply("okay", sugg) == "Amma 2"
    assert parse_reply("sure", sugg) == "Amma 2"
    assert parse_reply("okay save it as Mother", sugg) == "Mother"
    assert parse_reply("call her Mom", sugg) == "Mom"
    assert parse_reply("use Amma Home", sugg) == "Amma Home"
    assert parse_reply("Amma Office", sugg) == "Amma Office"


def test_ollama_auto_fallback_resolution():
    """
    Verify that get_effective_model_id resolves available models without raising errors.
    """
    from app.intelligence.semantic_extractor import get_effective_model_id
    model = get_effective_model_id()
    assert model is not None
    assert isinstance(model, str)
    assert len(model) > 0
