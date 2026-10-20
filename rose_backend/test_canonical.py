import asyncio
import json
from core.nlu.canonical_brain import CanonicalBrain
from models.database import Message as DBMessage

async def test_canonical():
    history = [
        DBMessage(id="1", role="user", content="I have a DBMS assignment"),
        DBMessage(id="2", role="assistant", content="Got it, DBMS assignment created.")
    ]
    
    print("--- Test 1: Correction ---")
    res1 = await CanonicalBrain.understand("change it to next Monday at 10 AM", history)
    print(json.dumps(res1, indent=2))
    
    print("\n--- Test 2: Factual Question ---")
    res2 = await CanonicalBrain.understand("Who is the CM of Kerala?", history)
    print(json.dumps(res2, indent=2))
    
    print("\n--- Test 3: Semantic Equivalence 1 ---")
    res3 = await CanonicalBrain.understand("WhatsApp call Arya", history)
    print(json.dumps(res3, indent=2))
    
    print("\n--- Test 4: Semantic Equivalence 2 ---")
    res4 = await CanonicalBrain.understand("Call Arya in WhatsApp", history)
    print(json.dumps(res4, indent=2))
    
if __name__ == "__main__":
    asyncio.run(test_canonical())
