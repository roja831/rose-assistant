import asyncio
import os
import json
from models.database import AsyncSessionLocal, User, Contact, Message
from api.chat import (
    validate_phone_number,
    _extract_contact_save_intent,
    _set_pending_contact_conflict,
    _get_pending_contact_conflict,
    _clear_pending_contact_conflict,
    _save_contact_relationship,
    _pending_contact_conflict
)

async def test_all():
    print("--- Testing Phone Validation ---")
    v1, d1, msg1 = validate_phone_number("830")
    assert not v1
    assert "Incorrect number" in msg1
    assert "3 digits" in msg1
    print("830 -> rejected correctly:", msg1)

    v2, d2, msg2 = validate_phone_number("12345678901234")
    assert not v2
    assert "14 digits" in msg2
    print("14 digits -> rejected correctly:", msg2)

    v3, d3, msg3 = validate_phone_number("+91 8547 803 410")
    assert v3
    assert d3 == "8547803410"
    print("+91 8547 803 410 -> valid:", d3)

    print("\n--- Testing Intent Extraction ---")
    n1, num1 = _extract_contact_save_intent("roja's number is 830")
    print("Actual n1, num1:", n1, num1)
    assert n1 == "Roja"
    assert num1 == "830"
    print("Extracted from roja's number is 830:", n1, num1)

    n2, num2 = _extract_contact_save_intent("Amma's number is 8547 803 410")
    assert n2 == "Amma"
    assert num2 == "8547 803 410"
    print("Extracted from Amma's number is 8547 803 410:", n2, num2)

    print("\n--- Testing Conflict Disk Persistence ---")
    uid = "test_user_persistence"
    _set_pending_contact_conflict(uid, "Amma", "8547803410", "Amma 3", conflict_type="name")
    assert os.path.exists(f"storage/pending_conflict_{uid}.json")
    
    # Wipe memory dictionary to simulate uvicorn restart
    _pending_contact_conflict.clear()
    assert uid not in _pending_contact_conflict
    
    # Reload from disk
    loaded = _get_pending_contact_conflict(uid)
    assert loaded is not None
    assert loaded["original_name"] == "Amma"
    assert loaded["suggested_name"] == "Amma 3"
    print("Reloaded conflict from disk successfully after memory wipe:", loaded["suggested_name"])

    _clear_pending_contact_conflict(uid)
    assert not os.path.exists(f"storage/pending_conflict_{uid}.json")
    print("Cleared conflict from disk successfully")

    print("\n>>> ALL NUMBER VALIDATION & CONTACT PERSISTENCE TESTS PASSED! <<<")

asyncio.run(test_all())
