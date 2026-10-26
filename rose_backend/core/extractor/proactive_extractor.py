"""
ROSE Proactive Agent - Intent Parser for Dynamic User Commands

Extracts proactive intents like:
- Monitor notifications/emails and alert/call when condition met
- Send location to contacts via WhatsApp/SMS/Call
- Emergency alerts

This module adds to rose_extractor.py patterns without modifying the original file.
"""
import json
import re
from typing import Any
from loguru import logger

from core.llm.provider_router import HybridLLMClient
from core.utils.json_parser import parse_json_response

_client = HybridLLMClient(default_task="extraction")


PROACTIVE_INTENTS = [
    "monitor_notification",
    "proactive_call",
    "send_location",
    "send_whatsapp",
    "send_sms",
    "make_call",
    "emergency_alert",
    "whatsapp_call",
    "whatsapp_video_call",
    "send_email",
    "send_voice_note",
    "driving_mode",
    "busy_mode",
]

# Channel/action words that must NEVER be part of a contact name. "send to Dona
# on whatsapp" → "dona"; "call amma in whatsapp" → "amma"; "mom on video call"
# → "mom"; "call now" → "call".
#
# These are applied in passes (most specific first) instead of one big
# alternation: the old single-pass pattern stripped only " call" from
# "mom on video call", leaving the dangling preposition ("mom on").
#   • CHANNEL  = "<preposition> <channel>"  ("on video call", "in whatsapp call")
#   • BARE     = "<channel>"                ("whatsapp call", "sms", "call")
#   • ACTION   = trailing filler            ("now", "please", "asap")
_CONTACT_CHANNEL_RE = re.compile(
    r"(?:\s+(?:on|in|via|through|using)\s+"
    r"(?:whatsapp(?:\s+(?:voice|video))?(?:\s+call)?"
    r"|\s*(?:video|voice)\s+call"
    r"|sms"
    r"|call))$",
    re.IGNORECASE,
)

_CONTACT_BARE_CHANNEL_RE = re.compile(
    r"(?:\s+(?:whatsapp(?:\s+(?:voice|video))?(?:\s+call)?"
    r"|(?:video|voice)\s+call"
    r"|sms"
    r"|call))$",
    re.IGNORECASE,
)

_CONTACT_ACTION_RE = re.compile(
    r"(?:\s+(?:now|right\s+now|immediately|asap|please))$",
    re.IGNORECASE,
)


def _clean_contact_name(name) -> str | None:
    """Strip channel/action suffixes from a contact name so 'dona in whatsapp'
    resolves to 'dona' (which is what is actually saved in contacts/memory)."""
    if not name:
        return None
    n = str(name).strip()
    # Repeat until stable — "dona on whatsapp please" needs more than one pass.
    for _ in range(6):
        before = n
        n = _CONTACT_CHANNEL_RE.sub("", n)
        n = _CONTACT_BARE_CHANNEL_RE.sub("", n)
        stripped = _CONTACT_ACTION_RE.sub("", n)
        # Never let the filler pass consume the WHOLE name: in "call now" the
        # user really did mean the word "call", and "" would become None.
        if stripped.strip():
            n = stripped
        if n == before:
            break
    n = re.sub(r"\s+", " ", n).strip(" .,'\"")
    return n or None


# ── Channel/meta vocabulary ─────────────────────────────────────────────────
# A captured "message" that consists ONLY of channel words ("in whatsapp",
# "on sms", "voice message", "a voice note on whatsapp") is NOT a message body:
# the user asked ROSE to send something and never said what. Returning it made
# ROSE send the literal text "in whatsapp" to the contact, so every capture is
# now screened by `_is_channel_only`.
_CHANNEL_WORD_RE = re.compile(
    r"\b(?:whatsapp|whats\s*app|sms|text\s*message|text|voice\s*(?:message|note|msg)"
    r"|audio\s*(?:message|note|msg)|video\s*call|voice\s*call|call|message|msg)\b",
    re.IGNORECASE,
)
_LEAD_PREP_RE = re.compile(r"^\s*(?:in|on|via|through|using|over|to|by|as|with)\s+", re.IGNORECASE)
_INNER_PREP_RE = re.compile(r"\b(?:in|on|via|through|using|over|to|by|as)\b", re.IGNORECASE)
_ARTICLE_RE = re.compile(r"\b(?:a|an|the|my|your|some)\b", re.IGNORECASE)


def _is_channel_only(text: str) -> bool:
    """True when `text` carries no real content — only channel/meta wording.

    'in whatsapp' / 'on whatsapp please' / 'a voice message' / 'voice note on
    whatsapp' -> True (nothing to send: ROSE must ask what to say)
    'call me back' / 'in 10 minutes' / 'reached home' -> False
    """
    if not text:
        return True
    t = str(text).strip()
    for _ in range(8):
        before = t
        t = _LEAD_PREP_RE.sub("", t)
        t = _ARTICLE_RE.sub(" ", t)
        t = _CHANNEL_WORD_RE.sub(" ", t)
        t = _INNER_PREP_RE.sub(" ", t)
        t = re.sub(r"\b(?:please|now|right|okay|ok)\b", " ", t, flags=re.IGNORECASE)
        t = re.sub(r"\s+", " ", t).strip(" .,:;!-'\"")
        if t == before:
            break
    return not t


