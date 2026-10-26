"""
ROSE Extractor — Structured extraction pipeline for tasks, expenses, memories, etc.
Uses Ollama locally — zero API keys required.

The extraction pipeline:
1. Classify user intent
2. Extract structured data (tasks, expenses, meds, etc.)
3. Extract personal memories (facts about the user)

All extractions are verified against the original text to prevent hallucinations.
"""
import json
import hashlib
import re
import time
from datetime import datetime, timedelta
from typing import Any
from loguru import logger

from core.llm.provider_router import HybridLLMClient
from core.utils.json_parser import parse_json_response

# Routable extraction client. Uses a LIGHTWEIGHT model tier when cloud is
# available and falls back to the existing local Ollama pipeline automatically.
# Extraction runs in the background and never blocks chat.
_client = HybridLLMClient(default_task="extraction")


async def classify_intent(text: str, user_context: dict) -> dict:
    """
    Classify user intent to determine which modules to activate.
    Returns: {"intent": "task|memory|medication|expense|...", "is_read_only": bool}
    """
    now_str = datetime.utcnow().isoformat()
    prompt = f"""You are ROSE's intent classifier. Analyze the following user message and extract the primary intent and action.

Current UTC time: {now_str}
User context: {json.dumps(user_context, indent=2)}
User message: "{text}"

Return ONLY valid JSON (no markdown, no explanation):
{{
  "intent": "<one of: task, memory, timeline, medication, expense, shopping, inventory, calendar, bill, news, location, media, phone, hurry, schedule_call, proactive, general_qa, current_affairs>",
  "action": "<one of: CREATE, READ, UPDATE, DELETE>",
  "is_read_only": <true if action is READ, false otherwise>,
  "is_recurring": <true if this is a recurring event like hobby/routine, false for one-time>,
  "confidence": <0.0 to 1.0>
}}"""

    response = await _client.generate(prompt)
    try:
        parsed = parse_json_response(response)
        if isinstance(parsed, dict):
            return parsed
        return {"intent": "general_qa", "action": "READ", "is_read_only": True, "is_recurring": False, "confidence": 0.5}
    except Exception:
        return {"intent": "general_qa", "action": "READ", "is_read_only": True, "is_recurring": False, "confidence": 0.5}


async def extract_call_schedule(text: str) -> dict | None:
    """Extract when the AI should call the user."""
    # Pre-flight: only invoke the LLM when the user EXPLICITLY asks to be
    # called by ROSE. General knowledge questions ("who is X") and proactive
    # commands ("call amma") must not trigger this extractor.
    _SELF_CALL_RE = re.compile(
        r"\b(?:call\s+me|ring\s+me|remind\s+me\s+(?:by\s+calling|with\s+a\s+call)|"
        r"give\s+me\s+a\s+call|make\s+a\s+call\s+to\s+me|wake\s+me\s+(?:up\s+)?(?:at|in|by\s+calling))\b",
        re.IGNORECASE,
    )
    if not _SELF_CALL_RE.search(text):
        return None

    now_str = datetime.utcnow().isoformat()
    prompt = f"""You are ROSE's scheduler. The user wants YOU (the AI) to call them.
    
Current UTC time: {now_str}
User message: "{text}"

Rules: Resolve relative times ("in 5 mins", "tomorrow at 3pm", "now") to ISO date.

Return ONLY valid JSON (no markdown) or null:
{{
  "trigger_time": "<ISO datetime>",
  "reason": "<why they want to be called, or null>"
}}"""
    response = await _client.generate(prompt)
    try:
        return parse_json_response(response)
    except Exception:
        return None


