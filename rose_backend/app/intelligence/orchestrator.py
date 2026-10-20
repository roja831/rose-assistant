"""
ROSE Intelligence Orchestrator — the single entry point for semantic understanding.

Pipeline:
    User message
        -> FAST PATH CHECK: is it clearly conversational? → return CHAT instantly
        -> context_builder (history + memories)
        -> semantic_extractor (LangExtract + Ollama)
        -> canonical (typed understanding)
        -> action_planner (resolve + normalize)
        -> returns list of action plans for chat.py to execute
"""
import asyncio
import re
from loguru import logger
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

try:
    from .semantic_extractor import extract_semantics
    from .canonical import build_canonical
    from .context_builder import build_context
    from .action_planner import create_action_plan
    from .embedding_gemma import embedding_classifier  # type: ignore
except (ImportError, ValueError):
    from app.intelligence.semantic_extractor import extract_semantics
    from app.intelligence.canonical import build_canonical
    from app.intelligence.context_builder import build_context
    from app.intelligence.action_planner import create_action_plan
    from app.intelligence.embedding_gemma import embedding_classifier  # type: ignore

# ─── Conversational fast-path ─────────────────────────────────────────────────
# Keywords that strongly suggest a module action is needed.
# If NONE of these appear in the message, we skip LangExtract entirely.
_MODULE_KEYWORDS = re.compile(
    r"\b("
    # Tasks / assignments
    r"task|tasks|assignment|assignments|project|projects|deadline|deadlines|submit|submission|hand.?in|"
    r"complete|completed|completion|finish|finished|done|mark|marked|due|task\s+name|task\s+title|"
    # Medication
    r"tablet|pill|medicine|medication|dose|dosage|mg|ml|capsule|syrup|paracetamol|"
    r"aspirin|ibuprofen|metformin|insulin|"
    # Bills / payments
    r"bill|pay|paid|payment|due|electricity|rent|emi|loan|subscription|recharge|"
    # Expenses / money
    r"spent|bought|expense|cost|price|budget|rupee|rupees|dollar|rs\.|inr|₹|cash|"
    # Shopping
    r"shop|buy|order|amazon|flipkart|purchase|cart|"
    # Inventory / stock
    r"rice|sugar|milk|oil|dal|flour|biscuit|biscuits|grocery|groceries|stock|finished|ran.?out|"
    r"empty|low|restock|inventory|delete|remove|clear|vanganam|theernnu|paal|arisi|panchasara|"
    # Calendar / events
    r"wedding|birthday|anniversary|appointment|event|meeting|cancel|"
    # Reminders
    r"remind|reminder|alert|notify|notification|alarm|"
    # Memory / preferences
    r"remember|save|note|preference|fact|habit|"
    # Communication
    r"call|whatsapp|sms|message|email|send|contact|"
    r"open|launch|start|app|youtube|spotify|maps|"
    # Routines / habits / timeline
    r"routine|habit|usually|wake\s*up|sleep|coffee|tea|breakfast|lunch|dinner|gym|workout|exercise|walk|jog|timeline|schedule|agenda|"
    # Time anchors (only if combined with other context)
    r"tomorrow|tonight|morning|evening|monday|tuesday|wednesday|thursday|friday|"
    r"saturday|sunday|january|february|march|april|may|june|july|august|"
    r"september|october|november|december"
    r")\b",
    re.IGNORECASE,
)

# Short messages that are purely conversational regardless of content
_CONVERSATIONAL_PREFIXES = re.compile(
    r"^("
    r"hi+|hey+|hello+|yo+|sup|what'?s up|how are you|how r u|"
    r"good morning|good evening|good night|good afternoon|"
    r"ok|okay|sure|thanks|thank you|thx|cool|great|nice|"
    r"yes|no|nope|yep|yeah|nah|"
    r"who are you|what can you do|help me|"
    r"lol|haha|hehe|wow|oh|ah|hmm|umm|"
    r"[a-z]{1,3}|"  # Very short messages (initials, abbreviations like "nj", "ok", "k")
    r")$",
    re.IGNORECASE,
)


def _is_conversational(message: str) -> bool:
    """
    Returns True if the message is clearly conversational and does NOT need
    the LangExtract semantic pipeline.

    Rules (applied in order):
    1. If very short (≤ 20 chars) AND no module keyword → conversational
    2. If matches a known greeting/chat prefix → conversational
    3. If contains ANY module keyword → NOT conversational (needs pipeline)
    4. If long (> 80 chars) → probably needs pipeline (complex instruction)
    5. Otherwise → assume conversational (safe default for unknown short text)
    """
    stripped = message.strip()
    word_count = len(stripped.split())

    # Rule 2: Known greeting / very short chat abbreviations
    if _CONVERSATIONAL_PREFIXES.match(stripped):
        return True

    # Rule 3: Has module keyword → needs semantic pipeline
    if _MODULE_KEYWORDS.search(stripped):
        return False

    # Rule 1: Short message with no module keyword → conversational
    if len(stripped) <= 30:
        return True

    # Rule 4: Long message with no module keyword is unusual; still treat as chat
    if word_count <= 8:
        return True

    return False


def _contains_multiple_domains(message: str) -> bool:
    """Keep mixed-domain messages on the multi-action extraction path."""
    text = (message or "").lower()
    domain_patterns = (
        r"\b(task|assignment|homework|deadline|submit|submission)\b",
        r"\b(tablets?|pills?|medicine|medication|dose|dosage|capsule)\b",
        r"\b(expense|spent|spend|cost|paid|rupees?|dollars?|\$|₹)\b",
        r"\b(bill|electricity|internet bill|rent|emi|recharge)\b",
        r"\b(inventory|stock|groceries|shopping list|need to buy|ran out)\b",
        r"\b(appointment|birthday|anniversary|meeting|calendar event)\b",
        r"\b(remind me|reminder|alarm|notify me)\b",
    )
    return sum(bool(re.search(pattern, text)) for pattern in domain_patterns) >= 2


def _chat_plan() -> list[dict]:
    """Return the trivial CHAT plan that routes directly to the LLM."""
    return [{"status": "READY", "rose_intent": "CHAT", "domain": "CONVERSATION",
             "module": "general", "action": "chat", "entities": {}}]


# ─── Correction / Amendment Detector ─────────────────────────────────────────
# Catches messages like:
#   "actually that was two calcium tablets"  → UPDATE last medication, quantity=2
#   "I mean 3 packets of milk"              → UPDATE last inventory, qty=3
#   "no, change it to 9 PM"                 → UPDATE last record, time=21:00
#   "sorry, make it 5000 rupees"            → UPDATE last bill/expense, amount=5000
#
# This runs BEFORE any other path so corrections are never treated as new creates.

_RE_CORRECTION_TRIGGER = re.compile(
    r"^(?:"
    r"(?:the\s+)?due\s+date\s+is\s+actually(?:\s+the)?|"
    r"change\s+(?:the\s+)?(?:amount|due\s+date|date|frequency|priority|time)\s+(?:to|is)|"
    r"(?:change|update|modify)\s+(?:the\s+|that\s+|this\s+)?(?:[a-zA-Z0-9][a-zA-Z0-9\s'-]{0,50}?)\s+(?:to|as)\s+|"
    r"actually(?:\s+that\s+(?:was|is|should\s+be|meant))?|"  # "actually that was"
    r"i\s+mean(?:\s+that)?|"                                  # "I mean"
    r"no(?:,?\s+(?:wait|actually|that\s+was|it\s+was|it'?s|it\s+is))?|"     # "no wait" / "no actually" / "no it's"
    r"sorry(?:,\s+i\s+meant)?|"                               # "sorry I meant"
    r"correction(?:\s*[,:]\s*)?|"                             # "correction:"
    r"wait(?:,\s+i\s+meant)?|"                                # "wait, I meant"
    r"make\s+it|"                                             # "make it 3 tablets"
    r"move\s+(?:it|that)\s+to|"                               # "move it to 7:30 AM"
    r"shift\s+(?:it|that)\s+to|"                              # "shift it to 9 PM"
    r"set\s+(?:it|that|the\s+time)\s+(?:to|for)|"            # "set it to 8 AM"
    r"change\s+(?:it|that|the\s+time)\s+to|"                 # "change it to 9 PM"
    r"change\s+the\s+task\s+name\s+to|"                      # "change the task name to ..."
    r"rename\s+(?:it|that|the\s+task)\s+to|"                  # "rename it to ..."
    r"change\s+the\s+time|"                                   # "change the time"
    r"update\s+(?:it|that)\s+to|"                            # "update that to 500"
    r"not\s+\d|"                                             # "not 2, it's 3"
    r"(?:it|that)\s+(?:was|is|should\s+be)\s*|"              # "it was 5000" / "that was two" / "it is 2"
    r"(?:it'?s|that'?s)\s*(?:actually\s+|wait\s+|no\s+)?|"   # "it's 2" / "it's actually 2"
    r"i\s+(?:said|meant)\s+"
    r")",
    re.IGNORECASE,
)

_RE_CONTEXTUAL_DELETE = re.compile(
    r"^\s*(?:please\s+)?(?:delete|remove|cancel|drop|discard|clear)\s+"
    r"(?:that|it|this|last\s+(?:one|entry|item|record)|the\s+last\s+(?:one|entry|item|record)|"
    r"that\s+(?:medication|medicine|task|bill|expense|routine|item))\s*[\.!\?]?\s*$"
    r"|^\s*(?:delete|remove|cancel)\s+(?:that|it|this)\s*[\.!\?]?\s*$",
    re.IGNORECASE,
)

# Numeric value extraction: "two" / "2" / "1.5"
_WORD_TO_NUM = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "half": 0.5,
}


def _parse_num(text: str) -> Optional[float]:
    """Extract the first number (digit or word) from text."""
    m = re.search(r"\b(\d+(?:\.\d+)?)\b", text)
    if m:
        return float(m.group(1))
    low = text.lower()
    for word, val in _WORD_TO_NUM.items():
        if re.search(rf"\b{word}\b", low):
            return float(val)
    return None


def _parse_time_from_text(text: str) -> Optional[str]:
    """Extract HH:MM from text if a time expression is present."""
    m = re.search(
        r"\b(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)\b"
        r"|\b(\d{1,2}):(\d{2})\b",
        text, re.IGNORECASE,
    )
    if not m:
        return None
    if m.group(4):  # HH:MM with no am/pm
        return f"{int(m.group(4)):02d}:{m.group(5)}"
    hr = int(m.group(1))
    minute = int(m.group(2) or 0)
    ampm = (m.group(3) or "").lower().replace(".", "")
    if ampm == "pm" and hr != 12:
        hr += 12
    elif ampm == "am" and hr == 12:
        hr = 0
    return f"{hr:02d}:{minute:02d}"


