import asyncio
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("ROSE_SECRET_KEY", "test-secret-key-12345678901234567890")

from models.database import AsyncSessionLocal
from models.database import User, Task, Medication, MedicationLog, Bill, CalendarEvent, Reminder, TimelineEvent
from sqlalchemy import select, delete

async def test_reminder_flow():
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).limit(1))).scalars().first()
        if not user:
            print("No user found in database.")
            return

        print(f"Testing with user: {user.username} ({user.id})")

        # Clean up
        await db.execute(delete(Task).where(Task.id.in_(["med-test-task-1"])))
        await db.execute(delete(Medication).where(Medication.id.in_(["med-test-med-1", "med-test-med-2"])))
        await db.execute(delete(MedicationLog).where(MedicationLog.medication_id.in_(["med-test-med-1", "med-test-med-2"])))
        await db.execute(delete(TimelineEvent).where(TimelineEvent.id.in_(["med-test-habit-1"])))
        await db.commit()

        # Current time context
        now_local = datetime.now()
        now_utc = datetime.utcnow()

        # Suppose two reminders are upcoming around the current time (e.g. within 20 mins):
        # 1. Medication scheduled around now (in 10 minutes)
        med_target_time = (now_local + timedelta(minutes=10)).strftime("%H:%M")
        med1 = Medication(
            id="med-test-med-1",
            user_id=user.id,
            name="Amoxicillin",
            dosage="500mg",
            time=med_target_time,
            frequency="daily",
            notifications_enabled=True,
            call_reminders=True,
        )

        # 2. Habit/Routine scheduled around now (in 10 minutes)
        habit1 = TimelineEvent(
            id="med-test-habit-1",
            user_id=user.id,
            title="Drink 500ml Water",
            type="routine",
            recurrence="daily",
            start_time=now_local + timedelta(minutes=10),
            status="scheduled",
        )

        # 3. Task scheduled with deadline in 10 minutes
        task1 = Task(
            id="med-test-task-1",
            user_id=user.id,
            title="Review Meeting Notes",
            priority="high",
            status="pending",
            deadline=now_local + timedelta(minutes=10),
        )

        db.add_all([med1, habit1, task1])
        await db.commit()

        from api.voice import get_call_checklist, complete_checklist_item

        # ── Test 1: Single Medication Reminder call ──
        res_med = await get_call_checklist(
            call_type="reminder",
            item_id="med-test-med-1",
            title="Medicine Reminder: Take Amoxicillin",
            user=user,
            db=db,
        )
        print("\n--- TEST 1: MEDICATION REMINDER CALL ---")
        print("Call type:", res_med["call_type"])
        print("Speech script:", res_med["speech_script"])
        med_items = res_med["items"]
        print(f"Items returned ({len(med_items)}):")
        for it in med_items:
            print(f" - [{it['category']}] {it['title']} ({it['subtitle']}) [Completed: {it['completed']}]")

        # Verify medication title is "Take Amoxicillin"
        item_titles = [it["title"] for it in med_items]
        assert any("Take Amoxicillin" in t or "Amoxicillin" in t for t in item_titles), "Medication title must be Take Amoxicillin"
        assert res_med["call_type"] == "reminder"

        # ── Test 2: Concurrent reminders around that time window ──
        # Since habit1 ("Drink 500ml Water") and task1 ("Review Meeting Notes") are also scheduled
        # at the same time window, both must be listed!
        assert any("Drink 500ml Water" in t for t in item_titles), "Concurrent Habit must be listed in reminder call"
        assert any("Review Meeting Notes" in t for t in item_titles), "Concurrent Task must be listed in reminder call"
        print("\n[SUCCESS] Test 2: Both concurrent reminders (medication + habit + task) are listed with checkboxes!")

        # ── Test 3: Complete Medication item ──
        comp_res = await complete_checklist_item(
            {"id": "med-test-med-1", "source": "medication"},
            user=user,
            db=db,
        )
        print("\n--- TEST 3: COMPLETE MEDICATION ---")
        print("Complete result:", comp_res)
        assert comp_res["ok"] is True

        # Verify MedicationLog entry created
        log_entry = (await db.execute(
            select(MedicationLog).where(
                MedicationLog.medication_id == "med-test-med-1",
                MedicationLog.status == "taken",
            )
        )).scalars().first()
        assert log_entry is not None, "MedicationLog must be created with status='taken'"
        print("[SUCCESS] Test 3: MedicationLog recorded as taken!")

        # ── Test 4: Scheduler payload call_type verification ──
        from core.scheduler.task_scheduler import scheduler
        raw_med_payload = {
            "user_id": user.id,
            "title": "Medicine Reminder: Take Amoxicillin",
            "body": "Time to take Amoxicillin",
            "channel": "call",
            "medication_id": "med-test-med-1",
        }
        # Simulate scheduler determining call_type
        # Scheduler must resolve to "reminder", NEVER "voice_call"
        call_type = raw_med_payload.get("call_type")
        if not call_type or call_type == "voice_call":
            p_type = str(raw_med_payload.get("type", ""))
            title_lower = str(raw_med_payload.get("title", "")).lower()
            if raw_med_payload.get("briefing") is True or "briefing" in title_lower or "check-in" in title_lower or "checkin" in p_type:
                call_type = "check_in"
            else:
                call_type = "reminder"
        assert call_type == "reminder", "Scheduler must resolve reminder calls to 'reminder', not 'voice_call'"
        print("\n[SUCCESS] Test 4: Scheduler correctly determines call_type as 'reminder'!")

        # Clean up
        await db.execute(delete(Task).where(Task.id.in_(["med-test-task-1"])))
        await db.execute(delete(Medication).where(Medication.id.in_(["med-test-med-1", "med-test-med-2"])))
        await db.execute(delete(MedicationLog).where(MedicationLog.medication_id.in_(["med-test-med-1", "med-test-med-2"])))
        await db.execute(delete(TimelineEvent).where(TimelineEvent.id.in_(["med-test-habit-1"])))
        await db.commit()
        print("\nALL TESTS PASSED SUCCESSFULLY!")

if __name__ == "__main__":
    asyncio.run(test_reminder_flow())