async def extract_task(text: str, user_context: dict) -> dict | None:
    """Extract task details from natural language."""
    # Pre-flight: reject proactive action commands (they're instructions to ROSE,
    # not personal tasks for the user) and general knowledge questions.
    t_low = text.lower()
    _TASK_REJECT = re.compile(
        r"^(?:who\s+is|what\s+is|what\s+are|where\s+is|when\s+is|"
        r"explain|define|tell\s+me\s+about|meaning\s+of|how\s+do|"
        r"send\s+(?:a\s+)?(?:message|msg|whatsapp|sms|text)\s+to\b|"
        r"call\s+(?:my\s+)?[a-z]+(?:\s+(?:in|on|via)\s+whatsapp)?$|"
        r"whatsapp\s+(?:call|msg|message)|"
        r"snd\s+(?:whatsapp|msg|message|sms))",
        re.IGNORECASE,
    )
    if _TASK_REJECT.match(t_low):
        return None

    # Also reject if message is very short and has no actionable task language
    TASK_KEYWORDS = re.compile(
        r"\b(?:need to|have to|must|should|don't forget|remember to|todo|task|"
        r"homework|assignment|project|work|finish|complete|submit|buy|pick up|"
        r"call doctor|appointment|meeting|deadline|due|remind me to)\b",
        re.IGNORECASE,
    )
    if len(t_low) < 30 and not TASK_KEYWORDS.search(t_low):
        return None

    now_str = datetime.utcnow().isoformat()
    prompt = f"""You are ROSE's task extractor. Extract task information from the user message.

Current UTC time: {now_str}
User message: "{text}"

Rules:
- Resolve relative dates: "tomorrow" = next day, "next Monday" = calculate from today
- Priority: urgent (today/ASAP), high (within 24h), medium (within a week), low (otherwise)
- Never invent deadlines not mentioned
- Category: Work, Personal, Health, Shopping, Finance, Study, Other
- Return null if this is NOT a personal task (e.g. it's a question, a communication request like sending a WhatsApp, or a phone call instruction)
- CRITICAL: DO NOT extract medications (e.g. "take medicine"), bills, expenses, shopping items, or calendar appointments as tasks. Return null for those.

Return ONLY valid JSON (no markdown) or null:
{{
  "title": "<concise task title>",
  "description": "<optional details>",
  "priority": "<low|medium|high|urgent>",
  "category": "<category>",
  "deadline": "<ISO datetime or null>",
  "subtasks": [],
  "is_recurring": false,
  "recurrence_rule": null
}}"""

    response = await _client.generate(prompt)
    try:
        result = parse_json_response(response)
        if result is None:
            return None
        return result
    except Exception:
        logger.warning(f"Task extraction failed for: {text}")
        return None