def _extract_module_from_context(last_assistant_message: str) -> Optional[str]:
    """
    Given the last assistant message, identify which module was just acted on.
    We look for phrases like "Added medication", "Recorded expense", etc.
    """
    text = last_assistant_message.lower()

    # 1. Direct confirmation phrase check:
    m_direct = re.search(
        r"\b(?:added|recorded|created|scheduled|saved|logged|updated)\s+"
        r"(medication|medicine|task|bill|expense|inventory|calendar|routine|reminder)\b",
        text,
    )
    if m_direct:
        mod = m_direct.group(1)
        if mod == "medicine":
            return "medication"
        return mod

    # 2. Keyword fallback with domain priority:
    patterns = [
        (r"\b(medication|medicine|tablet|tablets|pill|pills|dose|dosage|prescription)\b", "medication"),
        (r"\b(expense|expenses|spent|expenditure|spending)\b", "expense"),
        (r"\b(bill|bills|rent|electricity|recharge|emi|wifi|broadband)\b", "bill"),
        (r"\b(task|tasks|assignment|homework|project|deadline)\b", "task"),
        (r"\b(inventory|shopping|grocery|groceries|stock|packet|packets)\b", "inventory"),
        (r"\b(calendar|event|birthday|anniversary|appointment|meeting)\b", "calendar"),
        (r"\b(reminder|alarm|alert)\b", "reminder"),
    ]
    for pattern, module in patterns:
        if re.search(pattern, text):
            return module
    return None


def _extract_name_from_context(last_assistant_message: str, module: str) -> Optional[str]:
    """
    Try to find the entity name that was just created from the assistant's confirmation.
    e.g. "Added medication Calcium Tablets" → "Calcium Tablets"
    e.g. "Created task 'DBMS assignment'" → "DBMS assignment"
    e.g. "Recorded expense of 250 for Groceries" → "Groceries"
    """
    text = last_assistant_message
    # Look for quoted name: 'Calcium Tablet' or "Calcium Tablet"
    m = re.search(r'["\u2018\u2019\u201c\u201d\'](.*?)["\u2018\u2019\u201c\u201d\']', text)
    if m:
        return m.group(1).strip()

    # Look for expense pattern: "Recorded expense of 250 for Groceries"
    m_exp = re.search(r"recorded\s+expense\s+(?:of\s+[\d\.,]+\s+)?for\s+([A-Za-z\s]+)", text, re.IGNORECASE)
    if m_exp:
        return m_exp.group(1).strip().title()

    # Look for "Added X: Name" or "Added medication Calcium Tablets"
    m = re.search(
        r"(?:added|saved|created|scheduled|logged|recorded|updated|set)\s+[a-z]+\s*[:\-]?\s*([A-Z][a-zA-Z\s]{1,40}?)(?:\s+at|\s+for|\.|,|$)",
        text, re.IGNORECASE,
    )
    if m:
        return m.group(1).strip()
    return None


def detect_correction(
    message: str,
    recent_messages: list[dict],
) -> Optional[dict]:
    """
    Checks if `message` is a correction/amendment of the last created record.

    Returns an action plan dict with action='update' if a correction is detected,
    or None to let normal processing continue.

    Examples:
      "actually that was two calcium tablets"  →
          {module: medication, action: update, entities: {dosage: "2 tablets", name: "Calcium Tablets"}}

      "I mean 3 packets of milk"              →
          {module: inventory, action: update, entities: {quantity: 3, name: Milk}}

      "no, change the time to 9 PM"           →
          {module: <last_module>, action: update, entities: {time: "21:00"}}

      "sorry, make it 500 rupees"            →
          {module: <last_module>, action: update, entities: {amount: 500.0}}
    """
    text = (message or "").strip()
    if not text:
        return None

    # Must start with a correction trigger phrase
    if not _RE_CORRECTION_TRIGGER.match(text):
        return None

    # Find the last assistant message to understand context
    last_assistant = ""
    for msg in reversed(recent_messages):
        if msg.get("role") == "assistant":
            last_assistant = msg.get("content", "")
            break

    if not last_assistant:
        # No prior assistant context — cannot determine what to amend
        return None

    # Identify what module was last acted on, but prefer explicit module hints in the
    # current request when the user says things like "change the task name to ...".
    module = _extract_module_from_context(last_assistant)
    if re.search(r"\b(?:task|assignment|todo)\s+(?:name|title)\b|\brename\s+(?:the\s+)?task\b", text, re.IGNORECASE):
        module = "task"
    elif re.search(r"\b(?:medicine|medication|tablet|pill|dosage|dose)\b", text, re.IGNORECASE):
        module = "medication"
    elif re.search(r"\b(?:bill|rent|electricity|internet|recharge|emi|subscription)\b", text, re.IGNORECASE):
        module = "bill"
    elif re.search(r"\b(?:expense|spend|spent|groceries?|vegetables?|food|transport)\b", text, re.IGNORECASE):
        module = "expense"
    if not module:
        return None

    # ── Explicit task rename / update patterns ──────────────────────────────
    m_task_rename = re.search(
        r"\b(?:change|rename|update)\s+(?:the\s+)?(?:task|assignment)\s+(?:name|title)\s+to\s+(.+)$",
        text,
        re.IGNORECASE,
    )
    if m_task_rename:
        new_title = m_task_rename.group(1).strip().rstrip(".")
        return {
            "module": "task",
            "action": "update",
            "entities": {"name": new_title.title(), "new_title": new_title.title()},
            "_is_correction": True,
        }

    # ── Strip the correction trigger prefix to get the amendment body ──────
    amendment = _RE_CORRECTION_TRIGGER.sub("", text, count=1).strip(" ,.-")

    update_entities: dict = {}

    # ── Extract amended time first ─────────────────────────────────────────
    new_time = _parse_time_from_text(amendment)
    if new_time:
        update_entities["time"] = new_time

    # Preserve non-numeric amendment fields instead of reporting a no-op update.
    if re.search(r"\b(?:every\s+)?(?:alternate|other)\s+day\b", amendment, re.IGNORECASE):
        update_entities["frequency"] = "every other day"
    elif re.search(r"\b(?:daily|every\s+day|once\s+a\s+day)\b", amendment, re.IGNORECASE):
        update_entities["frequency"] = "daily"
    elif re.search(r"\b(?:weekly|every\s+week|once\s+a\s+week)\b", amendment, re.IGNORECASE):
        update_entities["frequency"] = "weekly"
    if re.search(r"\b(?:urgent|high\s+priority|very\s+important)\b", amendment, re.IGNORECASE):
        update_entities["priority"] = "high"
    elif re.search(r"\b(?:low\s+priority|not\s+urgent)\b", amendment, re.IGNORECASE):
        update_entities["priority"] = "low"

    # The due-date wording is frequently classified as a bill query by models.
    date_text = re.sub(r"\b(?:the\s+)?(?:due\s+date|date)\s+(?:is\s+)?(?:actually\s+)?", "", amendment, flags=re.IGNORECASE).strip()
    m_due_date = re.search(r"\b(?:due(?:\s+on)?|by|before)\s+(.+)$", amendment, re.IGNORECASE)
    if m_due_date:
        date_text = m_due_date.group(1).strip().rstrip(".")
    date_text = re.sub(r"^the\s+", "", date_text, flags=re.IGNORECASE)
    if re.search(r"\b(?:due\s+date|date|due(?:\s+on)?|by|before)\b", amendment, re.IGNORECASE) or re.fullmatch(r"(?:the\s+)?\d{1,2}(?:st|nd|rd|th)?", date_text, re.IGNORECASE):
        try:
            from app.intelligence.temporal_parser import normalize_date
            date_attrs = {"value": "DAY_OF_MONTH", "day": re.match(r"\d+", date_text).group(0)} if re.fullmatch(r"(?:the\s+)?\d{1,2}(?:st|nd|rd|th)?", date_text, re.IGNORECASE) else None
            normalized_date = normalize_date(date_text, date_attrs)
        except Exception:
            normalized_date = None
        if normalized_date:
            update_entities["due_date" if module == "bill" else "date"] = normalized_date

    # ── Extract amended amount (money) ────────────────────────────────────
    m_amt = re.search(
        r"(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(?:rupees?|rs)?",
        amendment, re.IGNORECASE,
    )
    if m_amt and "due_date" not in update_entities and "date" not in update_entities and (module in ("bill", "expense") or re.search(r"(?:rs\.?|inr|₹|rupees)", amendment, re.IGNORECASE)):
        amt = float(m_amt.group(1))
        if amt > 0:
            update_entities["amount"] = amt

    # ── Extract amended quantity ───────────────────────────────────────────
    # Exclude time expressions ("10 am") and currency ("500 rs") from quantity extraction
    qty_text = re.sub(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)\b|\b\d{1,2}:\d{2}\b", "", amendment, flags=re.IGNORECASE)
    qty_text = re.sub(r"(?:rs\.?|inr|₹)?\s*\d+(?:\.\d+)?\s*(?:rupees?|rs)\b", "", qty_text, flags=re.IGNORECASE)

    m_qty = re.search(
        r"(\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)\s*"
        r"(?:tablets?|pills?|packets?|pieces?|bottles?|kg|grams?|ml|capsules?|units?)?",
        qty_text, re.IGNORECASE,
    )
    if m_qty and module not in ("bill", "expense"):
        qty = _parse_num(m_qty.group(0))
        if qty is not None and qty > 0:
            update_entities["quantity"] = qty
            # For medications, quantity → dosage
            if module == "medication":
                unit_m = re.search(r"(tablets?|pills?|capsules?|drops?|ml|mg)", amendment, re.IGNORECASE)
                unit = unit_m.group(1) if unit_m else ("tablet" if qty == 1 else "tablets")
                if qty == 1 and unit.lower().endswith("s") and not unit.lower().endswith("ss"):
                    unit = unit[:-1]
                elif qty > 1 and not unit.lower().endswith("s"):
                    unit = unit + "s"
                update_entities["dosage"] = f"{int(qty)} {unit.lower()}"
                update_entities.pop("quantity", None)

    # ── Resolve entity name ───────────────────────────────────────────────
    ctx_name = _extract_name_from_context(last_assistant, module)

    if module == "expense":
        m_expense_target = re.search(
            r"\b(?:change|update|modify)\s+(?:the\s+)?([a-zA-Z][a-zA-Z\s]{0,30}?)\s+expense\s+(?:to|as)\b",
            text,
            re.IGNORECASE,
        )
        if m_expense_target:
            update_entities["category"] = m_expense_target.group(1).strip().title()

    # Check for explicit rename: e.g. "actually it was paracetamol, not aspirin"
    # or "actually I meant vitamin D"
    m_name_override = re.search(
        r"(?:it\s+was|that\s+was|it'?s|it\s+is|that'?s|that\s+is|i\s+meant|i\s+said)\s+([a-zA-Z0-9][a-zA-Z0-9\s]{1,35}?)(?:\s*,|\s+not|\s*$)",
        text, re.IGNORECASE,
    )
    if m_name_override:
        cand_name = m_name_override.group(1).strip()
        # Clean out leading quantity/number and trailing unit keywords
        # e.g. "two calcium tablets" -> number="two", unit="tablets", remainder="calcium"
        clean_cand = re.sub(
            r"^(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|half)\s*",
            "", cand_name, flags=re.IGNORECASE
        )
        clean_cand = re.sub(
            r"\b(tablets?|pills?|capsules?|drops?|packets?|pieces?|bottles?|kg|grams?|ml|units?|rs|rupees?)\b",
            "", clean_cand, flags=re.IGNORECASE
        ).strip(" ,.-")

        if clean_cand:
            # If the remainder matches the context item (e.g. "calcium" matches "Calcium Tablets"),
            # keep the authoritative context name.
            if ctx_name and (clean_cand.lower() in ctx_name.lower() or ctx_name.lower() in clean_cand.lower()):
                update_entities["name"] = ctx_name
            else:
                # Genuine rename to a new item
                if module == "medication":
                    if re.search(r"\btablets?\b", amendment, re.IGNORECASE) or (ctx_name and "tablet" in ctx_name.lower()):
                        new_title = f"{clean_cand.title()} Tablets"
                    elif re.search(r"\bcapsules?\b", amendment, re.IGNORECASE) or (ctx_name and "capsule" in ctx_name.lower()):
                        new_title = f"{clean_cand.title()} Capsules"
                    elif re.search(r"\bpills?\b", amendment, re.IGNORECASE) or (ctx_name and "pill" in ctx_name.lower()):
                        new_title = f"{clean_cand.title()} Pills"
                    elif re.search(r"\bsyrups?\b", amendment, re.IGNORECASE) or (ctx_name and "syrup" in ctx_name.lower()):
                        new_title = f"{clean_cand.title()} Syrup"
                    else:
                        new_title = clean_cand.title()
                else:
                    new_title = clean_cand.title()

                if ctx_name:
                    update_entities["name"] = ctx_name
                    update_entities["new_name"] = new_title
                else:
                    update_entities["name"] = new_title
        elif ctx_name:
            # Candidate was purely quantity/unit (e.g. "two tablets"), so target is context item
            update_entities["name"] = ctx_name
    elif ctx_name:
        update_entities["name"] = ctx_name

    # If we found nothing to update, don't pretend this is a correction
    if not update_entities:
        return None

    return {
        "module": module,
        "action": "update",
        "entities": update_entities,
        "_is_correction": True,
    }


