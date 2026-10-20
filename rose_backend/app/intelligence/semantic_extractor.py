"""
ROSE Semantic Extractor — LangExtract + Ollama pipeline.
Replaces keyword-based routing with meaning-based extraction.
Uses qwen2.5:7b locally. Does NOT execute any DB operations.
"""
import os
import textwrap
from typing import Any
import langextract as lx

OLLAMA_MODEL_ID = os.environ.get("OLLAMA_MODEL", "qwen2.5:0.5b")
OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")

_RESOLVED_MODEL: str | None = None

def get_effective_model_id(configured: str | None = None) -> str:
    """Auto-detect available models in Ollama, falling back to installed model."""
    global _RESOLVED_MODEL
    target = configured or os.environ.get("OLLAMA_MODEL", "qwen2.5:0.5b")
    if _RESOLVED_MODEL and not configured:
        return _RESOLVED_MODEL

    url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    try:
        import urllib.request
        import json
        req = urllib.request.Request(f"{url}/api/tags", headers={"User-Agent": "ROSE/4.0"})
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            data = json.loads(resp.read().decode())
            available = [m.get("name", "") for m in data.get("models", [])]
            for m in available:
                if m == target or m.split(":")[0] == target.split(":")[0]:
                    _RESOLVED_MODEL = m
                    return m
            if available:
                from loguru import logger
                logger.info(f"[SEMANTIC] Configured model '{target}' not found in Ollama. Auto-fallback to '{available[0]}'")
                _RESOLVED_MODEL = available[0]
                return available[0]
    except Exception:
        pass

    _RESOLVED_MODEL = target
    return target

ROSE_SYSTEM_PROMPT = textwrap.dedent("""
    You are ROSE\'s semantic understanding engine.

    Your job is to understand the MEANING of the user\'s complete message.
    NEVER classify a message using keyword matching alone.

    Understand:
    - what the user is trying to accomplish
    - the domain involved
    - the action (create / update / delete / read / mark_done)
    - entities (names, items, amounts, medicine names, bill names)
    - dates and times (relative or absolute)
    - amounts and quantities
    - people mentioned
    - communication channels (WhatsApp, SMS, call)
    - references such as "it", "that", "this", "the previous one"
    - corrections ("No, September", "Make it 10 AM", "Change that to Friday")
    - whether multiple actions are requested in one message

    ROSE domains:
    TASK         - one-time completable work items with a deadline
    MEDICATION   - medicine name, dosage, frequency, when to take
    EXPENSE      - money spent, budget setting
    CALENDAR     - important dates, appointments, birthdays, anniversaries
    SHOPPING     - products to buy online (triggers image+link search)
    INVENTORY    - home stock status (rice finished, sugar low)
    BILL         - recurring payment due dates (electricity, rent, EMI)
    COMMUNICATION - calls, messages, WhatsApp, SMS
    MEMORY       - explicit "remember that" / preferences / personal facts
    REMINDER     - alerts/notifications at a specific time
    WEB_SEARCH   - factual questions needing internet search
    CONVERSATION - normal chat, no structured action needed

    Domain selection rules:
    - "rice" -> INVENTORY if home stock, SHOPPING if buying online, EXPENSE if money spent
    - "call" -> COMMUNICATION if calling someone, REMINDER if setting a reminder to call
    - "assignment" -> TASK only if user has work to complete
    - "buy X" / "need you to buy X" for groceries (milk, bread) -> INVENTORY. NEVER classify grocery buying as TASK.
    - "electricity bill" -> BILL (recurring payment tracking)
    - "spent 800 on groceries" -> EXPENSE
    - "remind me to take medicine at 9 AM" -> MEDICATION (medicine is primary)
    - "remember I prefer dark mode" -> MEMORY
    - "who is the CM of Kerala" -> WEB_SEARCH
    - Corrections like "No, September" modify the previous context entity
    - "it", "that", "this" are references to the previous entity

    Domain selection rules (EXTRA — apply these before guessing):
    - "my mobile recharge is on the 12th" / "recharge due on 12th"
      -> BILL. A mobile recharge IS a recurring payment, NOT a calendar event.
    - "electricity bill", "water bill", "rent", "EMI", "subscription"
      -> BILL (recurring payment tracking).
    - "I work at TCS" / "I am a teacher" / "I work as an engineer" /
      "my office is in Kochi" / "I study at NIT"
      -> MEMORY (a lasting personal fact about the user, not a task).
    - "I have a habit of forgetting my wallet when I go outside" /
      "I always forget my keys" / "I usually skip breakfast"
      -> MEMORY (a recurring personal pattern worth remembering).
    - Personal facts (job, workplace, family, health, preferences, habits)
      are ALWAYS MEMORY. They are never TASK or CALENDAR.

    Completion / status rules (these MUST be understood):
    - "I have finished the DBMS assignment" / "I completed my homework" /
      "the report is done" / "mark the DBMS assignment as complete"
      -> intent MARK_DONE, domain TASK, entity TASK with the task name.
    - "I paid the electricity bill" / "the bill is paid" / "paid the rent"
      -> intent MARK_BILL_PAID, domain BILL, entity with the bill name.
    - A completion ALWAYS refers to work that already exists. NEVER emit
      CREATE_TASK for a completion — create is only for brand-new work items.
    - Keep the task name exactly as the user says it (e.g. "DBMS assignment",
      "homework", "the report") so it can be matched to the existing record.

    CRITICAL RULE FOR GROCERIES AND BUYING:
    - If the user asks to "buy", "need to buy", "get", or "add" grocery items (e.g., "milk", "biscuit", "bread", "rice", "flour"), or says an item is "finished" or "over":
      You MUST set domain to INVENTORY and intent to UPDATE_INVENTORY. Extract item name cleanly (e.g. "Milk", "Flour"), quantity, and unit. NEVER classify grocery requests as TASK, EXPENSE, or MARK_DONE.

    CRITICAL RULE FOR BIRTHDAYS AND EVENTS:
    - Birthdays ("Amma's birthday", "Dad's birthday", "Rahul's birthday"), anniversaries, and appointments are ALWAYS CALENDAR (domain: CALENDAR, intent: CREATE_CALENDAR).
      They are NEVER BILL! Bills are strictly financial utility payments (electricity, water, wifi, rent, EMI).

    CRITICAL RULE FOR BILLS:
    - "I need to pay the electricity bill 1450 rupees" -> domain: BILL, intent: CREATE_BILL, entity: "Electricity", amount: 1450.

    CRITICAL RULE FOR MEALS AND DAILY ROUTINES:
    - Meals ("breakfast", "lunch", "dinner", "supper", "tea", "coffee"), sleeping, waking up, gym, workout, walk are DAILY ROUTINES (domain: TIMELINE, intent: CREATE_ROUTINE).
    - NEVER classify meals or daily habits as BILL or EXPENSE! Bills are strictly utility and invoice payments.

    Extract only information supported by the user\'s message.
    Do NOT invent dates, times, amounts, people or records.
""")