def _extract_user_message(text_lower: str) -> str | None:
    """Extract the EXACT message the user asked to send.

    'send hai to dona on whatsapp' -> 'hai'
    'send my live location to bro' -> None (it's a location share, not a text msg)
    'send a message to amma'        -> None  (no content specified — must ask)
    'send emergency msg to mom'     -> 'emergency msg'
    'send a voice message to Arya in WhatsApp' -> None (channel-only, must ask)
    Returns None when no explicit message text exists (caller must ask the user).
    """
    if not text_lower:
        return None

    _META_RE = re.compile(
        r"^(?:an?\s+)?(?:message|msg|text|whatsapp\s+message|whatsapp\s+msg|sms|email"
        r"|voice\s+(?:message|note|msg))(?:\s+in\s+\w+)?$",
        re.IGNORECASE,
    )

    # ── "send <anything> to <contact>: <message>" ────────────────────────────
    # The colon (or dash) is an explicit separator: everything after it is the
    # message body. Without this, "send an SMS to Ravi: reached home" yielded
    # the literal string "an sms" as the message.
    if re.search(r"\b(?:send|snd|text|message|msg|forward)\b", text_lower):
        m_colon = re.search(
            r"\bto\s+([A-Za-z][\w.'\- ]{0,40}?)\s*[:\-]\s*(\S.{0,200})$",
            text_lower,
        )
        if m_colon:
            body = m_colon.group(2).strip().strip("'\"")
            if body and not _META_RE.match(body) and not _is_channel_only(body):
                return body

    m = re.search(
        r"\b(?:send|snd|text|message|msg|forward)\s+([\w\s.,!?'@/:-]{1,120}?)\s+to\s+\S+",
        text_lower,
    )
    
    msg = None
    if m:
        msg = re.sub(r"\s+", " ", m.group(1)).strip().strip('"\'')
        
    # If the first pattern failed, check if the message is at the end of the sentence:
    # "send a message to arya saying/that/as/because <message>"
    if not msg or _META_RE.match(msg) or msg.lower() in ("a message", "message", "msg", "a text", "text"):
        m2 = re.search(
            r"\b(?:to|with)\s+[a-z][a-z0-9._' ]{0,40}?\s+(?:saying|that|as|because|tell(?:ing)?(?: them)?|to(?: say)?)\s+(.+)$",
            text_lower,
        )
        if m2:
            body = m2.group(1).strip().strip("'\"")
            if body and not _is_channel_only(body):
                return body
            
    # Fallback for "whatsapp msg to amma call me after 10mins" (no divider).
    # The structure MUST be "<verb> to <name> <message>" — the optional
    # "to" in the old pattern let "send a message to amma" match with
    # name="a" / message="message to amma", which made ROSE send the literal
    # words "message to amma" instead of asking what to say.
    if not msg or _META_RE.match(msg) or msg.lower() in ("a message", "message", "msg", "a text", "text"):
        m3 = re.search(
            r"\b(?:whatsapp\s+msg|message|msg|text|tell|send)\s+to\s+"
            r"([a-z][a-z0-9_]{0,40})\s+(.+)$",
            text_lower,
        )
        if m3:
            candidate = m3.group(2).strip().strip("'\"")
            # Never treat channel/meta text as an actual message. The m3
            # pattern happily captured "in whatsapp" out of "send a voice
            # message to Arya in WhatsApp" — that literal string then went out
            # as the WhatsApp message body.
            if candidate and not _META_RE.match(candidate) and candidate.lower() not in (
                "a message", "message", "msg", "a text", "text",
            ) and not _is_channel_only(candidate):
                return candidate
        return None

    if not msg:
        return None

    # Drop trailing channel words that the regex may have caught.
    msg = re.sub(r"\s+(?:on|via|through|using)\s+\w+\s*$", "", msg).strip()
    if not msg:
        return None

    # ── REJECT meta-command words ───────────────────────────────────────
    # If the captured text IS the meta-command itself ("a message", "message in
    # whatsapp", "whatsapp message", "a text"), the user has not provided any
    # content and we must ask what to say.
    if _META_RE.match(msg):
        return None

    if msg.lower() in (
        "my", "location", "my location", "live location", "my live location",
        "the location", "current location", "my current location", "this",
        "a message", "message", "msg", "a text", "text",
    ):
        return None

    # Last line of defence: a body made only of channel words ("whatsapp",
    # "in whatsapp", "voice note on whatsapp") is not a message body.
    if _is_channel_only(msg):
        return None
    return msg


def _sanitize_intent(text: str, intent: dict | None) -> dict | None:
    """Normalize any intent (LLM or regex) into ONE canonical shape so every
    model / path produces identical, minimal actions:
      - contact name always cleaned (no 'dona in whatsapp')
      - message is ONLY what the user actually asked to send
      - NO "Emergency!" / "Here is my current location." templating unless the
        user typed 'emergency' or explicitly asked to share location
      - share_location flag drives the app to attach GPS only when requested
      - action.type normalized for the consumer (app / backend)."""
    if not intent or not intent.get("is_proactive"):
        return None

    intent_type = intent.get("intent_type")
    # Derive the allow-list from PROACTIVE_INTENTS so the sanitizer can never
    # drift from the intents the regex rules (and chat.py's `actionable_intents`)
    # actually support. Previously this was a hand-written subset that silently
    # dropped LLM-detected `send_email`, `send_voice_note` and `driving_mode`
    # requests — the user's command was ignored and ROSE replied "not proactive".
    allowed = set(PROACTIVE_INTENTS)
    if intent_type not in allowed:
        return None

    raw_text = re.sub(r"\[Context[^\]]*\]", "", text, flags=re.IGNORECASE).strip()
    text_lower = raw_text.lower()
    action = dict(intent.get("action") or {})

    # 1) Canonical contact
    contact = _clean_contact_name(action.get("contact"))
    if contact:
        action["contact"] = contact

    # 2) Exact user message
    user_msg = _extract_user_message(text_lower)
    asked_emergency = "emergency" in text_lower or "urgent" in text_lower
    # sharing_location is ONLY true when explicit location vocabulary is used.
    # "message", "whatsapp", "send" alone do NOT imply location sharing.
    _LOCATION_WORDS = re.compile(
        r"\b(my\s+(?:live\s+)?location|live\s+location|share\s+location|send\s+(?:my\s+)?(?:live\s+)?location|gps\b|current\s+location|where\s+i\s+am)\b",
        re.IGNORECASE,
    )
    sharing_location = bool(_LOCATION_WORDS.search(text_lower)) or intent_type == "send_location"

    if user_msg:
        action["message"] = user_msg if not asked_emergency else f"EMERGENCY! {user_msg}"
    elif sharing_location:
        action["message"] = (
            "EMERGENCY! I need help. My location:" if asked_emergency else "Here is my current location."
        )
    else:
        # No message content and not location — drop any stale message the LLM
        # may have hallucinated (e.g. setting message=user's raw utterance).
        action.pop("message", None)
        # Only TEXT-carrying intents need ROSE to ask "what should I say?".
        # Call-type intents (whatsapp_call / whatsapp_video_call / make_call)
        # never carry text, and email / voice-note / driving-mode intents use
        # their own dedicated payload fields (body, tts_text, auto_reply), so
        # prompting for a generic "message" there would be wrong.
        if intent_type not in (
            "whatsapp_call",
            "whatsapp_video_call",
            "make_call",
            "proactive_call",
            "send_email",
            "send_voice_note",
            "driving_mode",
            "monitor_notification",
        ):
            action["needs_message"] = True

    # 3) share_location flag
    action["share_location"] = bool(sharing_location)

    # 3b) Voice notes: keep the spoken payload in `tts_text` only.
    #     `_extract_user_message` may return "about calling her in 10 minutes"
    #     (the "about <content>" phrasing is how people describe a voice note),
    #     so normalise it down to the words ROSE should actually speak. Having a
    #     single field also lets chat.py decide reliably whether to ask
    #     "what should the voice message say?" instead of silently doing nothing.
    if intent_type == "send_voice_note":
        say = action.get("tts_text") or action.get("message")
        if say:
            say = re.sub(
                r"^(?:about|saying|saying that|that|regarding|telling(?:\s+(?:her|him|them))?)\s+",
                "",
                str(say).strip(),
                flags=re.IGNORECASE,
            ).strip(" .,'\"")
        if say and not _is_channel_only(say):
            action["tts_text"] = say
        else:
            action.pop("tts_text", None)
        # `message` must never be the delivery field for a voice note.
        action.pop("message", None)
        if not action.get("tts_text"):
            action["needs_message"] = True

    # 4) For call-type intents, strip any message or location that the LLM may
    #    have injected — a WhatsApp/phone call never carries a text payload.
    #    This prevents the chat-box-with-emergency-message bug.
    if intent_type in ("whatsapp_call", "whatsapp_video_call", "make_call"):
        action.pop("message", None)
        action["share_location"] = False
        action.pop("needs_message", None)

    # 5) Normalize action.type to intent
    type_map = {
        "send_whatsapp": "whatsapp",
        "send_sms": "sms",
        "send_location": "location",
        "make_call": "call",
        "whatsapp_call": "whatsapp_call",
        "whatsapp_video_call": "whatsapp_video_call",
        "emergency_alert": "call" if "call" in text_lower else "sms",
        "proactive_call": "call",
        "monitor_notification": "call",
        "send_email": "email",
        "send_voice_note": "voice_note",
        "driving_mode": "driving_mode",
    }
    action["type"] = type_map.get(intent_type, action.get("type", "notify"))

    intent["action"] = action
    
    # 6) LLM sometimes incorrectly asks for 'notification' for scheduled actions.
    # We only need 'notification' for monitor_notification.
    if intent_type != "monitor_notification":
        perms = intent.get("permissions_needed", [])
        if "notification" in perms:
            perms.remove("notification")
            intent["permissions_needed"] = perms
            
    return intent