def detect_contextual_deletion(
    message: str,
    recent_messages: list[dict],
) -> Optional[dict]:
    """
    Checks if `message` is a request to delete/remove the item just mentioned/created,
    e.g. "delete that", "remove that", "cancel that", "delete it".
    """
    text = (message or "").strip()
    if not text or not _RE_CONTEXTUAL_DELETE.match(text):
        return None

    last_assistant = ""
    for msg in reversed(recent_messages):
        if msg.get("role") == "assistant":
            last_assistant = msg.get("content", "")
            break

    if not last_assistant:
        return None

    module = _extract_module_from_context(last_assistant)
    if not module:
        return None

    name = _extract_name_from_context(last_assistant, module)
    return {
        "module": module,
        "action": "delete",
        "entities": {"name": name} if name else {"name": "that"},
    }


async def _detect_task_reminder_change(
    message: str, recent_messages: list[dict], user_id: str, db,
) -> dict | None:
    """Turn task reminder follow-ups into updates to the referenced task."""
    text = (message or "").strip()
    last_assistant = next(
        (m.get("content", "") for m in reversed(recent_messages) if m.get("role") == "assistant"),
        "",
    )
    if _extract_module_from_context(last_assistant) != "task":
        return None

    offset = re.search(
        r"\b(one|two|three|four|five|\d+)\s*(hours?|minutes?)\s+before\b",
        text,
        re.IGNORECASE,
    )
    clock = _parse_time_from_text(text)
    is_clock_update = bool(clock and re.search(r"\b(?:set|change|move)\b.*\btime\b|\bset\s+a\s+reminder\b", text, re.IGNORECASE))
    if not offset and not is_clock_update:
        return None

    task_name = _extract_name_from_context(last_assistant, "task")
    if not task_name:
        return None

    from models.database import Task
    from sqlalchemy import select
    task = (await db.execute(
        select(Task).where(Task.user_id == user_id, Task.title.ilike(f"%{task_name}%"))
        .order_by(Task.created_at.desc())
    )).scalars().first()
    if not task or not task.deadline:
        return None

    if offset:
        quantity = _parse_num(offset.group(1))
        reminder_minutes = int(quantity * (60 if offset.group(2).lower().startswith("hour") else 1))
    else:
        zone = ZoneInfo("Asia/Kolkata")
        due_utc = task.deadline.replace(tzinfo=timezone.utc)
        due_local = due_utc.astimezone(zone)
        reminder_day = due_local.date() - timedelta(days=1)
        hour, minute = map(int, clock.split(":"))
        reminder_local = datetime.combine(
            reminder_day, datetime.min.time().replace(hour=hour, minute=minute), tzinfo=zone
        )
        reminder_minutes = round((due_utc - reminder_local.astimezone(timezone.utc)).total_seconds() / 60)
        if reminder_minutes <= 0:
            return None

    return {
        "status": "READY",
        "rose_intent": "MODULE_ACTION",
        "domain": "TASK",
        "module": "task",
        "action": "update",
        "entities": {"title": task.title, "reminder_minutes": reminder_minutes},
    }


# ─── Instant "show me my …" fast path ─────────────────────────────────────────
# "what are my task to do" used to run the full LangExtract round trip (12s on
# a local model) only to answer with a count. These questions are answered
# straight from the database instead — instantly, and with the REAL rows.

_RE_QUERY_SHAPE = re.compile(
    r"^\s*(?:hey\s+|hi\s+)?(?:rose[,\s]+)?"
    r"(?:what|which|show|list|tell|give|do\s+i\s+have|have\s+i|how\s+many|"
    r"are\s+there|any|my|all\s+my|"
    # "i have so many tasks to do" / "i have 3 pending things" / "i got tasks"
    r"i\s+(?:have|got|ve\s+got))\b",
    re.IGNORECASE,
)

# An instruction that MUTATES data must never be treated as a query.
_RE_MUTATION = re.compile(
    r"\b(add|create|new|delete|remove|cancel|update|change|edit|move|postpone|"
    r"mark|complete|finish|finished|done|remind|call|send|spent|spend|paid|pay|"
    r"bought|buy|order|schedule|book|remember|forget|set)\b",
    re.IGNORECASE,
)

_RE_MEMORY_QUERY = re.compile(
    r"\bwhat\s+do\s+you\s+(?:remember|know)\b|\bknow\s+about\s+me\b",
    re.IGNORECASE,
)

# "I have …" statements are only queries when they are NOT actionable.
#   "I have so many tasks to do"          -> query (list them)
#   "I have an assignment due Friday"     -> a TASK, must not become a read
_RE_HAVE_STYLE = re.compile(
    r"^\s*(?:hey\s+|hi\s+)?(?:rose[,\s]+)?i\s+(?:have|got|'ve\s+got)\b",
    re.IGNORECASE,
)
_RE_TEMPORAL_MARKER = re.compile(
    r"\b(due|by|tomorrow|today|tonight|next|this\s+week|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"january|february|march|april|may|june|july|august|september|"
    r"october|november|december)\b"
    r"|\bat\s+\d|\d{1,2}\s*(?:am|pm)",
    re.IGNORECASE,
)

# Longest/most specific first so "shopping list" wins over "shopping".
_RE_READ_TARGETS: list[tuple[str, str]] = [
    ("shopping", r"\bshopping(?:\s+list)?\b|\bto\s+buy\b"),
    ("inventory", r"\binventory\b|\bhome\s+stock\b|\bstock\b|\bgrocer(?:y|ies)\b|\bitems\s+to\s+buy\b"),
    ("medication", r"\bmedications?\b|\bmeds?\b|\bmedicines?\b|\btablets?\b|"
                   r"\bpills?\b|\bdoses?\b|\bprescription\b"),
    ("bill", r"\bbills?\b|\bdues\b|\brecharges?\b"),
    ("expense", r"\bexpenses?\b|\bspendings?\b|\bbudgets?\b|\bhow\s+much\s+did\s+i\s+spend\b"),
    ("reminder", r"\breminders?\b|\balarms?\b"),
    ("calendar", r"\bcalendar\b|\bevents?\b|\bappointments?\b|\bbirthdays?\b"),
    ("timeline", r"\btimeline\b|\bschedule\b|\bagenda\b"),
    ("task", r"\btasks?\b|\bto-?dos?\b|\bassignments?\b|\bhomework\b|\bpendings?\b"),
]


def detect_read_query(message: str) -> dict | None:
    """Instant module-READ plan for "what are my tasks / meds / bills …".

    Deliberately conservative:
      * short messages only (a real data statement is longer),
      * an explicit query shape ("what/which/show/list/my/tell me …"),
      * never when a mutation verb is present ("add milk to my shopping list").
    Returns None whenever the normal semantic pipeline should handle it.
    """
    text = (message or "").strip()
    if not text or len(text) > 120:
        return None
    if len(text.split()) > 14:
        return None
    # Explicit QUERY forms that contain a word we otherwise treat as a verb.
    # These must be checked before the mutation guard.
    if _RE_MEMORY_QUERY.search(text):
        return {"module": "memory", "action": "read", "entities": {}}
    if re.search(
        r"\bhow\s+much\s+(?:did|have)\s+i\s+spen[dt]\b", text, re.IGNORECASE
    ):
        return {"module": "expense", "action": "read", "entities": {}}
    if re.search(r"\b(?:total|overall)\b.*\b(?:expense|spending|spent|grocery|groceries|food|transport)\b", text, re.IGNORECASE):
        return {"module": "expense", "action": "read", "entities": {}}
    # Timeline schedule queries: "what is my schedule for today", "show my unified timeline"
    if re.search(
        r"\b(?:what\s+is\s+my\s+schedule|show\s+(?:my\s+)?(?:unified\s+)?timeline|schedule\s+for\s+today|day\s+agenda)\b",
        text,
        re.IGNORECASE,
    ):
        return {"module": "timeline", "action": "read", "entities": {}}
    # Shopping / Inventory queries: "what do we need to buy from the store", "check home stock status"
    if re.search(
        r"\b(?:what\s+(?:all\s+)?(?:things\s+)?(?:do\s+we|do\s+i|should\s+i|i)?\s*(?:need|have)\s+to\s+buy|"
        r"what\s+to\s+buy|things\s+to\s+buy|show\s+(?:my\s+)?shopping\s+list|"
        r"check\s+(?:home\s+)?stock|stock\s+status|"
        r"what\s+is\s+(?:on|in)\s+my\s+shopping\s+list|items\s+to\s+buy|what\s+groceries\s+to\s+buy)\b",
        text,
        re.IGNORECASE,
    ):
        return {"module": "inventory", "action": "read", "entities": {"status": "to_buy"}}
    if re.search(
        r"\b(?:what\s+bills\s+(?:do\s+i\s+)?(?:need|have)\s+to\s+pay|bills?\s+to\s+pay|what\s+are\s+my\s+bills)\b",
        text,
        re.IGNORECASE,
    ):
        return {"module": "bill", "action": "read", "entities": {}}
    if re.search(
        r"\b(?:what\s+are\s+my\s+upcoming\s+events|upcoming\s+birthdays|what\s+events\s+do\s+i\s+have)\b",
        text,
        re.IGNORECASE,
    ):
        return {"module": "calendar", "action": "read", "entities": {}}
    if _RE_MUTATION.search(text):
        return None
    # A statement carrying an amount or a specific deadline/due date is NEVER a read query.
    if re.search(r"\b\d+\s*(?:rupees|rs|inr|₹)|\bof\s+\d+\b|\bdue\s+on\b|\bdue\s+by\b", text, re.IGNORECASE):
        return None
    if not _RE_QUERY_SHAPE.match(text):
        return None
    # "I have an assignment due Friday" is a TASK, not a question. Only the
    # non-actionable "I have so many tasks to do" shape is a real query.
    if _RE_HAVE_STYLE.match(text) and _RE_TEMPORAL_MARKER.search(text):
        return None
    for module, pattern in _RE_READ_TARGETS:
        if re.search(pattern, text, re.IGNORECASE):
            return {"module": module, "action": "read", "entities": {}}
    return None


