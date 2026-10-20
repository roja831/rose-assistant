import sys, os
from dotenv import load_dotenv
load_dotenv()
sys.path.insert(0, os.path.abspath("."))
import asyncio
from app.intelligence.orchestrator import understand
from core.services.domain_services import process_actions
from models.database import AsyncSessionLocal, User, Bill, CalendarEvent, InventoryItem
from sqlalchemy import select

async def main():
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User))).scalars().first()
        if not user:
            print("No user found in DB!")
            return
        uid = user.id

        tests = [
            ("Amma's birthday is on 25th October", "calendar"),
            ("what all things I need to buy", "inventory"),
            ("I need to buy two packets of milk", "inventory"),
            ("two packets of flour is finished", "inventory"),
            ("I need to pay the electricity bill 1450 rupees", "bill"),
        ]

        for msg, expected_mod in tests:
            print(f"\n--- Testing: {msg!r} ---")
            plans = await understand(uid, "conv-test", msg, db)
            print("Plans:", plans)
            for p in plans:
                mod = p.get("module")
                act = p.get("action")
                ent = p.get("entities", {})
                print(f"Executing: module={mod}, action={act}, entities={ent}")
                res = await process_actions([{"module": mod, "action": act, "entities": ent}], uid, db)
                print("Result:", res)

        await db.commit()

        # Check DB states
        print("\n=== FINAL DB VERIFICATION ===")
        cal = (await db.execute(select(CalendarEvent).where(CalendarEvent.user_id == uid, CalendarEvent.title.ilike("%birthday%")))).scalars().all()
        print("Calendar Birthdays:", [(c.title, c.type, str(c.date)) for c in cal])

        bills = (await db.execute(select(Bill).where(Bill.user_id == uid, Bill.name.ilike("%electricity%")))).scalars().all()
        print("Electricity Bills:", [(b.name, b.amount, str(b.due_date), b.is_paid) for b in bills])

        inv = (await db.execute(select(InventoryItem).where(InventoryItem.user_id == uid))).scalars().all()
        print("Inventory Items:", [(i.name, i.quantity, i.quantity_to_buy, i.unit, i.status) for i in inv])

if __name__ == "__main__":
    asyncio.run(main())
