import os
import sys
import asyncio
import uuid
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()
if "ROSE_SECRET_KEY" not in os.environ:
    os.environ["ROSE_SECRET_KEY"] = "test-secret-key-for-unit-tests-12345"

sys.path.insert(0, os.path.abspath("."))

from models.database import AsyncSessionLocal, User, Conversation, Message, Medication
from sqlalchemy import select, delete
from app.intelligence.orchestrator import understand
from core.services.domain_services import process_actions

async def run_dialogue_test():
    async with AsyncSessionLocal() as db:
        # 1. Setup test user and conversation
        user = (await db.execute(select(User))).scalars().first()
        if not user:
            user = User(
                id=str(uuid.uuid4()),
                email="test_user@example.com",
                name="Test Arya",
                phone="+1234567890",
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)

        user_id = user.id
        conv_id = f"test-conv-{uuid.uuid4().hex[:8]}"
        conv = Conversation(
            id=conv_id,
            user_id=user_id,
            title="Medication Test",
        )
        db.add(conv)
        # Clear existing medications for clean test environment
        await db.execute(delete(Medication).where(Medication.user_id == user_id))
        await db.commit()

        print(f"[TEST SETUP] User: {user_id}, Conv: {conv_id}")

        async def step(user_msg: str, expected_plan_action: str = None, expected_db_count: int = None):
            print(f"\n" + "=" * 60)
            print(f"USER: {user_msg!r}")
            print("=" * 60)

            # Record user message in DB
            u_msg_obj = Message(
                id=str(uuid.uuid4()),
                conversation_id=conv_id,
                role="user",
                content=user_msg,
            )
            db.add(u_msg_obj)
            await db.commit()

            # Call understand
            plans = await understand(user_id, conv_id, user_msg, db)
            print(f"[STAGE OUTPUT] Plans: {plans}")
            assert plans, f"Expected at least one action plan for {user_msg!r}"
            first_plan = plans[0]

            if expected_plan_action:
                assert first_plan.get("action") == expected_plan_action, (
                    f"Expected action={expected_plan_action!r}, got {first_plan.get('action')!r} in {first_plan}"
                )

            # Dispatch action
            res = await process_actions(
                [{"module": first_plan.get("module"), "action": first_plan.get("action"), "entities": first_plan.get("entities", {})}],
                user_id,
                db,
            )
            print(f"[DISPATCH RESULT] {res}")
            success_list = res.get("success", []) if isinstance(res, dict) else res
            assert success_list, f"Dispatch failed: {res}"
            asst_text = success_list[0].get("message", "Done")
            a_msg_obj = Message(
                id=str(uuid.uuid4()),
                conversation_id=conv_id,
                role="assistant",
                content=asst_text,
            )
            db.add(a_msg_obj)
            await db.commit()

            # Verify DB state
            meds = (await db.execute(select(Medication).where(Medication.user_id == user_id))).scalars().all()
            print(f"[DB STATE] Current Medications ({len(meds)}):")
            for m in meds:
                print(f"   - Name: {m.name!r}, Dosage: {m.dosage!r}, Time: {m.time!r}, Freq: {m.frequency!r}")

            if expected_db_count is not None:
                assert len(meds) == expected_db_count, f"Expected {expected_db_count} medications in DB, found {len(meds)}"

            return meds

        # ── Turn 1: Add Calcium tablets ──
        meds = await step("I need to take calcium tablets everyday at 9:00 a.m.", expected_plan_action="create", expected_db_count=1)
        assert "calcium" in meds[0].name.lower(), f"Expected calcium in {meds[0].name}"
        assert meds[0].time == "09:00", f"Expected 09:00, got {meds[0].time}"

        # ── Turn 2: Correct dosage to two calcium tablets ──
        meds = await step("actually that was two calcium tablets", expected_plan_action="update", expected_db_count=1)
        assert meds[0].dosage == "2 tablets", f"Expected '2 tablets', got {meds[0].dosage}"

        # ── Turn 3: Delete that ──
        meds = await step("delete that", expected_plan_action="delete", expected_db_count=0)

        # ── Turn 4: Add Vitamin E tablets ──
        meds = await step("I need to take Vitamin E tablets daily at 10:00 a.m.", expected_plan_action="create", expected_db_count=1)
        assert "vitamin e" in meds[0].name.lower()
        assert meds[0].time == "10:00"

        # ── Turn 5: Correct to 2 vitamin A tablets ──
        meds = await step("It's 2 vitamin A tablets", expected_plan_action="update", expected_db_count=1)
        assert "vitamin a" in meds[0].name.lower(), f"Expected Vitamin A in {meds[0].name}"
        assert meds[0].dosage == "2 tablets", f"Expected 2 tablets in {meds[0].dosage}"

        # ── Turn 6: Delete that ──
        meds = await step("delete that", expected_plan_action="delete", expected_db_count=0)

        # ── Turn 7: Add with leading digit '2 Vitamin E tablets at 10:00 a.m.' ──
        meds = await step("2 Vitamin E tablets at 10:00 a.m.", expected_plan_action="create", expected_db_count=1)
        assert meds[0].dosage == "2 tablets", f"Expected '2 tablets', got {meds[0].dosage}"
        assert meds[0].time == "10:00", f"Expected 10:00, got {meds[0].time} (not 02:00!)"
        assert "2" not in meds[0].name, f"Digit '2' remained in name: {meds[0].name}"

        # ── Turn 8: Deduplication: repeat adding two Vitamin E tablets ──
        meds = await step("I need to take two Vitamin E tablets daily at 10:00 a.m.", expected_plan_action="create", expected_db_count=1)
        assert len(meds) == 1, "Duplicate row was created instead of in-place update!"

        print("\n" + "*" * 60)
        print("ALL 8 TURNS PASSED PERFECTLY WITH ZERO DUPLICATES AND ACCURATE DELETIONS!")
        print("*" * 60)

if __name__ == "__main__":
    asyncio.run(run_dialogue_test())