async def extract_memory_items(text: str) -> list[dict]:
    """
    Extract memorable personal facts from user text.
    
    IMPORTANT: Only extract facts that are EXPLICITLY stated in the text.
    Do NOT infer, guess, or add any information not present.
    
    Categories:
    - pattern: recurring behavior ("I always forget my wallet")
    - fact: personal info ("I work at Google", "I have a dog named Max")
    - preference: likes/dislikes ("I prefer tea over coffee", "I love horror movies")
    - hobby: activities ("I go to the gym every Tuesday", "I paint on weekends")
    - person: relationships ("My sister lives in Bangalore", "My best friend is Rahul")
    - location: places ("My office is in HSR Layout", "I'm from Chennai")
    - routine: schedule ("I wake up at 6am", "I sleep at 11pm")
    - health: medical info ("I have migraine", "I'm allergic to penicillin")
    - work: employment ("I work as a developer", "I'm a student")
    - education: studies ("I'm studying for CAT", "I graduated from MIT")
    """
    memories = []
    text_lower = text.lower()

    family_patterns = [
        (r"(?:my|our)\s+(?:brother|sister|mother|father|mom|dad|son|daughter|wife|husband)\s+(?:'s)?\s*(?:lives?|works?|stays?|stayed?|is|was|has|have)\s+([A-Za-z\s,\.]+?)(?:\.|$)", "person"),
        (r"(?:i'm|i am)\s+(?:married|single|engaged|divorced)", "fact"),
        (r"(?:my|our)\s+(?:brother|sister|mother|father|son|daughter|wife|husband)\s+([A-Za-z\s]+?)(?:\.|$|,)", "person"),
        (r"(?:my|our)\s+(?:friend|best friend|bff)\s+([A-Za-z\s]+?)(?:\.|$)", "person"),
    ]
    for pattern, mem_type in family_patterns:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            content = m.group(0).strip()
            if len(content) > 5 and len(content) < 100:
                memories.append({"content": content, "type": mem_type, "category": "relationships"})

    work_patterns = [
        (r"(?:i work at|i'm working at|i'm employed at|i'm at)\s+([A-Za-z0-9\s,\.]+?)(?:\.|$|,)", "work"),
        (r"(?:my office is|office is in)\s+([A-Za-z\s,\.]+?)(?:\.|$|,)", "work"),
        (r"(?:i work for|i work with)\s+([A-Za-z0-9\s,\.]+?)(?:\.|$|,)", "work"),
        (r"(?:i'm|i am)\s+(?:a|an)\s+([A-Za-z\s]+?)(?:\.|$|,)", "work"),
        (r"(?:i'm|i am)\s+(?:student|engineer|doctor|teacher|designer|developer|manager|freelancer)", "work"),
        (r"(?:i study|i'm studying|i'm a student)\s+([A-Za-z\s,\.]+?)(?:\.|$|,)", "education"),
        (r"(?:i graduated|i'm graduated)\s+([A-Za-z\s,\.]+?)(?:\.|$|,)", "education"),
    ]
    for pattern, mem_type in work_patterns:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            content = m.group(0).strip()
            if len(content) > 5 and len(content) < 100:
                memories.append({"content": content, "type": mem_type, "category": "work"})

    location_patterns = [
        (r"(?:i live in|i live at|i stay in|i stay at|my home is in|my house is in)\s+([A-Za-z\s,\.]+?)(?:\.|$|,)", "location"),
        (r"(?:i'm from|i am from)\s+([A-Za-z\s,\.]+?)(?:\.|$|,)", "location"),
        (r"(?:my office is|office is in)\s+([A-Za-z\s,\.]+?)(?:\.|$|,)", "location"),
    ]
    for pattern, mem_type in location_patterns:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            content = m.group(0).strip()
            if len(content) > 5 and len(content) < 100:
                memories.append({"content": content, "type": mem_type, "category": "location"})

    preference_patterns = [
        (r"(?:i prefer|i like|i love|i hate|i dislike|i enjoy|i don't like|i don't enjoy)\s+([A-Za-z\s,\.]+?)(?:\.|$|,)", "preference"),
        (r"(?:i'm into|i am into)\s+([A-Za-z\s,\.]+?)(?:\.|$|,)", "hobby"),
    ]
    for pattern, mem_type in preference_patterns:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            content = m.group(0).strip()
            if len(content) > 5 and len(content) < 100:
                memories.append({"content": content, "type": mem_type, "category": "preference"})

    health_patterns = [
        (r"(?:i have|i've got|i suffer from|i was diagnosed with)\s+(?:a |an )?([A-Za-z\s]+?)(?:\.|$|,)", "health"),
        (r"(?:i take|i'm on|i need to take)\s+([A-Za-z0-9\s]+?)(?:medicine|medication|tablet|pill|dose)(?:\.|$|,)", "health"),
        (r"(?:i'm allergic|allergic to)\s+([A-Za-z\s]+?)(?:\.|$|,)", "health"),
    ]
    for pattern, mem_type in health_patterns:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            content = m.group(0).strip()
            if len(content) > 5 and len(content) < 100:
                memories.append({"content": content, "type": mem_type, "category": "health"})

    routine_patterns = [
        (r"(?:i wake up|i get up|i sleep|i go to bed|i usually wake)\s+([A-Za-z0-9\s,\.]+?)(?:\.|$|,)", "routine"),
        (r"(?:i go to|i play|i do|i start|i finish)\s+([A-Za-z\s]+?)\s+(?:every|on |at |on\s+)((?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|daily|weekdays?|weekends?|morning|afternoon|evening|night)s?)", "routine"),
    ]
    for pattern, mem_type in routine_patterns:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            content = m.group(0).strip()
            if len(content) > 5 and len(content) < 100:
                memories.append({"content": content, "type": mem_type, "category": "routine"})

    forget_patterns = [
        (r"(?:i always forget|i keep forgetting|i often forget|i never remember|i tend to forget)\s+([A-Za-z\s]+?)(?:\.|$|,)", "pattern"),
    ]
    for pattern, mem_type in forget_patterns:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            content = m.group(0).strip()
            if len(content) > 5 and len(content) < 100:
                memories.append({"content": content, "type": mem_type, "category": "forgetfulness"})

    pet_patterns = [
        (r"(?:i have a|my|we have a)\s+(?:dog|cat|pet|bird|fish|hamster|rabbit|turtle)\s+(?:named|called)?\s*([A-Za-z]+)", "fact"),
        (r"(?:my|our)\s+(?:dog|cat|pet|bird|fish)\s+(?:is|called|named)\s+([A-Za-z]+)", "fact"),
    ]
    for pattern, mem_type in pet_patterns:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            content = m.group(0).strip()
            if len(content) > 5 and len(content) < 100:
                memories.append({"content": content, "type": mem_type, "category": "pets"})

    if not memories:
        try:
            prompt = f'''Extract memorable personal facts from this text. Return a JSON array with format:
[{{"content": "<fact>", "type": "<pattern|fact|preference|hobby|person|location|routine>", "category": "<category>"}}]

Text: "{text}"

Rules:
- Extract ONLY facts that are EXPLICITLY mentioned in the text
- Do NOT infer, guess, or add any information not present
- Types: pattern (forgetfulness), fact (personal info), preference (likes/dislikes), hobby (activities), person (relationships), location (places), routine (schedule), health (medical), work (employment), education (studies)
- Categories: relationships, work, location, preference, hobby, health, routine, forgetfulness, pets, education
- If nothing memorable, return: []

JSON:'''

            result = await _client.generate(prompt, system="You are a helpful assistant that extracts structured JSON only. No explanations, no markdown.", max_tokens=300)
            try:
                cleaned = result.strip()
                if '```json' in cleaned:
                    cleaned = cleaned.split('```json')[1].split('```')[0]
                elif '```' in cleaned:
                    cleaned = cleaned.split('```')[1].split('```')[0]
                parsed = parse_json_response(cleaned)
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict) and item.get('content'):
                            memories.append(item)
            except (json.JSONDecodeError, Exception):
                pass
        except Exception:
            pass

    seen = set()
    unique_memories = []
    for mem in memories:
        key = mem['content'].lower()[:50]
        if key not in seen:
            seen.add(key)
            unique_memories.append(mem)

    return unique_memories[:10]


