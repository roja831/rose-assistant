"""
Canonical Understanding — converts LangExtract output into a typed object.
"""
import re
from dataclasses import dataclass, field
from typing import Any


# ─── Free-form domain → real module resolution ────────────────────────────────
# The extractor legitimately produces descriptive domain names the schema does
# not know ("DOSE_SCHEDULE", "MEDICATION_INFO", "HOME_STOCK"). They must be
# mapped onto a REAL module, because `domain_services.process_actions` only
# dispatches task/expense/bill/medication/calendar/timeline/reminder/inventory/
# shopping/memory.
#
# This used to be `domain_map.get(domain, domain.split()[0])`, which handed back
# the raw word: "dose schedule" became module="dose" → the dispatcher returned
# "Unknown module dose" and the user's medication was NEVER SAVED. Silent data
# loss, exactly what "extraction isn't working" looked like from the outside.
#
# Order matters: most specific first (medic* before the generic entries).
_DOMAIN_KEYWORDS: list[tuple[str, str]] = [
    ("medic", "medication"), ("dose", "medication"), ("dosage", "medication"),
    ("pill", "medication"), ("tablet", "medication"), ("capsule", "medication"),
    ("syrup", "medication"), ("drug", "medication"), ("prescription", "medication"),
    ("treatment", "medication"),
    ("expense", "expense"), ("spend", "expense"), ("transaction", "expense"),
    ("money", "expense"), ("cost", "expense"), ("budget", "expense"),
    ("payment", "expense"),
    ("bill", "bill"), ("utility", "bill"), ("recharge", "bill"),
    ("subscription", "bill"), ("emi", "bill"), ("rent", "bill"),
    ("task", "task"), ("assignment", "task"), ("homework", "task"),
    ("deadline", "task"), ("todo", "task"), ("submission", "task"),
    ("project", "task"),
    ("calendar", "calendar"), ("event", "calendar"), ("birthday", "calendar"),
    ("anniversary", "calendar"), ("appointment", "calendar"), ("meeting", "calendar"),
    ("shopping", "shopping"), ("product", "shopping"), ("order", "shopping"),
    ("inventory", "inventory"), ("stock", "inventory"), ("grocery", "inventory"),
    ("groceries", "inventory"), ("restock", "inventory"), ("supply", "inventory"),
    ("reminder", "reminder"), ("alarm", "reminder"), ("alert", "reminder"),
    ("notification", "reminder"),
    ("memory", "memory"), ("preference", "memory"), ("fact", "memory"),
    ("profile", "memory"), ("company", "memory"), ("employer", "memory"),
    ("employment", "memory"), ("occupation", "memory"), ("job", "memory"),
    ("workplace", "memory"), ("habit", "memory"), ("pattern", "memory"),
    ("personal", "memory"), ("biography", "memory"),
    ("communication", "communication"), ("call", "communication"),
    ("whatsapp", "communication"), ("sms", "communication"),
    ("message", "communication"), ("email", "communication"),
    ("web", "web_search"), ("search", "web_search"),
    ("query", "web_search"),
    ("conversation", "conversation"), ("chat", "conversation"),
    ("greeting", "conversation"), ("small talk", "conversation"),
]

# Modules the dispatcher actually implements. Anything else must become None so
# chat.py skips the action instead of calling a non-existent handler.
_KNOWN_MODULES = {
    "task", "medication", "expense", "bill", "calendar", "timeline",
    "reminder", "inventory", "shopping", "memory",
}

# Modules whose `_process_*` handler implements a "read" branch. Routing a
# "read" at any other module would answer "Unknown action", so `read` is only
# ever assigned inside this set.
_READABLE_MODULES = _KNOWN_MODULES


# ─── Temporal-phrase guard ────────────────────────────────────────────────────
# LangExtract is non-deterministic about WHICH span it labels as the ENTITY.
# For "I need to submit my DBMS assignment by Friday" it sometimes returns the
# deadline ("Friday") as the entity instead of the work item — which produced
# tasks literally titled "Friday", so the follow-up "I have finished the DBMS
# assignment" then matched nothing and the timeline never showed it.
#
# A bare date/time expression is NEVER a valid record title. These helpers
# re-classify such a span as the DATE (deterministically, in Python) and
# recover a real title from the domain/intent text instead.

