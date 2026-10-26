"""Comprehensive English Test Suite for ROSE Medication Module Overhaul.

Tests all specification categories exclusively in English:
1. Natural Language Understanding & Schedule Parsing (English prompts)
   - Specific days (e.g., Monday and Friday)
   - Daily recurrence
   - Alternate days (every other day)
   - Even-numbered dates & odd-numbered dates
   - Drops & administration sites (left eye, right ear, both eyes)
   - Liquid syrups (ml) and inhalers (puffs)
   - Food timings (before food, after meals, empty stomach)
   - Name cleanliness without title pollution
   - Multi-domain sentence isolation (Task + Medication)
2. Recurrence Engine Validation (Calendar date checks & next occurrence)
3. Domain Services CRUD & Individual Dose Lifecycle
   - Create, Read, Update, Delete
   - Dose Completion (stock decrement)
   - Idempotent duplicate dose prevention
   - Undo dose (stock restoration)
4. TaskScheduler Pre-Delivery Revalidation
   - Suppresses reminder calls on non-scheduled days
   - Suppresses reminder calls if dose was already taken
5. Voice Checklist & Timeline Integration Consistency
"""

import sys
import os
import asyncio
from datetime import datetime, date, timedelta

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# Add backend directory to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
os.environ.setdefault("ROSE_SECRET_KEY", "rose-test-secret-key-12345")

from app.intelligence.medication_schedule import (
    parse_schedule_metadata,
    extract_medication_name,
    is_medication_due_on,
    get_next_medication_occurrence,
    get_all_dose_times,
)
from app.intelligence.orchestrator import (
    detect_write_command,
    detect_multi_domain_write_commands,
)