# ── Schedule parsing for delayed / timed sends ──────────────────────────────
# "after 3 minutes" / "in 2 hours" / "at 7pm on monday" / "tomorrow at 9am"
_WEEKDAY_MAP = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}


_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "a": 1, "an": 1, "couple": 2, "few": 3,
}


def _parse_delay_seconds(text_lower: str) -> int | None:
    """Parse 'after/in <N> minutes/hours/seconds' → seconds, or None."""
    num_pattern = r"(?:\d+|" + "|".join(_NUMBER_WORDS.keys()) + r")"
    m = re.search(
        rf"\b(?:after|in)\s+({num_pattern})\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b",
        text_lower,
    )
    if not m:
        return None
    raw_amount = m.group(1).lower()
    if raw_amount.isdigit():
        amount = int(raw_amount)
    else:
        amount = _NUMBER_WORDS.get(raw_amount, 1)

    unit = m.group(2)
    if unit.startswith("sec"):
        return amount
    if unit.startswith("min") or unit.startswith("mi"):
        return amount * 60
    if unit.startswith("hour") or unit.startswith("hr"):
        return amount * 3600
    return None


def _parse_scheduled_send_at(text_lower: str) -> str | None:
    """Parse 'at 7pm' / 'at 7:30 pm' / 'on monday at 7pm' / 'tomorrow at 9am'
    → an ISO-8601 UTC timestamp string, or None. Uses naive UTC (matches ROSE)."""
    from datetime import datetime, timedelta

    # 1) absolute time like "7pm", "7:30 pm", "14:30"
    time_m = re.search(
        r"\bat\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b"
        r"(?:\s*on\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday"
        r"|mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun))?",
        text_lower,
    )
    if not time_m:
        return None

    hour = int(time_m.group(1))
    minute = int(time_m.group(2) or 0)
    ampm = time_m.group(3)
    if ampm:
        if ampm.lower() == "pm" and hour < 12:
            hour += 12
        elif ampm.lower() == "am" and hour == 12:
            hour = 0

    # Today by default.
    base = datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0)

    # If a 'tomorrow' keyword was present, shift a day.
    if "tomorrow" in text_lower:
        base += timedelta(days=1)

    # If a weekday was explicitly given, move to the next occurrence.
    weekday = (time_m.group(4) or "").lower()
    if weekday:
        resolved_weekday = _WEEKDAY_MAP.get(weekday)
        if resolved_weekday is not None:
            days_ahead = (resolved_weekday - base.weekday() + 7) % 7
            if days_ahead == 0:
                days_ahead = 7
            base += timedelta(days=days_ahead)

    # If the computed time is already in the past (e.g. "at 7pm" said at 8pm),
    # roll forward to satisfy the intent.
    if base <= datetime.now():
        if not weekday and "tomorrow" not in text_lower:
            base += timedelta(days=1)

    return base.strftime("%Y-%m-%dT%H:%M:%SZ")


async def extract_proactive_intent(text: str) -> dict | None:
    """
    Detect if user message contains a proactive/dynamic command.
    Returns structured intent if detected, None otherwise.
    """
    text_lower = text.lower()

    proactive_keywords = [
        "watch", "monitor", "alert me when", "tell me when",
        "call me when", "notify me when", "if in my", "if any",
        "when an email", "when a message", "when i get", "when an sms", "when any",
        "if an email", "if a message", "if i get", "if an sms",
        "send my location", "share my location",
        "send location to", "emergency", "urgent",
        "whatsapp", "sms to", "call my",
    ]

    if not any(kw in text_lower for kw in proactive_keywords):
        return None

    prompt = f"""You are ROSE's Proactive Intent Parser. Analyze if this message asks ROSE to:
1. MONITOR something and ACT when a condition is met (e.g., "watch my emails and call me when NBTL email arrives", "if in my email any NPTL message came please call me")
2. SEND something proactively (e.g., "send my location to my brother on WhatsApp")
3. MAKE a call with a message (e.g., "call my brother and tell him I'm in emergency")

User message: "{text}"

Return ONLY valid JSON (no markdown):
{{
  "is_proactive": <true if this is a proactive/dynamic command, false otherwise>,
    "intent_type": "<monitor_notification|proactive_call|send_location|send_whatsapp|send_sms|make_call|emergency_alert|whatsapp_call|whatsapp_video_call|null>",
  "trigger": {{
    "type": "<notification|time|location|voice_command|null>",
    "app": "<gmail|whatsapp|sms|phone|calendar|all|null>",
    "keyword": "<keyword to watch for or null>",
    "condition": "<description of trigger condition or null>"
  }},
  "action": {{
        "type": "<call|sms|whatsapp|notify|tts|location|whatsapp_call|whatsapp_video_call|null>",
    "contact": "<contact name or null>",
    "message": "<message to send or null>",
    "tts_message": "<message for text-to-speech or null>"
  }},
  "permissions_needed": ["<notification|contacts|location|phone|sms>"],
  "confidence": <0.0 to 1.0>
}}

Rules:
- Extract VERBATIM values from the message
- If a valid proactive intent is found (like monitoring or calling), you MUST set "is_proactive": true.
- If the message asks to monitor incoming emails, SMS, or app notifications (e.g., "if in my email any NPTL message came"), `intent_type` MUST be `monitor_notification` and `trigger.type` MUST be `notification`.
- For "watch emails for NBTL", intent_type = "monitor_notification", trigger = {{"type": "notification", "app": "gmail", "keyword": "NBTL"}}
- For "if in my email any NPTL message came please call me", intent_type = "monitor_notification", trigger = {{"type": "notification", "app": "gmail", "keyword": "NPTL"}}, action = {{"type": "call"}}
- For "if an email containing SJCE came please call me", intent_type = "monitor_notification", trigger = {{"type": "notification", "app": "gmail", "keyword": "SJCE"}}, action = {{"type": "call"}}
- For "send location to brother on WhatsApp", action = {{"type": "whatsapp", "contact": "brother"}}
- For "call Donna in WhatsApp", intent_type = "whatsapp_call", action.type = "whatsapp_call"
- For "video call brother on WhatsApp", intent_type = "whatsapp_video_call", action.type = "whatsapp_video_call"
- whatsapp_call / whatsapp_video_call never carry a text message or share_location flag"""

    try:
        response = await _client.generate(prompt, max_tokens=400)
        parsed = parse_json_response(response)
        if not parsed:
            raise ValueError(f"JSON parsing returned None. Raw: {response[:100]}")
        if parsed.get("is_proactive"):
            logger.info(f"[PROACTIVE] Detected: {parsed.get('intent_type')} with confidence {parsed.get('confidence')}")
        return parsed
    except Exception as e:
        logger.warning(f"[PROACTIVE] Intent extraction failed: {e}")
        return None