# Words that only glue a date together: "by Friday", "on the 12th", "due 5pm".
_TEMPORAL_FILLERS = {
    "by", "on", "at", "in", "before", "after", "until", "till", "for",
    "this", "next", "the", "of", "to", "due", "coming", "around", "from",
}

_MONTH_WORDS = {
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept",
    "oct", "nov", "dec",
}

_WEEKDAY_WORDS = {
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    "sunday", "mon", "tue", "tues", "wed", "thu", "thur", "thurs",
    "fri", "sat", "sun", "weekday", "weekend", "weekdays", "weekends",
}

_TEMPORAL_WORDS = {
    "today", "tomorrow", "tonight", "yesterday", "now", "later", "soon",
    "morning", "afternoon", "evening", "night", "midnight", "noon",
    "week", "weekly", "month", "monthly", "year", "yearly", "daily",
    "am", "pm", "a.m", "p.m", "oclock", "date", "eod", "eow",
}

_RE_CLOCK = re.compile(r"^\d{1,2}(?::\d{2})?\s*(?:am|pm)?$")
_RE_ORDINAL = re.compile(r"^\d{1,2}(?:st|nd|rd|th)$")
_RE_DAY_NUM = re.compile(r"^\d{1,2}$")
_RE_YEAR = re.compile(r"^(?:19|20)\d{2}$")


def is_temporal_phrase(text: str | None) -> bool:
    """True when `text` is ONLY a date/time expression — never a valid title.

    "Friday", "by Friday", "tomorrow at 5pm", "25th", "September 12" -> True
    "DBMS assignment", "Friday meeting", "pay rent"                 -> False
    """
    if not text:
        return False
    tokens = re.findall(r"[a-z0-9:'.]+", str(text).lower())
    if not tokens:
        return False
    saw_temporal = False
    for tok in tokens:
        if tok in _TEMPORAL_FILLERS:
            continue
        if tok in _MONTH_WORDS or tok in _WEEKDAY_WORDS or tok in _TEMPORAL_WORDS:
            saw_temporal = True
            continue
        if _RE_ORDINAL.match(tok) or _RE_CLOCK.match(tok) or _RE_DAY_NUM.match(tok):
            saw_temporal = True
            continue
        if _RE_YEAR.match(tok):
            saw_temporal = True
            continue
        return False
    return saw_temporal


# Leading words that carry no meaning in a title ("I need to <X>").
_LEADING_FILLERS = {
    "i", "my", "me", "the", "a", "an", "to", "need", "needs", "needed",
    "have", "has", "had", "want", "wants", "wanna", "would", "will",
    "like", "please", "also", "and", "that", "this", "is", "was", "for",
    "about", "of", "its", "it", "just", "must", "should", "shall",
}

# Action verbs that are redundant in a title ("submit <X>" -> "<X>").
_LEADING_VERBS = {
    "submit", "submission", "complete", "completing", "finish", "finishing",
    "add", "create", "set", "make", "remember", "note", "save", "schedule",
    "book", "pay", "buy", "purchase", "do", "get", "take", "start", "apply",
    "remind", "reminder", "notify",
}

# Dangling glue left behind after a date was removed ("report by", "homework at").
_TRAILING_JUNK = {
    "by", "on", "at", "in", "before", "after", "until", "till", "for", "of",
    "to", "due", "this", "next", "the", "a", "an", "and", "is", "was",
}

# "<preposition> <date phrase>" — stripped to recover the real content.
_RE_TEMPORAL_CLAUSE = re.compile(
    r"\b(?:by|on|at|before|after|until|till|due(?:\s+by|\s+on)?|coming)\s+"
    r"(?:next\s+|this\s+|the\s+)?"
    r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun|"
    r"january|february|march|april|may|june|july|august|september|"
    r"october|november|december|"
    r"tomorrow|today|tonight|next\s+week|next\s+month|next\s+year)"
    r"(?:\s+(?:morning|afternoon|evening|night))?"
    r"(?:\s+at\s+)?(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)?)?",
    re.IGNORECASE,
)