def _read_query_plan(module: str) -> list[dict]:
    return [{
        "status": "READY",
        "rose_intent": "MODULE_ACTION",
        "domain": module.upper(),
        "module": module,
        "action": "read",
        "entities": {},
    }]


# ─── Instant WRITE commands (no LLM at all) ───────────────────────────────────
# LangExtract costs ~10s on a local 3B model, so the most common commands are
# recognised deterministically and executed straight away. Anything not matched
# here falls through to the full semantic pipeline unchanged.

# The verb list is deliberately past-tense-only ("bought", not "buy"): "buy milk"
# and "order a cab" express FUTURE intent and belong to the shopping list and
# other modules, whereas "bought 60 snacks" reports money already spent. The
# module's own money-hint regex already treats "bought" as a spend signal, so
# leaving it out here meant "bought 60 snacks" fell through to the slow semantic
# pipeline despite being unambiguous.
#
# Note the shape: the amount follows the verb directly ("bought 60 snacks").
# "bought snacks for 60" is NOT matched - allowing words between the verb and the
# number makes "bought milk for 2 days" look like a ₹2 expense, which is worse
# than falling through to the semantic parser.
_RE_EXPENSE = re.compile(
    r"\b(?:i\s+)?(?:have\s+)?(?:spent|spend|paid|pay|bought|purchased)\s+"
    r"(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*"
    r"(?:rupees?\s+)?(?:on|for|to)?\s*([a-zA-Z][a-zA-Z\s]{1,30})?",
    re.IGNORECASE,
)

_RE_REMIND = re.compile(
    r"\b(?:set\s+(?:a\s+)?reminder(?:\s+(?:to|for|about))?|remind\s+me(?:\s+(?:to|for|about))?|reminder(?:\s+(?:to|for))?)\s*(.+)$",
    re.IGNORECASE,
)


