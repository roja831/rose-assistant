import os
import sys
import asyncio
from dotenv import load_dotenv
load_dotenv()
if "ROSE_SECRET_KEY" not in os.environ:
    os.environ["ROSE_SECRET_KEY"] = "test-secret-key-for-unit-tests-12345"

sys.path.insert(0, ".")

from models.database import get_db, Medication, User
from app.intelligence.orchestrator import detect_correction
from core.services.domain_services import process_actions
from sqlalchemy import select

async def main():
    async for db in get_db():
        # Clean up any test user or use default user
        stmt_u = select(User).limit(1)
        u = (await db.execute(stmt_u)).scalars().first()
        if not u:
            u = User(id=user_id, username="test_user_corr", email="test_corr@example.com", full_name="Test User", hashed_password="hashed_dummy_password")
            db.add(u)
            await db.commit()
        user_id = u.id

        # Clean prior test medications
        stmt_del = select(Medication).where(Medication.user_id == user_id)
        meds = (await db.execute(stmt_del)).scalars().all()
        for m in meds:
            await db.delete(m)
        await db.commit()

        # Step 1: User says: "I need to take calcium tablets every day at 9 a.m."
        # Domain services creates the medication
        create_res = await process_actions([{
            "module": "medication",
            "action": "create",
            "entities": {
                "name": "Calcium Tablets",
                "dosage": "1 tablet",
                "time": "09:00",
                "frequency": "daily"
            }
        }], user_id, db, raw_user_text="I need to take calcium tablets every day at 9 a.m.")
        await db.commit()

        print("STEP 1 CREATE RESULT:")
        print(create_res)

        # Check DB
        stmt = select(Medication).where(Medication.user_id == user_id)
        rows = (await db.execute(stmt)).scalars().all()
        print(f"Medications in DB after Step 1: count={len(rows)}")
        for r in rows:
            print(f"  id={r.id}, name={r.name!r}, dosage={r.dosage!r}, time={r.time!r}")

        assistant_msg = create_res["success"][0]["message"]
        print(f"Assistant message after Step 1: {assistant_msg!r}")

        # Step 2: User says: "actually that was two calcium tablets"
        recent = [
            {"role": "user", "content": "I need to take calcium tablets every day at 9 a.m."},
            {"role": "assistant", "content": assistant_msg}
        ]

        plan = detect_correction("actually that was two calcium tablets", recent)
        print("\nSTEP 2 CORRECTION PLAN:")
        print(plan)

        if plan:
            update_res = await process_actions([{
                "module": plan["module"],
                "action": plan["action"],
                "entities": plan["entities"]
            }], user_id, db, raw_user_text="actually that was two calcium tablets")
            await db.commit()
            print("\nSTEP 2 UPDATE RESULT:")
            print(update_res)

        # Check DB again
        stmt2 = select(Medication).where(Medication.user_id == user_id)
        rows2 = (await db.execute(stmt2)).scalars().all()
        print(f"\nMedications in DB after Step 2: count={len(rows2)}")
        for r in rows2:
            print(f"  id={r.id}, name={r.name!r}, dosage={r.dosage!r}, time={r.time!r}")

        break

if __name__ == "__main__":
    asyncio.run(main())
