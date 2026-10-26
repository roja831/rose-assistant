import asyncio
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
os.environ.setdefault("ROSE_SECRET_KEY", "rose-test-secret-key-12345")

from app.intelligence.medication_schedule import (
    parse_schedule_metadata,
    extract_medication_name,
)
from app.intelligence.embedding_gemma import embedding_classifier
from core.services.domain_services import execute_domain_action
from models.database import AsyncSessionLocal, User, Medication
from sqlalchemy import select

async def main():
    print("Testing User Utterances & In-Place Deduplication...")
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User))).scalars().first()
        if not user:
            print("No user found in DB!")
            return
        user_id = user.id

        # Clean existing test Vitamin C / Calcium
        res = await db.execute(select(Medication).where(Medication.user_id == user_id))
        for m in res.scalars().all():
            if m.name in ("Vitamin C", "Calcium"):
                await db.delete(m)
        await db.commit()

        # Step 1: User says "I need to take two tablets of Vitamin C on Monday and Friday"
        u1 = "I need to take two tablets of Vitamin C on Monday and Friday"
        ent1 = embedding_classifier.extract_entities(u1, "CREATE_MEDICATION", "MEDICATION")
        print(f"\n1. Input: {u1}")
        print(f"   Entities: name={ent1.get('name')!r}, dosage={ent1.get('dosage')!r}, freq={ent1.get('frequency')!r}, explicit={ent1.get('explicit')}")
        assert ent1.get("name") == "Vitamin C"
        assert "2 tablets" in ent1.get("dosage", "")

        act1 = await execute_domain_action(user_id, "medication", "create", ent1, db)
        print(f"   Action result: {act1.get('message')}")

        # Check DB
        med1 = (await db.execute(select(Medication).where(Medication.user_id == user_id, Medication.name == "Vitamin C"))).scalars().first()
        assert med1 is not None
        assert "2" in med1.dosage
        assert med1.days == "Monday, Friday"
        print(f"   DB Record: name={med1.name}, dosage={med1.dosage}, days={med1.days}, time={med1.time}, freq={med1.frequency}")

        # Step 2: User says "the timing of Vitamin C tablet is 9:00 a.m."
        u2 = "the timing of Vitamin C tablet is 9:00 a.m."
        ent2 = embedding_classifier.extract_entities(u2, "CREATE_MEDICATION", "MEDICATION")
        print(f"\n2. Input: {u2}")
        print(f"   Entities: name={ent2.get('name')!r}, time={ent2.get('time')!r}, explicit={ent2.get('explicit')}")
        assert ent2.get("name") == "Vitamin C"
        assert ent2.get("time") == "09:00"
        assert "time" in ent2.get("explicit", [])
        assert "dosage" not in ent2.get("explicit", [])

        act2 = await execute_domain_action(user_id, "medication", "create", ent2, db)
        print(f"   Action result: {act2.get('message')}")

        # Check DB: Dosage must NOT have been overwritten to 1 tablet! Days must NOT have been wiped out!
        await db.refresh(med1)
        print(f"   DB Record after update: name={med1.name}, dosage={med1.dosage}, days={med1.days}, time={med1.time}, freq={med1.frequency}")
        assert "2" in med1.dosage, f"Expected dosage to retain '2 tablets', got {med1.dosage}"
        assert med1.days == "Monday, Friday", f"Expected days to retain 'Monday, Friday', got {med1.days}"
        assert med1.time == "09:00"

        # Step 3: User says "I need to take Vitamin C tablet daily at 9:00 a.m. and 6:00 p.m."
        u3 = "I need to take Vitamin C tablet daily at 9:00 a.m. and 6:00 p.m."
        ent3 = embedding_classifier.extract_entities(u3, "CREATE_MEDICATION", "MEDICATION")
        print(f"\n3. Input: {u3}")
        print(f"   Entities: name={ent3.get('name')!r}, times={ent3.get('times')}, freq={ent3.get('frequency')!r}, explicit={ent3.get('explicit')}")
        assert ent3.get("name") == "Vitamin C"
        assert ent3.get("times") == ["09:00", "18:00"]
        assert "twice daily" in ent3.get("frequency", "")

        act3 = await execute_domain_action(user_id, "medication", "create", ent3, db)
        print(f"   Action result: {act3.get('message')}")
        await db.refresh(med1)
        print(f"   DB Record after multi-dose: name={med1.name}, time={med1.time}, freq={med1.frequency}, dosage={med1.dosage}")
        assert "09:00" in med1.time and "18:00" in med1.time
        assert "2" in med1.dosage, f"Dosage should be preserved! Got {med1.dosage}"

        # Step 4: User says "I want to take calcium tablets on Monday and Friday I can 9 o'clock after food"
        u4 = "I want to take calcium tablets on Monday and Friday I can 9 o'clock after food"
        ent4 = embedding_classifier.extract_entities(u4, "CREATE_MEDICATION", "MEDICATION")
        print(f"\n4. Input: {u4}")
        print(f"   Entities: name={ent4.get('name')!r}, days={ent4.get('days')!r}, time={ent4.get('time')!r}, food={ent4.get('food_instruction')!r}")
        assert ent4.get("name") == "Calcium", f"Expected 'Calcium', got {ent4.get('name')!r}"
        assert ent4.get("time") == "09:00"
        assert ent4.get("days") == "Monday, Friday"
        assert ent4.get("food_instruction") == "after food"

        act4 = await execute_domain_action(user_id, "medication", "create", ent4, db)
        print(f"   Action result: {act4.get('message')}")
        med_cal = (await db.execute(select(Medication).where(Medication.user_id == user_id, Medication.name == "Calcium"))).scalars().first()
        assert med_cal is not None
        print(f"   DB Record: name={med_cal.name}, days={med_cal.days}, time={med_cal.time}, food={med_cal.food_instruction}")

        # Cleanup test records
        await db.delete(med1)
        await db.delete(med_cal)
        await db.commit()
        print("\n ALL REAL USER DIALOGUE CASES VERIFIED AND PASSED!")

if __name__ == "__main__":
    asyncio.run(main())
