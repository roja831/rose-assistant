"""
Action Orchestrator — Translates natural language into structured CRUD operations.
Synchronous LLM extraction designed to handle multiple intents, translation to English, and strict JSON output.
"""
import json
from loguru import logger
from datetime import datetime
from core.llm.provider_router import HybridLLMClient
from core.utils.json_parser import parse_json_response

async def extract_actions(text: str, context: dict | None = None) -> list[dict]:
    """
    Extracts an array of CRUD actions from a user message.
    Translates all user text (Manglish/Malayalam/etc) into English for the structured fields.
    """
    client = HybridLLMClient(default_task="extraction")
    
    context_str = json.dumps(context) if context else "None"
    current_time_str = datetime.now().strftime("%A, %B %d, %Y %I:%M %p")
    prompt = f"""You are the Action Orchestrator for ROSE, an AI Personal Information Management system.
Your job is to extract one or more structured CRUD (Create, Read, Update, Delete) actions from the user's message.

CRITICAL INSTRUCTION: You MUST translate any Malayalam, Manglish, Hindi, or mixed-language text into pure English before storing it in the JSON fields. The final structured output must be 100% English.

Current Date and Time: {current_time_str}

Previous Context (for resolving 'it', 'that', 'the assignment', etc.):
{context_str}

CRITICAL RULE FOR UPDATES & CORRECTIONS: Do not split a single update request into multiple modules. If the user provides a short correction (e.g., "no, September", "change it to tomorrow"), you MUST output an "update" action targeting the module from the previous context. You MUST put the EXACT ORIGINAL TITLE from the context into the 'title' or 'name' entity so the backend can find it! DO NOT create a new task named after the correction (e.g. NEVER create a task named "no september").

CRITICAL RULE FOR ACTIONS: Unless the user explicitly asks to change, move, update, or delete an item, default to action="create". "Remind me to..." or "I have a..." should ALWAYS be "create".

CRITICAL RULE FOR DATES: Ensure your date mapping is perfectly accurate. September = 09, October = 10, November = 11, December = 12. Do not hallucinate month numbers.

User Message: "{text}"

Possible Modules:
- task (title, date, time, priority, status)
- timeline (title, time, type: routine/one_time, recurrence)
- reminder (title, time, type, status, muted)
- expense (amount, currency, category, date, description)
- bill (name, amount, due_day, frequency, status, recurring)
- medication (medicine_name, dosage, frequency, time, duration, status)
- calendar (name, date, time, type: birthday/event)
- inventory (item, quantity, status: needed/purchased/out_of_stock)
- shopping (category, budget, color, occasion)
- memory (content, type, category)

Output an array of JSON objects. Each object must have:
- "module": The target module (e.g., "task", "expense").
- "action": The CRUD action ("create", "read", "update", "delete").
- "entities": A dictionary of the extracted fields.

Example 1: "Naale 10 manikku assignment submit cheyyanam. Also spent 500 on groceries today."
[
  {{"module": "task", "action": "create", "entities": {{"title": "Submit assignment", "date": "tomorrow", "time": "10:00"}}}},
  {{"module": "expense", "action": "create", "entities": {{"amount": 500, "category": "groceries", "date": "today"}}}}
]

Example 2: "Usually I go to the office at 9 AM and have coffee."
[
  {{"module": "timeline", "action": "create", "entities": {{"title": "Go to office", "type": "routine", "recurrence": "daily", "time": "09:00"}}}},
  {{"module": "timeline", "action": "create", "entities": {{"title": "Have coffee", "type": "routine", "recurrence": "daily", "time": "09:00"}}}}
]

Example 2: "Delete that assignment task."
[
  {{"module": "task", "action": "delete", "entities": {{"title": "assignment"}}}}
]

Example 3: "Change my grocery budget to 6000."
[
  {{"module": "expense", "action": "update", "entities": {{"category": "grocery", "budget": 6000}}}}
]

Example 4: "Remember that I prefer simple explanations, and forget that I like black dresses."
[
  {{"module": "memory", "action": "create", "entities": {{"content": "I prefer simple explanations", "type": "preference"}}}},
  {{"module": "memory", "action": "delete", "entities": {{"content": "I like black dresses"}}}}
]

Return ONLY a valid JSON array. No markdown, no explanations.
"""
    try:
        response = await client.generate(prompt)
        result = parse_json_response(response)
        
        if result and isinstance(result, list):
            logger.info(f"[{datetime.utcnow().isoformat()}] [ORCHESTRATOR] Extracted {len(result)} actions: {result}")
            return result
        elif result and isinstance(result, dict) and "module" in result:
            logger.info(f"[{datetime.utcnow().isoformat()}] [ORCHESTRATOR] Extracted 1 action: {result}")
            return [result]
    except Exception as e:
        logger.warning(f"[{datetime.utcnow().isoformat()}] [ORCHESTRATOR] Failed to extract actions: {e}")
    
    return []