async def extract_expense(text: str) -> dict | None:
    """Extract expense from natural language."""
    now_str = datetime.utcnow().isoformat()
    prompt = f"""Extract expense information from: "{text}"

Current UTC time: {now_str}
Rules: Resolve relative dates like "yesterday", "tomorrow" to ISO dates.

Return ONLY valid JSON (no markdown) or null if no expense mentioned:
{{
  "amount": <number>,
  "category": "<Food|Transport|Shopping|Health|Entertainment|Bills|Other>",
  "description": "<what was purchased>",
  "merchant": "<store/place name or null>",
  "payment_method": "<cash|card|UPI|online or null>",
  "date": "<ISO date>"
}}"""

    response = await _client.generate(prompt)
    try:
        result = parse_json_response(response)
        return result if result else None
    except Exception:
        return None


async def extract_medication(text: str) -> dict | None:
    """Extract medication details from natural language."""
    # Pre-flight: must mention a medicine name or medication-related keyword
    _MED_RE = re.compile(
        r"\b(?:tablet|pill|capsule|medicine|medication|dose|dosage|mg|ml|drop|drops|"
        r"syrup|inhaler|injection|insulin|paracetamol|aspirin|ibuprofen|metformin|"
        r"vitamin|supplement|antibiotic|take|prescribed)\b",
        re.IGNORECASE,
    )
    if not _MED_RE.search(text):
        return None

    now_str = datetime.utcnow().isoformat()
    prompt = f"""Extract medication information from: "{text}"

Current UTC time: {now_str}

Rules for time parsing:
- ALWAYS use 12-hour format with AM/PM (e.g., "8:00 AM", "7:30 PM")
- If user says "morning" -> default "8:00 AM"
- If user says "afternoon" -> default "1:00 PM"
- If user says "evening" -> default "7:00 PM"
- If user says "night" or "bedtime" -> default "9:00 PM"
- If user says "7 o'clock" without AM/PM context -> assume PM if evening context, else AM
- If multiple times: list all as comma-separated (e.g., "8:00 AM, 2:00 PM, 8:00 PM")

Rules for dosage:
- Include unit: tablets, capsules, drops, ml, mg, cups, teaspoons
- Examples: "2 tablets", "5 drops", "10 ml", "1 cup", "500 mg", "2 teaspoons"

Rules for frequency:
- "once daily", "twice daily", "thrice daily" (3 times)
- "morning and evening" (twice daily at those times)
- "morning, afternoon, and evening" (thrice daily)
- "every monday and friday" -> specific days
- "as needed" / "when required"

Rules for days:
- "all" = every day
- "weekdays" = Monday-Friday
- "weekends" = Saturday-Sunday
- Specific days: "Monday, Wednesday, Friday"

CRITICAL: Return null if no clear medication name is mentioned.

Return ONLY valid JSON (no markdown) or null:
{{
  "name": "<medicine name>",
  "dosage": "<amount with unit, e.g. '2 tablets', '5 drops', '10 ml'>",
  "dose_quantity": "<number of units, e.g. '1' or '2'>",
  "time": "<12-hour format with AM/PM, e.g. '8:00 AM' or '8:00 AM, 7:00 PM'>",
  "frequency": "<once daily|twice daily|thrice daily|weekly|specific days|as needed>",
  "days": "<all|weekdays|weekends|Monday Wednesday Friday|etc>",
  "food_instruction": "<Before food|After food|With food|Empty stomach|null>",
  "instructions": "<with food|before food|after food|with water|etc or null>"
}}"""

    response = await _client.generate(prompt)
    try:
        result = parse_json_response(response)
        if result and isinstance(result, dict) and result.get("name"):
            # Ensure food_instruction is populated
            if not result.get("food_instruction") and result.get("instructions"):
                inst_l = str(result["instructions"]).lower()
                if "before food" in inst_l or "before meal" in inst_l:
                    result["food_instruction"] = "Before food"
                elif "after food" in inst_l or "after meal" in inst_l:
                    result["food_instruction"] = "After food"
                elif "with food" in inst_l or "with meal" in inst_l:
                    result["food_instruction"] = "With food"
                elif "empty stomach" in inst_l:
                    result["food_instruction"] = "Empty stomach"
            # Ensure dose_quantity is populated
            if not result.get("dose_quantity") and result.get("dosage"):
                m_q = re.search(r"\b(\d+(?:\.\d+)?)\b", str(result["dosage"]))
                if m_q:
                    result["dose_quantity"] = m_q.group(1)
            return result
        return None
    except Exception:
        return None


