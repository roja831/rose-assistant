"""
ROSE AI Call Relay — AI-Voiced SIM Call Backend

Flow:
  1. Flutter places SIM call to the contact via native ACTION_CALL.
  2. Flutter enables speakerphone + starts streaming audio FROM the call
     (other person's voice) to POST /api/modules/call-relay/audio.
  3. Backend transcribes the other person's speech → LLM → TTS → sends
     audio back as SSE or base64 JSON so Flutter plays it through speakerphone.
  4. Flutter listens for user barge-in; if user speaks during AI output, the
     AI yields instantly (same logic as the voice call screen).
  5. When the call ends, Flutter POSTs /api/modules/call-relay/end which saves
     a full transcript summary into the ROSE chat conversation.

Session state is held in-memory per call session (keyed by call_session_id).
"""
import asyncio
import base64
import json
import time
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

from api.auth import get_current_user
from models.database import User, Conversation, Message, get_db
from core.llm.provider_router import HybridLLMClient, route_stream as stream_chat
from core.stt.whisper_stt import transcribe_audio
from core.tts.kokoro_tts import synthesize_speech
from core.memory.memory_engine import build_system_prompt
from core.memory.conversation_buffer import (
    get_session, append_turn, get_history, set_system_prompt,
)

router = APIRouter()
_llm = HybridLLMClient()

# In-memory relay sessions  { call_session_id: RelaySession }
_relay_sessions: dict[str, dict] = {}
_SESSION_TTL = 3 * 3600  # 3 hours


class StartRelayRequest(BaseModel):
    contact_name: str
    contact_phone: str
    mission: str          # What the AI should say/accomplish on the call
    conversation_id: Optional[str] = None
    language: str = "en"


class AudioChunkRequest(BaseModel):
    call_session_id: str
    audio_b64: str       # base64-encoded WAV 16kHz mono PCM16


class EndRelayRequest(BaseModel):
    call_session_id: str
    reason: str = "completed"   # completed | user_ended | dropped


def _prune_sessions():
    now = time.time()
    stale = [k for k, v in _relay_sessions.items() if now - v.get('started_at', 0) > _SESSION_TTL]
    for k in stale:
        _relay_sessions.pop(k, None)


