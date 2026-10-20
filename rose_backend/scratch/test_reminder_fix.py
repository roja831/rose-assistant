import asyncio
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from app.intelligence.orchestrator import detect_write_command
from core.scheduler.task_scheduler import TaskScheduler
from models.database import get_db, Reminder, User
from sqlalchemy import select

def test_extraction():
    test_cases = [
        ("remind me to call mom at 1:54 p.m. today", "Call Mom", "13:54"),
        ("remind me to call mom at 1:54 pm", "Call Mom", "13:54"),
        ("remind me to call mom at 1:54", "Call Mom", "13:54"),
        ("set a reminder to buy groceries at 6:30 p.m. tomorrow", "Buy Groceries", "18:30"),
        ("reminder to take pill at 9:00 a.m.", "Take Pill", "09:00"),
    ]
    for text, expected_name, expected_time in test_cases:
        cmd = detect_write_command(text)
        assert cmd is not None, f"Failed to match: {text}"
        assert cmd["module"] == "reminder", f"Module mismatch: {cmd['module']}"
        actual_name = cmd["entities"]["name"]
        actual_time = cmd["entities"]["time"]
        print(f"PASS: '{text}' -> name='{actual_name}', time='{actual_time}'")
        assert actual_name == expected_name, f"Expected {expected_name}, got {actual_name}"
        assert actual_time == expected_time, f"Expected {expected_time}, got {actual_time}"

async def test_db_and_timeline():
    from core.services.domain_services import _process_reminder
    from api.modules.timeline import get_daily_timeline
    from core.scheduler.task_scheduler import scheduler
    from models.database import AsyncSessionLocal
    
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User))).scalars().first()
        if not user:
            print("No user found in DB")
            return
            
        print(f"Testing with user: {user.username} (id={user.id})")
        # Test creating reminder via _process_reminder
        res = await _process_reminder(
            action="create",
            entities={"name": "Call Mom", "time": "13:54", "date": "2026-10-20"},
            user_id=user.id,
            db=db
        )
        print("Create response:", res)
        assert res["status"] == "success"
        assert res["data"]["title"] == "Call Mom"
        # Local time returned in data:
        assert "13:54:00" in res["data"]["time"], f"Returned time is not local: {res['data']['time']}"
        
        # Now check timeline API output
        timeline_res = await get_daily_timeline(date="2026-10-20", user=user, db=db)
        reminder_items = [it for it in timeline_res.get("items", []) if it.get("source") == "reminder" and it.get("title") == "Call Mom"]
        assert len(reminder_items) > 0, "Reminder not found in timeline items!"
        item = reminder_items[0]
        print(f"Timeline item: title='{item['title']}', time='{item['time']}'")
        assert "13:54:00" in item["time"], f"Timeline time is not local 13:54! Got: {item['time']}"
        
        # Test delete
        del_res = await _process_reminder(
            action="delete",
            entities={"name": "Call Mom"},
            user_id=user.id,
            db=db
        )
        print("Delete response:", del_res)
        assert del_res["status"] == "success"

if __name__ == "__main__":
    test_extraction()
    asyncio.run(test_db_and_timeline())
    print("\nALL REMINDER AND TIMELINE TESTS PASSED SUCCESSFULLY!")