def _extract_contact_name(text_lower: str) -> str | None:
    """Extract the recipient/contact from a proactive command.

    Handles forms like:
      "send <loc> to Dona and send an emergency message too"  -> "dona"
      "send my live location to my brother on WhatsApp"        -> "my brother"
      "share location with mom please"                          -> "mom"
      "call dona"                                              -> "dona"
    Stops the name at clause words, pronouns, and relative time phrases."""
    if not text_lower:
        return None

    # Pronouns/stopwords that must NEVER be a contact name
    _NOT_A_NAME = re.compile(
        r"^(?:her|him|them|she|he|they|it|me|us|you|here|there|this|that|now|soon)$"
        r"|\b(?:in|after|at|within)\s+\d+\s*(?:min|mins|minute|minutes|hour|hours|sec|second)",
        re.IGNORECASE,
    )

    # Explicit "to X" / "share with X" — capture 1–3 words up to a clause break.
    # The break may be a word ("... to ravi on whatsapp") OR punctuation
    # ("... to ravi: reached home", "... to ravi - call me"). Without the
    # punctuation branch the name capture failed and the whole command fell
    # through to the LLM, which was non-deterministic.
    m = re.search(
        r"\b(?:to|with)\s+([a-z][a-z0-9._' ]{0,40}?)"
        r"(?=\s+(?:and|on|via|with|please|now|about|at|for|in|through|using|by|open|call|message|right|okay|ok|my|as|because|saying|that|since|tell|asking|\u2014)|[:;,]\s|\s+\u2014|\s*$)",
        text_lower,
    )
    if m:
        name = re.sub(r"\s+", " ", m.group(1)).strip()
        name = re.sub(r"\s*(?:mylocation|my live location|live location|location)\s*$", "", name).strip()
        name = name.strip(" .,'")
        # Reject pronouns and time-relative phrases as contact names
        if name and not _NOT_A_NAME.search(name):
            return name

    # Fallback "my <relation>" (e.g. "my brother on whatsapp").
    m2 = re.search(
        r"\bmy\s+([a-z][a-z0-9._' ]{0,40}?)"
        r"(?=\s+(?:on|via|with|and|please|now|in|through|using|to|as|because|saying|that|since|tell|asking|call|message)|$)",
        text_lower,
    )
    if m2:
        name2 = re.sub(r"\s+", " ", m2.group(1)).strip()
        name2 = re.sub(r"\s*(?:mylocation|my live location|live location|location)\s*$", "", name2).strip()
        name2 = name2.strip(" .,'")
        if name2 and "location" not in name2 and not _NOT_A_NAME.search(name2):
            return name2
    return None


# ── Voice note / voice message vocabulary ──────────────────────────────────
# "send a voice message to Arya in WhatsApp", "voice note to amma saying I'll
# be late", "record an audio message for brother".
_VOICE_NOTE_WORD = r"(?:voice\s*(?:message|note|msg)|audio\s*(?:message|note|msg)|voice\s*clip)"
_VOICE_NOTE_TRIGGER_RE = re.compile(
    r"\b(?:send|snd|record|compose|make|create|leave|drop)\b.{0,30}\b" + _VOICE_NOTE_WORD + r"\b"
    r"|\b" + _VOICE_NOTE_WORD + r"\b.{0,30}\b(?:to|for|send|whatsapp|on|in)\b",
    re.IGNORECASE,
)


def _extract_voice_note_targets(text_lower: str) -> tuple[str | None, str | None]:
    """Pull (contact, spoken_text) out of a voice-note request.

    'send a voice message to Arya in WhatsApp'                  -> ('arya', None)
    'voice message Arya in WhatsApp about calling her in 10 min' -> ('arya', 'calling her in 10 min')
    'send a voice note to amma saying I will be late'           -> ('amma', 'I will be late')
    'send voice message in WhatsApp as I will call Amma right now to Amma in WhatsApp' -> ('amma', 'i will call amma right now')

    The recipient may come with a preposition ("to/for Arya"), directly after
    the voice-note phrase, or at the end of the sentence. Spoken body is taken
    from as/saying/about/that/regarding/telling/with message.
    """
    _STOP = (
        r"(?=\s+(?:on|in|via|through|using|about|saying|that|as|and|please|now|regarding"
        r"|telling|for|with|to)\b|[,.;:]|$)"
    )
    contact: str | None = None

    # First attempt: directly after voice note phrase: "voice note to Amma", "voice message Amma"
    m = re.search(
        r"\b" + _VOICE_NOTE_WORD + r"\s+(?:to|for)\s+(?:my\s+)?([a-z][a-z0-9._'\- ]{1,40}?)" + _STOP,
        text_lower,
    )
    if not m:
        m = re.search(
            r"\b" + _VOICE_NOTE_WORD + r"\s+(?:to\s+|for\s+)?(?:my\s+)?"
            r"([a-z][a-z0-9._'\- ]{1,40}?)" + _STOP,
            text_lower,
        )
    if m:
        candidate = _clean_contact_name(m.group(1))
        if (
            candidate
            and not _is_channel_only(candidate)
            and not re.match(r"^(?:in|on|about|regarding|saying|that|as|telling|for|to|with)\b", candidate, re.IGNORECASE)
        ):
            contact = candidate

    # Second attempt: if contact was not found or was swallowed by channel, search for "to/for <contact>" anywhere
    if not contact:
        for m_all in re.finditer(r"\b(?:to|for)\s+(?:my\s+)?([a-z][a-z0-9._'\- ]{1,40}?)(?=[,.;:]|\s+(?:on|in|via|saying|as|that|please|now)\b|$)", text_lower):
            cand = _clean_contact_name(m_all.group(1))
            if cand and not _is_channel_only(cand) and cand.lower() not in ("voice message", "voice note"):
                contact = cand
                break

    spoken: str | None = None
    m_txt = re.search(
        r"\b(?:about|saying|saying that|that|as|regarding|with message|telling(?:\s+(?:her|him|them))?)\s+"
        r"['\"]?(.{2,220}?)['\"]?(?:[.!?]|$)",
        text_lower,
    )
    if m_txt:
        candidate_txt = re.sub(r"\s+", " ", m_txt.group(1)).strip(" .,'\"")
        # If text ends with "to <contact>" or "to <contact> in whatsapp", strip it
        if contact:
            candidate_txt = re.sub(
                rf"\s+to\s+{re.escape(contact.lower())}(?:\s+(?:in|on|via)\s+\w+)?\s*$",
                "",
                candidate_txt,
                flags=re.IGNORECASE,
            ).strip()
        # Drop a trailing channel mention ("call me back on whatsapp").
        candidate_txt = re.sub(
            r"\s+(?:on|in|via|through|using)\s+"
            r"(?:whatsapp|sms|call|voice\s*call|video\s*call)\s*$",
            "",
            candidate_txt,
            flags=re.IGNORECASE,
        ).strip()
        if candidate_txt and not _is_channel_only(candidate_txt):
            spoken = candidate_txt
    return contact, spoken