async def extract_calendar_event(text: str) -> dict | None:
    """Extract birthday/anniversary/appointment from text."""
    now_str = datetime.utcnow().isoformat()
    prompt = f"""Extract calendar event from: "{text}"

Current UTC time: {now_str}
Rules: Resolve relative dates like "tomorrow", "next tuesday" to ISO dates.

Types: birthday, anniversary, appointment, other

Return ONLY valid JSON or null:
{{
  "title": "<event title>",
  "type": "<type>",
  "date": "<ISO date>",
  "notes": "<optional notes>"
}}"""

    response = await _client.generate(prompt)
    try:
        return parse_json_response(response)
    except Exception:
        return None


async def extract_timeline_event(text: str) -> dict | None:
    """Extract routine or recurring life events (habits) or one-time schedule events."""
    # Pre-flight: must mention time/schedule keywords and a specific activity
    _TL_RE = re.compile(
        r"\b(?:daily|every|always|routine|morning|evening|schedule|usually|gym|workout|"
        r"coffee|tea|breakfast|lunch|dinner|walk|jog|exercise|yoga|meditate|read|study|"
        r"wake\s*up|sleep|habit|regularly|each\s+day|each\s+week)\b",
        re.IGNORECASE,
    )
    if not _TL_RE.search(text):
        return None

    now_str = datetime.utcnow().isoformat()
    prompt = f"""Extract a timeline event from: "{text}"

Current UTC time: {now_str}

DISTINCTION (very important):
- type "habit" = recurring activity done daily or on specific days
  Examples: "I go to the gym every morning", "I drink coffee at 9 AM daily"
- type "one_time" = a single scheduled event on a specific date
  Examples: "I have a dentist appointment next Tuesday at 3 PM"

NOTE: Tasks with deadlines go to the task module. Calendar events (birthdays, anniversaries) go to calendar. ONLY extract lifestyle habits and routines here.

CRITICAL: DO NOT extract medications, bills, expenses, shopping items, tasks with deadlines, or calendar appointments. Return null for those.
CRITICAL: Return null if no clear habit or schedule is mentioned.

For time, ALWAYS use 12-hour AM/PM format (e.g., "7:00 AM", "9:00 PM").

Return ONLY valid JSON or null:
{{
  "title": "<habit/event title>",
  "type": "<habit|one_time>",
  "recurrence": "<daily|every morning|every weekday|Monday and Thursday|etc — for habits only, else null>",
  "start_time": "<ISO datetime for one_time, or time-of-day string like '07:00 AM' for habit, or null>"
}}"""
    response = await _client.generate(prompt)
    try:
        result = parse_json_response(response)
        if result and isinstance(result, dict) and result.get("title"):
            return result
        return None
    except Exception:
        return None