def detect_write_command(message: str, today: str | None = None) -> dict | None:
    """Instant module action for the most common commands. None → LangExtract.

    Deliberately narrow: only patterns where the target and the value are
    unambiguous, so a fast path can never mis-file the user's data.
    """
    text = (message or "").strip()
    if not text or len(text) > 160:
        return None

    # A read query or simple chit-chat is never a write command.
    if detect_read_query(text):
        return None

    # ── Expense: "i have spend 250 on groceries" / "spent 450 on fuel" ──────
    m = _RE_EXPENSE.search(text)
    if m and "?" not in text:
        amount = float(m.group(1))
        category = (m.group(2) or "").strip().rstrip(".") or "General"
        # Guard against "paid the electricity bill" (a bill, not an expense)
        if amount > 0 and not re.search(r"\bbill\b|\brecharge\b|\bemi\b|\brent\b",
                                        text, re.IGNORECASE):
            return {
                "module": "expense",
                "action": "create",
                "entities": {"amount": amount, "category": category,
                             "description": category},
            }

    # ── Expense with "for X rupees/rs": "bought snacks for 60 rupees", "had lunch for 180 rs"
    m_exp_for = re.search(r"\b(?:i\s+)?(?:have\s+)?(?:bought|had|spent|paid)\s+([a-zA-Z\s]{2,25}?)\s+for\s+(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(?:rupees|rs)?\b", text, re.IGNORECASE)
    if m_exp_for and not re.search(r"\bbill\b|\brecharge\b|\brent\b|\bemi\b", text, re.IGNORECASE):
        cat = m_exp_for.group(1).strip().title()
        amt = float(m_exp_for.group(2))
        if amt > 0:
            return {
                "module": "expense",
                "action": "create",
                "entities": {"amount": amt, "category": cat, "description": cat}
            }

    # ── Expense add-on: "Add another 80 rupees for vegetables" / "record 150 for food"
    m_exp_add = re.search(
        r"\b(?:add|record|log)\s+(?:another\s+)?(?:an?\s+)?(?:rs\.?|inr|₹)?\s*"
        r"(\d+(?:\.\d+)?)\s*(?:rupees?|rs)?\s*(?:expense\s*)?(?:for\s+|on\s+)?"
        r"([a-zA-Z][a-zA-Z\s]{1,30})?",
        text,
        re.IGNORECASE,
    )
    if m_exp_add and not re.search(r"\bbill\b|\brecharge\b|\brent\b|\bemi\b", text, re.IGNORECASE):
        amt = float(m_exp_add.group(1))
        cat = (m_exp_add.group(2) or "General").strip().rstrip(".")
        cat = re.sub(r"^(?:expense\s+)?for\s+", "", cat, flags=re.IGNORECASE).strip()
        cat = re.sub(r"^expense(?:\s+for)?\s*", "", cat, flags=re.IGNORECASE).strip() or "General"
        if amt > 0:
            return {
                "module": "expense",
                "action": "create",
                "entities": {"amount": amt, "category": cat.title(), "description": cat.title()}
            }

    # ── Expense deletion with amount/category to avoid deleting a nearby row
    m_exp_delete = re.search(
        r"\b(?:delete|remove)\s+(?:the\s+)?(?:rs\.?\s*|₹\s*)?(\d+(?:\.\d+)?)\s*"
        r"(?:rupees?|rs)?\s+([a-zA-Z][a-zA-Z\s]{1,24}?)\s+expense\b",
        text,
        re.IGNORECASE,
    )
    if m_exp_delete:
        return {
            "module": "expense",
            "action": "delete",
            "entities": {
                "amount": float(m_exp_delete.group(1)),
                "category": m_exp_delete.group(2).strip().title(),
            },
        }

    # Manglish amount-first report: "Innu 150 rupa foodinu spend cheythu".
    m_manglish_spend = re.search(
        r"\b(?:innu\s+)?(\d+(?:\.\d+)?)\s*(?:rupa(?:y)?|rupees?)\s+"
        r"([a-zA-Z]+?)(?:inu|ilekku|il)?\s+spend\s+cheythu\b",
        text,
        re.IGNORECASE,
    )
    if m_manglish_spend:
        category = m_manglish_spend.group(2).strip().title()
        return {
            "module": "expense",
            "action": "create",
            "entities": {
                "amount": float(m_manglish_spend.group(1)),
                "category": category,
                "description": category,
            },
        }

    # ── Medication Log / Taken: "I took my morning medicine", "paracetamol taken"
    m_med_taken = re.search(
        r"\b(?:i\s+)?(?:have\s+)?(?:took|taken|consumed)\s+(?:my\s+|the\s+)?([a-zA-Z\s]{2,30})\b"
        r"|\b([a-zA-Z\s]{2,30}?)\s+(?:is\s+)?taken\b",
        text,
        re.IGNORECASE,
    )
    if m_med_taken and not re.search(r"\b(bill|rent|recharge|emi|photo|picture)\b", text, re.IGNORECASE):
        raw_med = (m_med_taken.group(1) or m_med_taken.group(2) or "").strip()
        raw_med = re.sub(r"\b(?:my|the|morning|evening|night|afternoon)\s+", "", raw_med, flags=re.IGNORECASE)
        return {
            "module": "medication",
            "action": "complete",
            "entities": {"name": raw_med.title() or "Medication", "status": "taken"}
        }

    # ── Bill Payment: "I paid the electricity bill 1450 rupees" / "house rent is paid"
    bill_payment_match = re.search(
        r"\b(?:paid|pay)\s+(?:the\s+|my\s+)?([a-zA-Z\s]{2,30}?(?:bill|rent|recharge|emi|wifi|broadband|electricity|water|gas))\b|\b([a-zA-Z\s]{2,30}?(?:bill|rent|recharge|emi))\s+(?:is\s+)?paid\b",
        text,
        re.IGNORECASE,
    )
    if bill_payment_match:
        m_amt = re.search(r"(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(?:rupees|rs)?", text, re.IGNORECASE)
        amount = float(m_amt.group(1)) if m_amt and m_amt.group(1) else 0.0
        explicit_paid_status = bool(re.search(r"\b(?:is|was|has)\s+paid\b", text, re.IGNORECASE))
        if amount > 0 or explicit_paid_status:
            b_name = re.sub(r"\b(?:i\s+)?(?:have\s+)?(?:paid|pay)\s+(?:the\s+|my\s+)?", "", text, flags=re.IGNORECASE)
            b_name = re.sub(r"(?:rs\.?|inr|₹)?\s*\d+(?:\.\d+)?\s*(?:rupees|rs)?", "", b_name, flags=re.IGNORECASE)
            b_name = re.sub(r"\b(?:is\s+)?paid\b", "", b_name, flags=re.IGNORECASE)
            b_name = re.sub(r"\b(?:for\s+this\s+month|today|now)\b", "", b_name, flags=re.IGNORECASE)
            b_name = re.sub(r"\s+", " ", b_name).strip(" ,.-")
            return {
                "module": "bill",
                "action": "mark_paid",
                "entities": {"name": b_name.title() or "Bill", "amount": amount}
            }

    # ── Bill Creation: "my house rent of 15000 is due on 1st", "electricity bill due on the 25th 1450 rupees"
    if re.search(r"\b(rent|electricity|water|wifi|broadband|recharge|emi|bill)\b", text, re.IGNORECASE) and re.search(r"\b(due|of\s+\d+|\d+\s*(?:rupees|rs|inr|₹))\b", text, re.IGNORECASE) and not re.search(r"\b(?:is\s+)?paid\b", text, re.IGNORECASE):
        m_amt = re.search(r"(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(?:rupees|rs)?|\bof\s+(\d+)\b", text, re.IGNORECASE)
        b_amt = float(m_amt.group(1) or m_amt.group(2)) if m_amt else 0.0
        m_due = re.search(r"\b(?:due\s+on|due\s+by|is\s+due)\s+([a-zA-Z0-9\s]+?)(?:$|\s+of\s+|\s+\d)", text, re.IGNORECASE)
        b_due = m_due.group(1).strip() if m_due else ""
        m_name = re.search(r"\b(?:my\s+)?([a-zA-Z\s]{2,25}?(?:rent|bill|recharge|emi|wifi|broadband|electricity|water|gas))\b", text, re.IGNORECASE)
        b_name = m_name.group(1).strip().title() if m_name else "Bill"
        return {
            "module": "bill",
            "action": "create",
            "entities": {"name": b_name, "amount": b_amt, "due_date": b_due}
        }

    # ── Calendar / Appointment Cancel: "cancel my appointment on Thursday"
    if re.search(r"\b(?:cancel|delete|remove)\s+(?:my\s+)?(appointment|meeting|event|reservation)\b", text, re.IGNORECASE):
        m_c = re.search(r"\b(?:cancel|delete|remove)\s+(?:my\s+)?([a-zA-Z\s]{3,30}?)(?:\s+on|\s+at|\s+tomorrow|\s+today|\s+for|$)", text, re.IGNORECASE)
        title = m_c.group(1).strip().title() if m_c else "Appointment"
        return {
            "module": "calendar",
            "action": "delete",
            "entities": {"title": title}
        }

    # Medication deletion: "delete calcium tablet", "remove vitamin C", "delete the vitamin D reminder"
    m_med_delete = re.search(
        r"\b(?:delete|remove|cancel)\s+(?:the\s+|my\s+)?(.+?)(?:\s+(?:reminder|schedule))?$",
        text,
        re.IGNORECASE,
    )
    if m_med_delete and re.search(r"\b(?:medicine|medications?|tablets?|pills?|capsules?|vitamins?|calcium|paracetamol|aspirin|mg|mcg|dose|drops?|syrup)\b", text, re.IGNORECASE):
        if not re.search(r"\b(task|bill|expense|appointment|meeting|event|reservation|subscription)\b", text, re.IGNORECASE):
            raw_target = m_med_delete.group(1).strip()
            med_name = re.sub(r"\b(?:the|my|medicine|medications?|tablets?|pills?|capsules?|reminders?|schedule|dose)\b", "", raw_target, flags=re.IGNORECASE).strip()
            if med_name:
                return {"module": "medication", "action": "delete", "entities": {"name": med_name.title()}}

    # Quantity corrections to a shopping-list item should mutate its existing
    # inventory row, not create a task or a second row.
    m_inventory_qty = re.search(
        r"\b(?:add|change|set|make)\s+(one|two|three|four|five|\d+)\s+"
        r"(packets?|pkts?|pieces?|bottles?|boxes?|kgs?|kg|grams?|g)\s+of\s+"
        r"([a-zA-Z]+)(?:\s+instead\s+of\s+(?:one|\d+))?\b",
        text,
        re.IGNORECASE,
    )
    if m_inventory_qty and re.search(r"\binstead\s+of\b", text, re.IGNORECASE):
        qty = _parse_num(m_inventory_qty.group(1)) or 1
        return {
            "module": "inventory",
            "action": "update",
            "entities": {
                "name": m_inventory_qty.group(3).title(),
                "quantity_to_buy": float(qty),
                "quantity": 0.0,
                "unit": m_inventory_qty.group(2).lower(),
                "status": "to_buy",
            },
        }

    m_inventory_delete = re.search(
        r"\b(?:remove|delete)\s+(?:the\s+)?([a-zA-Z][a-zA-Z\s]{0,30}?)\s+"
        r"(?:from\s+)?(?:my\s+)?(?:shopping\s+)?list\b",
        text,
        re.IGNORECASE,
    )
    if m_inventory_delete:
        item_name = re.sub(r"\s+from(?:\s+the)?$", "", m_inventory_delete.group(1).strip(), flags=re.IGNORECASE)
        return {"module": "inventory", "action": "delete", "entities": {"name": item_name.title()}}

    m_task_delete = re.search(
        r"\b(?:delete|remove|cancel)\s+(?:the\s+)?(.+?)\s+task\b|"
        r"\b([a-zA-Z][a-zA-Z\s]{1,40}?)\s+task\s+(?:delete|remove|cheyyu)\b",
        text,
        re.IGNORECASE,
    )
    if m_task_delete:
        title = (m_task_delete.group(1) or m_task_delete.group(2) or "").strip()
        if title and title.lower() not in {"that", "this", "it"}:
            return {"module": "task", "action": "delete", "entities": {"title": title.title()}}

    m_local_bill_paid = re.search(
        r"\b([a-zA-Z][a-zA-Z\s]{1,30}?)\s+(?:bill\s+)?(?:adachu|adachchu|paid)\b",
        text,
        re.IGNORECASE,
    )
    if m_local_bill_paid and re.search(r"\b(?:internet|electricity|water|wifi|broadband|recharge|rent|bill)\b", text, re.IGNORECASE):
        bill_name = m_local_bill_paid.group(1).strip()
        bill_name = re.sub(r"\s+bill$", "", bill_name, flags=re.IGNORECASE).strip()
        return {"module": "bill", "action": "mark_paid", "entities": {"name": bill_name.title(), "amount": 0.0}}

    # ── Task Creation: "create a task to study Python tomorrow" / "add task for DBMS submission"
    task_create_match = re.search(
        r"\b(?:create|add|new|set)\s+(?:a\s+)?task\s+(?:to\s+|for\s+)?(.+)$",
        text,
        re.IGNORECASE,
    )
    if task_create_match:
        title = task_create_match.group(1).strip().rstrip(".")
        title = re.sub(r"^\s*(?:to|for)\s+", "", title, flags=re.IGNORECASE)
        if title and "task" not in title.lower():
            date = None
            if re.search(r"\btomorrow\b", text, re.IGNORECASE):
                date = "tomorrow"
            elif re.search(r"\btoday\b", text, re.IGNORECASE):
                date = "today"
            return {
                "module": "task",
                "action": "create",
                "entities": {"title": title.title(), "date": date} if date else {"title": title.title()},
            }

    # ── Task Creation with Deadline: "submit DBMS assignment by Friday 5 PM", "finish project presentation before tomorrow"
    is_task_word = bool(re.search(r"\b(assignment|homework|project|presentation|report|task|submission|paper|thesis|exam)\b", text, re.IGNORECASE))
    task_request = bool(re.search(r"\b(?:need|have|want)\s+to\s+(?:finish|complete|submit|prepare|do|work\s+on)\b", text, re.IGNORECASE))
    passive_assignment = re.search(
        r"\b(?:i\s+)?(?:have|got)\s+(?:an?\s+)?(.{2,70}?)\s+to\s+be\s+submitted\s+(?:on|by)\s+(.+)$",
        text, re.IGNORECASE,
    )
    if passive_assignment and is_task_word:
        title = re.sub(r"^(?:my|the|an?)\s+", "", passive_assignment.group(1).strip(), flags=re.IGNORECASE)
        return {"module": "task", "action": "create", "entities": {
            "title": title.strip(" .,").title(), "due_date": passive_assignment.group(2).strip(" .,")
        }}
    task_date_phrase = bool(re.search(r"\b(?:tomorrow|today|tonight|next\s+\w+|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", text, re.IGNORECASE))
    if is_task_word and (
        re.search(r"\b(by|before|due|deadline|until)\b", text, re.IGNORECASE)
        or (task_request and task_date_phrase)
    ):
        m_dl = re.search(r"\b(?:by|before|due(?:\s+on)?|until)\s+([a-zA-Z0-9\s:]+(?:am|pm|a\.m\.?|p\.m\.?)?)", text, re.IGNORECASE)
        if not m_dl:
            m_dl = re.search(r"\b(tomorrow|today|tonight|next\s+\w+|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", text, re.IGNORECASE)
        deadline = m_dl.group(1).strip() if m_dl else ""
        t_clean = re.sub(r"\b(?:i\s+)?(?:need\s+to|have\s+to|want\s+to|must|please)?\s*(?:submit|finish|prepare|hand\s+in|complete|do|work\s+on)\s+(?:the\s+|my\s+)?", "", text, flags=re.IGNORECASE)
        if deadline:
            t_clean = re.sub(rf"\b(?:by|before|due(?:\s+on)?|until)\s+{re.escape(deadline)}.*", "", t_clean, flags=re.IGNORECASE)
            t_clean = re.sub(r"\s+\b(?:today|tomorrow|tonight|next\s+\w+|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b.*$", "", t_clean, flags=re.IGNORECASE)
        t_clean = re.sub(r"^(?:my|the)\s+", "", t_clean, flags=re.IGNORECASE)
        t_clean = re.sub(r"\s+", " ", t_clean).strip(" ,.-")
        return {
            "module": "task",
            "action": "create",
            "entities": {"title": t_clean.title() if t_clean else "Task", "due_date": deadline}
        }

    # ── Task Completion: "I have finished the DBMS assignment", "mark project presentation as completed"
    if re.search(r"\b(?:mark|complete|finished|done|completed)\b", text, re.IGNORECASE) and re.search(r"\b(assignment|homework|project|presentation|report|task|submission|paper|thesis|exam)\b", text, re.IGNORECASE):
        m_task_done = re.search(
            r"\b(?:mark|complete|done)\s+(?:the\s+|my\s+)?([a-zA-Z0-9\s\-:]{2,80}?)(?:\s+as\s+)?(?:complete|completed|done|finished)\b|\b(?:i\s+have\s+)?(?:finished|completed)\s+(?:the\s+|my\s+)?([a-zA-Z0-9\s\-:]{2,80})\b",
            text,
            re.IGNORECASE,
        )
        if m_task_done:
            t_clean = (m_task_done.group(1) or m_task_done.group(2) or "").strip().rstrip(".")
            t_clean = re.sub(r"^\s*(?:the|my)\s+", "", t_clean, flags=re.IGNORECASE)
            t_clean = re.sub(r"\s+", " ", t_clean).strip(" ,.-")
            return {
                "module": "task",
                "action": "mark_done",
                "entities": {"title": t_clean.title() if t_clean else "Task"}
            }
    if is_task_word and re.search(r"\b(?:finished|completed|done\s+with|mark\s+.*as\s+complete(?:d)?)\b", text, re.IGNORECASE) and not re.search(r"\b(by|before|due|until)\b", text, re.IGNORECASE):
        t_clean = re.sub(r"\b(?:i\s+)?(?:have\s+)?(?:finished|completed|done\s+with|mark)\s+(?:the\s+|my\s+)?", "", text, flags=re.IGNORECASE)
        t_clean = re.sub(r"\s+as\s+complete(?:d)?\b", "", t_clean, flags=re.IGNORECASE)
        t_clean = re.sub(r"\s+", " ", t_clean).strip(" ,.-")
        return {
            "module": "task",
            "action": "mark_done",
            "entities": {"title": t_clean.title() if t_clean else "Task"}
        }

    # ── Grocery Restocked / Bought: "I bought the milk and bread"
    if re.search(r"\b(?:i\s+)?(?:have\s+)?(?:bought|purchased|restocked)\s+(?:the\s+)?([a-zA-Z\s,]+)\b", text, re.IGNORECASE) and not re.search(r"\b(rs|rupees|inr|₹|\d+\s*(?:rs|rupees))\b", text, re.IGNORECASE):
        m_items = re.search(r"\b(?:bought|purchased|restocked)\s+(?:the\s+)?([a-zA-Z\s,]+)", text, re.IGNORECASE)
        raw_items = m_items.group(1).strip() if m_items else "Items"
        return {
            "module": "inventory",
            "action": "complete",
            "entities": {"name": raw_items.title(), "status": "restocked"}
        }
    m = _RE_REMIND.search(text)
    if m:
        body = m.group(1).strip().rstrip(".")
        time_str = None
        # Match explicit am/pm (supports "am", "pm", "a.m.", "p.m.", "a.m", "p.m")
        tm = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.?|p\.m\.?)\b", body, re.IGNORECASE)
        if tm:
            hour = int(tm.group(1))
            minute = int(tm.group(2) or 0)
            suffix = tm.group(3).lower().replace(".", "")
            if suffix == "pm" and hour != 12:
                hour += 12
            elif suffix == "am" and hour == 12:
                hour = 0
            time_str = f"{hour:02d}:{minute:02d}"
        else:
            tm = re.search(r"\bat\s+(\d{1,2})(?:[:.](\d{2}))?\b", body, re.IGNORECASE)
            if tm:
                hour = int(tm.group(1))
                minute = int(tm.group(2) or 0)
                if 1 <= hour <= 7:
                    hour += 12          # "at 6" means the evening
                time_str = f"{hour:02d}:{minute:02d}"

        # Clean title: strip the time and date phrases
        title = re.sub(r"\bat\s+\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)?\b", "", body, flags=re.IGNORECASE)
        title = re.sub(r"\b\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)\b", "", title, flags=re.IGNORECASE)
        title = re.sub(r"\b(?:am|pm|a\.m\.?|p\.m\.?)\b", "", title, flags=re.IGNORECASE)
        title = re.sub(r"\b(today|tomorrow|tonight|next\s+\w+|in\s+the\s+(?:morning|afternoon|evening|night))\b", "", title, flags=re.IGNORECASE)
        title = re.sub(r"^\s*(?:to|for|about)\s+", "", title.strip(), flags=re.IGNORECASE)
        title = re.sub(r"\s+", " ", title).strip(" ,.-")
        if title:
            title = title.title()
            entities: dict = {"name": title}
            if time_str:
                entities["time"] = time_str
            d = None
            try:
                from core.memory.task_manager import resolve_date_from_text
                d = resolve_date_from_text(body)
            except Exception:
                d = None
            if d:
                entities["date"] = d
            return {"module": "reminder", "action": "create", "entities": entities}

    # ── Birthday / Anniversary: "Amma's birthday is on 25th October", "Dad's birthday tomorrow"
    m_bday = re.search(
        r"\b([a-zA-Z\s']+?)(?:'s)?\s+(birthday|anniversary)\b(?:\s+is)?(?:\s+on)?\s*(.+)?$",
        text,
        re.IGNORECASE,
    )
    if m_bday:
        subject = m_bday.group(1).strip()
        ev_type = m_bday.group(2).lower()
        raw_date = (m_bday.group(3) or "").strip()
        title = f"{subject.capitalize()}'s {ev_type.capitalize()}" if "birthday" not in subject.lower() else subject.title()
        resolved_date = None
        if raw_date:
            try:
                from core.memory.task_manager import resolve_date_from_text
                resolved_date = resolve_date_from_text(raw_date)
            except Exception:
                pass
        if not resolved_date:
            try:
                from app.intelligence.temporal_parser import normalize_date
                norm = normalize_date(text)
                if norm:
                    resolved_date = norm
            except Exception:
                pass

        entities = {"title": title, "type": ev_type, "time": "00:00"}
        if resolved_date:
            entities["date"] = resolved_date.split("T")[0] if "T" in str(resolved_date) else str(resolved_date)
        return {"module": "calendar", "action": "create", "entities": entities}

    # ── Medication / Prescription: "I need to take calcium tablet everyday at 9:00 a.m.", "take 1 paracetamol tablet at 8 am daily"
    med_keywords = (
        r"tablets?|pills?|capsules?|syrups?|drops?|injections?|inhalers?|"
        r"medicines?|medications?|meds?|"
        r"calcium|paracetamol|aspirin|metformin|insulin|vitamins?|multivitamins?|"
        r"iron|antibiotics?|thyroid|blood\s+pressure|bp|sugar|atorvastatin|omeprazole|amoxicillin|cough\s+syrup|pan\s*40|dolo"
    )
    has_med_keyword = bool(re.search(rf"\b({med_keywords})\b", text, re.IGNORECASE))
    has_dosage = bool(re.search(r"\b\d+\s*(?:mg|ml|mcg|iu)\b", text, re.IGNORECASE))
    if has_med_keyword or has_dosage:
        has_take = bool(re.search(r"\b(?:take|have|consume|drink|inject|remind\s+(?:me\s+)?to\s+take|need\s+to\s+take|schedule|must\s+take)\b", text, re.IGNORECASE))
        has_time = bool(re.search(r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?))\b", text, re.IGNORECASE))
        if has_take or has_time:
            freq = "daily"
            if re.search(r"\btwice\s+(?:a\s+)?day\b|\b2\s+times\s+(?:a\s+)?day\b", text, re.IGNORECASE):
                freq = "twice daily"
            elif re.search(r"\bthree\s+times\s+(?:a\s+)?day\b|\bthrice\s+(?:a\s+)?day\b", text, re.IGNORECASE):
                freq = "thrice daily"
            elif re.search(r"\bweekly\b|\bevery\s+week\b", text, re.IGNORECASE):
                freq = "weekly"
            elif re.search(r"\beveryday\b|\bdaily\b|\bevery\s+day\b", text, re.IGNORECASE):
                freq = "daily"

            times = []
            for tm in re.finditer(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.?|p\.m\.?)?\b", text, re.IGNORECASE):
                hr = int(tm.group(1))
                mn = int(tm.group(2) or 0)
                sfx = (tm.group(3) or "").lower().replace(".", "")
                if sfx:
                    if sfx == "pm" and hr != 12:
                        hr += 12
                    elif sfx == "am" and hr == 12:
                        hr = 0
                    times.append(f"{hr:02d}:{mn:02d}")
                elif "morning" in text.lower() and hr <= 12:
                    times.append(f"{hr:02d}:{mn:02d}")
                elif ("night" in text.lower() or "evening" in text.lower()) and hr < 12:
                    times.append(f"{hr+12:02d}:{mn:02d}")

            formatted_time = times[0] if times else "08:00"

            dosage = "1 tablet"
            m_dose = re.search(r"\b(\d+(?:\.\d+)?\s*(?:mg|ml|mcg|iu|tablets?|pills?|capsules?|drops?|spoons?|puffs?))\b", text, re.IGNORECASE)
            if m_dose:
                dosage = m_dose.group(1)
            elif re.search(r"\btablets?\b", text, re.IGNORECASE):
                dosage = "1 tablet"
            elif re.search(r"\bpills?\b", text, re.IGNORECASE):
                dosage = "1 pill"
            elif re.search(r"\bcapsules?\b", text, re.IGNORECASE):
                dosage = "1 capsule"
            elif re.search(r"\bsyrups?\b", text, re.IGNORECASE):
                dosage = "1 spoon"

            instructions = []
            if re.search(r"\bafter\s+(?:food|meals?|lunch|dinner|breakfast)\b", text, re.IGNORECASE):
                m_inst = re.search(r"\b(after\s+(?:food|meals?|lunch|dinner|breakfast))\b", text, re.IGNORECASE)
                if m_inst: instructions.append(m_inst.group(1).lower())
            elif re.search(r"\bbefore\s+(?:food|meals?|lunch|dinner|breakfast)\b", text, re.IGNORECASE):
                m_inst = re.search(r"\b(before\s+(?:food|meals?|lunch|dinner|breakfast))\b", text, re.IGNORECASE)
                if m_inst: instructions.append(m_inst.group(1).lower())
            if re.search(r"\bwith\s+(?:water|milk)\b", text, re.IGNORECASE):
                m_inst = re.search(r"\b(with\s+(?:water|milk))\b", text, re.IGNORECASE)
                if m_inst: instructions.append(m_inst.group(1).lower())

            inst_str = ", ".join(instructions) if instructions else None

            name_clean = text
            name_clean = re.sub(
                r"\b(?:i\s+)?(?:need\s+to|have\s+to|want\s+to|must|remind\s+(?:me\s+)?to|please)?\s*(?:take|have|consume|drink|schedule)\b",
                "", name_clean, flags=re.IGNORECASE
            )
            name_clean = re.sub(r"\b(?:everyday|daily|every\s+day|weekly|twice\s+a\s+day|thrice\s+a\s+day)\b", "", name_clean, flags=re.IGNORECASE)
            name_clean = re.sub(r"\bat\s+\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)?\b", "", name_clean, flags=re.IGNORECASE)
            name_clean = re.sub(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)\b", "", name_clean, flags=re.IGNORECASE)
            if inst_str:
                for inst in instructions:
                    name_clean = re.sub(re.escape(inst), "", name_clean, flags=re.IGNORECASE)
            name_clean = re.sub(r"\b(?:my|the|a|an|to)\b", "", name_clean, flags=re.IGNORECASE)
            if dosage and dosage.lower() in name_clean.lower():
                name_clean = re.sub(re.escape(dosage), "", name_clean, flags=re.IGNORECASE)
            name_clean = re.sub(r"^\d+\s+", "", name_clean)
            name_clean = re.sub(r"\s+", " ", name_clean).strip(" ,.-")

            if not name_clean:
                name_clean = "Medication"
            else:
                name_clean = name_clean.title()

            return {
                "module": "medication",
                "action": "create",
                "entities": {
                    "name": name_clean,
                    "dosage": dosage,
                    "time": formatted_time,
                    "frequency": freq,
                    "instructions": inst_str,
                },
            }

    # ── Routine / Daily Schedule: "I usually drink the coffee at 7:30 a.m" / "I usually have my lunch I to one p.m. everyday"
    # Never match medication as a routine!
    m_routine = None
    t_clean = text
    if not (has_med_keyword or has_dosage):
        # Normalize STT artifacts ("I to one p.m.", word numbers)
        t_clean = re.sub(r"\b(?:i\s+to|eye\s+to)\s+", "at ", text, flags=re.IGNORECASE)
        _word_map = {
            "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
            "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12
        }
        for _w, _n in _word_map.items():
            t_clean = re.sub(rf"\b{_w}\s*(pm|am|p\.m\.?|a\.m\.?)", rf"{_n} \1", t_clean, flags=re.IGNORECASE)
            t_clean = re.sub(rf"\bat\s+{_w}\b", rf"at {_n}", t_clean, flags=re.IGNORECASE)

        # Declarative schedule facts are common: "my coffee time is 9 AM".
        # Catch them before the generative extractor, which can mistake the
        # drink for a grocery/inventory item.
        m_routine = re.search(
            r"\b(?:my\s+)?(coffee|tea|breakfast|lunch|dinner|supper)\s+time\s+(?:is|at|around|=)\s+"
            r"(\d{1,2}(?::\d{2})?\s*(?:a\.m\.?|p\.m\.?|am|pm)?)(?=\s|$|[,!?])",
            t_clean,
            re.IGNORECASE,
        )

        if not m_routine:
            m_routine = re.search(
                r"\b(?:i\s+)?(?:usually\s+)?(?:drink|have|take|make)\s+(?:the\s+|my\s+)?([a-zA-Z\s]+?)\s+(?:at|around|by)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)?)\b",
                t_clean,
                re.IGNORECASE,
            )
        if not m_routine:
            m_routine = re.search(
                r"\b(?:i\s+)?(?:usually\s+)?(wake\s*up|get\s*up|sleep|go\s+to\s+bed|go\s+to\s+gym|workout|exercise|walk|jog)\s+(?:at|by|around\s+)?(\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)?)\b",
                t_clean,
                re.IGNORECASE,
            )
        if not m_routine:
            m_routine = re.search(
                r"\b(?:i\s+)?usually\s+([a-zA-Z\s]{3,35}?)\s+(?:at|by|around)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.?|p\.m\.?)?)\b",
                t_clean,
                re.IGNORECASE,
            )
    if m_routine:
        raw_item = m_routine.group(1).strip()
        time_raw = m_routine.group(2).strip()
        tm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.?|p\.m\.?)?", time_raw, re.IGNORECASE)
        hr, mn = 13, 0
        raw_low = raw_item.lower()
        if tm:
            hr = int(tm.group(1))
            mn = int(tm.group(2) or 0)
            sfx = (tm.group(3) or "").lower().replace(".", "")
            if sfx == "pm" and hr != 12:
                hr += 12
            elif sfx == "am" and hr == 12:
                hr = 0
            elif not sfx:
                if "lunch" in raw_low or "afternoon" in t_clean.lower() or "evening" in t_clean.lower() or "night" in t_clean.lower():
                    if hr < 12: hr += 12
        time_formatted = f"{hr:02d}:{mn:02d}"

        if "lunch" in raw_low:
            title = "Lunch"
        elif "dinner" in raw_low or "supper" in raw_low:
            title = "Dinner"
        elif "breakfast" in raw_low:
            title = "Breakfast"
        elif "coffee" in raw_low:
            title = "Coffee time"
        elif "tea" in raw_low:
            title = "Tea time"
        elif raw_low in ("wake up", "get up"):
            title = "Wake up"
        elif raw_low in ("sleep", "go to bed"):
            title = "Bed time"
        elif "gym" in raw_low or "workout" in raw_low:
            title = "Gym workout"
        elif "walk" in raw_low:
            title = "Morning walk" if hr < 12 else "Evening walk"
        else:
            title = f"{raw_item.title()} time" if not raw_item.lower().endswith("time") else raw_item.title()

        return {
            "module": "timeline",
            "action": "create",
            "entities": {
                "title": title,
                "type": "routine",
                "recurrence": "daily",
                "time": time_formatted,
            },
        }

    # ── Grocery / Inventory: checked BEFORE bill so "I need three packets of milk" never hits bill
    is_finished = bool(re.search(r"\b(finished|theernnu|over|out\s+of\s+stock|empty|ran\s+out)\b", text, re.IGNORECASE))
    if bool(re.search(r"\b(assignment|homework|project|presentation|report|task|paper|thesis|exam)\b", text, re.IGNORECASE)):
        is_finished = False
    is_to_buy = bool(re.search(r"\b(?:i\s+)?(?:need\s+to\s+|want\s+to\s+)?buy\b|\bto\s+buy\b|\badd\b.*?\b(?:shopping|inventory|to\s+buy|list)\b", text, re.IGNORECASE))
    # Also "I need X packets/kg/bottles of Y" without "bill" context
    is_grocery_need = bool(
        re.search(
            r"\b(?:i\s+)?(?:need|want|get)\s+(?:\d+\s+|one\s+|two\s+|three\s+|four\s+|five\s+|six\s+|seven\s+|eight\s+|nine\s+|ten\s+)?"
            r"(?:packets?|kgs?|kilos?|grams?|gms?|liters?|litres?|ltrs?|bottles?|boxes?|cans?|bags?|pieces?|pcs?|pkts?)\s+(?:of\s+)?[a-zA-Z]",
            text, re.IGNORECASE
        ) and not re.search(r"\bbill\b", text, re.IGNORECASE)
    )
    if is_finished or is_to_buy or is_grocery_need:
        try:
            status = "out_of_stock" if is_finished else "to_buy"
            units_list = [
                "packets", "packet", "pkts", "pkt", "kilograms", "kilogram", "kgs", "kg", "kilos", "kilo",
                "grams", "gram", "gms", "gm", "g", "liters", "liter", "litres", "litre", "ltrs", "ltr", "l",
                "bottles", "bottle", "boxes", "box", "cans", "can", "bags", "bag",
                "pieces", "piece", "pcs"
            ]
            sorted_u = sorted(units_list, key=len, reverse=True)
            u_re = "|".join(sorted_u)
            num_w = r"\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|half|dozen"
            w_map = {
                "one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0, "five": 5.0,
                "six": 6.0, "seven": 7.0, "eight": 8.0, "nine": 9.0, "ten": 10.0,
                "half": 0.5, "dozen": 12.0
            }

            # Check for multiple items (e.g. "two packets of place three packets of biscuit and 5 packets of milk")
            matches = list(re.finditer(rf"\b({num_w})\s+(?:({u_re})\s+(?:of\s+)?)?([a-zA-Z]+)", text, re.IGNORECASE))
            if len(matches) >= 2:
                multi_actions = []
                for m in matches:
                    q_raw = m.group(1).lower()
                    qty = w_map.get(q_raw, float(q_raw) if q_raw.replace('.', '', 1).isdigit() else 1.0)
                    unit = m.group(2).lower() if m.group(2) else "packets"
                    name = m.group(3).strip().title()
                    if name.lower() in ("of", "the", "a", "an", "to", "buy", "packets", "items"):
                        continue
                    multi_actions.append({
                        "module": "inventory",
                        "action": "create",
                        "entities": {
                            "name": name,
                            "quantity": 0.0 if status == "to_buy" else qty,
                            "quantity_to_buy": qty if status == "to_buy" else 0.0,
                            "unit": unit,
                            "status": status,
                        },
                    })
                if len(multi_actions) >= 2:
                    return multi_actions

            from app.intelligence.canonical import clean_inventory_specs
            parsed = clean_inventory_specs(text, status)
            if parsed and parsed["name"] and parsed["name"].lower() not in ("item", "something", "shopping", "products"):
                return {
                    "module": "inventory",
                    "action": "create",
                    "entities": {
                        "name": parsed["name"],
                        "quantity": parsed.get("quantity", 0.0),
                        "quantity_to_buy": parsed.get("quantity_to_buy", 1.0),
                        "unit": parsed.get("unit") or "units",
                        "status": parsed.get("status", status),
                    },
                }
        except Exception:
            pass

    # ── Bill Creation: requires BOTH the word "bill" AND a numeric amount
    # "I need to pay the electricity bill 1450 rupees" ✓
    # "actually I need three packets of milk" ✗ (no "bill" + no amount)
    m_bill = re.search(
        r"\b(?:i\s+)?(?:need\s+to\s+|have\s+to\s+)?(?:pay\s+)?(?:the\s+)?([a-zA-Z]+(?:\s+[a-zA-Z]+)?)\s+bill\b"
        r"(?:\s+(?:of|is|worth|for))?\s*(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(?:rupees?|rs)?\b"
        r"(?:\s*(?:due\s+(?:on|by)?|on|by)?\s*([a-zA-Z0-9\s]+))?",
        text,
        re.IGNORECASE,
    )
    if not m_bill:
        m_bill = re.search(
            r"\b(?:i\s+)?(?:need\s+to\s+|have\s+to\s+)?(?:pay\s+)?(?:the\s+)?(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(?:rupees?|rs)?\s+(?:for\s+)?([a-zA-Z]+(?:\s+[a-zA-Z]+)?)\s+bill\b",
            text,
            re.IGNORECASE,
        )
        if m_bill:
            amt = float(m_bill.group(1))
            bname = m_bill.group(2).strip().title()
            return {
                "module": "bill",
                "action": "create",
                "entities": {"name": bname, "amount": amt},
            }

    if m_bill:
        bname = m_bill.group(1).strip().title()
        amt = float(m_bill.group(2))
        due_text = m_bill.group(3).strip() if len(m_bill.groups()) >= 3 and m_bill.group(3) else None
        bill_entities = {"name": bname, "amount": amt}
        if due_text:
            try:
                from core.memory.task_manager import resolve_date_from_text
                d = resolve_date_from_text(due_text)
                if d:
                    bill_entities["due_date"] = d
            except Exception:
                pass
        return {
            "module": "bill",
            "action": "create",
            "entities": bill_entities,
        }

    return None



