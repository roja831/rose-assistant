import asyncio
import os
import sys

# Set stdout encoding to UTF-8
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

# Ensure backend root is on sys.path
sys.path.insert(0, r"b:\Rose Final 2026\rose_backend")

from dotenv import load_dotenv
load_dotenv(r"b:\Rose Final 2026\rose_backend\.env")

from api.modules.email_assistant import _analyze_email_with_ai, _call_ollama_for_email_analysis
from models.database import AsyncSessionLocal, User, EmailActionLog
from sqlalchemy import select
from core.memory.memory_engine import build_system_prompt

async def main():
    print("==================================================")
    print("STEP 1: Verify Direct Local Ollama Email Analysis")
    print("==================================================")
    test_sender = "sarah.director@filmlab.org"
    test_subject = "Urgent: Create a Documentary Script on Proactive AI"
    test_body = (
        "Hi Roja,\n\n"
        "We need a comprehensive documentary production script on Proactive AI and ambient intelligence. "
        "Please provide the full blueprint including title, logline, multi-act breakdown, and narration guidelines.\n\n"
        "Thanks,\nSarah"
    )

    result = await _analyze_email_with_ai(
        sender=test_sender,
        subject=test_subject,
        body=test_body,
        account_holder_name="Roja Sebastian",
    )

    print(f"Ollama Result Category: {result.get('category')}")
    print(f"Ollama Action Summary: {result.get('action_summary')}")
    print(f"Is Action Required: {result.get('is_action_required')}")
    print(f"Is Work Deliverable: {result.get('is_work_deliverable')}")
    print(f"Deliverable Title: {result.get('deliverable_title')}")
    print(f"Task Title: {result.get('task_title')}")
    draft = result.get('draft_reply') or ""
    print(f"Draft Length: {len(draft)} chars")
    print(f"Draft Snippet:\n{draft[:250]}...\n")

    assert result.get("category") in ["Action Item", "Information", "Meeting Request"], "Unexpected category"
    assert len(draft) > 50, "Draft reply was not generated"
    assert "Roja Sebastian" in draft, "Mandatory sign-off missing"
    print("[SUCCESS] Ollama email assistant processing passed!")

    print("\n==================================================")
    print("STEP 2: Verify Grok / Groq System Prompt Email Awareness")
    print("==================================================")
    async with AsyncSessionLocal() as db:
        user_res = await db.execute(select(User).limit(1))
        user = user_res.scalars().first()
        assert user is not None, "No user in database"

        # Check existing EmailActionLog rows or insert test log
        prompt = await build_system_prompt(user, db)
        assert "━━━ RECENT INBOX EMAILS & WORK DELIVERABLES ━━━" in prompt, "Email block missing from prompt"
        assert "EMAIL & INBOX AWARENESS (CRITICAL RULE)" in prompt, "Awareness rule missing from prompt"
        print("[SUCCESS] build_system_prompt() contains full inbox & deliverable awareness block!")

        # Verify task read path includes email work requests
        from app.intelligence.orchestrator import detect_read_query
        read_query = detect_read_query("what are my tasks")
        assert read_query is not None and read_query["module"] == "task", "Read query detection failed"
        print(f"[SUCCESS] detect_read_query('what are my tasks') -> {read_query}")

    print("\n==================================================")
    print("ALL VERIFICATIONS COMPLETED SUCCESSFULLY!")
    print("==================================================")

if __name__ == "__main__":
    asyncio.run(main())
