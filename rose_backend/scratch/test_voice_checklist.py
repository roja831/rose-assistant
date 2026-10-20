import asyncio
import os
import sys
from datetime import datetime, timedelta

# Ensure python path includes rose_backend
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("ROSE_SECRET_KEY", "test-secret-key-12345678901234567890")

from models.database import AsyncSessionLocal
from models.database import User, Task, Medication, MedicationLog, Bill, CalendarEvent, Reminder, TimelineEvent
from sqlalchemy import select, delete

async def test_checklist():
    async with AsyncSessionLocal() as db:
        # Get or create test user
        user = (await db.execute(select(User).limit(1))).scalars().first()
        if not user:
            print("No user found in database.")
            return
        
        print(f"Testing with user: {user.username} ({user.id})")
        
        # Clean up any previous test items
        await db.execute(delete(Task).where(Task.id == "test-task-1"))
        await db.execute(delete(Medication).where(Medication.id == "test-med-1"))
        await db.execute(delete(Bill).where(Bill.id.in_(["test-bill-1", "test-bill-2"])))
        await db.execute(delete(CalendarEvent).where(CalendarEvent.id == "test-cal-1"))
        await db.execute(delete(TimelineEvent).where(TimelineEvent.id == "test-habit-1"))
        await db.commit()

        # Insert test items
        now = datetime.utcnow()
        task = Task(
            id="test-task-1",
            user_id=user.id,
            title="Test Checklist Task",
            priority="high",
            status="pending",
            deadline=now + timedelta(days=1),
        )
        med = Medication(
            id="test-med-1",
            user_id=user.id,
            name="Test Checklist Vitamin",
            dosage="1 tablet",
            time="09:00",
            frequency="daily",
            notifications_enabled=True,
        )
        bill_soon = Bill(
            id="test-bill-1",
            user_id=user.id,
            name="Test Checklist Bill",
            amount=500.0,
            due_date=now + timedelta(days=3), # Within 7 days
            is_paid=False,
        )
        bill_far = Bill(
            id="test-bill-2",
            user_id=user.id,
            name="Test Checklist Far Bill",
            amount=1500.0,
            due_date=now + timedelta(days=15), # Beyond 7 days -> should NOT appear in check-in
            is_paid=False,
        )
        bday_soon = CalendarEvent(
            id="test-cal-1",
            user_id=user.id,
            title="Test Checklist Birthday",
            type="birthday",
            date=now + timedelta(days=1), # Within 2 days
            status="scheduled",
        )
        habit = TimelineEvent(
            id="test-habit-1",
            user_id=user.id,
            title="Test Habit Drinking Water",
            type="routine",
            recurrence="daily",
            start_time=now + timedelta(hours=1),
            status="scheduled",
        )

        db.add_all([task, med, bill_soon, bill_far, bday_soon, habit])
        await db.commit()

        # Test GET /api/voice/call-checklist for check_in
        from api.voice import get_call_checklist, complete_checklist_item
        
        check_in_res = await get_call_checklist(
            call_type="check_in",
            item_id=None,
            title=None,
            user=user,
            db=db,
        )
        print("\n--- CHECK-IN RESULT ---")
        print(f"Speech Script: {check_in_res['speech_script']}")
        items = check_in_res["items"]
        item_titles = [it["title"] for it in items]
        print(f"Items returned ({len(items)}): {item_titles}")
        
        # Assertions for check-in:
        assert "Test Checklist Task" in item_titles, "Task should be in check-in"
        assert "Test Checklist Vitamin" in item_titles, "Medication should be in check-in"
        assert "Test Checklist Bill" in item_titles, "Bill due in 3 days should be in check-in"
        assert "Test Checklist Far Bill" not in item_titles, "Bill due in 15 days must NOT be in check-in"
        assert "Test Checklist Birthday" in item_titles, "Birthday in 1 day should be in check-in"
        assert "Test Habit Drinking Water" not in item_titles, "Habits must NOT be in check-in calls per specification!"
        print("ALL CHECK-IN FILTERING ASSERTIONS PASSED!")

        # Test GET /api/voice/call-checklist for reminder (Habits ARE allowed in reminder)
        reminder_res = await get_call_checklist(
            call_type="reminder",
            item_id="test-habit-1",
            title="Drink Water",
            user=user,
            db=db,
        )
        print("\n--- REMINDER RESULT FOR HABIT ---")
        rem_items = [it["title"] for it in reminder_res["items"]]
        print(f"Reminder items: {rem_items}")
        assert "Test Habit Drinking Water" in rem_items, "Habits ARE allowed in reminder calls!"
        print("HABIT REMINDER ASSERTION PASSED!")

        # Test POST /api/voice/complete-item
        comp_res = await complete_checklist_item(
            {"id": "test-task-1", "source": "task"},
            user=user,
            db=db,
        )
        print("\n--- TASK COMPLETION RESULT ---")
        print(comp_res)
        assert comp_res["ok"] is True

        # Verify task is now completed in DB
        updated_task = await db.get(Task, "test-task-1")
        assert updated_task.status == "completed", "Task status must be 'completed'"
        print("TASK COMPLETION VERIFIED IN DB!")

        # Clean up test data
        await db.execute(delete(Task).where(Task.id == "test-task-1"))
        await db.execute(delete(Medication).where(Medication.id == "test-med-1"))
        await db.execute(delete(Bill).where(Bill.id.in_(["test-bill-1", "test-bill-2"])))
        await db.execute(delete(CalendarEvent).where(CalendarEvent.id == "test-cal-1"))
        await db.execute(delete(TimelineEvent).where(TimelineEvent.id == "test-habit-1"))
        await db.commit()
        print("\nALL VERIFICATION TESTS COMPLETED SUCCESSFULLY!")

if __name__ == "__main__":
    asyncio.run(test_checklist())
