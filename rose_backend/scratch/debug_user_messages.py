import sys, os
sys.path.insert(0, os.path.abspath("."))
import asyncio
from app.intelligence.orchestrator import understand

async def test():
    messages = [
        "Amma's birthday is on 25th October",
        "what all things I need to buy",
        "I need to buy two packets of milk",
        "I need to buy two packets of biscuit",
        "two packets of flour is finished",
        "I need to pay the electricity bill 1450 rupees"
    ]
    for msg in messages:
        print("\n=== MESSAGE:", msg)
        try:
            plans = await understand("u1", "c1", msg, None)
            for p in plans:
                print("  Plan:", p)
        except Exception as e:
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(test())
