import pytest
from datetime import datetime
from core.memory.task_manager import resolve_time_from_text, resolve_date_from_text
from app.intelligence.orchestrator import detect_write_command, _contains_multiple_domains

def test_resolve_time_from_text():
    assert resolve_time_from_text("remind me to complete my DBMS assignment by 4:00 PM tomorrow") == "16:00"
    assert resolve_time_from_text("I need to complete my DBMS as assignment by 4:00 p.m. tomorrow") == "16:00"
    assert resolve_time_from_text("submit assignment by 4pm tomorrow") == "16:00"
    assert resolve_time_from_text("study at 10 AM") == "10:00"
    assert resolve_time_from_text("meeting at 15:30") == "15:30"
    assert resolve_time_from_text("no time here tomorrow") is None

def test_contains_multiple_domains_with_remind_me():
    assert not _contains_multiple_domains("remind me to complete my DBMS assignment by 4:00 PM tomorrow")
    assert not _contains_multiple_domains("please remind me to submit my project tomorrow")
    # True multi-domain: bill + medication
    assert _contains_multiple_domains("I paid the electricity bill and take paracetamol tablet")

def test_detect_write_command_task_time():
    res = detect_write_command("I need to complete my DBMS as assignment by 4:00 p.m. tomorrow")
    assert res is not None
    assert res["module"] == "task"
    assert res["action"] == "create"
    assert "Dbms Assignment" in res["entities"]["title"]
    assert res["entities"].get("time") == "16:00"
    assert "tomorrow" in res["entities"].get("date", "").lower()

    res2 = detect_write_command("remind me to complete my DBMS assignment by 4:00 PM tomorrow")
    assert res2 is not None
    assert res2["module"] == "task"
    assert res2["action"] == "create"
    assert "Dbms Assignment" in res2["entities"]["title"]
    assert res2["entities"].get("time") == "16:00"

@pytest.mark.asyncio
async def test_process_task_deadline_with_time(seeded_user):
    from core.services.domain_services import _process_task
    from models.database import Task
    from sqlalchemy import select

    user, Session = seeded_user
    async with Session() as session:
        # 1. Create with embedded time in due_date
        ent = {"name": "DBMS Assignment Test", "due_date": "4:00 PM tomorrow"}
        create_res = await _process_task("create", ent, user.id, session, True)
        assert create_res["status"] == "success"
        await session.commit()

        task = (await session.execute(
            select(Task).where(Task.user_id == user.id, Task.title == "DBMS Assignment Test")
        )).scalars().first()
        assert task is not None
        assert task.deadline is not None
        assert task.deadline.hour == 16
        assert task.deadline.minute == 0

        # 2. Update to new date without specifying time -> must PRESERVE 16:00
        update_ent = {"name": "DBMS Assignment Test", "date": "2026-10-30"}
        update_res = await _process_task("update", update_ent, user.id, session, True)
        assert update_res["status"] == "success"
        await session.commit()

        # 3. Verify get_daily_timeline renders 16:00 (4:00 PM) on the timeline
        from api.modules.timeline import get_daily_timeline
        timeline_items = await get_daily_timeline(date="2026-10-30", user=user, db=session)
        matching = [item for item in timeline_items if item["title"] == "DBMS Assignment Test"]
        assert len(matching) == 1
        assert "16:00:00" in matching[0]["time"]