_RE_BARE_TEMPORAL = re.compile(
    r"\b(?:tomorrow|today|tonight|yesterday|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun|"
    r"january|february|march|april|may|june|july|august|september|"
    r"october|november|december)\b",
    re.IGNORECASE,
)

_RE_BARE_ORDINAL = re.compile(r"\b\d{1,2}(?:st|nd|rd|th)\b", re.IGNORECASE)


def derive_title(text: str | None) -> str | None:
    """Recover a real record title from a raw phrase. None when impossible.

    "submit my DBMS assignment by Friday" -> "DBMS assignment"
    "I need to submit my assignment"      -> "assignment"
    "Friday"                              -> None   (a date is not a title)
    """
    if not text:
        return None
    candidate = _RE_TEMPORAL_CLAUSE.sub(" ", str(text))
    candidate = _RE_BARE_TEMPORAL.sub(" ", candidate)
    candidate = _RE_BARE_ORDINAL.sub(" ", candidate)
    candidate = re.sub(r"\s+", " ", candidate).strip(" .,:;-")

    tokens = candidate.split()
    # Drop leading filler ("I", "my", "need", "to", ...) — safe, no meaning.
    while len(tokens) > 1 and tokens[0].lower().strip("'\"") in _LEADING_FILLERS:
        tokens = tokens[1:]
    # Drop ONE leading action verb, but only when real content remains, so
    # "call mom" stays "call mom" while "submit my report" becomes "my report".
    if len(tokens) > 2 and tokens[0].lower().strip("'\"") in _LEADING_VERBS:
        tokens = tokens[1:]
    while len(tokens) > 1 and tokens[0].lower().strip("'\"") in _LEADING_FILLERS:
        tokens = tokens[1:]

    # Drop dangling glue left behind by the date removal ("report by",
    # "homework at 5pm") — never the whole title.
    while len(tokens) > 1:
        last = tokens[-1].lower().strip("'\"")
        if (last in _TRAILING_JUNK
                or _RE_CLOCK.match(last)
                or _RE_ORDINAL.match(last)
                or _RE_YEAR.match(last)):
            tokens = tokens[:-1]
            continue
        break

    candidate = " ".join(tokens).strip(" .,:;-")
    if not candidate or is_temporal_phrase(candidate):
        return None
    return candidate


def resolve_domain_keywords(domain: str | None) -> str | None:
    """Map a free-form domain string onto a real module name.

    Returns None when nothing matches — the caller must then treat the message
    as normal conversation rather than firing an action at a handler that
    does not exist.

    Matching is WORD-BASED, not raw-substring. Raw substring matching meant the
    short bill keyword "emi" matched any word containing it — so the intent
    "REMINDER" resolved to module `bill` ("r-EMI-nder") and a reminder got
    created as a bill. Single-word keys must match a whole word (a >=4 char key
    may also be a prefix, so "medications"/"medical" still resolve via "medic").
    """
    if not domain:
        return None
    needle = domain.lower().replace("_", " ").strip()
    if not needle:
        return None
    words = set(re.findall(r"[a-z0-9]+", needle))
    if not words:
        return None
    for key, module in _DOMAIN_KEYWORDS:
        if " " in key:
            # Multi-word phrase ("small talk", "home stock").
            if key in needle:
                return module
            continue
        for word in words:
            if word == key or (len(key) >= 4 and word.startswith(key)):
                return module
    return None