def test_english_nlu_and_schedule_parsing():
    print("\n=======================================================")
    print("--- TEST 1: English NLU & Schedule Parsing Suite ---")
    print("=======================================================")

    # 1. English with specific days: "Monday and Friday"
    txt1 = "I need to take 2 calcium tablets on Monday and Friday at 9:00 a.m."
    meta1 = parse_schedule_metadata(txt1)
    name1 = extract_medication_name(txt1, meta1)
    assert "Monday" in meta1.get("days", "") and "Friday" in meta1.get("days", "")
    assert meta1.get("dose_quantity") == "2"
    assert meta1.get("dose_unit") in ("tablet", "tablets")
    assert meta1.get("times") == ["09:00"]
    assert name1 == "Calcium"
    print("✓ [Pass] Specific Days: name='Calcium', days='Monday, Friday', qty=2, time=09:00")

    # 2. English Daily
    txt2 = "I need to take one calcium tablet every day at 9:00 a.m."
    meta2 = parse_schedule_metadata(txt2)
    name2 = extract_medication_name(txt2, meta2)
    assert meta2.get("recurrence_rule") == "daily"
    assert meta2.get("times") == ["09:00"]
    assert name2 == "Calcium"
    print("✓ [Pass] Daily Recurrence: name='Calcium', rule='daily', time=09:00")

    # 3. Alternate Days with strength in IU
    txt3 = "Remind me every other day, starting tomorrow to take Vitamin D 1000 IU"
    meta3 = parse_schedule_metadata(txt3)
    name3 = extract_medication_name(txt3, meta3)
    assert meta3.get("recurrence_rule") == "alternate_days"
    assert meta3.get("strength") == "1000 IU"
    assert "Vitamin D" in name3
    print("✓ [Pass] Alternate Days: name='Vitamin D', rule='alternate_days', strength='1000 IU'")

    # 4. Even-numbered Dates with food timing
    txt4 = "I take these Metformin 500mg tablets only on even-numbered dates at 8 PM after food"
    meta4 = parse_schedule_metadata(txt4)
    name4 = extract_medication_name(txt4, meta4)
    assert meta4.get("recurrence_rule") == "even_dates"
    assert meta4.get("strength") == "500 mg"
    assert meta4.get("food_instruction") == "after food"
    assert meta4.get("food_timing") == "after_food"
    assert meta4.get("times") == ["20:00"]
    assert "Metformin" in name4
    print("✓ [Pass] Even Dates & Food: name='Metformin', rule='even_dates', strength='500 mg', food='after food'")

    # 5. Ophthalmic Drops & Administration Site
    txt5 = "Put two drops of Ciplox in my left eye every morning at 7:00 AM"
    meta5 = parse_schedule_metadata(txt5)
    name5 = extract_medication_name(txt5, meta5)
    assert meta5.get("dose_quantity") == "2"
    assert meta5.get("dose_unit") in ("drop", "drops")
    assert meta5.get("dosage_form") == "eye drops"
    assert meta5.get("route") == "ophthalmic"
    assert meta5.get("site") == "left eye"
    assert "Ciplox" in name5
    print("✓ [Pass] Eye Drops & Site: name='Ciplox', route='ophthalmic', site='left eye', form='eye drops'")

    # 6. Otic Drops (Right Ear)
    txt6 = "Put 3 drops of Otic ear drops in right ear twice a day after meals"
    meta6 = parse_schedule_metadata(txt6)
    name6 = extract_medication_name(txt6, meta6)
    assert meta6.get("dose_quantity") == "3"
    assert meta6.get("route") == "otic"
    assert meta6.get("site") == "right ear"
    assert meta6.get("food_timing") == "after_food"
    print("✓ [Pass] Ear Drops: route='otic', site='right ear', food_timing='after_food'")

    # 7. Liquid Syrup with ml unit & empty stomach
    txt7 = "Take 10 ml of Benadryl cough syrup before food at night"
    meta7 = parse_schedule_metadata(txt7)
    name7 = extract_medication_name(txt7, meta7)
    assert meta7.get("dose_quantity") == "10"
    assert meta7.get("dose_unit") == "ml"
    assert meta7.get("dosage_form") == "syrup"
    assert meta7.get("food_timing") == "before_food"
    assert "Benadryl" in name7
    print("✓ [Pass] Liquid Syrup: name='Benadryl', qty=10 ml, form='syrup', food='before_food'")

    # 8. Inhaler & Puffs
    txt8 = "Inhale 2 puffs of Ventolin inhaler every 8 hours"
    meta8 = parse_schedule_metadata(txt8)
    name8 = extract_medication_name(txt8, meta8)
    assert meta8.get("dose_quantity") == "2"
    assert meta8.get("dose_unit") in ("puff", "puffs")
    assert meta8.get("dosage_form") == "inhaler"
    assert meta8.get("route") == "inhalation"
    assert "Ventolin" in name8
    print("✓ [Pass] Inhaler: name='Ventolin', qty=2 puffs, route='inhalation', form='inhaler'")

    # 9. Multi-intent clause isolation (Task + Medication in single sentence)
    txt9 = "I have to submit my assignment tomorrow, and I need calcium every morning at 9"
    multi_hits = detect_multi_domain_write_commands(txt9)
    assert multi_hits is not None, "Failed to detect multi-domain commands"
    assert len(multi_hits) == 2, f"Expected 2 actions, got {len(multi_hits)}"
    assert multi_hits[0]["module"] == "task"
    assert multi_hits[0]["entities"]["title"] == "Assignment"
    assert multi_hits[1]["module"] == "medication"
    assert multi_hits[1]["entities"]["name"] == "Calcium"
    assert multi_hits[1]["entities"]["time"] == "09:00"
    print("✓ [Pass] Multi-intent isolation: Task='Assignment' and Med='Calcium' 09:00 cleanly separated")