async def parse_proactive_command(text: str) -> dict:
    """
    Full parsing of proactive command with fallback regex patterns.
    Used when LLM extraction fails or as secondary validation.
    """
    raw_text = re.sub(r"\[Context[^\]]*\]", "", text, flags=re.IGNORECASE).strip()
    text_lower = raw_text.lower()
    
    # Do not trigger proactive commands if this is explicitly a reminder or task creation
    if text_lower.startswith("remind me") or "remind me to" in text_lower:
        return None

    # Check for location sharing / WhatsApp / SMS commands first (high priority)
    location_sharing_patterns = [
        (r"send.*location.*whatsapp", "send_whatsapp"),
        (r"share.*location.*whatsapp", "send_whatsapp"),
        (r"send.*whatsapp.*location", "send_whatsapp"),
        (r"send.*live.*location.*to.*whatsapp", "send_whatsapp"),
        (r"send.*location.*to.*brother.*whatsapp", "send_whatsapp"),
        (r"send.*location.*on.*whatsapp", "send_whatsapp"),
        (r"share.*live.*location.*to", "send_location"),
        (r"send.*my.*location.*to", "send_location"),
        (r"share.*my.*location.*with", "send_location"),
        (r"send.*my.*location.*whatsapp", "send_whatsapp"),
    ]

    for pattern, intent in location_sharing_patterns:
        if re.search(pattern, text_lower):
            contact = _extract_contact_name(text_lower)
            has_emergency = "emergency" in text_lower
            has_whatsapp = "whatsapp" in text_lower
            # Extract phone number if provided in the message
            phone_match = re.search(r'[\+]?[(]?[0-9]{1,3}[)]?[-\s\.]?[(]?[0-9]{1,4}[)]?[-\s\.]?[0-9]{1,4}[-\s\.]?[0-9]{1,9}', text)
            phone = phone_match.group(0) if phone_match else None

            if has_whatsapp or "whatsapp" in pattern:
                return {
                    "is_proactive": True,
                    "intent_type": "send_whatsapp",
                    "trigger": None,
                    "action": {
                        "type": "whatsapp",
                        "contact": contact,
                        "phone": phone,
                        "share_location": True,
                        "message": "EMERGENCY! I'm in trouble. My location:" if has_emergency else "Here is my current location.",
                    },
                    "permissions_needed": ["location", "contacts"],
                    "confidence": 0.95,
                }
            else:
                return {
                    "is_proactive": True,
                    "intent_type": "send_location",
                    "trigger": None,
                    "action": {
                        "type": "location",
                        "contact": contact,
                        "phone": phone,
                        "share_location": True,
                        "message": "EMERGENCY! I'm in trouble. My location:" if has_emergency else "Here is my current location.",
                    },
                    "permissions_needed": ["location", "contacts"],
                    "confidence": 0.9,
                }

    # ── Voice note / voice message ─────────────────────────────────────────
    # MUST run BEFORE the generic send rule below: "send a voice message to
    # Arya in WhatsApp" contains "send" AND "whatsapp", so the generic rule
    # stole it and produced a TEXT WhatsApp message whose body was the channel
    # words ("in whatsapp") — and no voice note was ever recorded.
    if _VOICE_NOTE_TRIGGER_RE.search(text_lower):
        contact, spoken = _extract_voice_note_targets(text_lower)
        channel = "sms" if ("sms" in text_lower and "whatsapp" not in text_lower) else "whatsapp"
        text_for_schedule = text_lower
        if spoken:
            text_for_schedule = text_for_schedule.replace(spoken.lower(), " ")
        delay = _parse_delay_seconds(text_for_schedule)
        scheduled_at = _parse_scheduled_send_at(text_for_schedule)
        action: dict = {
            "type": "voice_note",
            "contact": contact,
            "channel": channel,
            "share_location": False,
        }
        if spoken:
            action["tts_text"] = spoken
        else:
            # No spoken content given → ROSE must ask what the note should say.
            action["needs_message"] = True
        if delay:
            action["delay_seconds"] = delay
        if scheduled_at:
            action["scheduled_send_at"] = scheduled_at
        return {
            "is_proactive": True,
            "intent_type": "send_voice_note",
            "trigger": {
                "type": "time" if (delay or scheduled_at) else "voice_command",
                "condition": str(delay or scheduled_at or "now"),
            },
            "action": action,
            "permissions_needed": ["contacts"],
            "confidence": 0.9,
        }

    # ── "send a message to X that/saying <content>" WITHOUT explicit channel ──
    # e.g. "send a message to Arya that I will call her in 10 minutes"
    # Must run BEFORE the call/make_call rules, which would erroneously capture
    # "call her in 10 minutes" inside the message body as a call intent.
    _send_msg_to = re.search(
        r"\b(?:send|snd)\s+(?:a\s+)?(?:message|msg|text)\s+to\s+([a-z][a-z0-9._'\- ]{1,40}?)\s+(?:that|saying|saying that|telling|as|with message)\s+(.+)$",
        text_lower,
    )
    if _send_msg_to:
        raw_contact = _send_msg_to.group(1).strip()
        raw_message = _send_msg_to.group(2).strip()
        contact = _clean_contact_name(raw_contact)
        # Default to whatsapp when no channel specified (most common intent)
        text_for_schedule = text_lower.replace(raw_message.lower(), "")
        delay = _parse_delay_seconds(text_for_schedule)
        scheduled_at = _parse_scheduled_send_at(text_for_schedule)
        action: dict = {
            "type": "whatsapp",
            "contact": contact,
            "message": raw_message,
            "share_location": False,
            "needs_message": False,
        }
        if delay:
            action["delay_seconds"] = delay
        if scheduled_at:
            action["scheduled_send_at"] = scheduled_at
        return {
            "is_proactive": True,
            "intent_type": "send_whatsapp",
            "trigger": {
                "type": "time" if (delay or scheduled_at) else "voice_command",
                "condition": str(delay or scheduled_at or "now"),
            },
            "action": action,
            "permissions_needed": ["contacts"],
            "confidence": 0.92,
        }

    # ── Generic send: "send <msg> to <contact> on whatsapp/sms [after X / at Y]"
    #    (also covers location sends with a schedule). Adds delay_seconds / 
    #    scheduled_send_at so the action can fire at a later time.
    if re.search(r"\bsend\b|\bsnd\b|\bshare\b|\bsms\b|\btext\b|\bmessage\b|\bmsg\b", text_lower):
        channel = "whatsapp" if "whatsapp" in text_lower else ("sms" if ("sms" in text_lower or "text" in text_lower) else None)
        if channel:
            contact = _extract_contact_name(text_lower)
            message = _extract_user_message(text_lower)
            
            text_for_schedule = text_lower
            if message:
                text_for_schedule = text_for_schedule.replace(message.lower(), "")
                
            delay = _parse_delay_seconds(text_for_schedule)
            scheduled_at = _parse_scheduled_send_at(text_for_schedule)
            
            if delay or scheduled_at or contact:
                # Message: EXACTLY what the user asked to send. Do NOT bake in
                # "emergency"/"location" unless they actually said it.
                asked_emergency = "emergency" in text_lower or "urgent" in text_lower
                sharing_location = "location" in text_lower
                if message and asked_emergency:
                    message = f"EMERGENCY! {message}"
                if not message and sharing_location:
                    message = "Here is my current location."
                if contact:
                    action = {
                        "type": "whatsapp" if channel == "whatsapp" else "sms",
                        "contact": contact,
                        "share_location": bool(sharing_location),
                    }
                    if message:
                        action["message"] = message
                    if delay:
                        action["delay_seconds"] = delay
                    if scheduled_at:
                        action["scheduled_send_at"] = scheduled_at
                    # If the user said 'send a message' but gave no content,
                    # mark needs_message=True so the backend asks what to say.
                    if not message and not sharing_location:
                        action["needs_message"] = True
                    return {
                        "is_proactive": True,
                        "intent_type": "send_whatsapp" if channel == "whatsapp" else "send_sms",
                        "trigger": {
                            "type": "time" if (delay or scheduled_at) else "voice_command",
                            "condition": f"{delay or scheduled_at or 'now'}",
                        },
                        "action": action,
                        "permissions_needed": ["contacts", "sms"] if channel == "sms" else ["contacts"],
                        "confidence": 0.9,
                    }

    # Emergency alert patterns
    if "emergency" in text_lower and any(kw in text_lower for kw in ["call", "sms", "message", "help"]):
        contact = _extract_contact_name(text_lower)
        if not contact:
            contact_match = re.search(r"\bcall\s+([a-z][a-z0-9 .']{1,40})", text_lower)
            contact = contact_match.group(1) if contact_match else None
        # Extract phone number if provided
        phone_match = re.search(r'[\+]?[(]?[0-9]{1,3}[)]?[-\s\.]?[(]?[0-9]{1,4}[)]?[-\s\.]?[0-9]{1,4}[-\s\.]?[0-9]{1,9}', text)
        phone = phone_match.group(0) if phone_match else None
        return {
            "is_proactive": True,
            "intent_type": "emergency_alert",
            "trigger": None,
            "action": {
                "type": "call" if "call" in text_lower else "sms",
                "contact": contact,
                "phone": phone,
                "message": "EMERGENCY! I need help immediately!",
                "tts_message": "Emergency! I need help right now!",
            },
            "permissions_needed": ["phone", "contacts", "sms"],
            "confidence": 0.7,
        }


    # ── Driving mode detection ─────────────────────────────────────────────
    # Phrases like "I am going to drive", "I'm driving", "driving mode on",
    # "I am about to drive".
    #
    # NOTE: the verb must be matched with `driv\w*` (not a bare `driv`): the old
    # pattern ended in "driv" followed by `\b`, and since "driving" continues
    # with word characters there is no boundary there — so the natural phrasings
    # "I am driving" / "I'm driving" NEVER matched and driving mode never armed.
    if re.search(
        r"\b(i(?:'m| am| will be|'m about to| am about to)\s+(?:going to )?driv\w*|"
        r"driving mode|start driving|enable driving|do not disturb.*driv\w*|"
        r"driv\w*.*mode)\b",
        text_lower,
    ):
        # Extract an optional custom reply message ("tell them I'm driving and will call later")
        msg_match = re.search(
            r"(?:tell them|say|respond with|reply with|answer with)\s+['\"]?(.{5,120}?)['\"]?(?:\.|$)",
            text_lower,
        )
        custom_reply = msg_match.group(1).strip() if msg_match else None
        return {
            "is_proactive": True,
            "intent_type": "driving_mode",
            "trigger": {"type": "voice_command", "condition": "driving mode"},
            "action": {
                "type": "driving_mode",
                "active": True,
                "auto_reply": custom_reply or "The user is currently driving and will call you back later.",
            },
            "permissions_needed": ["phone"],
            "confidence": 0.92,
        }

    # ── Busy mode detection ────────────────────────────────────────────────
    # "I'm going into a meeting", "I'm in a class", "I'm going for a ride,
    # handle my calls", "I'm busy for 2 hours". When active, incoming calls
    # are intercepted, the caller hears a TTS message, and the user receives
    # a summary in the chat. Stops when user says "busy mode off" / "I'm free".
    _BUSY_OFF = re.search(
        r"\b(?:busy\s+mode\s+(?:off|stop|end|disable)|i(?:'m| am)\s+(?:free|done|available|back|not\s+busy)|meeting\s+(?:over|done|ended)|class\s+(?:over|done|ended))",
        text_lower,
    )
    _BUSY_ON = re.search(
        r"\b(?:i(?:'m| am| will be|'m going|'m going into|'m going to|'m about to|\s+am going)\s+"
        r"(?:going\s+into\s+|in\s+|into\s+)?(?:a\s+)?(?:meeting|class|lecture|session|conference|interview|exam|busy|call|office|clinic|hospital)|\b"
        r"i(?:'m| am)\s+going\s+for\s+a\s+(?:ride|drive|run|walk|trip|journey|flight)|\b"
        r"busy\s+mode\s+on|handle\s+my\s+calls|intercept\s+my\s+calls|answer\s+my\s+calls|when someone calls(?: me)?(?: please)? attend(?: it)?)",
        text_lower,
    )
    if _BUSY_OFF:
        return {
            "is_proactive": True,
            "intent_type": "busy_mode",
            "trigger": {"type": "voice_command", "condition": "busy mode off"},
            "action": {"type": "busy_mode", "active": False},
            "permissions_needed": [],
            "confidence": 0.93,
        }
    if _BUSY_ON:
        # Extract optional duration: "for 2 hours", "for 30 minutes"
        dur_m = re.search(r"for\s+(\d+)\s*(hour|hr|minute|min)", text_lower)
        duration_sec = None
        if dur_m:
            n = int(dur_m.group(1))
            unit = dur_m.group(2)
            duration_sec = n * 3600 if "hour" in unit or "hr" in unit else n * 60
        # Extract custom reply: "tell them I'm in a meeting"
        msg_m = re.search(
            r"(?:tell them|say|respond with|reply with|answer with|reply saying)\s+['\"]?(.{5,180}?)['\"]?(?:\.|$)",
            text_lower,
        )
        custom_reply = msg_m.group(1).strip() if msg_m else None
        # Detect activity for the auto-reply
        activity = "busy"
        for kw in ("meeting", "class", "lecture", "session", "interview", "exam",
                   "ride", "drive", "run", "walk", "trip", "hospital", "clinic", "conference"):
            if kw in text_lower:
                activity = kw
                break
        return {
            "is_proactive": True,
            "intent_type": "busy_mode",
            "trigger": {"type": "voice_command", "condition": f"busy mode ({activity})"},
            "action": {
                "type": "busy_mode",
                "active": True,
                "activity": activity,
                "duration_seconds": duration_sec,
                "auto_reply": custom_reply or f"The user is in a {activity} right now and will call you back shortly.",
                "send_summary": True,
            },
            "permissions_needed": ["phone"],
            "confidence": 0.91,
        }

    # ── Email sending detection ────────────────────────────────────────────
    if re.search(r"\b(send|write|compose|draft)\b.{0,30}\b(email|mail|gmail)\b", text_lower) or \
       re.search(r"\bemail\b.{0,20}\b(to|my|the)\b", text_lower):
        contact_match = re.search(r"(?:to|email)\s+(?:my\s+)?([a-z][a-z0-9 .']{1,40}?)(?:\s+(?:about|saying|that|with|the|an)|\.?$)", text_lower)
        contact = _clean_contact_name(contact_match.group(1)) if contact_match else None
        # Extract subject
        subject_match = re.search(r"(?:about|subject:|regarding)\s+(.{5,80}?)(?:\.|$)", text_lower)
        subject = subject_match.group(1).strip() if subject_match else None
        # Extract body hint
        body_match = re.search(r"(?:saying|tell(?:ing)? (?:them|him|her)|that)\s+(.{5,200}?)(?:\.|$)", text_lower)
        body = body_match.group(1).strip() if body_match else None
        return {
            "is_proactive": True,
            "intent_type": "send_email",
            "trigger": {"type": "voice_command"},
            "action": {
                "type": "email",
                "contact": contact,
                "to_email": None,
                "subject": subject,
                "body": body,
            },
            "permissions_needed": [],
            "confidence": 0.88,
        }

    # ── "call me now" / "call me in 5 mins" → ROSE calls YOU ──
    # (rings the user's device via an incoming_call, not by dialing a number)
    call_me_m = re.search(r"\b(?:call me|give me a call|ring me)\b", text_lower)
    is_conditional = any(k in text_lower for k in ("if", "when", "watch", "monitor", "alert"))
    if call_me_m and not is_conditional:
        after_call_me = text_lower[call_me_m.end():].strip()
        num_word_re = r"(?:\d+|" + "|".join(_NUMBER_WORDS.keys()) + r")"
        is_calling_user = (
            not after_call_me
            or re.match(r"^(now|right now|immediately|asap|urgently|please)\b", after_call_me)
            or re.match(rf"^(in|after|at|within)\s+{num_word_re}\b", after_call_me)
            or re.match(r"^(in|after|at|within)\b", after_call_me)
            or re.match(r"^(back|again)\b", after_call_me)
        )
        if is_calling_user:
            delay = _parse_delay_seconds(text_lower)
            scheduled_at = _parse_scheduled_send_at(text_lower)
            action = {"type": "call", "tts_message": "ROSE is calling you now", "contact": None}
            if delay:
                action["delay_seconds"] = delay
            if scheduled_at:
                action["scheduled_send_at"] = scheduled_at
            
            return {
                "is_proactive": True,
                "intent_type": "proactive_call",
                "trigger": {
                    "type": "time" if (delay or scheduled_at) else "voice_command", 
                    "condition": str(delay or scheduled_at or "call me now")
                },
                "action": action,
                "permissions_needed": [],
                "confidence": 0.95,
            }

    # ── WhatsApp voice/video call ────────────────────────────────────────────
    # "whatsapp call amma" / "call dona on whatsapp" / "video call mom" /
    # "call mom on video call" → whatsapp_call | whatsapp_video_call.
    #
    # MUST run BEFORE the generic "call <name>" rule below. That rule is a
    # catch-all which hardcoded action.type="call", so every call — including
    # "whatsapp call amma" — was routed to the SIM dialer and the channel the
    # user asked for was silently discarded.
    def _wa_call_name(pattern: str) -> str | None:
        m = re.search(pattern, text_lower)
        if not m:
            return None
        raw = m.group(1).strip()
        # Drop a trailing schedule/delay phrase ("in 1 hour") before cleaning.
        raw = re.sub(r"\s+(?:in|after|at)\s+\d.*$", "", raw).strip() or raw
        return _clean_contact_name(raw)

    wa_name = (
        _wa_call_name(r"\bwhatsapp\s+(?:video\s+|voice\s+)?call\s+([a-z0-9][a-z0-9 .'\-]{0,40})")
        or _wa_call_name(
            r"\bcall\s+([a-z0-9][a-z0-9 .'\-]{0,40}?)\s+(?:on|in|via|through|using)\s+"
            r"(?:whatsapp|(?:a\s+)?(?:video|voice)\s+call)"
        )
        or _wa_call_name(r"\b(?:video|voice)\s+call\s+([a-z0-9][a-z0-9 .'\-]{0,40})")
    )
    if wa_name:
        is_video = bool(re.search(r"\bvideo\b|\bfacetime\b", text_lower))
        delay = _parse_delay_seconds(text_lower)
        scheduled_at = _parse_scheduled_send_at(text_lower)
        action = {
            "type": "whatsapp_video_call" if is_video else "whatsapp_call",
            "contact": wa_name,
            "tts_message": "",
        }
        if delay:
            action["delay_seconds"] = delay
        if scheduled_at:
            action["scheduled_send_at"] = scheduled_at
        return {
            "is_proactive": True,
            "intent_type": "whatsapp_video_call" if is_video else "whatsapp_call",
            "trigger": {
                "type": "time" if (delay or scheduled_at) else "voice_command",
                "condition": str(delay or scheduled_at or f"{'video ' if is_video else ''}call {wa_name}"),
            },
            "action": action,
            "permissions_needed": ["contacts"],
            "confidence": 0.9,
        }

    # ── "call dona" / "call my brother" / "call mom now" → make_call ──
    # Simple name capture: "call <someone>" (optionally with a delay).
    # Negative lookbehind prevents "i will call you later" from extracting "you later".
    call_match = re.search(r"(?<!i will )(?<!i'll )\bcall(?: me)?\s+([a-z0-9][a-z0-9 .'+]{1,40}?)(?:\s+now|\s+immediately|\s+in\s+.*|\s+after\s+.*|\s+at\s+.*)?$", text_lower)
    if call_match:
        raw_contact = call_match.group(1).strip()
        num_word_re = r"(?:\d+|" + "|".join(_NUMBER_WORDS.keys()) + r")"
        # If the contact is literally just "in 5 minutes", this should have been proactive_call
        if re.match(rf"^(in|after|at)\s+{num_word_re}\b", raw_contact) or re.match(r"^(in|after|at)\s+\d+", raw_contact):
            pass # Skip, likely "call in 5 minutes" which is handled above
        else:
            name = _clean_contact_name(raw_contact)
            if name and not re.search(r"\b(me|when| us |if|and|or|about|to)\b", name):
                delay = _parse_delay_seconds(text_lower)
                scheduled_at = _parse_scheduled_send_at(text_lower)
                action = {"type": "call", "contact": name, "tts_message": f"Calling {name} now"}
                if delay:
                    action["delay_seconds"] = delay
                if scheduled_at:
                    action["scheduled_send_at"] = scheduled_at
                
                return {
                    "is_proactive": True,
                    "intent_type": "make_call",
                    "trigger": {
                        "type": "time" if (delay or scheduled_at) else "voice_command", 
                        "condition": str(delay or scheduled_at or f"call {name}")
                    },
                    "action": action,
                    "permissions_needed": ["phone", "contacts"],
                    "confidence": 0.85,
                }

    # Try LLM extraction — ALWAYS normalized into the same canonical shape so the
    # hosted models / local Ollama / Groq produce identical, minimal actions
    # (same contact cleaning, exact user message, no templated emergency msg).
    result = await extract_proactive_intent(text)
    if result and result.get("is_proactive"):
        normalized = _sanitize_intent(text_lower, result)
        if normalized:
            return normalized

    return {
        "is_proactive": False,
        "intent_type": None,
        "trigger": None,
        "action": None,
        "permissions_needed": [],
        "confidence": 0.0,
    }


