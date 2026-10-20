"""
Regression tests for ROSE voice notes and channel-only message bodies.

Bugs these lock down (reported from the phone):

1. "send a voice message to Arya in WhatsApp" was parsed as a TEXT WhatsApp
   message whose body was the literal channel words **"in whatsapp"** — Arya
   received "in whatsapp" and no voice note was ever recorded.
2. "voice message Arya in WhatsApp about calling her in 10 minutes" lost BOTH
   the contact and the spoken text, so the app had nothing to send and stayed
   silent.
3. A voice note broadcast without a resolved number was dropped by the app
   without any feedback (chat.py now asks for the number / the words first).

The extractor is deliberately deterministic here: every assertion is served by a
regex rule, so no LLM/Ollama round-trip is involved.
"""

from __future__ import annotations

import asyncio

import pytest

from core.extractor.proactive_extractor import (
    _extract_user_message,
    _extract_voice_note_targets,
    _is_channel_only,
    parse_proactive_command,
)


def _run(coro):
    return asyncio.run(coro)


# ─── channel-only "messages" are never a message body ────────────────────────

@pytest.mark.parametrize(
    "body",
    [
        "in whatsapp",
        "on whatsapp please",
        "a voice message",
        "voice note on whatsapp",
        "via sms",
        "whatsapp",
        "on sms",
    ],
)
def test_channel_only_bodies_are_rejected(body):
    assert _is_channel_only(body) is True
    assert _extract_user_message(f"send a voice message to arya {body}") is None


@pytest.mark.parametrize(
    "body",
    ["call me back", "reached home", "in 10 minutes", "I will be late"],
)
def test_real_bodies_survive(body):
    assert _is_channel_only(body) is False


# ─── voice-note intent detection ─────────────────────────────────────────────

def test_voice_message_command_is_a_voice_note():
    intent = _run(parse_proactive_command("send a voice message to Arya in WhatsApp"))

    assert intent["intent_type"] == "send_voice_note"
    action = intent["action"]
    assert action["contact"] == "arya"
    # Never a text message, and ROSE must ask what the note should say.
    assert "message" not in action
    assert action.get("needs_message") is True
    assert "in whatsapp" not in str(action)


def test_voice_note_with_content_keeps_contact_and_words():
    intent = _run(
        parse_proactive_command(
            "voice message Arya in WhatsApp about calling her in 10 minutes"
        )
    )

    assert intent["intent_type"] == "send_voice_note"
    action = intent["action"]
    assert action["contact"] == "arya"
    assert action["tts_text"] == "calling her in 10 minutes"


def test_voice_note_saying_phrasing():
    intent = _run(
        parse_proactive_command("send a voice note to amma on WhatsApp saying I will be late")
    )

    action = intent["action"]
    assert intent["intent_type"] == "send_voice_note"
    assert action["contact"] == "amma"
    assert action["tts_text"] == "i will be late"
    assert action.get("needs_message") is None


def test_voice_note_target_helper_handles_both_phrasings():
    assert _extract_voice_note_targets("send a voice message to arya in whatsapp") == ("arya", None)
    assert _extract_voice_note_targets(
        "voice message arya in whatsapp about calling her in 10 minutes"
    ) == ("arya", "calling her in 10 minutes")


# ─── the plain text send paths must stay untouched ──────────────────────────

def test_text_whatsapp_send_still_works():
    intent = _run(parse_proactive_command("send hai to dona on whatsapp"))

    assert intent["intent_type"] == "send_whatsapp"
    assert intent["action"]["contact"] == "dona"
    assert intent["action"]["message"] == "hai"


def test_sms_colon_body_still_works():
    intent = _run(parse_proactive_command("send an SMS to Ravi: reached home"))

    assert intent["intent_type"] == "send_sms"
    assert intent["action"]["contact"] == "ravi"
    assert intent["action"]["message"] == "reached home"


def test_message_to_contact_that_phrasing_still_works():
    intent = _run(
        parse_proactive_command("send a message to Arya that I will call her in 10 minutes")
    )

    assert intent["intent_type"] == "send_whatsapp"
    assert intent["action"]["contact"] == "arya"
    assert intent["action"]["message"] == "i will call her in 10 minutes"


# ─── pending-content follow-up completes the voice note ─────────────────────

def test_pending_voice_note_content_completes_the_action():
    """After ROSE asks "what should the voice message say?", the user's reply is
    injected as the spoken text — the app reads `tts_text ?? message`."""
    from api.chat import (
        _clear_pending_message,
        _resolve_pending_message_with_content,
        _set_pending_message,
    )

    user_id = "voice-note-pending-user"
    _clear_pending_message(user_id)
    intent_data = {
        "is_proactive": True,
        "intent_type": "send_voice_note",
        "trigger": {"type": "voice_command"},
        "action": {
            "type": "voice_note",
            "contact": "arya",
            "phone": "+919000000000",
            "needs_message": True,
        },
        "permissions_needed": ["contacts"],
        "_original_text": "voice message arya in whatsapp",
    }
    _set_pending_message(user_id, "arya", intent_data)

    completed = _resolve_pending_message_with_content(user_id, "call me back in 10 minutes")

    assert completed is not None
    action = completed["action"]
    assert action["contact"] == "arya"
    assert action["phone"] == "+919000000000"
    assert action.get("needs_message") is None
    assert (action.get("tts_text") or action.get("message")) == "call me back in 10 minutes"
    _clear_pending_message(user_id)


# ─── chat.py must ask for the missing number / words, never fire blind ──────

