"""Fact extraction — the "remember this about me" half of ROSE's memory.

Design rules (from the architecture spec):

* ONE permanent fact per message, maximum.
* Only lasting personal facts: location, people, skills, routines, preferences.
* Tasks / appointments / one-off events are NOT facts — they belong to the task
  system, and storing them here would duplicate that.
* Small talk is ignored.
* The model is asked for JSON ONLY, with a tight token budget.

A cheap deterministic pre-filter runs first: most messages cannot contain a
permanent fact, so the model call is skipped entirely for them. That keeps the
background path cheap and keeps chit-chat out of long-term memory.
"""
from __future__ import annotations

import json
import os
import re

from loguru import logger

# phi3:mini is tiny and fast, which is what a background extractor needs. It is
# env-overridable: set ROSE_MEMORY_MODEL to any locally installed model.
MEMORY_MODEL = os.environ.get("ROSE_MEMORY_MODEL", "phi3:mini")

ALLOWED_TYPES = (
    "WORK_LOCATION",
    "HOME_LOCATION",
    "PERSON_NAME",
    "SKILL",
    "ROUTINE",
    "PREFERENCE",
)

# Canonical keys the rest of ROSE resolves against ("my office", "my home", …).
KEY_ALIASES = {
    "office_location": "office_location",
    "work_location": "office_location",
    "workplace": "office_location",
    "office": "office_location",
    "home_location": "home_location",
    "home_address": "home_location",
    "house_location": "home_location",
    "college_location": "college_location",
    "college": "college_location",
    "school_location": "college_location",
    # Clothing / shoe sizes are remembered the same way, so the user never has
    # to repeat them for a recommendation.
    "clothing_size": "clothing_size",
    "clothes_size": "clothing_size",
    "shirt_size": "shirt_size",
    "t_shirt_size": "shirt_size",
    "tshirt_size": "shirt_size",
    "top_size": "shirt_size",
    "pant_size": "pant_size",
    "trouser_size": "pant_size",
    "jean_size": "pant_size",
    "jeans_size": "pant_size",
    "waist_size": "pant_size",
    "shoe_size": "shoe_size",
    "footwear_size": "shoe_size",
    "dress_size": "dress_size",
    "kurta_size": "dress_size",
    "ring_size": "ring_size",
}

_EXTRACTOR_PROMPT = """You are ROSE Memory Extractor.

User said:
"{message}"

Today's date:
"{today}"

Extract ONLY one important permanent personal fact that ROSE should remember long-term.

Allowed types:
WORK_LOCATION
HOME_LOCATION
PERSON_NAME
SKILL
ROUTINE
PREFERENCE

A CHANGE to something ROSE already tracks is STILL a fact. Extract it with the
SAME fact_key so the old value is replaced:

"I moved my office to Cyberpark Kozhikode."
-> {{"has_fact": true, "fact_type": "WORK_LOCATION", "fact_key": "office_location", "fact_value": "Cyberpark Kozhikode", "confidence": 0.95}}

"I shifted my house to Thrippunithura."
-> {{"has_fact": true, "fact_type": "HOME_LOCATION", "fact_key": "home_location", "fact_value": "Thrippunithura", "confidence": 0.95}}

"I now work at Infosys."
-> {{"has_fact": true, "fact_type": "WORK_LOCATION", "fact_key": "office_location", "fact_value": "Infosys", "confidence": 0.9}}

Sizes are PREFERENCE facts. Keep the size as the value and use a *_size key:

"My t-shirt size is M."
-> {{"has_fact": true, "fact_type": "PREFERENCE", "fact_key": "shirt_size", "fact_value": "M", "confidence": 0.95}}

"My shoe size is 9."
-> {{"has_fact": true, "fact_type": "PREFERENCE", "fact_key": "shoe_size", "fact_value": "9", "confidence": 0.95}}

"I wear size L shirts."
-> {{"has_fact": true, "fact_type": "PREFERENCE", "fact_key": "shirt_size", "fact_value": "L", "confidence": 0.9}}

Ignore:
- greetings
- small talk
- temporary information
- tasks
- appointments
- ordinary conversation

Return JSON ONLY.

Schema:
{{"has_fact": true, "fact_type": "WORK_LOCATION", "fact_key": "office_location", "fact_value": "Infopark Kakkanad", "confidence": 0.95}}

If there is no long-term fact:

{{"has_fact": false, "fact_type": null, "fact_key": null, "fact_value": null, "confidence": 0}}"""