@router.post("/start")
async def start_relay(
    req: StartRelayRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Start an AI relay session for a SIM call.
    Returns call_session_id + the opening TTS script ROSE should say first.
    """
    _prune_sessions()
    session_id = str(uuid.uuid4())

    # Use/create a conversation for the call summary.
    conv_id = req.conversation_id or f"relay_{session_id}"

    # Build the relay system prompt.
    base_system = await build_system_prompt(user, db)
    relay_prompt = f"""{base_system}

--- AI RELAY CALL MODE ---
You are now on a LIVE phone call on behalf of {user.display_name or user.email}.
You are speaking to: {req.contact_name} ({req.contact_phone})
Your mission: {req.mission}

Rules:
- Speak naturally and conversationally as a polite human assistant.
- Keep responses SHORT (1-3 sentences max) — this is a live phone call.
- Complete the mission, then politely end the call.
- If asked who you are, say you are ROSE, an AI assistant for {user.display_name or user.email}.
- After you've completed the mission, say "Thank you, goodbye!" and the call will end.
"""

    # Generate the opening line
    opening_llm = await _llm.generate(
        f"Generate a short, natural opening sentence for a phone call. "
        f"Contact name: {req.contact_name}. Mission: {req.mission}. "
        f"Just the first sentence the AI should say when the call connects. No quotes."
    )
    opening_text = opening_llm.strip() if opening_llm else f"Hello {req.contact_name}, this is ROSE calling on behalf of {user.display_name or user.email}."

    # Synthesize opening TTS
    opening_audio_b64 = None
    try:
        audio_bytes = await synthesize_speech(opening_text)
        opening_audio_b64 = base64.b64encode(audio_bytes).decode()
    except Exception as e:
        logger.warning(f"[RELAY] TTS failed for opening: {e}")

    _relay_sessions[session_id] = {
        'started_at': time.time(),
        'user_id': user.id,
        'contact_name': req.contact_name,
        'contact_phone': req.contact_phone,
        'mission': req.mission,
        'conversation_id': conv_id,
        'system_prompt': relay_prompt,
        'transcript': [
            {'role': 'assistant', 'text': opening_text, 'time': datetime.utcnow().isoformat()},
        ],
        'turn_count': 0,
        'mission_complete': False,
    }

    set_system_prompt(conv_id, relay_prompt)

    logger.info(f"[RELAY] Session {session_id} started for {req.contact_name}")
    return {
        'call_session_id': session_id,
        'opening_text': opening_text,
        'opening_audio_b64': opening_audio_b64,
    }


@router.post("/audio")
async def relay_audio_turn(
    req: AudioChunkRequest,
    user: User = Depends(get_current_user),
):
    """
    Receive a chunk of the other person's speech audio.
    Transcribes → LLM → returns ROSE's reply as TTS audio.
    
    Response is JSON:
      { reply_text, reply_audio_b64, mission_complete }
    """
    session = _relay_sessions.get(req.call_session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Call session not found")
    if session['user_id'] != user.id:
        raise HTTPException(status_code=403, detail="Unauthorized")

    # Decode audio
    try:
        audio_bytes = base64.b64decode(req.audio_b64)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid base64 audio")

    # Transcribe other person's speech
    other_text = ""
    try:
        other_text = await transcribe_audio(audio_bytes)
        other_text = other_text.strip()
    except Exception as e:
        logger.warning(f"[RELAY] STT failed: {e}")

    if not other_text:
        return {'reply_text': '', 'reply_audio_b64': None, 'mission_complete': False}

    session['transcript'].append({
        'role': 'caller',
        'text': other_text,
        'time': datetime.utcnow().isoformat(),
    })
    session['turn_count'] += 1

    # Build conversation history for LLM
    history = []
    for turn in session['transcript'][-10:]:
        role = 'user' if turn['role'] == 'caller' else 'assistant'
        history.append({'role': role, 'content': turn['text']})

    # Generate ROSE's reply
    history_text = '\n'.join(f"{t['role'].upper()}: {t['content']}" for t in history[-6:])
    prompt = f"""{session['system_prompt']}

Recent conversation:
{history_text}

CALLER: {other_text}

Reply in 1-3 sentences maximum. If the mission is complete, end with "Thank you, goodbye!" exactly."""

    reply_text = ""
    try:
        reply_text = await _llm.generate(prompt)
        reply_text = reply_text.strip()
    except Exception as e:
        logger.warning(f"[RELAY] LLM failed: {e}")
        reply_text = "I'm sorry, could you repeat that?"

    session['transcript'].append({
        'role': 'assistant',
        'text': reply_text,
        'time': datetime.utcnow().isoformat(),
    })

    # Detect mission completion
    mission_complete = (
        'thank you, goodbye' in reply_text.lower()
        or 'goodbye' in reply_text.lower()[-30:]
        or session['turn_count'] >= 20
    )
    session['mission_complete'] = mission_complete

    # Synthesize reply TTS
    reply_audio_b64 = None
    try:
        audio_bytes = await synthesize_speech(reply_text)
        reply_audio_b64 = base64.b64encode(audio_bytes).decode()
    except Exception as e:
        logger.warning(f"[RELAY] TTS reply failed: {e}")

    return {
        'reply_text': reply_text,
        'reply_audio_b64': reply_audio_b64,
        'mission_complete': mission_complete,
    }


@router.post("/end")
async def end_relay(
    req: EndRelayRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    End the relay session. Generates a call summary and saves it to the ROSE chat.
    """
    session = _relay_sessions.pop(req.call_session_id, None)
    if not session:
        return {'status': 'not_found'}
    if session['user_id'] != user.id:
        raise HTTPException(status_code=403, detail="Unauthorized")

    transcript_text = '\n'.join(
        f"{t['role'].upper()} [{t['time']}]: {t['text']}"
        for t in session['transcript']
    )

    # Generate call summary
    summary = ""
    try:
        summary = await _llm.generate(
            f"Summarize this phone call transcript concisely in 2-4 bullet points:\n\n{transcript_text}\n\nSummary:"
        )
        summary = summary.strip()
    except Exception:
        summary = f"Call to {session['contact_name']} completed."

    summary_message = (
        f"📞 **AI Relay Call Summary** — {session['contact_name']} ({session['contact_phone']})\n\n"
        f"**Mission:** {session['mission']}\n\n"
        f"**Summary:**\n{summary}\n\n"
        f"**Status:** {'✅ Mission Complete' if session.get('mission_complete') else '⚠️ ' + req.reason.title()}\n"
        f"**Turns:** {session['turn_count']}"
    )

    # Save to chat conversation
    conv_id = session['conversation_id']
    try:
        result = await db.execute(
            select(Conversation).where(Conversation.id == conv_id)
        )
        conv = result.scalar_one_or_none()

        if not conv:
            conv = Conversation(
                id=conv_id,
                user_id=user.id,
                title=f"Call to {session['contact_name']}",
            )
            db.add(conv)

        msg = Message(
            id=str(uuid.uuid4()),
            conversation_id=conv_id,
            role='assistant',
            content=summary_message,
        )
        db.add(msg)
        await db.commit()
    except Exception as e:
        logger.warning(f"[RELAY] Failed to save call summary: {e}")

    # Notify Flutter via WebSocket so the chat screen refreshes.
    try:
        from api.websocket import manager
        await manager.broadcast(
            {
                'type': 'ai_call_summary',
                'call_session_id': req.call_session_id,
                'contact_name': session['contact_name'],
                'summary': summary_message,
                'conversation_id': conv_id,
            },
            target_user_id=user.id,
        )
    except Exception:
        pass

    logger.info(f"[RELAY] Session {req.call_session_id} ended: {req.reason}")
    return {
        'status': 'ended',
        'summary': summary_message,
        'conversation_id': conv_id,
        'turns': session['turn_count'],
    }


@router.get("/status/{call_session_id}")
async def get_relay_status(
    call_session_id: str,
    user: User = Depends(get_current_user),
):
    """Check if a relay session is still alive."""
    session = _relay_sessions.get(call_session_id)
    if not session:
        return {'active': False}
    if session['user_id'] != user.id:
        raise HTTPException(status_code=403, detail="Unauthorized")
    return {
        'active': True,
        'contact_name': session['contact_name'],
        'turn_count': session['turn_count'],
        'mission_complete': session.get('mission_complete', False),
    }
