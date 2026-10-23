import os
import sys
import asyncio
from dotenv import load_dotenv

load_dotenv(os.path.abspath(os.path.dirname(__file__) + '/../.env'), override=True)
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__) + '/..'))
import json
from core.llm.provider_router import HybridLLMClient

async def test_llm():
    llm = HybridLLMClient()
    prompt = """You are an intelligent AI Email Assistant for ROSE. Analyze this real incoming email received by the user:
Sender: Google <no-reply@accounts.google.com>
Subject: Someone added you as their recovery email
Body: Someone added roja.seb.2004@gmail.com as their recovery email. roja20021234@gmail.com wants your email address to be their recovery email. If you don't recognize this account, disconnect your email.

Extract a JSON response with:
{
  "category": "Action Item" | "Security Alert" | "Meeting Request" | "Billing/Invoice" | "Information",
  "action_summary": "Concise 1-2 sentence AI analysis explaining what this email is and what action the user needs to take",
  "is_action_required": true,
  "task_title": "Clear actionable task title if action needed, or null",
  "priority": "high",
  "draft_reply": null,
  "key_details": "Key details"
}
Return ONLY valid JSON."""
    res = await llm.chat(messages=[{'role': 'user', 'content': prompt}])
    print("LLM Output:")
    print(res)

asyncio.run(test_llm())
