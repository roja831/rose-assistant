import os
import sys
import asyncio
from dotenv import load_dotenv
load_dotenv()
if "ROSE_SECRET_KEY" not in os.environ:
    os.environ["ROSE_SECRET_KEY"] = "test-secret-key-for-unit-tests-12345"

sys.path.insert(0, ".")

from app.intelligence.orchestrator import detect_correction

def test_cases():
    cases = [
        # Medication dosage correction
        (
            "actually that was two calcium tablets",
            [{"role": "assistant", "content": "Added medication Calcium Tablets"}],
            "medication",
            {"dosage": "2 tablets", "name": "Calcium Tablets"}
        ),
        (
            "actually that was 1 tablet",
            [{"role": "assistant", "content": "Added medication Calcium Tablets"}],
            "medication",
            {"dosage": "1 tablet", "name": "Calcium Tablets"}
        ),
        (
            "change it to 10 am",
            [{"role": "assistant", "content": "Added medication Calcium Tablets"}],
            "medication",
            {"time": "10:00", "name": "Calcium Tablets"}
        ),
        # Inventory quantity correction
        (
            "I mean 3 packets of milk",
            [{"role": "assistant", "content": "Added 'Milk' (1 packet - to_buy) to inventory"}],
            "inventory",
            {"quantity": 3.0, "name": "Milk"}
        ),
        (
            "actually that was 5 packets",
            [{"role": "assistant", "content": "Added 'Lays' (2 packets - to_buy) to inventory"}],
            "inventory",
            {"quantity": 5.0, "name": "Lays"}
        ),
        # Expense amount correction
        (
            "sorry, make it 500 rupees",
            [{"role": "assistant", "content": "Recorded expense of 250 for Groceries"}],
            "expense",
            {"amount": 500.0, "name": "Groceries"}
        ),
        # Bill amount correction
        (
            "actually that was 2500",
            [{"role": "assistant", "content": "Added bill 'Electricity Bill' due 25 Oct 2026"}],
            "bill",
            {"amount": 2500.0, "name": "Electricity Bill"}
        ),
        # Non-correction (should return None and not hijack normal chat/creates)
        (
            "I need to take paracetamol at 8 pm",
            [{"role": "assistant", "content": "Added medication Calcium Tablets"}],
            None,
            None
        ),
        (
            "what are my medications?",
            [{"role": "assistant", "content": "Added medication Calcium Tablets"}],
            None,
            None
        ),
    ]

    for msg, recent, expected_mod, expected_entities in cases:
        res = detect_correction(msg, recent)
        print(f"MSG: {msg!r}")
        print(f"  Result: {res}")
        if expected_mod is None:
            assert res is None, f"Expected None for {msg!r}, got {res}"
        else:
            assert res is not None, f"Expected correction for {msg!r}, got None"
            assert res["module"] == expected_mod, f"Expected module {expected_mod}, got {res['module']}"
            for k, v in expected_entities.items():
                assert res["entities"].get(k) == v, f"Expected entity {k}={v!r}, got {res['entities'].get(k)!r}"
        print("  PASS\n")

if __name__ == "__main__":
    test_cases()
    print("ALL TESTS PASSED!")