# ─── Deterministic pre-filter ────────────────────────────────────────────────
# A permanent fact is stated in first person about a lasting aspect of life.
_FACT_VERBS = re.compile(
    r"\b(i\s+(?:work|live|stay|study|am\s+based|am\s+from|belong)|"
    r"i(?:'ve|\s+have)?\s+(?:moved|shifted|relocated)|"
    r"my\s+(?:office|home|house|workplace|college|school|company|"
    r"native|hometown)|"
    # Clothing / footwear sizes ("my t-shirt size is M", "my shoe size is 9")
    r"my\s+(?:shirts?|t-?shirts?|tshirts?|tops?|pants?|trousers?|jeans?|"
    r"dress(?:es)?|kurtas?|shoes?|footwear|rings?|waist|clothing|clothes)\s+size|"
    r"i\s+(?:wear|take)\s+(?:size\s+)?(?:xs|s|m|l|xl|xxl|\d{1,2})\b|"
    r"i\s+(?:know|can|speak|play|use)|"
    r"i\s+(?:usually|always|normally|generally|prefer|like|love|hate))\b",
    re.IGNORECASE,
)

# Things that must never be stored as facts.
_NOT_A_FACT = re.compile(
    r"\b(remind\s+me|add\s+(?:a\s+)?task|create\s+(?:a\s+)?task|delete|remove|"
    r"please\s+call|send\s+(?:a\s+)?(?:message|sms|whatsapp)|"
    r"what(?:'s|\s+is)\s+the\s+(?:date|time|weather)|"
    r"who\s+is\s+the\s+cm|brics|news|price\s+of)\b",
    re.IGNORECASE,
)

# Pure small talk / acknowledgements.
_SMALL_TALK = re.compile(
    r"^(?:hi+|hey+|hello+|yo+|sup|ok(?:ay)?|k|yes|yeah|yep|no|nope|nah|"
    r"thanks|thank\s+you|thx|cool|great|nice|hmm+|oh|ah|wow|lol|haha|"
    r"how\s+are\s+you|what'?s\s+up|good\s+(?:morning|night|evening|afternoon))"
    r"[\s!.?,]*$",
    re.IGNORECASE,
)


def looks_like_fact(message: str) -> bool:
    """True when a message COULD carry a permanent personal fact.

    Deterministic and conservative: this only decides whether it is worth
    calling the extractor, never what the fact is.
    """
    text = (message or "").strip()
    if len(text) < 8 or len(text.split()) < 3:
        return False
    if _SMALL_TALK.match(text):
        return False
    if _NOT_A_FACT.search(text):
        return False
    return bool(_FACT_VERBS.search(text))


def _parse_json(raw: str) -> dict | None:
    """Pull the first JSON object out of a model response (phi3 adds prose)."""
    if not raw:
        return None
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        pass
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(raw[start:end + 1])
        except (ValueError, TypeError):
            return None
    return None


# ─── Deterministic size-key guard ────────────────────────────────────────────
# The model occasionally files a SIZE under the wrong key: a real run stored
# "My shirt size is L now." as `office_location = L`, which then corrupted the
# office location. When the message names the garment (or the value is plainly a
# size), the key is decided from the TEXT, not from the model.

