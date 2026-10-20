import os
import sys
import uuid
import asyncio
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()
if "ROSE_SECRET_KEY" not in os.environ:
    os.environ["ROSE_SECRET_KEY"] = "test-secret-key-for-unit-tests-12345"

sys.path.insert(0, ".")

from models.database import get_db, Medication, Reminder, User, Conversation, Message
from app.intelligence.orchestrator import understand
from core.services.domain_services import process_actions
from sqlalchemy import select

async def run_full_suite():
    print("=" * 60)
    print("STARTING FULL END-TO-END VERIFICATION SUITE")
    print("=" * 60)
    
    async for db in get_db():
        # Get or create user
        stmt_u = select(User).limit(1)
        u = (await db.execute(stmt_u)).scalars().first()
        if not u:
            u = User(id="test_user_suite", username="test_user_suite", email="suite@example.com", full_name="Suite User", hashed_password="hashed_dummy_password")
            db.add(u)
            await db.commit()
        user_id = u.id

        # Clean prior test data for this user
        for m in (await db.execute(select(Medication).where(Medication.user_id == user_id))).scalars().all():
            await db.delete(m)
        for r in (await db.execute(select(Reminder).where(Reminder.user_id == user_id))).scalars().all():
            await db.delete(r)
        await db.commit()

        # Create a test conversation
        conv_id = f"test_conv_{uuid.uuid4().hex[:8]}"
        conv = Conversation(id=conv_id, user_id=user_id, title="Test Flow")
        db.add(conv)
        await db.commit()

        async def step(user_text: str):
            # Record user message
            msg_u = Message(
                id=str(uuid.uuid4()),
                conversation_id=conv_id,
                role="user",
                type="text",
                content=user_text,
                created_at=datetime.utcnow()
            )
            db.add(msg_u)
            await db.commit()

            # Understand
            plans = await understand(user_id, conv_id, user_text, db)
            
            # Execute actions
            actions = [
                {"module": p["module"], "action": p["action"], "entities": p["entities"]}
                for p in plans if p.get("module")
            ]
            res = await process_actions(actions, user_id, db, raw_user_text=user_text)
            await db.commit()

            # Record assistant response message
            reply = ""
            if res.get("success"):
                reply = res["success"][0]["message"]
            elif res.get("errors"):
                reply = res["errors"][0]["message"]
            else:
                reply = "Processed"

            msg_a = Message(
                id=str(uuid.uuid4()),
                conversation_id=conv_id,
                role="assistant",
                type="text",
                content=reply,
                created_at=datetime.utcnow()
            )
            db.add(msg_a)
            await db.commit()

            return plans, res, reply

        # -------------------------------------------------------------
        # Turn 1: "I need to take calcium tablets everyday at 9:00 a.m."
        # -------------------------------------------------------------
        print("\n--- TURN 1: 'I need to take calcium tablets everyday at 9:00 a.m.' ---")
        plans, res, reply = await step("I need to take calcium tablets everyday at 9:00 a.m.")
        print(f"Plans: {plans}")
        print(f"Reply: {reply}")
        meds1 = (await db.execute(select(Medication).where(Medication.user_id == user_id))).scalars().all()
        assert len(meds1) == 1, f"Expected 1 med, found {len(meds1)}"
        print(f"DB Meds: count={len(meds1)}, name={meds1[0].name!r}, dosage={meds1[0].dosage!r}, time={meds1[0].time!r}")

        # -------------------------------------------------------------
        # Turn 2: "actually that was two calcium tablets" (Correction)
        # -------------------------------------------------------------
        print("\n--- TURN 2: 'actually that was two calcium tablets' (Correction) ---")
        plans, res, reply = await step("actually that was two calcium tablets")
        print(f"Plans: {plans}")
        print(f"Reply: {reply}")
        meds2 = (await db.execute(select(Medication).where(Medication.user_id == user_id))).scalars().all()
        assert len(meds2) == 1, f"Expected 1 med (NO DUPLICATE), found {len(meds2)}"
        assert "2" in meds2[0].dosage, f"Expected dosage to contain 2, got {meds2[0].dosage}"
        print(f"DB Meds: count={len(meds2)}, name={meds2[0].name!r}, dosage={meds2[0].dosage!r}")

        # -------------------------------------------------------------
        # Turn 3: "I need to take Vitamin E tablets daily at 10:00 a.m."
        # -------------------------------------------------------------
        print("\n--- TURN 3: 'I need to take Vitamin E tablets daily at 10:00 a.m.' ---")
        plans, res, reply = await step("I need to take Vitamin E tablets daily at 10:00 a.m.")
        print(f"Plans: {plans}")
        print(f"Reply: {reply}")
        meds3 = (await db.execute(select(Medication).where(Medication.user_id == user_id))).scalars().all()
        assert len(meds3) == 2, f"Expected 2 meds, found {len(meds3)}"
        print(f"DB Meds: count={len(meds3)}")
        for m in meds3:
            print(f"  - {m.name}: {m.dosage} at {m.time}")

        # -------------------------------------------------------------
        # Turn 4: "It's 2 vitamin A tablets" (Correction)
        # -------------------------------------------------------------
        print("\n--- TURN 4: 'It's 2 vitamin A tablets' (Correction) ---")
        plans, res, reply = await step("It's 2 vitamin A tablets")
        print(f"Plans: {plans}")
        print(f"Reply: {reply}")
        meds4 = (await db.execute(select(Medication).where(Medication.user_id == user_id))).scalars().all()
        print(f"DB Meds: count={len(meds4)}")
        for m in meds4:
            print(f"  - {m.name}: {m.dosage} at {m.time}")
            if "vitamin" in m.name.lower():
                assert "vitamin a" in m.name.lower(), f"Expected 'Vitamin A', but got {m.name}"

        # -------------------------------------------------------------
        # Turn 5: "delete that" (Contextual Deletion)
        # -------------------------------------------------------------
        print("\n--- TURN 5: 'delete that' (Contextual Deletion) ---")
        plans, res, reply = await step("delete that")
        print(f"Plans: {plans}")
        print(f"Reply: {reply}")
        meds5 = (await db.execute(select(Medication).where(Medication.user_id == user_id))).scalars().all()
        print(f"DB Meds: count={len(meds5)}")
        for m in meds5:
            print(f"  - {m.name}: {m.dosage} at {m.time}")
        assert len(meds5) == len(meds4) - 1, f"Expected {len(meds4) - 1} meds after deletion, found {len(meds5)}"

        # -------------------------------------------------------------
        # Turn 6: "remind me to call mom at 4:20 p.m"
        # -------------------------------------------------------------
        print("\n--- TURN 6: 'remind me to call mom at 4:20 p.m' ---")
        plans, res, reply = await step("remind me to call mom at 4:20 p.m")
        print(f"Plans: {plans}")
        print(f"Reply: {reply}")
        assert len(res.get("success", [])) > 0, f"Expected success in creating reminder, got: {res}"
        assert len(res.get("errors", [])) == 0, f"Expected 0 errors, got: {res.get('errors')}"

        rems6 = (await db.execute(select(Reminder).where(Reminder.user_id == user_id))).scalars().all()
        print(f"DB Reminders: count={len(rems6)}")
        for r in rems6:
            print(f"  - {r.title} at {r.time}")
        assert len(rems6) >= 1, "Expected at least 1 reminder in DB"

        print("\n" + "=" * 60)
        print("ALL VERIFICATION SUITE TESTS PASSED PERFECTLY!")
        print("=" * 60)
        break

if __name__ == "__main__":
    asyncio.run(run_full_suite())