# ─── Main entry point ─────────────────────────────────────────────────────────

async def understand(
    user_id: str,
    conversation_id: str,
    message: str,
    db,
) -> list[dict]:
    """
    Main entry point. Returns a list of action plan dicts.
    Each plan has: {status, rose_intent, domain, module, action, entities, ...}
    """
    ts = datetime.utcnow().isoformat()

    # ── STAGE 0: Correction / Amendment Detector (fastest path, no AI needed) ──
    # Must run BEFORE everything else so "actually that was two tablets"
    # is never misclassified as a new medication creation.
    try:
        from models.database import Message as DbMessage
        from sqlalchemy import select, desc as _desc
        _stmt = (
            select(DbMessage)
            .where(DbMessage.conversation_id == conversation_id)
            .order_by(_desc(DbMessage.created_at))
            .limit(6)
        )
        _recent_rows = (await db.execute(_stmt)).scalars().all()
        recent_for_correction = [
            {"role": r.role, "content": r.content}
            for r in reversed(_recent_rows)
        ]
    except Exception:
        recent_for_correction = []

    _task_reminder_change = await _detect_task_reminder_change(
        message, recent_for_correction, user_id, db
    )
    if _task_reminder_change:
        logger.info(f"[{ts}] [TASK_REMINDER] Updating task reminder from context: {_task_reminder_change['entities']}")
        return [_task_reminder_change]

    # Stage 0A: Contextual Delete ("delete that", "remove that", "cancel that")
    _deletion = detect_contextual_deletion(message, recent_for_correction)
    if _deletion:
        logger.info(
            f"[{ts}] [CONTEXT_DELETE] Contextual deletion detected -> module={_deletion['module']} "
            f"entities={_deletion['entities']} for: {message[:60]!r}"
        )
        return [{
            "status": "READY",
            "rose_intent": "MODULE_ACTION",
            "domain": _deletion["module"].upper(),
            "module": _deletion["module"],
            "action": "delete",
            "entities": _deletion["entities"],
        }]

    # Stage 0B: Contextual Correction / Amendment ("actually that was two tablets", "it's 2 tablets")
    _correction = detect_correction(message, recent_for_correction)
    if _correction:
        logger.info(
            f"[{ts}] [CORRECTION] Amendment detected -> module={_correction['module']} "
            f"entities={_correction['entities']} for: {message[:60]!r}"
        )
        return [{
            "status": "READY",
            "rose_intent": "MODULE_ACTION",
            "domain": _correction["module"].upper(),
            "module": _correction["module"],
            "action": "update",
            "entities": _correction["entities"],
        }]

    # ── STAGE 1 AI: Google EmbeddingGemma fast classification (<0.2 ms) ────
    stage1 = embedding_classifier.classify(message)
    logger.info(
        f"[{ts}] [STAGE-1 GEMMA] intent={stage1.intent} (conf={stage1.confidence:.2f}, "
        f"ambiguous={stage1.is_ambiguous}) for: {message[:60]!r}"
    )

    # ── STAGE-1 GEMMA DIRECT EXTRACTION: Routines & Medications ─────────────
    # When Gemma confidently identifies a routine or medication, extract directly
    # without paying 10s for LangExtract or risking Ollama hallucinations.
    if (stage1.intent in ("CREATE_ROUTINE", "CREATE_MEDICATION")
            and stage1.confidence >= 0.20
            and not _contains_multiple_domains(message)):
        gemma_entities = embedding_classifier.extract_entities(message, stage1.intent, stage1.domain)
        if gemma_entities:
            target_mod = gemma_entities.get("_module") or ("timeline" if stage1.domain == "TIMELINE" else stage1.domain.lower())
            clean_entities = {k: v for k, v in gemma_entities.items() if not k.startswith("_")}
            logger.info(
                f"[{ts}] [STAGE-1 GEMMA] Direct neural extraction → module={target_mod} "
                f"action={stage1.action} entities={clean_entities} for: {message[:60]!r}"
            )
            return [{
                "status": "READY",
                "rose_intent": "MODULE_ACTION",
                "domain": target_mod.upper(),
                "module": target_mod,
                "action": stage1.action,
                "entities": clean_entities,
            }]

    # If Gemma has very high confidence chat and no module keywords present, fast-path chat
    if stage1.intent == "chat" and not stage1.is_ambiguous and not _MODULE_KEYWORDS.search(message):
        logger.info(f"[{ts}] [STAGE-1 GEMMA] High confidence chat fast-path for: {message[:60]!r}")
        return _chat_plan()

    # ── INSTANT PATH: "what are my tasks / meds / bills …" ─────────────────
    # Answered straight from the database: no Ollama round trip (this used to
    # take ~12s) and the reply carries the real rows, not just a count.
    _read_hit = detect_read_query(message)
    if _read_hit:
        logger.info(
            f"[{ts}] [SEMANTIC] FAST-PATH read query → module="
            f"{_read_hit['module']} for: {message[:60]!r}"
        )
        return _read_query_plan(_read_hit["module"])

    # When a message clearly spans domains, split its clauses and run the
    # existing domain-specific fast extractors independently. A single
    # generative extraction can otherwise return only one clause (as happened
    # with an assignment followed by a medication schedule).
    _multi_write_hit = detect_multi_domain_write_commands(message)
    if _multi_write_hit:
        logger.info(
            f"[{ts}] [SEMANTIC] FAST-PATH multi-domain write -> "
            f"{[hit['module'] for hit in _multi_write_hit]} for: {message[:60]!r}"
        )
        return [
            {
                "status": "READY",
                "rose_intent": "MODULE_ACTION",
                "domain": hit["module"].upper(),
                "module": hit["module"],
                "action": hit["action"],
                "entities": hit["entities"],
            }
            for hit in _multi_write_hit
        ]

    # ── INSTANT PATH: common WRITE commands (expense / reminder) ───────────
    # These are unambiguous, so they are executed immediately instead of paying
    # ~10s for LangExtract. Everything else still goes through the pipeline.
    _write_hit = detect_write_command(message)
    if _write_hit and not _contains_multiple_domains(message):
        if isinstance(_write_hit, list):
            logger.info(
                f"[{ts}] [SEMANTIC] FAST-PATH multi-write → {len(_write_hit)} actions for: {message[:60]!r}"
            )
            return [
                {
                    "status": "READY",
                    "rose_intent": "MODULE_ACTION",
                    "domain": hit["module"].upper(),
                    "module": hit["module"],
                    "action": hit["action"],
                    "entities": hit["entities"],
                }
                for hit in _write_hit
            ]
        logger.info(
            f"[{ts}] [SEMANTIC] FAST-PATH write → module={_write_hit['module']} "
            f"entities={_write_hit['entities']} for: {message[:60]!r}"
        )
        return [{
            "status": "READY",
            "rose_intent": "MODULE_ACTION",
            "domain": _write_hit["module"].upper(),
            "module": _write_hit["module"],
            "action": _write_hit["action"],
            "entities": _write_hit["entities"],
        }]

    # ── FAST PATH: skip heavy Ollama call for conversational messages ──────
    if _is_conversational(message):
        logger.info(f"[{ts}] [SEMANTIC] FAST-PATH: conversational → skipping LangExtract for: {message[:60]!r}")
        return _chat_plan()

    # ── SLOW PATH: full semantic pipeline ─────────────────────────────────
    logger.info(f"[{ts}] [SEMANTIC] Running LangExtract for: {message[:60]!r}")

    # 1. Build context (history, memories, active entity)
    context = await build_context(
        user_id=user_id,
        conversation_id=conversation_id,
        current_message=message,
        db=db,
    )

    # 2. Run LangExtract (blocking Ollama call — run in thread pool)
    extracted = await asyncio.to_thread(
        extract_semantics, message, context
    )
    n_extractions = len(extracted["extractions"])
    logger.info(f"[{ts}] [SEMANTIC] {n_extractions} extractions from: {message[:60]!r}")

    # If LangExtract returned nothing (e.g. timed out), use Stage-1 Gemma fallback if confident
    if n_extractions == 0:
        stage1_domain = (getattr(stage1, "domain", None) or "").upper()
        domain_to_module = {
            "TASK": "task",
            "MEDICATION": "medication",
            "BILL": "bill",
            "EXPENSE": "expense",
            "SHOPPING": "inventory",
            "INVENTORY": "inventory",
            "CALENDAR": "calendar",
            "REMINDER": "reminder",
            "MEMORY": "memory",
        }
        mod = domain_to_module.get(stage1_domain)
        if mod and stage1.confidence >= 0.25:
            logger.info(f"[{ts}] [SEMANTIC] Zero extractions from LangExtract — recovering via Stage-1 Gemma (domain={stage1_domain}, intent={stage1.intent})")
            return [{
                "status": "READY",
                "rose_intent": "MODULE_ACTION",
                "domain": stage1_domain,
                "module": mod,
                "action": getattr(stage1, "action", None) or "create",
                "entities": {"title": message, "name": message},
            }]
        logger.info(f"[{ts}] [SEMANTIC] Zero extractions — routing as CHAT")
        return _chat_plan()

    # 3. Build canonical understanding objects (may be multiple for multi-action)
    canonicals = build_canonical(extracted)

    # 4. Create action plans for each canonical
    plans = []
    # A reminder intent ("remind me to call Arya at 6pm") often arrives with NO
    # domain span at all. It must NOT be short-circuited into the plain-chat
    # passthrough, or the reminder is never created and silently never appears
    # on the reminder page.
    _REMINDER_HINTS = ("REMIND", "ALARM")
    for c in canonicals:
        _intent_upper = (c.intent or "").upper()
        _is_reminder_intent = any(k in _intent_upper for k in _REMINDER_HINTS)
        if (
            (not c.domain or c.domain in ("CONVERSATION", "WEB_SEARCH", "COMMUNICATION"))
            and not _is_reminder_intent
        ):
            # These are handled by intent-level routing in chat.py
            plans.append({
                "status": "READY",
                "rose_intent": {
                    "CONVERSATION": "CHAT",
                    "WEB_SEARCH": "WEB_SEARCH",
                    "COMMUNICATION": "PROACTIVE_ACTION",
                }.get(c.domain, "CHAT"),
                "domain": c.domain,
                "module": None,
                "action": None,
                "entities": {},
                "person": c.person,
                "channel": c.channel,
            })
            continue

        # If LangExtract supplies a non-module label (for example
        # FILE_OR_FOLDERS), use a confident Stage-1 module/action only as a
        # fallback. Never dispatch an unknown domain string to CRUD services.
        _canonical_module = c.to_module_action().get("module")
        if _canonical_module not in {
            "task", "medication", "expense", "bill", "calendar", "inventory",
            "shopping", "reminder", "timeline", "memory",
        }:
            _stage1_modules = {
                "TASK": "task", "MEDICATION": "medication", "EXPENSE": "expense",
                "BILL": "bill", "CALENDAR": "calendar", "INVENTORY": "inventory",
                "SHOPPING": "inventory", "REMINDER": "reminder", "TIMELINE": "timeline",
                "MEMORY": "memory",
            }
            _fallback_module = _stage1_modules.get(str(getattr(stage1, "domain", "")).upper())
            if _fallback_module and stage1.confidence >= 0.5:
                _fallback_action = str(getattr(stage1, "action", "") or "").lower()
                if _fallback_action in {"create", "update", "delete", "read", "mark_done", "mark_paid", "complete"}:
                    _gemma_entities = embedding_classifier.extract_entities(
                        message, stage1.intent, stage1.domain
                    ) or {}
                    _fallback_entities = {
                        k: v for k, v in _gemma_entities.items()
                        if not k.startswith("_") and k not in {"module", "domain"}
                    }
                    if not any(_fallback_entities.get(k) for k in ("name", "title", "id", "category")):
                        candidate = c.entity_name or ""
                        if candidate and candidate.lower() != "module":
                            _fallback_entities["title"] = candidate
                    if _fallback_action != "delete" or _fallback_entities:
                        return [{
                            "status": "READY",
                            "rose_intent": "MODULE_ACTION",
                            "domain": _fallback_module.upper(),
                            "module": _fallback_module,
                            "action": _fallback_action,
                            "entities": _fallback_entities,
                        }]

        plan = await create_action_plan(
            canonical=c,
            context=context,
            db=db,
            user_id=user_id,
        )
        plans.append(plan)
        plan_status = plan["status"]
        plan_action = plan.get("action")
        logger.info(f"[{ts}] [PLANNER] {plan_status} | intent={c.intent} | domain={c.domain} | action={plan_action}")

    # Safety net: if all canonicals were non-actionable, return CHAT
    if not plans:
        return _chat_plan()

    return plans