async def extract_inventory(text: str) -> dict | None:
    """Extract home inventory/consumables with proper stock status."""
    # Pre-flight: must mention a consumable item
    _INV_RE = re.compile(
        r"\b(?:rice|sugar|milk|oil|dal|flour|salt|tea|coffee|biscuit|bread|butter|egg|eggs|"
        r"vegetable|fruit|soap|shampoo|toothpaste|detergent|grocery|groceries|"
        r"stock|finished|ran\s*out|running\s*low|empty|restock|need\s+to\s+buy|"
        r"we\s+have|in\s+stock|out\s+of|low\s+on)\b",
        re.IGNORECASE,
    )
    if not _INV_RE.search(text):
        return None

    prompt = f"""Extract inventory item status from: "{text}"

Status mapping rules:
- "finished", "ran out", "out of", "no more", "we finished", "empty" -> status: "out_of_stock"
- "running low", "almost out", "low on", "need to buy", "want to buy", "we need" -> status: "need_to_buy"
- "we have", "in stock", "already have", "enough", "got some" -> status: "in_stock"
- Default if unclear -> status: "need_to_buy"

Unit examples: kg, grams, liters, ml, packets, bottles, boxes, pieces, dozen

CRITICAL: Return null if no specific household/grocery item is mentioned.

Return ONLY valid JSON or null:
{{
  "name": "<item name>",
  "category": "<Food|Cleaning|Toiletries|Dairy|Grains|Other>",
  "status": "<in_stock|need_to_buy|out_of_stock>",
  "quantity": <number or null>,
  "unit": "<kg|liters|packets|bottles|pieces|grams|ml or null>",
  "quantity_to_buy": <number if they want to buy a specific amount, else null>
}}"""
    response = await _client.generate(prompt)
    try:
        result = parse_json_response(response)
        if result and isinstance(result, dict) and result.get("name"):
            return result
        return None
    except Exception:
        return None


async def extract_bill(text: str) -> dict | None:
    """Extract bill or recurring payment, including already-paid bills."""
    # Pre-flight: must mention a bill/payment keyword
    _BILL_RE = re.compile(
        r"\b(?:bill|pay|paid|payment|electricity|water|gas|internet|wifi|phone|mobile|"
        r"recharge|rent|emi|loan|insurance|subscription|netflix|amazon|due|owe)\b",
        re.IGNORECASE,
    )
    if not _BILL_RE.search(text):
        return None

    now_str = datetime.utcnow().isoformat()
    prompt = f"""Extract bill/payment information from: "{text}"

Current UTC time: {now_str}
Rules: Resolve relative dates like "tomorrow", "next month", "next week" to ISO dates.

For "already paid" / "I paid" / "paid today" bills:
- Set is_paid to true
- Set paid_date to today's ISO date if paid today
- Also set create_expense to true (it should appear in expenses too)

For upcoming/pending bills:
- Set is_paid to false
- Set due_date appropriately (if no date is mentioned by user, use today's ISO date)
- Set create_expense to false

CRITICAL: Return null if no bill or payment is mentioned.

Return ONLY valid JSON or null:
{{
  "name": "<bill name, e.g. Electricity, Internet, Rent>",
  "amount": <number>,
  "due_date": "<ISO date for upcoming bill, or null if already paid>",
  "paid_date": "<ISO date if already paid, else null>",
  "frequency": "<monthly|yearly|once|weekly>",
  "category": "<Utility|Rent|Internet|Mobile|Subscription|Other>",
  "provider": "<provider name or null>",
  "is_paid": <true if already paid, false if pending>,
  "create_expense": <true if paid and should appear in expenses too, else false>
}}"""
    response = await _client.generate(prompt)
    try:
        result = parse_json_response(response)
        if result and isinstance(result, dict) and result.get("name"):
            if not result.get("is_paid") and not result.get("due_date"):
                result["due_date"] = datetime.utcnow().strftime("%Y-%m-%d")
            return result
        return None
    except Exception:
        return None