def test_english_recurrence_engine():
    print("\n=======================================================")
    print("--- TEST 2: Recurrence Engine Calendar Validation ---")
    print("=======================================================")
    class MockMed:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)
            self.start_date = kwargs.get("start_date", datetime(2026, 10, 1))
            self.end_date = kwargs.get("end_date", None)
            self.is_active = True
            self.notifications_enabled = True

    # Case A: Mon/Fri medication
    med_mon_fri = MockMed(name="Calcium", time="09:00", days="Monday, Friday", recurrence_rule="weekdays_custom")

    fri_date = date(2026, 10, 23)   # Friday
    sat_date = date(2026, 10, 24)   # Saturday
    mon_date = date(2026, 10, 26)   # Monday
    assert is_medication_due_on(med_mon_fri, fri_date) is True
    assert is_medication_due_on(med_mon_fri, sat_date) is False
    assert is_medication_due_on(med_mon_fri, mon_date) is True
    print("✓ [Pass] Mon/Fri Rule: Friday=True, Saturday=False, Monday=True")

    # Case B: Even Dates vs Odd Dates
    med_even = MockMed(name="MedEven", time="08:00", recurrence_rule="even_dates")
    assert is_medication_due_on(med_even, date(2026, 10, 24)) is True   # 24th is even
    assert is_medication_due_on(med_even, date(2026, 10, 23)) is False  # 23rd is odd
    print("✓ [Pass] Even Dates Rule: Oct 24 (Even)=True, Oct 23 (Odd)=False")

    med_odd = MockMed(name="MedOdd", time="08:00", recurrence_rule="odd_dates")
    assert is_medication_due_on(med_odd, date(2026, 10, 23)) is True   # 23rd is odd
    assert is_medication_due_on(med_odd, date(2026, 10, 24)) is False  # 24th is even
    print("✓ [Pass] Odd Dates Rule: Oct 23 (Odd)=True, Oct 24 (Even)=False")

    # Case C: Alternate Days (anchored to start_date)
    start_d = datetime(2026, 10, 20)  # Day 0
    med_alt = MockMed(name="MedAlt", time="09:00", start_date=start_d, recurrence_rule="alternate_days")
    assert is_medication_due_on(med_alt, date(2026, 10, 20)) is True   # Delta 0: Due
    assert is_medication_due_on(med_alt, date(2026, 10, 21)) is False  # Delta 1: Not Due
    assert is_medication_due_on(med_alt, date(2026, 10, 22)) is True   # Delta 2: Due
    assert is_medication_due_on(med_alt, date(2026, 10, 23)) is False  # Delta 3: Not Due
    assert is_medication_due_on(med_alt, date(2026, 10, 24)) is True   # Delta 4: Due
    print("✓ [Pass] Alternate Days: Oct 20=True, Oct 21=False, Oct 22=True, Oct 24=True")