async def generate_proactive_response_text(intent_data: dict) -> str:
    """Generate appropriate AI response text for proactive command confirmation."""
    if not intent_data or not intent_data.get("is_proactive"):
        return ""

    intent_type = intent_data.get("intent_type")
    permissions = intent_data.get("permissions_needed", [])
    action = intent_data.get("action", {})

    permission_text = ""
    if permissions:
        perm_names = {
            "notification": "notification access",
            "location": "location access",
            "contacts": "contacts access",
            "phone": "phone permission",
            "sms": "SMS permission",
        }
        perm_list = [perm_names.get(p, p) for p in permissions]
        permission_text = f" I'll need {', '.join(perm_list)} to do this."

    # When the action already carries a resolved phone, the user previously gave
    # us the alias's number (or it was already saved) — say we remember it now.
    saved_note = ""
    if action.get("phone"):
        contact_note = action.get("contact", "that contact")
        saved_note = f" I've saved {contact_note}'s number so you never have to tell me again."

    if intent_type == "monitor_notification":
        keyword = intent_data.get("trigger", {}).get("keyword", "that")
        return f"I'll monitor your notifications and alert you when I see '{keyword}'.{permission_text} Should I set this up?"

    elif intent_type == "open_app":
        app_name = action.get("name") or "the application"
        return f"I'll open {app_name} for you now."

    elif intent_type == "send_location":
        contact = action.get("contact", "your contact")
        channel = action.get("type", "WhatsApp")
        return f"I'll send your current location to {contact} via {channel}.{permission_text}{saved_note} Sending now."

    elif intent_type == "send_whatsapp":
        contact = action.get("contact", "your contact")
        message = action.get("message")
        share_loc = action.get("share_location", False)
        is_scheduled = bool(action.get("delay_seconds") or action.get("scheduled_send_at"))
        if share_loc:
            base = f"I'll send your current location to {contact} on WhatsApp"
        elif message:
            base = f"I'll send \"{message}\" to {contact} on WhatsApp"
        else:
            base = f"I'll open WhatsApp for {contact}"
        if is_scheduled:
            when = action.get("delay_seconds")
            when_txt = f"in {int(when) // 60} minute(s)" if when and not action.get("scheduled_send_at") else f"at {action.get('scheduled_send_at', 'the scheduled time')}"
            base += f" {when_txt}"
        return base + f".{permission_text}{saved_note}"

    elif intent_type == "send_sms":
        contact = action.get("contact", "your contact")
        message = action.get("message")
        share_loc = action.get("share_location", False)
        is_scheduled = bool(action.get("delay_seconds") or action.get("scheduled_send_at"))
        if share_loc:
            base = f"I'll send your current location to {contact} by SMS"
        elif message:
            base = f"I'll send \"{message}\" to {contact} by SMS"
        else:
            base = f"I'll text {contact}"
        if is_scheduled:
            when = action.get("delay_seconds")
            when_txt = f"in {int(when) // 60} minute(s)" if when and not action.get("scheduled_send_at") else f"at {action.get('scheduled_send_at', 'the scheduled time')}"
            base += f" {when_txt}"
        return base + f".{permission_text}{saved_note}"

    elif intent_type == "make_call":
        contact = action.get("contact", "your contact")
        return f"I'll call {contact}.{permission_text} Connecting now."

    elif intent_type in ("whatsapp_call", "whatsapp_video_call"):
        contact = action.get("contact", "your contact")
        kind = "video call" if intent_type == "whatsapp_video_call" else "call"
        return f"I'll start a WhatsApp {kind} with {contact}.{permission_text}{saved_note} Starting now."

    elif intent_type == "emergency_alert":
        return f"Emergency mode activated.{permission_text} Sending alert now."

    elif intent_type == "send_email":
        contact = action.get("contact") or action.get("to_name") or "your contact"
        to_email = action.get("to_email")
        subject = action.get("subject")
        if to_email:
            base = f"I'll open an email draft to {contact} ({to_email})"
        else:
            base = f"I'll compose an email to {contact}"
        if subject:
            base += f" about '{subject}'"
        return base + f".{permission_text}{saved_note}"

    elif intent_type == "send_voice_note":
        contact = action.get("contact") or "your contact"
        raw_channel = str(action.get("channel") or "whatsapp").lower()
        channel = "SMS" if raw_channel == "sms" else "WhatsApp"
        spoken = action.get("tts_text") or action.get("message")
        base = f"I'll record a voice note for {contact}"
        if spoken:
            base += f' saying "{spoken}"'
        base += f" and send it on {channel}"
        if action.get("delay_seconds"):
            base += f" in {max(1, int(action['delay_seconds']) // 60)} minute(s)"
        elif action.get("scheduled_send_at"):
            base += f" at {action['scheduled_send_at']}"
        return base + f".{permission_text}{saved_note}"

    elif intent_type == "driving_mode":
        auto_reply = action.get("auto_reply", "The user is currently driving and will call you back later.")
        return (f"Driving mode activated! I'll automatically respond to incoming calls with: \"{auto_reply}\" "
                f"whenever someone calls while you're driving.{permission_text}")

    elif intent_type == "busy_mode":
        active = action.get("active", True)
        if not active:
            return "Busy mode deactivated. I'll stop intercepting calls. Welcome back! 👋"
        activity = action.get("activity", "busy")
        auto_reply = action.get("auto_reply", f"The user is in a {activity} right now and will call you back shortly.")
        dur = action.get("duration_seconds")
        dur_txt = ""
        if dur:
            if dur >= 3600:
                dur_txt = f" for {int(dur // 3600)} hour(s)"
            else:
                dur_txt = f" for {int(dur // 60)} minute(s)"
        return (
            f"Busy mode activated{dur_txt}! 🔕 While you're in your {activity}, I'll automatically "
            f"intercept incoming calls, reply with: \"{auto_reply}\", and send you a summary of each call "
            f"when it ends. Say \"I'm free\" or \"busy mode off\" to stop.{permission_text}"
        )

    elif intent_type == "proactive_call":
        delay_sec = action.get("delay_seconds")
        sched_at = action.get("scheduled_send_at")
        if delay_sec:
            mins = max(1, int(delay_sec) // 60)
            return f"I'll call you in {mins} minute(s)."
        elif sched_at:
            return f"I'll call you at {sched_at}."
        else:
            return "I'll call you right now."

    return "I've understood your request. Let me set that up for you."


def needs_permission_request(intent_data: dict) -> bool:
    """Check if intent requires runtime permission from user."""
    if not intent_data or not intent_data.get("is_proactive"):
        return False
    return len(intent_data.get("permissions_needed", [])) > 0