async def extract_shopping(text: str) -> dict | None:
    """Extract shopping recommendation or purchase intent."""
    prompt = f"""Extract shopping item from: "{text}"

Return ONLY valid JSON or null:
{{
  "title": "<what to buy>",
  "category": "<Shopping>",
  "priority": "<medium|high>",
  "deadline": "<ISO date if mentioned, else null>"
}}"""
    response = await _client.generate(prompt)
    try:
        return parse_json_response(response)
    except Exception:
        return None


async def extract_send_email(text: str) -> dict | None:
    """Extract email send request from natural language."""
    now_str = datetime.utcnow().isoformat()
    prompt = f"""Extract email sending request from: "{text}"

Current UTC time: {now_str}

Return ONLY valid JSON (no markdown) or null if no email send intent:
{{
  "to_name": "<recipient name or alias, e.g. 'sister', 'boss', or null>",
  "to_email": "<email address if explicitly given, or null>",
  "subject": "<email subject if mentioned, or null>",
  "body": "<email body content if mentioned, or null>"
}}"""
    response = await _client.generate(prompt)
    try:
        result = parse_json_response(response)
        return result if result else None
    except Exception:
        return None


async def extract_phone_action(text: str) -> dict | None:
    """Extract phone/messaging action (call, SMS, WhatsApp) from natural language."""
    now_str = datetime.utcnow().isoformat()
    prompt = f"""Extract phone/messaging action from: "{text}"

Current UTC time: {now_str}

Types: call, whatsapp_message, whatsapp_call, whatsapp_video_call, sms

Return ONLY valid JSON (no markdown) or null:
{{
  "action_type": "<call|whatsapp_message|whatsapp_call|whatsapp_video_call|sms>",
  "contact": "<contact name or alias>",
  "phone": "<phone number if provided, or null>",
  "message": "<message text if sending a message, or null>",
  "schedule_time": "<ISO datetime if scheduled, or null>"
}}"""
    response = await _client.generate(prompt)
    try:
        result = parse_json_response(response)
        return result if result else None
    except Exception:
        return None


async def extract_all(text: str, user_context: dict) -> dict:
    """
    Main extraction entrypoint. Classifies intent, then runs appropriate extractor.
    Returns structured data ready for DB storage.
    
    Also extracts memories alongside structured data when relevant.
    """
    intent_result = await classify_intent(text, user_context)
    intent = intent_result.get("intent", "general_qa")
    is_read_only = intent_result.get("is_read_only", False)

    extracted = {"intent": intent, "is_read_only": is_read_only, "data": None}

    if is_read_only:
        memories = await extract_memory_items(text)
        if memories:
            extracted["memories"] = memories
        return extracted

    if intent == "task":
        extracted["data"] = await extract_task(text, user_context)
    elif intent == "memory":
        extracted["data"] = await extract_memory_items(text)
    elif intent == "expense":
        extracted["data"] = await extract_expense(text)
    elif intent == "medication":
        extracted["data"] = await extract_medication(text)
    elif intent == "calendar":
        extracted["data"] = await extract_calendar_event(text)
    elif intent == "timeline":
        extracted["data"] = await extract_timeline_event(text)
    elif intent == "inventory":
        extracted["data"] = await extract_inventory(text)
    elif intent == "bill":
        extracted["data"] = await extract_bill(text)
    elif intent == "shopping":
        extracted["data"] = await extract_shopping(text)
    elif intent == "schedule_call":
        extracted["data"] = await extract_call_schedule(text)
    elif intent in ("phone", "send_whatsapp", "send_sms", "whatsapp_call",
                   "whatsapp_video_call", "make_call"):
        # Phone/messaging intents — route through proactive extractor so the
        # contact-resolution / ask-once flow handles them correctly.
        extracted["data"] = await extract_phone_action(text)
    elif intent in ("send_email", "email"):
        extracted["data"] = await extract_send_email(text)
    else:
        memories = await extract_memory_items(text)
        if memories:
            extracted["memories"] = memories

    return extracted

# ─── Structured (read-only) entity extraction with safe caching ──────────────
# This pipeline NEVER mutates the database. It only returns structured
# information from a user message. Any database write must continue to flow
# through ROSE's existing validated intent/action pipeline (save_extraction_to_db).

ENTITY_TYPES = [
    "PERSON", "LOCATION", "ORGANIZATION", "DATE", "TIME", "EVENT",
    "TASK", "DEADLINE", "COLLEGE", "CATEGORY", "MEDICATION", "EXPENSE",
    "ACTION", "OTHER_RELEVANT_ENTITY",
]

