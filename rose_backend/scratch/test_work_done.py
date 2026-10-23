import os
import sys
import json
import asyncio
from dotenv import load_dotenv

load_dotenv(os.path.abspath(os.path.dirname(__file__) + '/../.env'), override=True)
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__) + '/..'))

from core.llm.provider_router import route_generate

async def test_work_done():
    sender = "Roja Sebastian <roja.seb.2004@gmail.com>"
    subject = "(No Subject)"
    body = "create a documentary on proactive ai"

    prompt = f"""You are ROSE AI, an elite proactive AI personal assistant and autonomous task worker.
The user received this email:
Sender: {sender}
Subject: {subject}
Body: {body}

The sender is asking for work to be done ("create a documentary on proactive ai").
Do NOT write a lazy placeholder response asking for more details.
YOU MUST DELIVER AND EXECUTE THE WORK RIGHT NOW.

Generate a comprehensive JSON response matching:
{{
  "category": "Action Item",
  "action_summary": "Created a complete documentary production blueprint and script for Proactive AI",
  "is_action_required": true,
  "task_title": "Documentary: Proactive AI - Blueprint & Script",
  "priority": "high",
  "draft_reply": "A professional reply that delivers the complete work. Include the full documentary title, logline, 4-5 detailed act breakdowns (Act 1: The Reactive Era, Act 2: Genesis of Anticipation, Act 3: Under the Hood - Memory & Neural Prediction, Act 4: Ethical Frontiers, Act 5: Tomorrow's Coexistence), scene directions, narration script, and production guidelines.",
  "deliverable_title": "Proactive AI: The Mind Before the Command - Documentary Script & Guidelines",
  "deliverable_markdown": "# Markdown version of the complete documentary document..."
}}
Return ONLY valid JSON."""

    print("Generating comprehensive work done...")
    res = await route_generate(prompt, task="chat", timeout=25.0)
    print("Response length:", len(res) if res else 0)
    print(res[:500] if res else "None")

asyncio.run(test_work_done())