_SIZE_KEY_HINTS: list[tuple[str, str]] = [
    (r"\b(t-?shirts?|tshirts?|shirts?|tops?)\b", "shirt_size"),
    (r"\b(shoes?|footwear|sandals?|chappals?)\b", "shoe_size"),
    (r"\b(pants?|trousers?|jeans?|waist)\b", "pant_size"),
    (r"\b(dress(?:es)?|kurtas?|sarees?|frocks?)\b", "dress_size"),
    (r"\brings?\b", "ring_size"),
    (r"\b(clothing|clothes)\b", "clothing_size"),
]

_RE_SIZE_VALUE = re.compile(r"^(?:xs|s|m|l|xl|xxl|xxxl|\d{1,2}(?:\.\d)?)$", re.IGNORECASE)


def expected_size_key(message: str) -> str | None:
    """The size key implied by the message text, else None."""
    text = (message or "").lower()
    for pattern, key in _SIZE_KEY_HINTS:
        if re.search(pattern, text):
            return key
    if re.search(r"\bmy\s+size\b", text):
        return "clothing_size"
    return None


def _normalize_key(key: str | None, fact_type: str | None) -> str | None:
    if not key:
        return None
    k = re.sub(r"[^a-z0-9]+", "_", str(key).strip().lower()).strip("_")
    k = KEY_ALIASES.get(k, k)
    if not k:
        return None
    # Guard against the model inventing a free-form key for a known type.
    if not k.endswith("_location") and (fact_type or "").endswith("LOCATION"):
        k = f"{k}_location"
    return k[:100]


async def extract_fact(message: str, today: str | None = None,
                       model: str | None = None) -> dict | None:
    """Extract at most ONE permanent fact. Returns None when there is none.

    Never raises: a failed extraction must not affect anything the user sees.
    """
    if not looks_like_fact(message):
        return None

    if today is None:
        from datetime import date as _date
        today = _date.today().isoformat()
    prompt = _EXTRACTOR_PROMPT.format(message=message.strip()[:400], today=today)

    try:
        from core.llm.provider_router import HybridLLMClient
        client = HybridLLMClient(default_task="extraction")
        raw = await client.generate(
            prompt,
            max_tokens=80,          # spec §12: tiny budget, JSON only
            model=model or MEMORY_MODEL,
        )
    except Exception as e:
        logger.warning(f"[FACTS] extractor call failed (non-fatal): {e}")
        return None

    data = _parse_json(raw)
    if not data or not data.get("has_fact"):
        return None

    fact_type = str(data.get("fact_type") or "").strip().upper()
    if fact_type not in ALLOWED_TYPES:
        logger.debug(f"[FACTS] rejected unknown fact_type={fact_type!r}")
        return None

    value = str(data.get("fact_value") or "").strip()
    if not value or len(value) > 300:
        return None

    key = _normalize_key(data.get("fact_key"), fact_type)
    if not key:
        return None

    # Deterministic key guard. Two cases:
    #  1. the message names the garment → that key wins
    #  2. the MODEL said "location" but the value is a bare size → nonsense
    #     (this is how `office_location = L` happened) → treat as a size
    _size_key = expected_size_key(message)
    if _size_key and _RE_SIZE_VALUE.match(value):
        if key != _size_key:
            logger.info(
                f"[FACTS] key corrected {key!r} → {_size_key!r} for size {value!r}"
            )
        key, fact_type = _size_key, "PREFERENCE"
    elif _RE_SIZE_VALUE.match(value) and (fact_type or "").endswith("LOCATION"):
        logger.info(
            f"[FACTS] rejected {key!r}={value!r} (a size is not a location)"
        )
        return None

    try:
        confidence = float(data.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    if confidence < 0.5:
        logger.debug(f"[FACTS] rejected low confidence={confidence} for {key}")
        return None

    return {
        "fact_key": key,
        "fact_value": value,
        "fact_type": fact_type,
        "confidence": min(confidence, 1.0),
    }