def detect_multi_domain_write_commands(message: str) -> list[dict] | None:
    """Extract simple, conjunctive actions independently when domains differ."""
    if not _contains_multiple_domains(message):
        return None
    # Keep each independently actionable statement isolated so deadline and
    # medication details never bleed across domains.
    clauses = re.split(
        r"\s+(?:(?:and\s+also|and\s+then|also|then|and)\s+)(?=(?:i\s+|my\s+|the\s+|take\b|add\b|create\b|remind\b|log\b|record\b))",
        message.strip(), flags=re.IGNORECASE,
    )
    if len(clauses) < 2:
        return None

    actions = []
    for clause in clauses:
        hit = detect_write_command(clause)
        if hit and isinstance(hit, dict):
            actions.append(hit)

    # Do not partially execute a mixed sentence. The deterministic splitter is
    # accepted only when it confidently handles every clause and spans domains.
    if len(actions) != len(clauses) or len({hit["module"] for hit in actions}) < 2:
        return None
    return actions


def is_personal_crud_request(message: str) -> bool:
    """Cheap guard used while semantic extraction is still running."""
    text = (message or "").lower()
    has_domain = bool(re.search(
        r"\b(task|assignment|homework|medication|medicine|tablet|pill|expense|bill|inventory|shopping|habit|reminder)\b", text
    ))
    has_mutation = bool(re.search(
        r"\b(add|create|record|log|update|change|edit|delete|remove|cancel|mark|finish|complete|submit|take|need\s+to|have\s+to|remind\s+me|spent|paid)\b", text
    ))
    return has_domain and has_mutation


def separate_information_query(message: str) -> str | None:
    """Return only a distinct informational clause from a mixed utterance."""
    clauses = re.split(r"\s+(?:and\s+also|and\s+then|also|then|and)\s+", (message or "").strip(), flags=re.IGNORECASE)
    informational = []
    for clause in clauses:
        if is_personal_crud_request(clause):
            continue
        if re.search(r"\b(?:what|why|how|who|where|when|which|explain|tell\s+me\s+about|is|are|can\s+you)\b", clause, re.IGNORECASE):
            informational.append(clause.strip(" ,.;"))
    return " ".join(informational) or None
