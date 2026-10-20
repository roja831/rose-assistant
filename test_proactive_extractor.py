"""
Ad-hoc regression test for the proactive intent extractor.

Covers the bugs that were fixed:
  1. Contact names must never keep channel words ("dona in whatsapp" -> "dona").
  2. Only the exact user message is sent (never "message to amma").
  3. LLM-reported send_email / send_voice_note / driving_mode are no longer
     silently dropped by _sanitize_intent.
  4. call-type intents never carry a message / location payload.

Run:  python test_proactive_extractor.py
"""
import asyncio
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "rose_backend"))

from core.extractor.proactive_extractor import (  # noqa: E402
    _sanitize_intent,
    _clean_contact_name,
    _extract_user_message,
    needs_permission_request,
)

_PASS = 0
_FAIL = 0


def check(label: str, actual, expected, cmp=None):
    global _PASS, _FAIL
    ok = (cmp or (lambda a, e: a == e))(actual, expected)
    if ok:
        _PASS += 1
        print(f"  PASS  {label}")
    else:
        _FAIL += 1
        print(f"  FAIL  {label}\n          expected: {expected!r}\n          actual:   {actual!r}")


def test_contact_cleaning():
    print("\n[1] _clean_contact_name strips channel/action suffixes")
    cases = [
        ("dona in whatsapp", "dona"),
        ("dona on whatsapp", "dona"),
        ("amma in whatsapp call", "amma"),
        ("bro via sms", "bro"),
        ("mom on video call", "mom"),
        ("call now", "call"),
        ("Dona", "Dona"),
        (None, None),
        ("", None),
    ]
    for raw, expected in cases:
        check(f"{raw!r} -> {expected!r}", _clean_contact_name(raw), expected)


def test_user_message():
    print("\n[2] _extract_user_message picks ONLY the real message")
    cases = [
        ("send hai to dona on whatsapp", "hai"),
        ("send my live location to bro", None),
        ("send a message to amma", None),
        ("send emergency msg to mom", "emergency msg"),
        ("whatsapp msg to amma call me after 10mins", "call me after 10mins"),
    ]
    for text, expected in cases:
        check(f"{text!r} -> {expected!r}", _extract_user_message(text.lower()), expected)


def test_sanitize_accepts_all_intents():
    print("\n[3] _sanitize_intent accepts every PROACTIVE_INTENT (incl. email/voice/driving)")
    from core.extractor.proactive_extractor import PROACTIVE_INTENTS

    for intent_type in PROACTIVE_INTENTS:
        out = _sanitize_intent("do the thing", {"is_proactive": True, "intent_type": intent_type, "action": {}})
        check(f"{intent_type} survives sanitize", out is not None and out.get("intent_type") == intent_type, True)


def test_sanitize_shapes():
    print("\n[4] _sanitize_intent produces the canonical action shape")
    out = _sanitize_intent(
        "send hi to dona in whatsapp",
        {"is_proactive": True, "intent_type": "send_whatsapp", "action": {"contact": "dona in whatsapp"}},
    )
    check("contact cleaned", out["action"]["contact"], "dona")
    check("message exact", out["action"]["message"], "hi")
    check("type normalized", out["action"]["type"], "whatsapp")
    check("no location leak", out["action"]["share_location"], False)
    check("no needs_message", out["action"].get("needs_message"), None)

    out = _sanitize_intent(
        "send email to john about the meeting",
        {"is_proactive": True, "intent_type": "send_email",
         "action": {"type": "email", "contact": "john", "body": "bring documents"}},
    )
    check("email body kept", out["action"]["body"], "bring documents")
    check("email contact cleaned", out["action"]["contact"], "john")
    check("email no needs_message", out["action"].get("needs_message"), None)

    out = _sanitize_intent(
        "send a voice note to mom saying hello",
        {"is_proactive": True, "intent_type": "send_voice_note",
         "action": {"type": "voice_note", "contact": "mom", "tts_text": "hello"}},
    )
    check("voice tts_text kept", out["action"]["tts_text"], "hello")
    check("voice no needs_message", out["action"].get("needs_message"), None)

    out = _sanitize_intent(
        "call amma on whatsapp",
        {"is_proactive": True, "intent_type": "whatsapp_call",
         "action": {"type": "whatsapp_call", "contact": "amma", "message": "oops"}},
    )
    check("call drops message", out["action"].get("message"), None)
    check("call drops location", out["action"]["share_location"], False)


def test_location_only_when_asked():
    print("\n[5] share_location is opt-in")
    plain = _sanitize_intent(
        "send hello to bro",
        {"is_proactive": True, "intent_type": "send_whatsapp", "action": {"contact": "bro"}},
    )
    check("plain message -> no GPS", plain["action"]["share_location"], False)

    loc = _sanitize_intent(
        "send my live location to bro",
        {"is_proactive": True, "intent_type": "send_location", "action": {"contact": "bro"}},
    )
    check("explicit location -> GPS", loc["action"]["share_location"], True)


def test_permissions():
    print("\n[6] needs_permission_request")
    check("non-proactive -> False", needs_permission_request({"is_proactive": False, "permissions_needed": ["phone"]}), False)
    check("no perms -> False", needs_permission_request({"is_proactive": True, "permissions_needed": []}), False)
    check("perms -> True", needs_permission_request({"is_proactive": True, "permissions_needed": ["phone"]}), True)
    check("None -> False", needs_permission_request(None), False)


def main():
    test_contact_cleaning()
    test_user_message()
    test_sanitize_accepts_all_intents()
    test_sanitize_shapes()
    test_location_only_when_asked()
    test_permissions()
    print(f"\n{'=' * 50}\nRESULT: {_PASS} passed, {_FAIL} failed\n{'=' * 50}")
    return 1 if _FAIL else 0


if __name__ == "__main__":
    sys.exit(main())