def clean_inventory_specs(raw_name: str, raw_status: str | None = None, entities: dict | None = None) -> dict:
    text = (raw_name or "").strip()
    words_map = {
        "one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0, "five": 5.0,
        "six": 6.0, "seven": 7.0, "eight": 8.0, "nine": 9.0, "ten": 10.0,
        "half": 0.5, "dozen": 12.0
    }
    units = [
        "packets", "packet", "pkts", "pkt", "kilograms", "kilogram", "kgs", "kg", "kilos", "kilo",
        "grams", "gram", "gms", "gm", "g", "liters", "liter", "litres", "litre", "ltrs", "ltr", "l",
        "bottles", "bottle", "boxes", "box", "cans", "can", "bags", "bag",
        "pieces", "piece", "pcs"
    ]
    sorted_units = sorted(units, key=len, reverse=True)
    units_re = "|".join(sorted_units)
    
    qty = None
    unit = (entities or {}).get("unit")
    status = raw_status or "in_stock"
    
    low_text = text.lower()
    if any(k in low_text for k in ["need to buy", "to buy", "buy", "want to buy", "get", "purchase", "need"]):
        status = "to_buy"
    elif any(k in low_text for k in ["finished", "ran out", "out of stock", "empty", "over", "theernnu", "completely out"]):
        status = "out_of_stock"
    elif any(k in low_text for k in ["low", "running low", "almost"]):
        status = "low"

    # Number + attached unit e.g. "5kg", "2L", "5 kilograms"
    m_att = re.search(rf"\b(\d+(?:\.\d+)?)\s*({units_re})?\b", text, re.IGNORECASE)
    if m_att:
        qty = float(m_att.group(1))
        att_u = (m_att.group(2) or "").lower()
        if att_u in units:
            unit = att_u

    if not qty:
        for w, val in words_map.items():
            if re.search(r"\b" + w + r"\b", text, re.IGNORECASE):
                qty = val
                break

    if not unit:
        for u in sorted_units:
            if re.search(r"\b" + u + r"\b", text, re.IGNORECASE):
                unit = u
                break

    clean = text
    clean = re.sub(
        r"\b(?:we\s+)?(?:i\s+)?(?:actually\s+)?(?:need\s+to\s+buy|want\s+to\s+buy|buy|to\s+buy|get|purchase|"
        r"we\s+have|i\s+have|have|is\s+finished|finished|ran\s+out\s+of|ran\s+out|out\s+of\s+stock|"
        r"completely\s+out\s+of|completely\s+out|out\s+of|"
        r"is\s+empty|empty|low\s+on|at\s+home|add|to\s+my\s+inventory|in\s+inventory|to\s+inventory)\b",
        "", clean, flags=re.IGNORECASE
    )
    for w in sorted(words_map.keys(), key=len, reverse=True):
        clean = re.sub(r"\b" + w + r"\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(rf"\b\d+(?:\.\d+)?\s*(?:{units_re})?\b", "", clean, flags=re.IGNORECASE)
    for u in sorted_units:
        clean = re.sub(r"\b" + u + r"\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\b(?:we|i|our|of|more|some|a|an|the|is|are|need|want|actually|completely|out)\b", "", clean, flags=re.IGNORECASE)
    clean = re.sub(r"\s+", " ", clean).strip(" ,.-")
    clean = clean.title() if clean else "Item"

    explicit_qty = (entities or {}).get("quantity_to_buy") if (entities or {}).get("quantity_to_buy") is not None else (entities or {}).get("quantity")
    if explicit_qty is not None and float(explicit_qty) > 0:
        final_qty = float(explicit_qty)
    else:
        final_qty = qty or 1.0

    return {
        "name": clean,
        "quantity": 0.0 if status == "to_buy" else final_qty,
        "quantity_to_buy": final_qty if status == "to_buy" else 0.0,
        "unit": unit or "units",
        "status": status,
    }


@dataclass
class CanonicalUnderstanding:
    intent: str | None = None        # e.g. CREATE_TASK, UPDATE, MARK_BILL_PAID
    domain: str | None = None        # e.g. TASK, MEDICATION, BILL, INVENTORY
    action: str | None = None        # create / update / delete / read / mark_paid

    entity_type: str | None = None
    entity_name: str | None = None

    # Raw spans the model labelled as intent/domain. Used ONLY as a last-resort
    # source for a record title when the entity span was unusable (e.g. the
    # model returned a bare date). Never used for module resolution.
    intent_text: str | None = None
    domain_text: str | None = None

    target_id: str | None = None
    reference: str | None = None     # "it", "that" -> resolved by entity_resolver

    date_text: str | None = None
    normalized_date: str | None = None

    time_text: str | None = None
    normalized_time: str | None = None

    amount: float | None = None
    quantity: float | None = None
    currency: str = "INR"

    person: str | None = None
    channel: str | None = None

    attributes: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    ambiguous: bool = False
    needs_confirmation: bool = False

    raw_extractions: list[dict[str, Any]] = field(default_factory=list)

    # ── Derived helpers ────────────────────────────────────────────────────────
    @property
    def is_correction(self) -> bool:
        return self.intent in ("UPDATE", "CORRECTION") or self.domain == "CORRECTION"

    @property
    def has_reference(self) -> bool:
        return bool(self.reference)

    @property
    def primary_domain(self) -> str:
        return self.domain or "CONVERSATION"

    def to_module_action(self) -> dict:
        """Convert to the format expected by domain_services.process_actions."""
        intent = (self.intent or "").upper()
        domain_upper = (self.domain or "").upper()

        # A "…_LIST" request is a QUERY, not a creation. The model labels
        # "I have so many tasks to do today" as CREATE_TASK_LIST, and matching
        # "CREATE" first made ROSE invent a task literally called
        # "Tasks for Today". LIST / READ / SHOW / GET therefore win over CREATE.
        _wants_read = (
            any(k in intent for k in ("LIST", "READ", "SHOW", "GET", "VIEW"))
            or domain_upper.endswith("_LIST")
        )
        if _wants_read:
            action = "read"
        elif "CREATE" in intent or "ADD" in intent:
            action = "create"
        elif "UPDATE" in intent or "CORRECTION" in intent:
            action = "update"
        elif "DELETE" in intent or "REMOVE" in intent or "CANCEL" in intent:
            action = "delete"
        elif "MARK_BILL_PAID" in intent:
            action = "mark_paid"
        elif "MARK_DONE" in intent or "COMPLETE" in intent or "FINISH" in intent:
            action = "mark_done"
        elif "READ" in intent or "LIST" in intent or "SHOW" in intent or "GET" in intent:
            action = "read"
        else:
            # Fallback based on domain if it's a query
            action = "read" if self.domain in ("TASK_LIST", "SHOPPING_SEARCH") else "create"

        domain = self.primary_domain.lower().replace("_", " ").strip()
        # Map all creative domain names the LLM might produce → known module names
        domain_map = {
            # Tasks
            "task": "task", "assignment": "task", "work": "task",
            "deadline": "task", "homework": "task", "project": "task",
            # Medication
            "medication": "medication", "medicine": "medication",
            "medication information": "medication", "prescription": "medication",
            # Expense
            "expense": "expense", "spending": "expense", "purchase": "expense",
            "transaction": "expense",
            # Bill
            "bill": "bill", "payment": "bill", "bill payment": "bill",
            "utility": "bill", "subscription": "bill",
            # Calendar
            "calendar": "calendar", "calendar event": "calendar",
            "event": "calendar", "appointment": "calendar",
            "birthday": "calendar", "anniversary": "calendar",
            # Shopping
            "shopping": "shopping", "shopping list": "shopping",
            "shopping item": "shopping", "product search": "shopping",
            "buy": "shopping", "purchase intention": "shopping",
            # Inventory
            "inventory": "inventory", "inventory item": "inventory",
            "stock": "inventory", "home stock": "inventory",
            # Reminder
            "reminder": "reminder", "alarm": "reminder",
            "alert": "reminder", "notification": "reminder",
            # Memory / Preference
            "memory": "memory", "preference": "memory",
            "personal fact": "memory", "fact": "memory",
            # Communication
            "communication": "communication", "call": "communication",
            "whatsapp": "communication", "message": "communication",
            "sms": "communication",
            # Device / OS Apps
            "device": "device", "app": "device", "youtube": "device", "spotify": "device", "maps": "device",
            # Passthrough (handled by intent router)
            "web search": "web_search", "web_search": "web_search",
            "conversation": "conversation", "chat": "conversation",
            # Correction — target resolved by entity_resolver
            "correction": "correction", "corrected value": "correction",
            "previous active entity": "correction",
        }
        # Resolve to a REAL module. Fall back to keyword matching instead of
        # returning the raw domain word (which produced non-existent modules
        # like "dose"/"schedule" and silently dropped the user's data).
        #
        # Resolution order matters: the DOMAIN the model chose is most
        # descriptive, but it is sometimes too vague ("SCHEDULE" for "I take
        # Paracetamol 500mg twice a day"). The structured entity TYPE, then the
        # entity NAME (which carries words like "dosage"), then the INTENT are
        # progressively more reliable signals, so they are tried in that order.
        def _first_known(*candidates) -> str | None:
            """First candidate that maps onto a REAL module, else None.

            A candidate that resolves to a non-dispatcher name ("conversation",
            "communication", "correction") must NOT end the search — that is
            what stopped a domain-less reminder from ever reaching the reminder
            module. Only a name in `_KNOWN_MODULES` is accepted.
            """
            for cand in candidates:
                if not cand:
                    continue
                found = domain_map.get(cand)
                if found is None:
                    found = resolve_domain_keywords(cand)
                if found in _KNOWN_MODULES:
                    return found
            return None

        # The domain SPAN is only trustworthy when the model actually emitted
        # one. `primary_domain` defaults to CONVERSATION, which would otherwise
        # hijack every domain-less intent (e.g. a bare "remind me to ...").
        module = None
        if self.domain and self.domain.upper() != "CONVERSATION":
            module = _first_known(domain)
        if module is None:
            module = _first_known(self.entity_type, self.entity_name, self.intent)
        # Nothing matched → no action. Returning None makes chat.py skip the
        # action entirely rather than call a handler that does not exist.
        if module is None:
            return {"module": None, "action": action, "entities": {}}

        # STRICT GUARD 1: Birthdays, anniversaries, weddings, meetings are NEVER bills!
        _all_text = " ".join(filter(None, [self.entity_name, self.domain, self.intent, self.domain_text, self.intent_text])).lower()
        if any(w in _all_text for w in ("birthday", "anniversary", "wedding", "appointment", "meeting", "party", "conference")):
            if module in ("bill", None) or (self.domain and self.domain.upper() == "BILL"):
                module = "calendar"
                self.domain = "CALENDAR"
                self.intent = "CREATE_CALENDAR"
                action = "create"

        # STRICT GUARD 2: Groceries without explicit utility bill context are INVENTORY, NEVER EXPENSE OR BILL!
        _grocery_keywords = ("milk", "biscuit", "biscuits", "flour", "bread", "rice", "sugar", "oil", "egg", "eggs", "packet", "packets", "kg", "groceries", "grocery", "vegetables", "fruits", "soap")
        _bill_utility_keywords = ("electricity", "water", "rent", "kseb", "internet", "wifi", "broadband", "recharge", "emi", "gas", "phone bill")
        if (module in ("expense", "bill")) and not any(bw in _all_text for bw in _bill_utility_keywords) and any(w in _all_text for w in _grocery_keywords):
            module = "inventory"
            self.domain = "INVENTORY"
            action = "create"

        # STRICT GUARD 3: Items marked "finished" / "over" are INVENTORY out_of_stock, NEVER TASK mark_done!
        if (action == "mark_done" or (self.intent and "MARK_DONE" in self.intent.upper())) and any(w in _all_text for w in _grocery_keywords):
            module = "inventory"
            self.domain = "INVENTORY"
            action = "create"

        # STRICT GUARD 4: "what to buy" / "shopping with groceries" queries are READ, not CREATE!
        _is_generic_query = False
        if module in ("inventory", "shopping"):
            _name_low = (self.entity_name or "").lower()
            if _name_low in ("products", "shopping", "groceries", "items", "things", "shopping with groceries", "shopping item", "something", "stuff"):
                action = "read"
                _is_generic_query = True

        # STRICT GUARD 5: Meals and daily routines without amount are TIMELINE routines, NEVER BILL!
        _routine_keywords = ("lunch", "dinner", "breakfast", "supper", "wake up", "sleep", "bed time", "gym", "workout", "routine")
        _coffee_tea_schedule = (
            any(word in _all_text for word in ("coffee", "tea"))
            and bool(self.time_text or self.normalized_time or self.attributes.get("time"))
            and any(word in _all_text for word in ("time", "usually", "drink", "have", "daily", "every morning"))
        )
        _possible_routine = (
            any(rw in _all_text for rw in _routine_keywords)
            or _coffee_tea_schedule
        )
        if (
            (module in ("bill", "expense") or (self.domain and self.domain.upper() in ("BILL", "EXPENSE"))
             or (_coffee_tea_schedule and module == "inventory"))
            and _possible_routine
            and not any(bw in _all_text for bw in _bill_utility_keywords)
        ):
            if self.amount and self.amount > 0:
                module = "expense"
                self.domain = "EXPENSE"
                action = "create"
            else:
                module = "timeline"
                self.domain = "TIMELINE"
                self.intent = "CREATE_ROUTINE"
                action = "create"

        # `read` is only valid on modules that actually implement it; anything
        # else would answer "Unknown action". Guard so a future domain can
        # never route a query at a handler that cannot read.
        if action == "read" and module not in _READABLE_MODULES:
            action = "create"

        # `date_attrs` is INTERNAL planner state (the model's raw date hint),
        # not a record field. It used to be shipped to the dispatcher verbatim
        # as a stray `date_attrs` value on the created row.
        entities = {
            k: v for k, v in self.attributes.items()
            if k not in ("type", "date_attrs")
        }
        if _is_generic_query:
            entities["status"] = "to_buy"

        # ── Title recovery ────────────────────────────────────────────────────
        # The entity span is the title — UNLESS the model handed back a bare
        # date/time ("Friday"), which is exactly the bug that created a task
        # called "Friday" and orphaned "I finished the DBMS assignment".
        # Recover the real name from the domain span, then the intent span.
        name = self.entity_name
        if isinstance(name, list):
            name = ", ".join(str(x) for x in name)
        name = (name or "").strip()
        # An ACTION-type entity carries the VERB ("Call"), not the subject.
        # The intent span holds the real content ("remind me to call Arya").
        if name and (self.entity_type or "").upper() in ("ACTION",):
            name = derive_title(self.intent_text) or name
        if not name or is_temporal_phrase(name):
            name = (
                derive_title(self.domain_text)
                or derive_title(self.intent_text)
                or ""
            )
        if name:
            entities["name"] = name
        if self.normalized_date:
            entities["date"] = self.normalized_date
        if self.normalized_time:
            entities["time"] = self.normalized_time
        if self.amount is not None:
            entities["amount"] = self.amount
        if self.quantity is not None:
            entities["quantity"] = self.quantity
        if self.person:
            entities["person"] = self.person
        if self.channel:
            entities["channel"] = self.channel
        if self.target_id:
            entities["id"] = self.target_id

        if module == "inventory" and action in ("create", "update"):
            specs = clean_inventory_specs(entities.get("name") or "", self.intent, entities)
            entities["name"] = specs["name"]
            entities["quantity"] = 0.0
            entities["quantity_to_buy"] = specs["quantity"]
            entities["unit"] = specs["unit"]
            entities["status"] = specs["status"]

        return {"module": module, "action": action, "entities": entities}


# ── Canonical builder ─────────────────────────────────────────────────────────

INTENT_TO_ACTION = {
    "CREATE_TASK": "create",
    "CREATE_MEDICATION": "create",
    "UPDATE_MEDICATION": "update",
    "DELETE_MEDICATION": "delete",
    "READ_MEDICATION": "read",
    "LOG_MEDICATION_TAKEN": "complete",
    "CREATE_EXPENSE": "create",
    "CREATE_BILL": "create",
    "CREATE_CALENDAR": "create",
    "CREATE_SHOPPING_ITEM": "create",
    "UPDATE_INVENTORY": "create",  # inventory upsert
    "DELETE_INVENTORY": "delete",
    "READ_INVENTORY": "read",
    "CREATE_REMINDER": "create",
    "SAVE_MEMORY": "create",
    "UPDATE": "update",
    "CORRECTION": "update",
    "MARK_BILL_PAID": "mark_paid",
    "MARK_DONE": "mark_done",
    "DELETE": "delete",
    "READ": "read",
    "SEARCH": "search",
    "CALL": "call",
}


def build_canonical(result: dict) -> list[CanonicalUnderstanding]:
    """
    Build a list of CanonicalUnderstanding objects from LangExtract output.
    Handles multi-action messages by returning one object per (intent, domain) pair.
    """
    extractions = result.get("extractions", [])
    if not extractions:
        return [CanonicalUnderstanding(domain="CONVERSATION")]

    # Collect all intents and domains in order
    intent_groups: list[CanonicalUnderstanding] = []
    current = CanonicalUnderstanding(raw_extractions=extractions)

    for item in extractions:
        cls = item["class"]
        text = item["text"]
        attrs = item.get("attributes") or {}

        if cls == "intent":
            # Start a new group when we see a new intent (for multi-action)
            if current.intent is not None and attrs.get("value") != current.intent:
                intent_groups.append(current)
                current = CanonicalUnderstanding(raw_extractions=extractions)
            current.intent = attrs.get("value")
            current.intent_text = text or current.intent_text
            current.action = INTENT_TO_ACTION.get(current.intent, "create")

        elif cls == "domain":
            if current.domain is None:
                current.domain = attrs.get("value")
            if text:
                current.domain_text = text

        elif cls == "entity":
            current.entity_type = attrs.get("type")
            raw_chosen = attrs.get("name") or text or ""
            if isinstance(raw_chosen, list):
                raw_chosen = ", ".join(str(x) for x in raw_chosen)
            chosen = str(raw_chosen).strip()
            if chosen and not is_temporal_phrase(chosen):
                current.entity_name = chosen
                # Absorb all entity attributes
                for k, v in attrs.items():
                    if k not in ("type",):
                        current.attributes[k] = v
            elif chosen:
                # The model labelled a bare DATE ("Friday") as the entity.
                # That is a deadline, not a title: keep it as the date so the
                # planner can resolve it, and leave entity_name empty so the
                # title is recovered from the domain/intent span instead.
                if not current.date_text:
                    current.date_text = chosen
                for k, v in attrs.items():
                    if k not in ("type", "name"):
                        current.attributes[k] = v

        elif cls == "reference":
            current.reference = text

        elif cls == "date":
            if not current.date_text:
                current.date_text = text
                current.attributes["date_attrs"] = attrs

        elif cls in ("time", "date_time", "datetime"):
            if not current.time_text:
                current.time_text = text
                # The model sometimes hands us a ready HH:MM in `time_of_day`
                # ("6pm" -> RELATIVE_TIME / 18:00).
                tod = attrs.get("time_of_day")
                v = attrs.get("value", "")
                if tod and ":" in str(tod):
                    current.normalized_time = str(tod)
                else:
                    current.normalized_time = v if ":" in str(v) else None

        elif cls == "person":
            current.person = attrs.get("name") or text

        elif cls == "channel":
            current.channel = attrs.get("value") or text

        elif cls == "amount":
            try:
                current.amount = float(attrs.get("value", text))
                current.currency = attrs.get("currency", "INR")
            except (TypeError, ValueError):
                pass

        elif cls == "quantity":
            try:
                current.quantity = float(attrs.get("value", text))
            except (TypeError, ValueError):
                pass

    intent_groups.append(current)
    return intent_groups
