import json
from loguru import logger
from datetime import datetime
from core.llm.provider_router import HybridLLMClient
from core.utils.json_parser import parse_json_response


def build_canonical_prompt(user_text, current_time, history_str, context_str):
    lines = [
        "You are the Canonical Understanding Brain for ROSE, an AI Personal Assistant.",
        "Your job: produce ONE definitive structured interpretation of the user message.",
        "",
        f"Current Date and Time: {current_time}",
        "",
        "History:",
        history_str,
        f"Context: {context_str}",
        "",
        f"User Message: \"{user_text}\"",
        "",
        "INTENT OPTIONS:",
        "- MODULE_ACTION: store/read/update/delete personal structured data (tasks, reminders, meds, expenses, bills, inventory, shopping, calendar, memory)",
        "- PROACTIVE_ACTION: phone command (WhatsApp call, send SMS, share location, driving mode)",
        "- WEB_SEARCH: factual/external knowledge (who is PM, weather). NEVER for personal data",
        "- SHOPPING_SEARCH: browsing products online (Nike shoes, laptop under 50000)",
        "- IMAGE_SEARCH: user wants pictures",
        "- CHAT: normal conversation",
        "",
        "MODULE ROUTING (MEANING-BASED, NOT KEYWORD-BASED):",
        "",
        "task:",
        "  What: One-time completable work items with deadline. User does it once and marks done.",
        "  Good: submit assignment, finish project, pay college fee, complete report",
        "  NOT: habits, medicine reminders, social calls, recurring activities",
        "",
        "reminder:",
        "  What: Alerts/notifications at a specific time. Call reminders, alarms, habits, wake-up.",
        "  Good: call mom at 7 PM, alarm at 6 AM, drink water every 2 hours, wake me at 5:30",
        "  NOT: work items to complete, medicine (medicine has own module)",
        "",
        "medication:",
        "  What: Medicine intake. Name, dosage, frequency, time.",
        "  Good: paracetamol 500mg twice a day, metformin every morning, BP tablet 9 AM",
        "  RULE: Even if user says remind me to take medicine -> route to MEDICATION not reminder",
        "",
        "expense:",
        "  What: Money user SPENT. Past/present spending. Also monthly budget setting.",
        "  Good: spent 500 on groceries, bought shirt for 1200, set food budget to 5000",
        "",
        "bill:",
        "  What: Recurring/upcoming payment DUE DATES. Utilities, subscriptions, rent, EMI.",
        "  Good: electricity bill due 25th, Netflix renews next week, rent 8000/month",
        "",
        "calendar:",
        "  What: Important dates/events: anniversaries, exams, appointments, travel, birthdays.",
        "  Good: sister wedding Dec 12, doctor appointment Tuesday 3 PM, exam Monday",
        "",
        "shopping:",
        "  What: Products user wants to BUY online. Triggers product image+link search.",
        "  Good: buy Nike shoes, add bluetooth speaker to list, find laptop under 50000",
        "",
        "inventory:",
        "  What: Home stock/groceries status. Items running low or finished at home.",
        "  Good: ran out of rice, sugar almost finished, salt is over",
        "  Difference: inventory=tracking home stock. shopping=buying online.",
        "",
        "memory:",
        "  What: ONLY when user explicitly says Remember/Note/My favorite/I prefer/Always know.",
        "  Good: remember I am vegetarian, my wife name is Priya",
        "  NOT: factual questions, general chat",
        "",
        "DISAMBIGUATION EXAMPLES:",
        "call mom at 7 PM -> reminder",
        "submit project by Monday -> task",
        "paracetamol 500mg morning night -> medication",
        "electricity bill due 25th -> bill",
        "spent 500 on groceries -> expense",
        "sister wedding next month -> calendar",
        "ran out of rice -> inventory",
        "buy wireless headphones -> shopping",
        "who is PM of India -> WEB_SEARCH, actions:[]",
        "remember I hate spicy food -> memory",
        "",
        "RULES:",
        "1. RESOLVED TEXT: Rewrite with all pronouns resolved using history context.",
        "2. CREATE vs UPDATE: If user corrects previous item use update with EXACT ORIGINAL TITLE from context.",
        "3. NO JUNK TITLES: title should be short. Date/time as separate entity fields.",
        "   Bad: {title: DBMS assignment due Friday at 10 AM}",
        "   Good: {title: DBMS assignment, date: Friday, time: 10:00}",
        "4. PROACTIVE_ACTION -> actions always []",
        "5. WEB_SEARCH -> actions always []",
        "6. Translate Malayalam/Manglish to English in entities",
        "",
        "OUTPUT FORMAT (return ONLY valid JSON, no explanation, no markdown):",
        '{',
        '  "resolved_text": "<explicit standalone sentence>",',
        '  "intent": "<INTENT_NAME>",',
        '  "actions": [',
        '    {',
        '      "module": "<module_name>",',
        '      "action": "create|update|read|delete",',
        '      "entities": {}',
        '    }',
        '  ]',
        '}',
        "",
        "MODULE ENTITIES REFERENCE:",
        "task: title, date, time, priority(low/medium/high), status",
        "reminder: title, time, date, recurrence(once/daily/weekly), type(call/alarm/habit/notification)",
        "medication: medicine_name, dosage, frequency, time, duration, instructions",
        "expense: amount, currency, category, description, date",
        "bill: name, amount, due_date, frequency, status, recurring(true/false)",
        "calendar: name, date, time, type(birthday/anniversary/exam/appointment/travel/other), notes",
        "shopping: item_name, search_query, budget, category",
        "inventory: item_name, quantity, category, status(running_low/finished/restocked)",
        "memory: content, type(preference/fact/person/habit), category",
    ]
    return "\n".join(lines)


class CanonicalBrain:
    @staticmethod
    async def understand(user_text: str, conversation_history: list, context: dict | None = None) -> dict:
        """Unified Canonical Understanding Layer."""
        if not user_text or len(user_text.strip()) < 2:
            return {"resolved_text": user_text, "intent": "CHAT", "actions": []}

        client = HybridLLMClient(default_task="extraction")
        current_time = datetime.now().strftime("%A, %B %d, %Y %I:%M %p")

        history_str = ""
        for m in conversation_history[-6:]:
            role = "ROSE" if m.role == "assistant" else "USER"
            history_str += f"{role}: {m.content}\n"

        context_str = json.dumps(context) if context else "None"
        prompt = build_canonical_prompt(user_text, current_time, history_str, context_str)

        try:
            response = await client.generate(prompt)
            result = parse_json_response(response)
            if result and isinstance(result, dict):
                ts = datetime.utcnow().isoformat()
                intent = result.get("intent")
                n_actions = len(result.get("actions", []))
                logger.info(f"[{ts}] [CANONICAL] Intent: {intent} | Actions: {n_actions}")
                return result
        except Exception as exc:
            ts = datetime.utcnow().isoformat()
            logger.warning(f"[{ts}] [CANONICAL] Failed to extract understanding: {exc}")

        return {"resolved_text": user_text, "intent": "CHAT", "actions": []}