EXAMPLES = [
    lx.data.ExampleData(
        text="I\'ve got to hand in my DBMS work by Friday.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="hand in my DBMS work", attributes={"value": "CREATE_TASK"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="DBMS work", attributes={"value": "TASK"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="DBMS work", attributes={"type": "TASK", "name": "DBMS assignment"}),
            lx.data.Extraction(extraction_class="date", extraction_text="Friday", attributes={"value": "RELATIVE_DATE", "relative": "friday"}),
        ],
    ),
    lx.data.ExampleData(
        text="I take Paracetamol 500mg twice a day.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="take Paracetamol", attributes={"value": "CREATE_MEDICATION"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="Paracetamol 500mg", attributes={"value": "MEDICATION"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="Paracetamol 500mg", attributes={"type": "MEDICATION", "name": "Paracetamol", "dosage": "500mg", "frequency": "twice daily"}),
        ],
    ),
    lx.data.ExampleData(
        text="Remind me to call mom at 7 PM.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="remind me to call mom", attributes={"value": "CREATE_REMINDER"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="call mom", attributes={"value": "REMINDER"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="call mom", attributes={"type": "REMINDER", "name": "Call mom", "reminder_type": "call"}),
            lx.data.Extraction(extraction_class="time", extraction_text="7 PM", attributes={"value": "19:00"}),
        ],
    ),
    lx.data.ExampleData(
        text="Can you make a WhatsApp call to Arya?",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="make a WhatsApp call", attributes={"value": "CALL"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="WhatsApp call to Arya", attributes={"value": "COMMUNICATION"}),
            lx.data.Extraction(extraction_class="person", extraction_text="Arya", attributes={"name": "Arya"}),
            lx.data.Extraction(extraction_class="channel", extraction_text="WhatsApp", attributes={"value": "WHATSAPP"}),
        ],
    ),
    lx.data.ExampleData(
        text="We ran out of rice.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="ran out of rice", attributes={"value": "UPDATE_INVENTORY"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="rice", attributes={"value": "INVENTORY"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="rice", attributes={"type": "INVENTORY_ITEM", "name": "rice", "status": "OUT_OF_STOCK"}),
        ],
    ),
    lx.data.ExampleData(
        text="I want to buy Nike shoes under 3000.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="buy Nike shoes", attributes={"value": "CREATE_SHOPPING_ITEM"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="Nike shoes", attributes={"value": "SHOPPING"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="Nike shoes", attributes={"type": "SHOPPING_ITEM", "name": "Nike shoes", "search_query": "Nike shoes under 3000"}),
            lx.data.Extraction(extraction_class="amount", extraction_text="3000", attributes={"value": "3000", "type": "budget"}),
        ],
    ),
    lx.data.ExampleData(
        text="I spent 500 on groceries today.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="spent 500 on groceries", attributes={"value": "CREATE_EXPENSE"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="groceries", attributes={"value": "EXPENSE"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="groceries", attributes={"type": "EXPENSE", "category": "Groceries"}),
            lx.data.Extraction(extraction_class="amount", extraction_text="500", attributes={"value": "500", "currency": "INR"}),
            lx.data.Extraction(extraction_class="date", extraction_text="today", attributes={"value": "TODAY"}),
        ],
    ),
    lx.data.ExampleData(
        text="Electricity bill due on the 25th.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="Electricity bill due", attributes={"value": "CREATE_BILL"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="electricity bill", attributes={"value": "BILL"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="electricity bill", attributes={"type": "BILL", "name": "Electricity", "recurring": "true", "frequency": "monthly"}),
            lx.data.Extraction(extraction_class="date", extraction_text="25th", attributes={"value": "DAY_OF_MONTH", "day": "25"}),
        ],
    ),
    lx.data.ExampleData(
        text="I paid my electricity bill today.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="paid my electricity bill", attributes={"value": "MARK_BILL_PAID"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="electricity bill", attributes={"value": "BILL"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="electricity bill", attributes={"type": "BILL", "name": "Electricity", "status": "PAID"}),
            lx.data.Extraction(extraction_class="date", extraction_text="today", attributes={"value": "TODAY"}),
        ],
    ),
    lx.data.ExampleData(
        text="My sister\'s wedding is on December 12.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="sister\'s wedding is on December 12", attributes={"value": "CREATE_CALENDAR"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="wedding", attributes={"value": "CALENDAR"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="sister\'s wedding", attributes={"type": "CALENDAR", "name": "Sister\'s wedding", "event_type": "wedding"}),
            lx.data.Extraction(extraction_class="date", extraction_text="December 12", attributes={"value": "December 12", "month": "12", "day": "12"}),
        ],
    ),
    lx.data.ExampleData(
        text="Amma\'s birthday is on 25th October.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="Amma\'s birthday is on 25th October", attributes={"value": "CREATE_CALENDAR"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="birthday", attributes={"value": "CALENDAR"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="Amma\'s birthday", attributes={"type": "CALENDAR", "name": "Amma\'s birthday", "event_type": "birthday"}),
            lx.data.Extraction(extraction_class="date", extraction_text="25th October", attributes={"value": "October 25", "month": "10", "day": "25"}),
        ],
    ),
    lx.data.ExampleData(
        text="Remember that I prefer WhatsApp calls over notifications.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="Remember that I prefer WhatsApp calls", attributes={"value": "SAVE_MEMORY"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="prefer WhatsApp calls", attributes={"value": "MEMORY"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="prefer WhatsApp calls over notifications", attributes={"type": "MEMORY", "category": "preference", "content": "Prefers WhatsApp calls over notifications"}),
        ],
    ),
    lx.data.ExampleData(
        text="Make it 10 AM.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="Make it 10 AM", attributes={"value": "UPDATE"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="it", attributes={"value": "CORRECTION"}),
            lx.data.Extraction(extraction_class="reference", extraction_text="it", attributes={"type": "PREVIOUS_ACTIVE_ENTITY"}),
            lx.data.Extraction(extraction_class="time", extraction_text="10 AM", attributes={"value": "10:00"}),
        ],
    ),
    lx.data.ExampleData(
        text="No, September, not October.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="No, September, not October", attributes={"value": "CORRECTION"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="September", attributes={"value": "CORRECTION"}),
            lx.data.Extraction(extraction_class="date", extraction_text="September", attributes={"value": "September", "type": "CORRECTED_VALUE"}),
        ],
    ),
    lx.data.ExampleData(
        text="The rice is finished, add it to my shopping list and remind me tomorrow.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="rice is finished", attributes={"value": "UPDATE_INVENTORY"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="rice", attributes={"value": "INVENTORY"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="rice", attributes={"type": "INVENTORY_ITEM", "name": "rice", "status": "OUT_OF_STOCK"}),
            lx.data.Extraction(extraction_class="intent", extraction_text="add it to my shopping list", attributes={"value": "CREATE_SHOPPING_ITEM"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="shopping list", attributes={"value": "SHOPPING"}),
            lx.data.Extraction(extraction_class="intent", extraction_text="remind me tomorrow", attributes={"value": "CREATE_REMINDER"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="remind", attributes={"value": "REMINDER"}),
            lx.data.Extraction(extraction_class="date", extraction_text="tomorrow", attributes={"value": "RELATIVE_DATE", "relative": "tomorrow"}),
        ],
    ),
    lx.data.ExampleData(
        text="I need you buy two packets of milk.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="buy two packets of milk", attributes={"value": "UPDATE_INVENTORY"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="milk", attributes={"value": "INVENTORY"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="milk", attributes={"type": "INVENTORY_ITEM", "name": "milk", "quantity": "two packets", "status": "OUT_OF_STOCK"}),
        ],
    ),
    lx.data.ExampleData(
        text="Who is the Chief Minister of Kerala?",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="Who is the Chief Minister of Kerala", attributes={"value": "SEARCH"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="Chief Minister of Kerala", attributes={"value": "WEB_SEARCH"}),
        ],
    ),
    lx.data.ExampleData(
        text="Open YouTube",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="Open YouTube", attributes={"value": "OPEN_APP"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="YouTube", attributes={"value": "DEVICE"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="YouTube", attributes={"type": "APP", "name": "YouTube"}),
        ],
    ),
    lx.data.ExampleData(
        text="I have finished the DBMS assignment.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="finished the DBMS assignment", attributes={"value": "MARK_DONE"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="DBMS assignment", attributes={"value": "TASK"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="DBMS assignment", attributes={"type": "TASK", "name": "DBMS assignment"}),
        ],
    ),
    lx.data.ExampleData(
        text="I completed my homework and the report is done too.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="completed my homework", attributes={"value": "MARK_DONE"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="homework", attributes={"value": "TASK"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="homework", attributes={"type": "TASK", "name": "homework"}),
            lx.data.Extraction(extraction_class="intent", extraction_text="the report is done", attributes={"value": "MARK_DONE"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="report", attributes={"value": "TASK"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="report", attributes={"type": "TASK", "name": "report"}),
        ],
    ),
    lx.data.ExampleData(
        text="I paid the electricity bill.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="paid the electricity bill", attributes={"value": "MARK_BILL_PAID"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="electricity bill", attributes={"value": "BILL"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="electricity bill", attributes={"type": "BILL", "name": "electricity"}),
        ],
    ),
    lx.data.ExampleData(
        text="My mobile recharge is on the 12th.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="mobile recharge is on the 12th", attributes={"value": "CREATE_BILL"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="mobile recharge", attributes={"value": "BILL"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="mobile recharge", attributes={"type": "BILL", "name": "mobile recharge"}),
            lx.data.Extraction(extraction_class="date", extraction_text="12th", attributes={"value": "RELATIVE_DATE", "day": "12"}),
        ],
    ),
    lx.data.ExampleData(
        text="I work at TCS.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="I work at TCS", attributes={"value": "SAVE_MEMORY"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="work at TCS", attributes={"value": "MEMORY"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="I work at TCS", attributes={"type": "MEMORY", "name": "Works at TCS"}),
        ],
    ),
    lx.data.ExampleData(
        text="I have a habit of forgetting my wallet when I go outside.",
        extractions=[
            lx.data.Extraction(extraction_class="intent", extraction_text="habit of forgetting my wallet", attributes={"value": "SAVE_MEMORY"}),
            lx.data.Extraction(extraction_class="domain", extraction_text="habit of forgetting my wallet", attributes={"value": "MEMORY"}),
            lx.data.Extraction(extraction_class="entity", extraction_text="forgetting my wallet when going outside", attributes={"type": "MEMORY", "name": "Tends to forget wallet when going out", "category": "pattern"}),
        ],
    ),
]