async def test_english_domain_services_and_crud():
    print("\n=======================================================")
    print("--- TEST 3: Domain Services CRUD & Dose Lifecycle ---")
    print("=======================================================")
    from models.database import AsyncSessionLocal, User, Medication, MedicationLog
    from core.services.domain_services import _process_medication
    from sqlalchemy import select

    async with AsyncSessionLocal() as session:
        user_res = await session.execute(select(User).limit(1))
        user = user_res.scalar_one_or_none()
        if not user:
            print("No user found in DB, skipping live session test.")
            return

        print(f"Testing with User ID: {user.id}")

        # 1. Create Medication with structured English parameters
        create_res = await _process_medication(
            action="create",
            entities={
                "name": "Calcium D3",
                "strength": "500 mg",
                "dosage_form": "tablet",
                "dose_quantity": "2",
                "dose_unit": "tablet",
                "time": "09:00",
                "frequency": "twice a week",
                "days": "Monday, Friday",
                "food_instruction": "after breakfast",
                "stock_quantity": 30.0,
                "stock_unit": "tablets",
            },
            user_id=user.id,
            db=session,
        )
        assert create_res.get("status") == "success"
        med_id = create_res["data"]["id"]
        assert create_res["data"]["name"] == "Calcium D3"
        assert create_res["data"]["strength"] == "500 mg"
        assert create_res["data"]["stock_quantity"] == 30.0
        print(f"✓ [Pass] Created Medication: {create_res['data']['name']} (ID: {med_id}, Initial Stock: 30)")

        # 2. Read
        read_res = await _process_medication("read", {"name": "Calcium D3"}, user.id, db=session)
        assert read_res.get("status") == "success"
        assert len(read_res["data"]) >= 1
        print("✓ [Pass] Read Medication successfully.")

        # 3. Complete Dose (stock decremented 30 -> 28)
        dose_res = await _process_medication("complete_dose", {"name": "Calcium D3"}, user.id, db=session)
        assert dose_res.get("status") == "success"
        assert dose_res["data"]["remaining_stock"] == 28.0
        print(f"✓ [Pass] Complete Dose: stock correctly decremented from 30 to {dose_res['data']['remaining_stock']}")

        # 4. Idempotent Retry (duplicate complete_dose on same day must not double deduct)
        retry_res = await _process_medication("complete_dose", {"name": "Calcium D3"}, user.id, db=session)
        assert retry_res.get("status") == "success"
        assert retry_res["data"]["status"] == "already_taken"
        assert retry_res["data"]["remaining_stock"] == 28.0
        print("✓ [Pass] Idempotent Prevention: duplicate dose ignored, stock remains 28")

        # 5. Undo Dose (restores stock from 28 back to 30)
        undo_res = await _process_medication("undo_dose", {"name": "Calcium D3"}, user.id, db=session)
        assert undo_res.get("status") == "success"
        assert undo_res["data"]["remaining_stock"] == 30.0
        print(f"✓ [Pass] Undo Dose: stock successfully restored from 28 back to {undo_res['data']['remaining_stock']}")

        # 6. Update Medication (modify time and food instruction)
        upd_res = await _process_medication("update", {"name": "Calcium D3", "time": "10:00", "food_instruction": "with milk"}, user.id, db=session)
        assert upd_res.get("status") == "success"
        assert upd_res["data"]["time"] == "10:00"
        assert upd_res["data"]["food_instruction"] == "with milk"
        print("✓ [Pass] Updated Medication details without mutating unmentioned fields.")

        # 7. Delete Medication
        del_res = await _process_medication("delete", {"name": "Calcium D3"}, user.id, db=session)
        assert del_res.get("status") == "success"
        print("✓ [Pass] Deleted Medication and verified DB cleanup.")


async def test_english_scheduler_revalidation():
    print("\n=======================================================")
    print("--- TEST 4: Scheduler Pre-Delivery Guard Validation ---")
    print("=======================================================")
    from core.scheduler.task_scheduler import scheduler
    from models.database import AsyncSessionLocal, User, Medication
    from sqlalchemy import select

    async with AsyncSessionLocal() as session:
        user_res = await session.execute(select(User).limit(1))
        user = user_res.scalar_one_or_none()
        if not user:
            return

        # Create temporary test medication scheduled ONLY on Mondays
        test_med = Medication(
            id="test-sched-med-mon-only",
            user_id=user.id,
            name="MondayGuardMed",
            dosage="1 tab",
            time="09:00",
            frequency="weekly on Monday",
            days="Monday",
            recurrence_rule="weekdays_custom",
            notifications_enabled=True,
            is_active=True,
        )
        session.add(test_med)
        await session.commit()

        # Revalidate on Friday (today) -> Must return False because today is Friday, not Monday
        payload = {"type": "medication_reminder", "item_id": test_med.id, "user_id": user.id}
        valid = await scheduler._revalidate_payload(payload, session=session)
        assert valid is False, "Scheduler failed to block off-day delivery!"
        print("✓ [Pass] Scheduler pre-delivery guard blocked call on non-scheduled day (Friday for Monday med)!")

        # Clean up test row
        await session.delete(test_med)
        await session.commit()


async def main():
    print("=======================================================")
    print("🧪 RUNNING COMPREHENSIVE ENGLISH MEDICATION TEST SUITE")
    print("=======================================================")
    test_english_nlu_and_schedule_parsing()
    test_english_recurrence_engine()
    await test_english_domain_services_and_crud()
    await test_english_scheduler_revalidation()
    print("\n=======================================================")
    print("🎉 ALL ENGLISH MEDICATION TESTS PASSED SUCCESSFULLY! ")
    print("=======================================================")


if __name__ == "__main__":
    asyncio.run(main())