def _stub_proactive_chat(monkeypatch, phone: str | None):
    """Prewire api.chat so the proactive branch runs with no DB, no scheduler."""
    import types

    import models.database as database
    from api import chat as chat_mod

    broadcasts: list[dict] = []

    class _Engine:
        def create_rule(self, **kwargs):
            return 4242

    class _FakeSession:
        """Swallows the SSE persistence so the real rose.db is never touched."""

        def add(self, obj):
            pass

        async def get(self, model, pk):
            return None

        async def commit(self):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    async def _fake_broadcast(payload, target_user_id=None):
        broadcasts.append(payload)

    async def _fake_phone(user_id, name):
        return phone

    monkeypatch.setattr(chat_mod, "get_rule_engine", lambda: _Engine())
    monkeypatch.setattr(
        chat_mod, "manager", types.SimpleNamespace(broadcast=_fake_broadcast)
    )
    monkeypatch.setattr(chat_mod, "_resolve_contact_phone", _fake_phone)
    monkeypatch.setattr(database, "AsyncSessionLocal", lambda: _FakeSession())
    return chat_mod, broadcasts


def _stream_ctx(user_id: str, intent: dict) -> dict:
    """Minimal ctx for `_stream_reply_events` (no LLM / no real conversation)."""
    from datetime import datetime

    from models.database import Conversation, Message

    return {
        "user_id": user_id,
        "is_proactive": True,
        "proactive_intent": intent,
        "conv_id": "test-conv",
        "conv": Conversation,
        "user_msg": Message(
            id="test-msg",
            conversation_id="test-conv",
            role="user",
            content="voice note",
            created_at=datetime.utcnow(),
        ),
        "extracted_intent": None,
    }


def test_voice_note_with_number_and_words_is_broadcast(monkeypatch):
    chat_mod, broadcasts = _stub_proactive_chat(monkeypatch, "+919000000000")
    intent = _run(
        parse_proactive_command("send a voice note to Arya on WhatsApp saying I will be late")
    )

    reply = _run(
        chat_mod._generate_ai_response(
            {"user_id": "u-voice-ok", "is_proactive": True, "proactive_intent": intent}
        )
    )

    assert "voice note" in reply.lower()
    assert len(broadcasts) == 1
    payload = broadcasts[0]
    assert payload["intent_type"] == "send_voice_note"
    assert payload["action"]["phone"] == "+919000000000"
    assert payload["action"]["tts_text"] == "i will be late"


def test_voice_note_without_number_asks_instead_of_firing(monkeypatch):
    chat_mod, broadcasts = _stub_proactive_chat(monkeypatch, None)
    intent = _run(parse_proactive_command("send a voice message to Arya in WhatsApp"))

    reply = _run(
        chat_mod._generate_ai_response(
            {"user_id": "u-voice-nonum", "is_proactive": True, "proactive_intent": intent}
        )
    )

    assert "arya" in reply.lower()
    assert "number" in reply.lower()
    assert broadcasts == []  # nothing may reach the phone without a real number
    chat_mod._clear_pending_alias("u-voice-nonum")


def test_voice_note_without_words_asks_what_to_say(monkeypatch):
    chat_mod, broadcasts = _stub_proactive_chat(monkeypatch, "+919000000000")
    intent = _run(parse_proactive_command("send a voice note to Arya on WhatsApp"))

    reply = _run(
        chat_mod._generate_ai_response(
            {"user_id": "u-voice-nowords", "is_proactive": True, "proactive_intent": intent}
        )
    )

    assert "voice message" in reply.lower()
    assert broadcasts == []
    chat_mod._clear_pending_message("u-voice-nowords")


# ─── the streaming (SSE) path must behave identically ──────────────────────

def _stream_text(chat_mod, ctx) -> tuple[str, list[str]]:
    """Collect the token text a `_stream_reply_events` generator yields."""
    import json

    async def _collect():
        tokens: list[str] = []
        events: list[str] = []
        async for event in chat_mod._stream_reply_events(ctx, None):
            events.append(event)
            if event.startswith("data: "):
                payload = json.loads(event[len("data: "):].strip())
                if payload.get("type") == "token":
                    tokens.append(payload.get("text", ""))
        return "".join(tokens), events

    return _run(_collect())


def test_stream_voice_note_without_number_asks(monkeypatch):
    chat_mod, broadcasts = _stub_proactive_chat(monkeypatch, None)
    intent = _run(parse_proactive_command("send a voice message to Arya in WhatsApp"))

    text, _events = _stream_text(chat_mod, _stream_ctx("u-voice-stream", intent))

    assert "number" in text.lower()
    # The only thing the app may receive is the "I need the number" card — never
    # a dial/send action without a real phone.
    assert len(broadcasts) == 1
    assert broadcasts[0]["needs_phone"] is True
    assert not broadcasts[0]["action"].get("phone")
    chat_mod._clear_pending_alias("u-voice-stream")


def test_stream_voice_note_without_words_asks(monkeypatch):
    chat_mod, broadcasts = _stub_proactive_chat(monkeypatch, "+919000000000")
    intent = _run(parse_proactive_command("send a voice note to Arya on WhatsApp"))

    text, _events = _stream_text(chat_mod, _stream_ctx("u-voice-stream2", intent))

    assert "voice message" in text.lower()
    assert broadcasts == []
    chat_mod._clear_pending_message("u-voice-stream2")


def test_stream_voice_note_with_number_and_words_broadcasts(monkeypatch):
    chat_mod, broadcasts = _stub_proactive_chat(monkeypatch, "+919000000000")
    intent = _run(
        parse_proactive_command("send a voice note to Arya on WhatsApp saying I will be late")
    )

    text, _events = _stream_text(chat_mod, _stream_ctx("u-voice-stream3", intent))

    assert text  # ROSE always answers
    assert len(broadcasts) == 1
    payload = broadcasts[0]
    assert payload["action"]["phone"] == "+919000000000"
    assert payload["action"]["tts_text"] == "i will be late"