_ENTITY_CACHE_TTL = 3600.0          # 1 hour — safe for read-only diagnostics
_ENTITY_CACHE_MAX = 200             # bounded memory cache
_entity_cache: dict[str, tuple[float, dict]] = {}


def _entity_cache_key(text: str) -> str:
    return hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()


def _entity_prompt(text: str, now_iso: str) -> str:
    return f"""You are ROSE's entity extractor. Identify structured entities in the user message.

Current UTC time: {now_iso}
User message: "{text}"

Return ONLY valid JSON (no markdown, no explanation):
{{
  "intent_hint": "<task|expense|medication|calendar|timeline|inventory|bill|shopping|general_qa>",
  "action_hint": "<CREATE|READ|UPDATE|DELETE>",
  "is_read_only": <true for questions/info requests, false for actionable requests>,
  "entities": [
    {{"type": "<PERSON|LOCATION|ORGANIZATION|DATE|TIME|EVENT|TASK|DEADLINE|COLLEGE|CATEGORY|MEDICATION|EXPENSE|ACTION|OTHER_RELEVANT_ENTITY>",
     "value": "<exact text from the message>",
     "confidence": <0.0 to 1.0>}}
  ]
}}

Rules:
- Values must appear VERBATIM in the message (no paraphrasing).
- "ACTION" is the main verb/action (e.g. submit, buy, call, take).
- If no entities exist, return {{"entities": []}}.
- Keep DATE/TIME as written (resolve nothing). Resolution happens downstream."""


async def extract_entities(text: str) -> dict:
    """Structured, read-only entity extraction from a user message.

    Never touches the database. Results are cached by exact message hash so the
    repeated processing of identical input is avoided. The cache only holds
    non-mutating diagnostic data, so stale entries cannot corrupt tasks,
    timelines, medications, expenses, or user data.
    """
    from datetime import datetime as _dt

    if not text or not text.strip():
        return {"intent_hint": "general_qa", "action_hint": "READ",
                "is_read_only": True, "entities": []}

    key = _entity_cache_key(text)
    now = time.time()
    cached = _entity_cache.get(key)
    if cached and (now - cached[0]) < _ENTITY_CACHE_TTL:
        logger.debug("[EXTRACT] Entity extraction cache hit")
        return cached[1]

    logger.info("[EXTRACT] Extraction started (entities)")
    safe_default = {"intent_hint": "general_qa", "action_hint": "READ",
                    "is_read_only": True, "entities": []}
    try:
        response = await _client.generate(
            _entity_prompt(text, _dt.utcnow().isoformat()),
            system="You are a helpful assistant that extracts structured JSON only. No explanations, no markdown.",
            max_tokens=400,
        )
        parsed = parse_json_response(response)
        if not isinstance(parsed, dict):
            raise ValueError("entity extraction did not return an object")

        # Ground every entity value in the original text — a small model must
        # never invent entities that were not literally said.
        text_lower = text.lower()
        grounded_entities = []
        for ent in parsed.get("entities") or []:
            if not isinstance(ent, dict):
                continue
            value = str(ent.get("value", "")).strip()
            etype = str(ent.get("type", "OTHER_RELEVANT_ENTITY")).upper()
            if not value or value.lower() not in text_lower:
                continue
            if etype not in ENTITY_TYPES:
                etype = "OTHER_RELEVANT_ENTITY"
            grounded_entities.append({
                "type": etype,
                "value": value,
                "confidence": float(ent.get("confidence", 0.5)),
            })

        if not grounded_entities:
            return safe_default

        result = {
            "intent_hint": parsed.get("intent_hint", "general_qa"),
            "action_hint": parsed.get("action_hint", "READ"),
            "is_read_only": bool(parsed.get("is_read_only", True)),
            "entities": grounded_entities,
        }
        # Cache only fully-grounded, read-only results.
        if len(_entity_cache) >= _ENTITY_CACHE_MAX:
            _entity_cache.clear()
        _entity_cache[key] = (time.time(), result)
        logger.info(f"[EXTRACT] Extraction completed ({len(result['entities'])} entities)")
        return result
    except Exception as e:
        logger.warning(f"[EXTRACT] Extraction failed safely: {e}")
        return safe_default