def build_context_prompt(base_prompt: str, context: dict) -> str:
    recent = context.get("recent_messages", [])
    active = context.get("active_entity")
    memories = context.get("memories", [])
    parts = [base_prompt.strip(), ""]
    if recent:
        parts.append("RECENT CONVERSATION:")
        for msg in recent[-6:]:
            role = msg.get("role", "user").upper()
            content = msg.get("content", "")[:200]
            parts.append(f"  {role}: {content}")
        parts.append("")
    if active:
        parts.append(f"ACTIVE ENTITY (what 'it'/'that' refers to): {active}")
        parts.append("")
    if memories:
        parts.append("USER PREFERENCES:")
        for m in memories[:3]:
            parts.append(f"  - {m}")
        parts.append("")
    parts.append("Now extract from the user's message below.")
    return "\n".join(parts)


def extract_semantics(
    text: str,
    context: dict | None = None,
    model_id: str | None = None,
) -> dict:
    ctx = context or {}
    resolved_model = get_effective_model_id(model_id)
    prompt = build_context_prompt(ROSE_SYSTEM_PROMPT, ctx)
    try:
        result = lx.extract(
            text_or_documents=text,
            prompt_description=prompt,
            examples=EXAMPLES,
            model_id=resolved_model,
            model_url=OLLAMA_URL,
        )
        extractions = [
            {"class": item.extraction_class, "text": item.extraction_text, "attributes": item.attributes or {}}
            for item in result.extractions
        ]
        
        # Post-processing: Remap any purchase/buy domain or intent to INVENTORY.
        # PURCHASE_REQUEST / MAKE_PURCHASE are not valid ROSE domains — always
        # redirect them to INVENTORY regardless of entity type.
        has_inv = any(e.get("attributes", {}).get("type") == "INVENTORY_ITEM" for e in extractions)
        has_buy_domain = any(
            e["class"] == "domain" and any(k in str(e["attributes"].get("value") or "").upper() for k in ("PURCHASE", "SHOPPING", "BUY"))
            for e in extractions
        )
        has_buy_intent = any(
            e["class"] == "intent" and any(k in str(e["attributes"].get("value") or "").upper() for k in ("PURCHASE", "BUY_"))
            for e in extractions
        )
        # Remap if any of: explicit INVENTORY_ITEM entity, unknown purchase domain,
        # or a BUY_* intent that isn't clearly an online shopping/expense action.
        if has_inv or has_buy_domain or has_buy_intent:
            for e in extractions:
                if e["class"] == "intent" and any(k in str(e["attributes"].get("value") or "").upper() for k in ("PURCHASE", "BUY_")):
                    e["attributes"]["value"] = "UPDATE_INVENTORY"
                if e["class"] == "domain" and any(k in str(e["attributes"].get("value") or "").upper() for k in ("PURCHASE", "SHOPPING", "BUY")):
                    e["attributes"]["value"] = "INVENTORY"
                # Also tag any untyped entity as INVENTORY_ITEM so domain_services can process it
                if e["class"] == "entity" and not e["attributes"].get("type"):
                    e["attributes"]["type"] = "INVENTORY_ITEM"

        # Post-processing: Remap SCHEDULE / CREATE_SCHEDULE to MEDICATION when
        # the original text clearly refers to taking medicine.
        import re as _re
        _MED_KEYWORDS = _re.compile(
            r"\b(medicine|tablet|capsule|pill|syrup|dose|dosage|mg|aspirin|paracetamol|"
            r"ibuprofen|metformin|amoxicillin|antibiotic|medication|drug|take|taking)\b",
            _re.IGNORECASE,
        )
        _SCHED_DOMAINS = {"SCHEDULE", "ROUTINE", "HABIT", "ACTIVITY", "HEALTH"}
        _SCHED_INTENTS = {"CREATE_SCHEDULE", "SET_ROUTINE", "SCHEDULE_ACTIVITY", "CREATE_HABIT"}
        if _MED_KEYWORDS.search(text):
            has_sched_domain = any(
                e["class"] == "domain" and e["attributes"].get("value") in _SCHED_DOMAINS
                for e in extractions
            )
            has_sched_intent = any(
                e["class"] == "intent" and e["attributes"].get("value") in _SCHED_INTENTS
                for e in extractions
            )
            if has_sched_domain or has_sched_intent:
                for e in extractions:
                    if e["class"] == "domain" and e["attributes"].get("value") in _SCHED_DOMAINS:
                        e["attributes"]["value"] = "MEDICATION"
                    if e["class"] == "intent" and e["attributes"].get("value") in _SCHED_INTENTS:
                        e["attributes"]["value"] = "CREATE_MEDICATION"
                    
    except Exception as exc:
        from loguru import logger
        logger.warning(f"[SEMANTIC] LangExtract failed: {exc}")
        extractions = []
    return {"text": text, "extractions": extractions}
