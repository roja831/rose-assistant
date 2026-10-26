"""
Voice Call Backend — Fast, context-aware, user-priority voice interactions.
"""
import uuid
import os
import asyncio

_bg_tasks = set()
def _fire_and_forget(coro):
    task = asyncio.create_task(coro)
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)
    return task
from datetime import datetime
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, func, or_, and_
from loguru import logger

from models.database import get_db, User, Conversation, Message
from api.auth import get_current_user
from core.llm.provider_router import HybridLLMClient, route_stream as stream_chat
from core.memory.memory_engine import build_system_prompt
from core.memory.semantic_engine import (
    extract_and_verify_memories,
    extract_structured,
    fetch_relevant_memories,
    format_memory_block,
)
from core.memory.conversation_buffer import (
    get_session,
    append_turn,
    get_history,
    set_system_prompt,
    get_system_prompt,
    clear_session,
)
from core.stt.whisper_stt import transcribe_audio
from core.tts.kokoro_tts import synthesize_speech
from fastapi.responses import StreamingResponse
import json as _json

from core.extractor.unified_extractor import extract_and_classify_all
from core.stt.vad_engine import vad_engine
from core.memory.topic_merger import detect_and_merge
import time

router = APIRouter()
_llm = HybridLLMClient()

_ts = lambda: datetime.now().strftime("%H:%M:%S.%f")[:-3]


class VoiceMessageRequest(BaseModel):
    conversation_id: str
    text: str


class SaveCallRequest(BaseModel):
    conversation_id: str
    transcript: str


class ProactiveContextRequest(BaseModel):
    conversation_id: str


class VoiceAudioTurnRequest(BaseModel):
    """One full-duplex turn: base64 WAV audio instead of pre-transcribed text."""
    conversation_id: str
    audio: str  # base64-encoded WAV (16 kHz, mono, PCM16)
    vision_frame: str | None = None  # Optional base64-encoded JPG from the camera


# ─── Helpers ──────────────────────────────────────────────────────────────────

async def _get_recent_messages(db: AsyncSession, conversation_id: str, limit: int = 50) -> list[Message]:
    """Fetch recent messages from a conversation."""
    try:
        result = await db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(desc(Message.created_at))
            .limit(limit)
        )
        messages = result.scalars().all()
        return list(reversed(messages))
    except Exception:
        return []


def _build_history_context(messages: list[Message]) -> str:
    """Build a context string from conversation history."""
    if not messages:
        return "\n\n(No previous conversation history)\n"

    lines = ["\n\n━━━ CONVERSATION HISTORY (in this call and before) ━━━"]
    for msg in messages:
        role = "User" if msg.role == "user" else "Assistant"
        content = msg.content[:500] + "..." if len(msg.content) > 500 else msg.content
        lines.append(f"[{role}]: {content}")

    return "\n".join(lines)


# ─── STT / TTS ──────────────────────────────────────────────────────────────

@router.post("/stt")
async def speech_to_text(
    request: Request,
    user: User = Depends(get_current_user),
):
    """Convert audio to text using local Whisper.

    Accepts either:
    - JSON body with base64 encoded audio (key: 'audio')
    - multipart file upload (key: 'audio')

    Used both for chat voice-messages and for LIVE partial transcripts in the
    voice-call screen (the call itself uses /stream-turn, which transcribes
    server-side and streams the LLM reply in one request).
    """
    import base64
    from fastapi import HTTPException

    content_type = request.headers.get("content-type", "").lower()

    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            audio_file = form.get("audio")
            if audio_file is None:
                raise HTTPException(status_code=400, detail="No audio file provided")
            audio_bytes = await audio_file.read()
        elif "application/json" in content_type:
            body = await request.json()
            raw = body.get("audio")
            if not raw:
                raise HTTPException(status_code=400, detail="No audio data provided")
            audio_bytes = base64.b64decode(raw)
        else:
            raise HTTPException(status_code=415, detail="Unsupported content type")

        text = await transcribe_audio(audio_bytes)
        return {"text": text}
    except HTTPException:
        raise
    except Exception as e:
        from loguru import logger
        logger.error(f"STT error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/tts")
async def text_to_speech(
    data: dict,
    user: User = Depends(get_current_user),
):
    """Convert text to natural speech using Kokoro TTS."""
    text = data.get("text", "")
    voice_id = data.get("voice_id", user.voice_id or "kokoro_en_us_1")
    speed = data.get("speed", user.voice_speed or 1.0)

    audio_path = await synthesize_speech(text, voice_id=voice_id, speed=speed)
    filename = os.path.basename(audio_path)
    return {"audio_url": f"/static/audio/{filename}"}


# ─── Call Initiation ────────────────────────────────────────────────────────

@router.post("/start-call")
async def start_call_prep(
    req: ProactiveContextRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Called when user CLICK the voice call button.
    This starts AI thinking EARLY so the intro is ready when user expects it.
    
    Returns immediately - the actual intro generation happens async.
    """
    from loguru import logger
    logger.info(f"[VOICE CALL] User {user.username} clicked call button - starting AI thinking")

    # Fresh per-call context: drop any history/prompt cached from a previous call.
    from core.llm.provider_router import reset_provider_health
    reset_provider_health()
    clear_session(req.conversation_id)

    system_prompt = await build_system_prompt(user, db)
    recent_messages = await _get_recent_messages(db, req.conversation_id, limit=50)
    history_context = _build_history_context(recent_messages)
    relevant_mems = await fetch_relevant_memories(db, user.id, None, limit=20)
    mem_block = format_memory_block(relevant_mems)
    user_name = user.user_nickname or user.full_name or "there"
    ai_name = user.ai_name or "Rose"

    prompt = f"""You are {ai_name}, preparing to start a voice call with {user_name}.

Generate a warm, natural greeting (1-2 sentences) that:
- Acknowledges the call naturally
- Feels like talking to a friend who knows you
- Does NOT list tasks, facts, or reminders unless explicitly discussed
- Is personal and context-aware based on the history below

Remember: You know {user_name} only through their past messages. Be warm but honest about what you know."""

    guard = """
CRITICAL RULES FOR CALL OPENING:
- 1-2 warm sentences only. This is a greeting, not a status report.
- Only mention things that appear in CONVERSATION HISTORY or MEMORIES below.
- If nothing specific was discussed, just say a friendly hello.
- NEVER invent tasks, appointments, birthdays, medications, or personal facts.
- NEVER say "happy birthday" or acknowledge any birthday unless explicitly in the history.
- Be conversational, not robotic."""

    # Fire and forget - intro will be fetched separately via /call-intro
    async def _prepare_intro():
        try:
            intro = await _llm.chat(
                messages=[{"role": "user", "content": prompt}],
                system=system_prompt + history_context + f"\n\nMEMORIES:\n{mem_block}\n" + guard,
            )
            logger.info(f"[VOICE CALL] Intro prepared: {intro[:80]}...")
            # Store for retrieval
            from models.database import AsyncSessionLocal
            async with AsyncSessionLocal() as temp_db:
                # Save intro as a temp message for context
                pass
        except Exception as e:
            logger.error(f"[VOICE CALL] Intro prep failed: {e}")

    _fire_and_forget(_prepare_intro())

    return {"status": "thinking", "conversation_id": req.conversation_id}


@router.get("/call-intro")
async def get_call_intro(
    conversation_id: str,
    briefing: bool = False,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Get the call intro. Called after /start-call to get the actual intro message.

    When briefing=true (daily briefing call), ROSE opens with a task walkthrough
    instead of a generic greeting, listing pending items by due date/time.
    """
    from loguru import logger

    # Fresh per-call in-RAM context so the streaming turns below start clean.
    clear_session(conversation_id)

    system_prompt = await build_system_prompt(user, db)
    recent_messages = await _get_recent_messages(db, conversation_id, limit=50)
    history_context = _build_history_context(recent_messages)
    relevant_mems = await fetch_relevant_memories(db, user.id, None, limit=20)
    mem_block = format_memory_block(relevant_mems)
    user_name = user.user_nickname or user.full_name or "there"
    ai_name = user.ai_name or "Rose"

    if briefing:
        # Briefing mode: pull pending tasks, reminders, and daily habits/routines
        from sqlalchemy import select, asc
        from models.database import Task, Reminder, Medication, Habit, TimelineEvent
        from zoneinfo import ZoneInfo
        user_tz = ZoneInfo(getattr(user, "timezone", None) or "Asia/Kolkata")

        def _to_local_time(dt_val: _dt | None, fmt: str = '%I:%M %p') -> str:
            if not dt_val:
                return ""
            if dt_val.tzinfo is None:
                dt_utc = dt_val.replace(tzinfo=_tz.utc)
            else:
                dt_utc = dt_val.astimezone(_tz.utc)
            return dt_utc.astimezone(user_tz).strftime(fmt)

        # Collect all pending tasks due today or overdue
        tasks_res = await db.execute(
            select(Task)
            .where(Task.user_id == user.id, Task.status != "completed")
            .order_by(asc(Task.deadline))
            .limit(10)
        )
        pending_tasks = tasks_res.scalars().all()

        # Also grab today's reminders
        reminders_res = await db.execute(
            select(Reminder)
            .where(Reminder.user_id == user.id, Reminder.status != "completed")
            .order_by(asc(Reminder.time))
            .limit(5)
        )
        reminders = reminders_res.scalars().all()

        # Grab today's active habits and routines
        habits_res = await db.execute(
            select(Habit).where(Habit.user_id == user.id, Habit.is_active == True)
        )
        habits = habits_res.scalars().all()

        routines_res = await db.execute(
            select(TimelineEvent).where(
                TimelineEvent.user_id == user.id,
                TimelineEvent.type == "routine",
                TimelineEvent.status != "cancelled",
            )
        )
        routines = routines_res.scalars().all()

        task_lines = []
        for t in pending_tasks:
            due = ""
            if t.deadline:
                try:
                    due = f" — due {_to_local_time(t.deadline, '%a %b %d')}"
                except Exception:
                    due = ""
            task_lines.append(f"- {t.title}{due}")

        rem_lines = []
        for r in reminders:
            at = ""
            if r.time:
                try:
                    at = f" at {_to_local_time(r.time)}"
                except Exception:
                    at = ""
            rem_lines.append(f"- {r.title}{at}")

        habit_lines = []
        for h in habits:
            h_time_str = ""
            if h.time:
                try:
                    hr, mn = map(int, h.time.split(":"))
                    h_time_str = f" at {_dt(2000, 1, 1, hr, mn).strftime('%I:%M %p')}"
                except Exception:
                    h_time_str = f" at {h.time}"
            habit_lines.append(f"- {h.title}{h_time_str}")

        for rt in routines:
            if not any(h.title.lower() == rt.title.lower() for h in habits):
                rt_time_str = f" at {_to_local_time(rt.start_time)}" if rt.start_time else ""
                habit_lines.append(f"- {rt.title}{rt_time_str}")

        tasks_str = "\n".join(task_lines) if task_lines else "No pending tasks."
        rems_str = "\n".join(rem_lines) if rem_lines else "No reminders."
        habits_str = "\n".join(habit_lines) if habit_lines else "No scheduled habits or routines."

        briefing_prompt = (
            f"You are {ai_name} calling {user_name} for their daily briefing.\n"
            f"Here are their pending tasks:\n{tasks_str}\n\n"
            f"Active reminders:\n{rems_str}\n\n"
            f"Scheduled habits and routines for today:\n{habits_str}\n\n"
            f"RULES:\n"
            f"- Greet them warmly and provide a concise, pleasant summary of today's schedule (tasks, reminders, and habits/routines).\n"
            f"- Speak naturally, as if on a phone call. No markdown, no bullet points.\n"
            f"- Mention reminder or routine times accurately.\n"
            f"- After reading, ask: 'Is there anything you would like to mark as done or update?'\n"
            f"- Keep the briefing under 5 sentences.\n"
            f"- If there are no items say: 'You are completely caught up today! Anything new you would like to add?'"
        )
        intro = await _llm.chat(
            messages=[{"role": "user", "content": briefing_prompt}],
            system=system_prompt,
        )
        logger.info(f"[VOICE CALL] Briefing intro: {intro[:100]}...")
    else:
        guard = """
CRITICAL RULES:
- 1-2 warm sentences only. No status reports.
- Only mention things explicitly in CONVERSATION HISTORY or MEMORIES.
- If nothing relevant, just say a friendly hello.
- NEVER invent personal facts, birthdays, or appointments.
- Be conversational, like talking to a friend."""

        intro = await _llm.chat(
            messages=[{
                "role": "user",
                "content": f"Say hello to {user_name}. Keep it brief, warm, and natural.",
            }],
            system=system_prompt + history_context + f"\n\nMEMORIES:\n{mem_block}\n" + guard,
        )

    logger.info(f"[VOICE CALL] Intro: {intro[:80]}...")
    print(f"\n\033[92m[ROSE VOICE]: {intro}\033[0m\n")
    return {"intro": intro}


@router.post("/trigger-briefing-call")
async def trigger_briefing_call(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Trigger an incoming briefing call to the user right now.
    Called by the APScheduler daily job or by the user saying 'call me now'.

    Pushes an `incoming_call` WebSocket event with briefing=True so the
    Flutter app shows the ringing screen; when the user accepts, the voice
    call opens in briefing mode.
    """
    from api.websocket import manager

    logger.info(f"[BRIEFING CALL] Triggering briefing call for {user.username}")
    await manager.broadcast(
        {
            "type": "incoming_call",
            "title": "ROSE Daily Check-in",
            "briefing": True,
            "call_type": "check_in",
            "channel": "call",
            "auto_open_voice": False,  # Ring first, open call on accept
        },
        target_user_id=user.id,
    )
    return {"ok": True}


# ─── In-memory conversation helpers (low-latency, no per-turn DB re-fetch) ────

async def _bg_extract(text: str, user_id: str, message_id: str | None = None):
    """Fire-and-forget memory learning per voice turn (never blocks the reply).

    IMPORTANT: During a voice call, we ONLY extract long-term memories (personal
    facts, preferences, relationships) per turn. Structured module data (tasks,
    medications, bills, inventory, timeline events) is extracted ONLY after the
    call ends from the complete transcript via /save-call.

    This prevents false positives — the user may be mid-sentence, speaking
    context that doesn't represent an actual intent to create a task or medication.
    """
    from loguru import logger

    # Long-term memory only: personal facts, preferences, relationships
    try:
        from core.memory.memory_pipeline import process_memory
        from models.database import AsyncSessionLocal
        async with AsyncSessionLocal() as _s:
            report = await process_memory(user_id, text, _s, source="voice_call")
            await _s.commit()
            if report.get("fact"):
                logger.info(f"[VOICE CALL] background memory saved: {report}")
    except Exception as e:  # noqa: BLE001
        logger.debug(f"[VOICE CALL] memory pipeline skipped (non-fatal): {e}")


async def _seed_history_if_needed(db, conversation_id: str, limit: int = 20):
    """Load recent DB messages into the in-RAM buffer once per call."""
    if get_session(conversation_id).history:
        return
    try:
        result = await db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(desc(Message.created_at))
            .limit(limit)
        )
        for m in reversed(result.scalars().all()):
            if m.role in ("user", "assistant"):
                append_turn(conversation_id, m.role, m.content)
    except Exception:
        pass


async def _voice_system_prompt(user, db, conversation_id: str, text: str) -> str:
    """Build (and cache for the call) the voice-call system prompt.

    Caching means we don't re-run the heavy memory/task DB queries on every
    turn — only the first turn of the call pays that cost. Subsequent turns
    read the prompt straight from RAM (avoids 1-3s of DB queries per turn).
    """
    cached = get_system_prompt(conversation_id)
    if cached is not None:
        # Fast path: already built — skip all DB/LLM calls for this turn
        return cached

    # Slow path (first turn only): build the full context
    from core.context.live_context import get_live_weather, is_weather_question, live_context_block
    from core.context.situational_awareness import situation_prompt_blocks
    live_block = ""
    if is_weather_question(text):
        live_block = live_context_block(await get_live_weather(user.location))

    awareness_block = await situation_prompt_blocks(user, db, text)

    # Long-term memory (relevant facts + relevant active tasks) so a voice turn
    # can answer "where is my office?" and use what the user told ROSE before.
    from core.memory.quick_context import build_quick_context
    quick_block = await build_quick_context(db, user.id, text)

    system_prompt = await build_system_prompt(
        user, db, extra_context=live_block, situation_block=awareness_block,
        quick_memory_block=quick_block,
    )
    relevant_mems = await fetch_relevant_memories(db, user.id, text, limit=20)
    mem_block = format_memory_block(relevant_mems)

    system_instruction = system_prompt + (
        f"\n\nMEMORIES:\n{mem_block}\n"
        "\n━━━ VOICE CALL MODE ━━━\n"
        "You are currently in a live, real-time voice call with the user. You can hear the user, and the user can hear you speak. Never claim you are just a text-based AI.\n"
        "CRITICAL RULES — FOLLOW EXACTLY:\n"
        "1. Speak in 1-2 SHORT sentences. No exceptions.\n"
        "2. NEVER use markdown, bullet points, numbered lists, or headings.\n"
        "3. Use only plain words and punctuation (periods, commas, question marks).\n"
        "4. Write like natural spoken conversation, not an article.\n"
        "5. End with a question to invite the next response, OR stop after one clear point.\n"
        "6. NEVER invent facts, names, dates, tasks, or appointments.\n"
        "   Only mention things from MEMORIES or conversation history.\n"
        "7. If you don't know something, say so honestly.\n"
        "8. If asked the date, day or time, read it from the CURRENT DATE & TIME section.\n"
        "BAD example: 'Cloud computing offers several key benefits: cost efficiency, scalability, and flexibility.'\n"
        "GOOD example: 'Cloud computing helps you save money and scale easily. What would you like to explore?'\n"
    )
    set_system_prompt(conversation_id, system_instruction)
    return system_instruction


def _format_voice_read_reply(success: dict) -> str:
    """Natural, concise 1-2 sentence voice reply for a database read query."""
    module = (success.get("module") or "").lower()
    data = success.get("data")
    if not isinstance(data, list) or not data:
        if module == "medication":
            return "You don't have any medications scheduled right now."
        elif module == "task":
            return "You have no pending tasks right now."
        elif module == "bill":
            return "You don't have any upcoming bills due."
        elif module == "expense":
            return "I couldn't find any recent expenses recorded."
        elif module == "inventory":
            return "Your shopping list has no items right now."
        return success.get("message") or "You don't have any items recorded right now."

    if module == "medication":
        names = [it.get("name") for it in data if it.get("name")]
        if not names:
            return "You don't have any medications scheduled right now."
        if len(names) == 1:
            return f"You have one medication scheduled: {names[0]}."
        elif len(names) == 2:
            return f"You have two medications scheduled: {names[0]} and {names[1]}."
        else:
            return f"You have {len(names)} medications scheduled: {', '.join(names[:-1])}, and {names[-1]}."

    elif module == "task":
        titles = [it.get("title") or it.get("name") for it in data if it.get("title") or it.get("name")]
        if not titles:
            return "You have no pending tasks right now."
        if len(titles) == 1:
            return f"You have one pending task: {titles[0]}."
        return f"You have {len(titles)} pending tasks: {', '.join(titles[:3])}{', and more' if len(titles) > 3 else ''}."

    elif module == "bill":
        names = [f"{it.get('name')}" for it in data if it.get("name")]
        if not names:
            return "You have no upcoming bills due."
        return f"You have {len(names)} bills due: {', '.join(names[:3])}."

    elif module == "inventory":
        items = [it.get("name") for it in data if it.get("name")]
        if not items:
            return "Your shopping list is currently clear."
        return f"Here are the items to buy: {', '.join(items[:5])}."

    elif module == "calendar":
        titles = [it.get("title") for it in data if it.get("title")]
        if not titles:
            return "You don't have any upcoming events on your calendar."
        return f"You have {len(titles)} upcoming events: {', '.join(titles[:3])}."

    return success.get("message") or f"Found {len(data)} items in your records."


def _sse(payload: dict) -> str:
    return f"data: {_json.dumps(payload)}\n\n"


def _sse_headers() -> dict:
    return {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


async def _stream_turn_events(
    conversation_id: str,
    text: str,
    system_instruction: str,
    history: list,
):
    """Stream one assistant turn as SSE `token` events + a final `done` event.

    Stores the assistant reply in the in-RAM buffer so the next turn continues
    naturally. The client may disconnect at any moment (barge-in); the
    StreamingResponse will then close this generator and nothing is persisted
    beyond the in-RAM buffer.
    """
    full: list[str] = []
    async for delta in stream_chat(
        history=history,
        user_message=text,
        is_voice=True,
        system=system_instruction,
    ):
        full.append(delta)
        yield _sse({"type": "token", "text": delta})

    reply = "".join(full).strip()
    if reply:
        append_turn(conversation_id, "assistant", reply)
        print(f"\n\033[92m[ROSE VOICE]: {reply}\033[0m\n")
        yield _sse({"type": "done", "text": reply})


@router.post("/stream-message")
async def stream_message(
    req: VoiceMessageRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Streaming voice reply (Server-Sent Events) — text input variant.

    Streams LLM tokens as they are generated so the client can begin TTS as
    soon as the first sentence is ready, instead of waiting for the full
    response. Conversation history is kept in RAM for speed. If the client
    disconnects (e.g. the user barges in), the generator is closed and we do
    NOT store the partial answer.
    """
    from loguru import logger

    logger.info(f"[VOICE CALL] USER (stream): {req.text}")
    print(f"\n\033[96m[USER VOICE]: {req.text}\033[0m\n")

    # ── Instant Traffic Analysis & Persistent Place Memory in Voice ──
    from core.services.traffic_service import handle_traffic_interaction
    traffic_res = await handle_traffic_interaction(
        text=req.text,
        user_id=user.id,
        user_location_hint=user.location,
        db=db,
    )
    if traffic_res:
        voice_reply = traffic_res["say"]
        append_turn(req.conversation_id, "user", req.text)
        append_turn(req.conversation_id, "assistant", voice_reply)
        async def _traffic_gen():
            yield _sse({"type": "token", "text": voice_reply})
            yield _sse({"type": "done", "text": voice_reply})
        return StreamingResponse(_traffic_gen(), media_type="text/event-stream", headers=_sse_headers())

    await _seed_history_if_needed(db, req.conversation_id)
    system_instruction = await _voice_system_prompt(user, db, req.conversation_id, req.text)
    history = get_history(req.conversation_id, limit=20)

    _fire_and_forget(_bg_extract(req.text, user.id))
    append_turn(req.conversation_id, "user", req.text)

    return StreamingResponse(
        _stream_turn_events(req.conversation_id, req.text, system_instruction, history),
        media_type="text/event-stream",
        headers=_sse_headers(),
    )


@router.post("/stream-turn")
async def stream_voice_turn(
    req: VoiceAudioTurnRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """FULL-DUPLEX voice turn — audio in, streamed reply out (SSE).

    This is the single request the voice-call screen uses for one user turn:

    1. Transcribe the uploaded WAV with Whisper (server-side).
    2. Emit `stt` with the authoritative user transcript.
    3. Stream the LLM reply as `token` events (client starts TTS on the first
       sentence) and finish with a `done` event carrying the full reply.

    One round-trip instead of two (STT then LLM) = the smallest possible
    delay between the user stopping and ROSE starting to speak.

    Events: {"type":"stt","text":…} → {"type":"token","text":…} → {"type":"done","text":…}
    """
    import base64

    t0 = datetime.now()
    logger.info(f"[{_ts()}] [VOICE] [stream-turn] START — conversation={req.conversation_id}, user={user.username}")

    async def event_gen():
        t_start = datetime.now()
        text = ""
        try:
            audio_bytes = base64.b64decode(req.audio)
            
            # Trim silence using server-side VAD
            audio_bytes = vad_engine.trim_silence(audio_bytes)
            
            logger.info(f"[{_ts()}] [VOICE] [stream-turn] STT: decoding {len(audio_bytes)} bytes...")
            text = (await transcribe_audio(audio_bytes)).strip()
            t_stt = datetime.now()
            logger.info(f"[{_ts()}] [VOICE] [stream-turn] STT done ({(t_stt-t_start).total_seconds():.3f}s): \"{text}\"")
        except Exception as e:
            t_stt = datetime.now()
            logger.warning(f"[{_ts()}] [VOICE] [stream-turn] STT failed after {(t_stt-t_start).total_seconds():.3f}s: {e}")

        if not text:
            yield _sse({
                "type": "error",
                "text": "I didn't quite catch that. Could you say it again?",
            })
            return

        yield _sse({"type": "stt", "text": text})
        
        if req.vision_frame:
            logger.info(f"[{_ts()}] [VOICE] [stream-turn] Processing vision frame locally with gemma3:4b...")
            try:
                from core.llm.llm_client import get_ollama_client
                client = get_ollama_client()
                vision_resp = await client.chat(
                    model="gemma3:4b",
                    messages=[{
                        "role": "user",
                        "content": "Briefly describe what you see in this image in one short sentence.",
                        "images": [req.vision_frame]
                    }]
                )
                desc = vision_resp.get("message", {}).get("content", "").strip()
                if desc:
                    text += f"\n\n[System Note: The user's live camera is currently pointing at: {desc}]"
                    logger.info(f"[{_ts()}] [VOICE] [stream-turn] Vision description injected: {desc}")
            except Exception as e:
                logger.warning(f"[{_ts()}] [VOICE] [stream-turn] Vision processing failed: {e}")

        logger.info(f"[{_ts()}] [VOICE] [stream-turn] USER TEXT: {text}")
        logger.info(f"\n========================================\n[USER MESSAGE (VOICE stream-turn)]: {text}\n========================================\n")

        # Apply topic merging for split utterances
        session = get_session(req.conversation_id)
        final_text, was_merged, new_topic, new_context = detect_and_merge(
            text, 
            session.pending_topic, 
            session.pending_context, 
            session.last_topic_timestamp
        )
        session.pending_topic = new_topic
        session.pending_context = new_context
        if new_topic:
            session.last_topic_timestamp = time.time()
            
        if not final_text:
            logger.info(f"[{_ts()}] [VOICE] [stream-turn] Incomplete utterance detected. Waiting for more.")
            yield _sse({"type": "stt", "text": text + " ..."})
            yield _sse({"type": "done", "text": ""})
            return
            
        text = final_text
        logger.info(f"\n========================================\n[USER MESSAGE (VOICE CALL)]: {text}\n========================================\n")

        # ── Instant Traffic Analysis & Persistent Place Memory in Voice Call ──
        from core.services.traffic_service import handle_traffic_interaction
        traffic_res = await handle_traffic_interaction(
            text=text,
            user_id=user.id,
            user_location_hint=user.location,
            db=db,
        )
        if traffic_res:
            voice_reply = traffic_res["say"]
            logger.info(f"\n========================================\n[AI RESPONSE (VOICE CALL TRAFFIC)]: {voice_reply}\n========================================\n")
            append_turn(req.conversation_id, "user", text)
            append_turn(req.conversation_id, "assistant", voice_reply)
            yield _sse({"type": "token", "text": voice_reply})
            yield _sse({"type": "done", "text": voice_reply})
            return

        # ── Instant authoritative READ query (e.g. "what are my medications?") ──
        from app.intelligence.orchestrator import detect_read_query, detect_write_command, understand
        from core.services.domain_services import process_actions
        _read_plan = detect_read_query(text)
        if _read_plan:
            read_res = await process_actions([_read_plan], user.id, db, raw_user_text=text)
            read_successes = read_res.get("success", [])
            if read_successes:
                voice_reply = _format_voice_read_reply(read_successes[0])
                logger.info(f"\n========================================\n[AI RESPONSE (VOICE CALL READ)]: {voice_reply}\n========================================\n")
                append_turn(req.conversation_id, "user", text)
                append_turn(req.conversation_id, "assistant", voice_reply)
                yield _sse({"type": "token", "text": voice_reply})
                yield _sse({"type": "done", "text": voice_reply})
                return

        # ── Authoritative WRITE / DELETE / CREATE command (e.g. tasks, habits, medications, expenses, bills, inventory) ──
        _write_plan = detect_write_command(text)
        if _write_plan:
            plans = _write_plan if isinstance(_write_plan, list) else [_write_plan]
            write_res = await process_actions(plans, user.id, db, raw_user_text=text)
            await db.commit()
            set_system_prompt(req.conversation_id, None)
            write_successes = write_res.get("success", [])
            if write_successes:
                msgs = [s.get("message") for s in write_successes if s.get("message")]
                voice_reply = " ".join(msgs) if msgs else "I've updated that for you."
                logger.info(f"\n========================================\n[AI RESPONSE (VOICE CALL WRITE)]: {voice_reply}\n========================================\n")
                append_turn(req.conversation_id, "user", text)
                append_turn(req.conversation_id, "assistant", voice_reply)
                yield _sse({"type": "token", "text": voice_reply})
                yield _sse({"type": "done", "text": voice_reply})
                return

        # ── Full Semantic Intelligence Pipeline (for natural language multi-turn & conversational tasks/habits) ──
        try:
            semantic_actions = await understand(user.id, req.conversation_id, text, db)
            if semantic_actions and any(a.get("status") == "READY" for a in semantic_actions):
                act_res = await process_actions(semantic_actions, user.id, db, raw_user_text=text)
                await db.commit()
                set_system_prompt(req.conversation_id, None)
                act_successes = act_res.get("success", [])
                if act_successes:
                    msgs = [s.get("message") for s in act_successes if s.get("message")]
                    voice_reply = " ".join(msgs) if msgs else "All set! I've taken care of that for you."
                    logger.info(f"\n========================================\n[AI RESPONSE (VOICE CALL SEMANTIC)]: {voice_reply}\n========================================\n")
                    append_turn(req.conversation_id, "user", text)
                    append_turn(req.conversation_id, "assistant", voice_reply)
                    yield _sse({"type": "token", "text": voice_reply})
                    yield _sse({"type": "done", "text": voice_reply})
                    return
        except Exception as e:
            logger.warning(f"[VOICE CALL] Semantic understand error (falling back to chat LLM): {e}")

        await _seed_history_if_needed(db, req.conversation_id)
        system_instruction = await _voice_system_prompt(user, db, req.conversation_id, text)
        history = get_history(req.conversation_id, limit=20)

        _fire_and_forget(_bg_extract(text, user.id))
        append_turn(req.conversation_id, "user", text)

        t_llm_start = datetime.now()
        logger.info(f"[{_ts()}] [VOICE] [stream-turn] LLM streaming start...")

        reply_parts = []
        async for event in _stream_turn_events(
            req.conversation_id, text, system_instruction, history
        ):
            yield event
            if event.startswith("data: "):
                import json
                try:
                    d = json.loads(event[6:])
                    if d.get("type") == "token":
                        reply_parts.append(d.get("text", ""))
                except Exception:
                    pass

        t_done = datetime.now()
        full_reply = "".join(reply_parts)
        ai_name = user.ai_name or "Rose"
        logger.info(f"[{_ts()}] [VOICE] [stream-turn] AI DONE ({(t_done-t_llm_start).total_seconds():.3f}s): {full_reply[:100]}")
        logger.info(f"\n========================================\n[AI RESPONSE (VOICE stream-turn)]: {full_reply}\n========================================\n")

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers=_sse_headers(),
    )


@router.post("/message")
async def voice_message(
    req: VoiceMessageRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Non-streaming voice reply (kept for backwards compatibility).

    Uses the same in-RAM history + cached system prompt as /stream-message so
    it stays fast; the Flutter app now prefers /stream-message.
    """
    import json

    logger.info(f"[{_ts()}] [VOICE] [message] USER ({user.username}): {req.text}")

    # ── Instant Traffic Analysis & Persistent Place Memory in Voice ──
    from core.services.traffic_service import handle_traffic_interaction
    traffic_res = await handle_traffic_interaction(
        text=req.text,
        user_id=user.id,
        user_location_hint=user.location,
        db=db,
    )
    if traffic_res:
        voice_reply = traffic_res["say"]
        append_turn(req.conversation_id, "user", req.text)
        append_turn(req.conversation_id, "assistant", voice_reply)
        return {"response": voice_reply}

    # ── Instant authoritative READ query in voice message ──
    from app.intelligence.orchestrator import detect_read_query, detect_write_command
    from core.services.domain_services import process_actions
    _read_plan = detect_read_query(req.text)
    if _read_plan:
        read_res = await process_actions([_read_plan], user.id, db, raw_user_text=req.text)
        read_successes = read_res.get("success", [])
        if read_successes:
            voice_reply = _format_voice_read_reply(read_successes[0])
            append_turn(req.conversation_id, "user", req.text)
            append_turn(req.conversation_id, "assistant", voice_reply)
            return {"response": voice_reply}

    # ── Authoritative WRITE / DELETE / CREATE command in voice message ──
    _write_plan = detect_write_command(req.text)
    if _write_plan:
        plans = _write_plan if isinstance(_write_plan, list) else [_write_plan]
        write_res = await process_actions(plans, user.id, db, raw_user_text=req.text)
        await db.commit()
        set_system_prompt(req.conversation_id, None)
        write_successes = write_res.get("success", [])
        if write_successes:
            msgs = [s.get("message") for s in write_successes if s.get("message")]
            voice_reply = " ".join(msgs) if msgs else "I've updated that for you."
            append_turn(req.conversation_id, "user", req.text)
            append_turn(req.conversation_id, "assistant", voice_reply)
            return {"response": voice_reply}

    # ── Full Semantic Intelligence Pipeline in voice message ──
    try:
        from app.intelligence.orchestrator import understand
        semantic_actions = await understand(user.id, req.conversation_id, req.text, db)
        if semantic_actions and any(a.get("status") == "READY" for a in semantic_actions):
            act_res = await process_actions(semantic_actions, user.id, db, raw_user_text=req.text)
            await db.commit()
            set_system_prompt(req.conversation_id, None)
            act_successes = act_res.get("success", [])
            if act_successes:
                msgs = [s.get("message") for s in act_successes if s.get("message")]
                voice_reply = " ".join(msgs) if msgs else "All set! I've taken care of that for you."
                append_turn(req.conversation_id, "user", req.text)
                append_turn(req.conversation_id, "assistant", voice_reply)
                return {"response": voice_reply}
    except Exception as e:
        logger.warning(f"[VOICE MESSAGE] Semantic understand error: {e}")

    await _seed_history_if_needed(db, req.conversation_id)
    system_instruction = await _voice_system_prompt(user, db, req.conversation_id, req.text)
    history = get_history(req.conversation_id, limit=20)

    async def _bg_extract_local():
        from models.database import AsyncSessionLocal
        async with AsyncSessionLocal() as bg_db:
            try:
                await extract_and_verify_memories(req.text, user.id, bg_db, source="call")
                await bg_db.commit()
            except Exception as e:
                logger.warning(f"[{_ts()}] [VOICE] [message] Background extract error: {e}")

    _fire_and_forget(_bg_extract_local())
    append_turn(req.conversation_id, "user", req.text)
    logger.info(f"\n========================================\n[USER MESSAGE (VOICE message)]: {req.text}\n========================================\n")

    try:
        parts = [
            p
            async for p in stream_chat(
                history=history,
                user_message=req.text,
                is_voice=True,
                system=system_instruction,
            )
        ]
        raw_response = "".join(parts).strip()
        logger.info(f"\n========================================\n[AI RESPONSE (VOICE)]: {raw_response}\n========================================\n")
    except Exception as e:
        logger.error(f"[{_ts()}] [VOICE] [message] LLM error: {e}")
        raw_response = "I'm here. What can I help you with?"


    # Check for device action JSON
    try:
        data = json.loads(raw_response.strip('` \n'))
        if isinstance(data, dict) and "action" in data and "response" in data:
            ai_name = user.ai_name or "Rose"
            logger.info(f"[{_ts()}] [VOICE] [message] {ai_name} (Action): {data['response']}")
            return data
    except Exception:
        pass

    if raw_response:
        append_turn(req.conversation_id, "assistant", raw_response)

    ai_name = user.ai_name or "Rose"
    logger.info(f"[{_ts()}] [VOICE] [message] {ai_name}: {raw_response[:100]}")
    return {"response": raw_response}


# ─── Proactive Speaking ─────────────────────────────────────────────────────

@router.post("/proactive-speak")
async def proactive_speak(
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Called when user is silent for 2+ seconds during a voice call.
    
    AI should:
    - Follow up on something the USER literally just said
    - Mention tasks/reminders that are VERBATIM in the system sections
    - If nothing relevant, give a warm acknowledgment
    - NEVER invent information
    """
    from loguru import logger

    recent_transcript = data.get("recent_transcript", "")
    conversation_id = data.get("conversation_id", "")

    logger.info(f"[VOICE CALL] Proactive speak triggered. Transcript: {recent_transcript[:100]}")

    # During a live call ROSE should know what is actually pending, so a
    # proactive remark ("you still have the report due today") is grounded.
    from core.context.situational_awareness import situation_prompt_blocks
    awareness_block = await situation_prompt_blocks(user, db, recent_transcript)
    system_prompt = await build_system_prompt(
        user, db, situation_block=awareness_block
    )
    recent_messages = await _get_recent_messages(db, conversation_id, limit=50)
    history_context = _build_history_context(recent_messages)
    relevant_mems = await fetch_relevant_memories(db, user.id, recent_transcript, limit=15)
    mem_block = format_memory_block(relevant_mems)

    # Get what user actually said
    user_utterances = [m.content for m in recent_messages if m.role == "user"][-10:]
    user_context = ""
    if user_utterances:
        user_context = "\n\nWhat the USER has literally said:\n" + "\n".join(f"- {u}" for u in user_utterances)

    guard = """
PROACTIVE SPEAK RULES (CRITICAL):
1. If the user just said something, follow up on THAT specifically.
2. Only mention tasks/meds that appear VERBATIM in ACTIVE TASKS or MEDICATIONS sections.
3. If the user was making small talk, respond naturally.
4. If nothing relevant to say, respond with: "I'm here when you're ready."
5. NEVER invent names, dates, places, appointments, or personal facts.
6. 1-2 short sentences. No lists, no markdown.
7. NEVER mention birthdays, anniversaries, or events not explicitly shared.
"""

    message = await _llm.chat(
        messages=[{
            "role": "user",
            "content": "The user has been silent for a moment. What would be natural to say?",
        }],
        system=system_prompt + f"\n\nMEMORIES:\n{mem_block}\n{history_context}{user_context}\n" + guard,
    )

    ai_name = user.ai_name or "Rose"
    logger.info(f"[VOICE CALL] {ai_name} (proactive): {message}")
    return {"message": message}


# ─── Call End ──────────────────────────────────────────────────────────────

@router.post("/save-call")
async def save_call(
    req: SaveCallRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Save call transcript and extract all structured information post-call.
    Called when the call ends.

    This is the ONLY place structured module data (tasks, medications, bills,
    inventory, timeline events) is extracted from voice calls — NEVER during
    individual turns. This gives the AI the full context of the conversation
    and avoids false positives from mid-sentence or ambiguous speech.
    """
    from loguru import logger

    logger.info(f"[VOICE CALL] Saving call transcript for {user.username}")

    from api.chat import resolve_conversation_for_user

    conv = await resolve_conversation_for_user(
        db, user, req.conversation_id, create_fallback=True
    )
    if conv is None:
        logger.warning(
            f"[VOICE CALL] conversation_id={req.conversation_id!r} not found — skipping transcript save"
        )
        return {"status": "skipped", "reason": "conversation not found"}
    conv_id = conv.id

    # Save transcript as assistant message
    summary_msg = Message(
        id=str(uuid.uuid4()),
        conversation_id=conv_id,
        role="assistant",
        type="text",
        content=f"📞 **Voice Call**\n\n{req.transcript}",
    )
    db.add(summary_msg)
    await db.commit()

    # ── Post-call extraction: AI first summarizes what NEEDS to be stored, ──
    # then the unified extractor saves only confirmed items.
    # This is intentional: the full transcript gives full context, preventing
    # the mid-sentence false positives that happen with per-turn extraction.
    if req.transcript and len(req.transcript.strip()) > 10:
        try:
            logger.info("[VOICE CALL] Running post-call structured extraction from full transcript")
            # Step 1: Use AI to extract a clean action summary from the transcript
            action_summary = await _extract_voice_call_actions(req.transcript, user)
            # Step 2: Run unified extraction on the condensed action summary
            if action_summary:
                await extract_and_classify_all(
                    action_summary,
                    user.id,
                    source="voice_call",
                    message_id=summary_msg.id,
                )
        except Exception as e:
            logger.warning(f"[VOICE CALL] Post-call extraction error: {e}")

    return {"ok": True}


async def _extract_voice_call_actions(transcript: str, user) -> str:
    """Use AI to extract a concise list of actionable items from a voice call transcript.

    Returns a clean text summary of ONLY what the user explicitly stated they
    want to store (tasks, medications, bills, inventory, timeline). This summary
    is then fed to the unified extractor, avoiding false positives from
    conversational filler, questions, and mid-sentence speech.
    """
    from core.llm.provider_router import HybridLLMClient
    _llm = HybridLLMClient(default_task="extraction")

    user_name = user.user_nickname or user.full_name or "the user"

    prompt = f"""You are ROSE's post-call data extractor. Analyze this voice call transcript between {user_name} and their AI assistant.

Extract ONLY the clear, explicit items that {user_name} mentioned wanting to save, do, take, buy, or pay.

Transcript:
{transcript[:3000]}

Return a concise plain-text summary of ONLY real actionable items mentioned, one per line. Examples:
- "Take paracetamol 500mg twice daily at 8 AM and 8 PM"
- "Buy milk 2 packets, rice 2 kg, oil 1 liter"
- "Submit the data science assignment by Friday 11:59 PM"
- "Pay electricity bill 2000 rupees by November 15"
- "I already paid the internet bill 500 rupees today"
- "Go to gym every morning at 7 AM"
- "Running out of sugar, need to buy"
- "We finished the oil, it's out of stock"

Rules:
- ONLY include things explicitly stated by {user_name} (not the AI)
- SKIP general conversation, questions, greetings, and AI responses
- SKIP anything the user was just asking about (read-only queries)
- If NOTHING actionable was said by the user, return exactly: NONE
- Be specific: include quantities, times (with AM/PM), dates, amounts

Actionable items:"""

    try:
        response = await _llm.generate(prompt, max_tokens=500)
        response = response.strip()
        if not response or response.upper() == "NONE" or len(response) < 5:
            logger.info("[VOICE CALL] No actionable items found in transcript")
            return ""
        logger.info(f"[VOICE CALL] Extracted action summary:\n{response}")
        return response
    except Exception as e:
        logger.warning(f"[VOICE CALL] Action summary extraction failed: {e}")
        return ""


# ─── Busy Mode Call Summary ─────────────────────────────────────────────────

class BusyCallSummaryRequest(BaseModel):
    conversation_id: str
    caller_number: str
    activity: str = "busy"
    auto_reply_used: str = ""


@router.post("/busy-call-summary")
async def save_busy_call_summary(
    req: BusyCallSummaryRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Called by the Android app (RoseCallReceiver) after an auto-intercepted call ends.
    Saves a summary chat message so the user can see what happened while they were busy.
    """
    from api.websocket import manager
    from models.database import AsyncSessionLocal

    logger.info(f"[BUSY MODE] Received call summary — caller={req.caller_number}, activity={req.activity}")

    # Ensure the conversation exists AND resolve it to the per-user default row
    # (create it when the app sent the 'main' fallback id).
    from api.chat import resolve_conversation_for_user

    conv = await resolve_conversation_for_user(
        db, user, req.conversation_id, create_fallback=True
    )
    if conv is None:
        return {"status": "skipped", "reason": "conversation not found"}
    conv_id = conv.id

    summary_text = (
        f"📞 **Intercepted call while you were in your {req.activity}**\n\n"
        f"• **Caller:** {req.caller_number}\n"
        f"• **Auto-reply sent:** \"{req.auto_reply_used}\"\n\n"
        f"The caller was informed you are busy. You can call them back when you're free."
    )

    msg = Message(
        id=str(uuid.uuid4()),
        conversation_id=conv_id,
        role="assistant",
        type="text",
        content=summary_text,
        created_at=datetime.utcnow(),
    )
    db.add(msg)
    await db.commit()
    logger.info(f"[BUSY MODE] Saved call summary message {msg.id}")

    # Push the summary immediately over WebSocket so it appears in chat
    try:
        await manager.broadcast(
            {
                "type": "chat_message",
                "message": {
                    "id": msg.id,
                    "role": "assistant",
                    "content": summary_text,
                    "type": "text",
                    "created_at": msg.created_at.isoformat(),
                },
            },
            target_user_id=user.id,
        )
    except Exception as e:
        logger.warning(f"[BUSY MODE] WebSocket broadcast failed: {e}")

    return {"ok": True, "message_id": msg.id}


# ─── Checklist & Reminder Call Endpoints ─────────────────────────────────────

@router.get("/call-checklist")
async def get_call_checklist(
    call_type: str = "check_in",
    item_id: str | None = None,
    title: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Returns items to show in the ChecklistCallScreen and an AI speech script.
    - check_in:
      * Daily summary of pending items
      * Includes: Medications (today), Tasks (pending), Upcoming Bills (due within <= 7 days),
        Birthday / Event reminders (within <= 2 days), Other active reminders.
      * STRICT: Habits are NOT included in check_in calls!
    - reminder:
      * Reminders for the triggered item(s) (Medication, Task, Habit, Reminder, Bill, Calendar)
      * Habits ARE included if user set a reminder for it.
    """
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    from sqlalchemy import select, and_, or_, func
    from zoneinfo import ZoneInfo
    from models.database import (
        Task, Medication, MedicationLog, Bill, CalendarEvent, Reminder, TimelineEvent, Habit, Routine
    )

    user_tz = ZoneInfo(getattr(user, "timezone", None) or "Asia/Kolkata")
    now = _dt.utcnow()
    now_local = _dt.now(user_tz)
    today_local = now_local.date()

    # UTC day boundaries corresponding to user's local day
    today_local_start = _dt.combine(today_local, _dt.min.time(), tzinfo=user_tz)
    today_local_end = today_local_start + _td(days=1)
    today_start = today_local_start.astimezone(_tz.utc).replace(tzinfo=None)
    today_end = today_local_end.astimezone(_tz.utc).replace(tzinfo=None)

    def to_local_time_str(dt_val: _dt | None, fmt: str = '%I:%M %p') -> str:
        if not dt_val:
            return ""
        if dt_val.tzinfo is None:
            dt_utc = dt_val.replace(tzinfo=_tz.utc)
        else:
            dt_utc = dt_val.astimezone(_tz.utc)
        return dt_utc.astimezone(user_tz).strftime(fmt)

    items = []

    if call_type == "check_in":
        # 1. Medications: ONLY today's uncompleted dose (strictly today's date, never tomorrow's)
        meds_stmt = select(Medication).where(
            Medication.user_id == user.id,
            Medication.notifications_enabled == True,
        )
        meds = (await db.execute(meds_stmt)).scalars().all()

        log_stmt = select(MedicationLog.medication_id).where(
            MedicationLog.user_id == user.id,
            MedicationLog.status == "taken",
            MedicationLog.taken_at >= today_start,
            MedicationLog.taken_at < today_end,
        )
        taken_med_ids = set((await db.execute(log_stmt)).scalars().all())

        from app.intelligence.medication_schedule import is_medication_due_on
        for m in meds:
            # Only show if due TODAY — never show tomorrow's or future medications
            if m.id not in taken_med_ids and is_medication_due_on(m, today_local):
                sub_parts = []
                if getattr(m, "strength", None):
                    sub_parts.append(m.strength)
                if getattr(m, "dose_quantity", None) and getattr(m, "dose_unit", None):
                    sub_parts.append(f"{m.dose_quantity} {m.dose_unit}")
                elif m.dosage:
                    sub_parts.append(m.dosage)
                if getattr(m, "route", None):
                    sub_parts.append(m.route)
                if getattr(m, "food_instruction", None):
                    sub_parts.append(m.food_instruction)
                sub_parts.append(f"scheduled at {m.time}")
                items.append({
                    "id": m.id,
                    "source": "medication",
                    "category": "Medication",
                    "title": m.name,
                    "subtitle": " • ".join(sub_parts),
                    "completed": False,
                })

        # 2. Tasks: non-completed tasks
        tasks_stmt = select(Task).where(
            Task.user_id == user.id,
            Task.status != "completed",
        ).order_by(Task.deadline.asc().nulls_last())
        tasks = (await db.execute(tasks_stmt)).scalars().all()

        for t in tasks:
            sub = f"Priority: {t.priority.capitalize()}"
            if t.deadline:
                sub += f" • Due {to_local_time_str(t.deadline, '%b %d')}"
            items.append({
                "id": t.id,
                "source": "task",
                "category": "Task",
                "title": t.title,
                "subtitle": sub,
                "completed": False,
            })

        # 3. Upcoming Bills: unpaid bills due within one week or below (<= 7 days) or overdue
        bill_cutoff = now + _td(days=7)
        bills_stmt = select(Bill).where(
            Bill.user_id == user.id,
            Bill.is_paid == False,
            Bill.due_date <= bill_cutoff,
        ).order_by(Bill.due_date.asc())
        bills = (await db.execute(bills_stmt)).scalars().all()

        for b in bills:
            items.append({
                "id": b.id,
                "source": "bill",
                "category": "Bill",
                "title": b.name,
                "subtitle": f"Due {to_local_time_str(b.due_date, '%b %d')} - Rs. {b.amount:g}",
                "completed": False,
            })

        # 4. Calendar Events / Birthdays — STRICTLY today only (never tomorrow or future events)
        events_stmt = select(CalendarEvent).where(
            CalendarEvent.user_id == user.id,
            CalendarEvent.status != "cancelled",
            CalendarEvent.status != "completed",
            CalendarEvent.date >= today_start,
            CalendarEvent.date < today_end,
        ).order_by(CalendarEvent.date.asc())
        events = (await db.execute(events_stmt)).scalars().all()

        for ev in events:
            ev_type_lower = (ev.type or "").lower()
            ev_title_lower = (ev.title or "").lower()
            cat = "Birthday" if "birthday" in ev_type_lower or "birthday" in ev_title_lower else "Calendar"
            items.append({
                "id": ev.id,
                "source": "calendar_event",
                "category": cat,
                "title": ev.title,
                "subtitle": to_local_time_str(ev.date, '%b %d at %I:%M %p') if ev.date else "Upcoming",
                "completed": False,
            })

        # 5. Reminders — STRICTLY today only (never tomorrow's reminders)
        rems_stmt = select(Reminder).where(
            Reminder.user_id == user.id,
            Reminder.status != "completed",
            Reminder.time >= today_start,
            Reminder.time < today_end,
        ).order_by(Reminder.time.asc())
        rems = (await db.execute(rems_stmt)).scalars().all()

        for r in rems:
            items.append({
                "id": r.id,
                "source": "reminder",
                "category": "Reminder",
                "title": r.title,
                "subtitle": to_local_time_str(r.time) if r.time else "Reminder",
                "completed": False,
            })

        # 6. Routines and Habits scheduled for today
        habits_stmt = select(Habit).where(
            Habit.user_id == user.id,
            Habit.is_active == True,
        ).order_by(Habit.time.asc().nulls_last())
        all_habits = (await db.execute(habits_stmt)).scalars().all()

        today_iso = today_local.isoformat()
        today_weekday = today_local.strftime("%A").lower()

        for h in all_habits:
            is_due_today = True
            if h.days:
                days_lower = h.days.lower()
                is_due_today = today_weekday in days_lower or "daily" in days_lower or "every" in days_lower
            if is_due_today:
                is_done = today_iso in (h.completed_dates or [])
                h_time_sub = ""
                if h.time:
                    try:
                        hr, mn = map(int, h.time.split(":"))
                        h_time_sub = _dt(2000, 1, 1, hr, mn).strftime("%I:%M %p")
                    except Exception:
                        h_time_sub = h.time
                sub_parts = []
                if h_time_sub:
                    sub_parts.append(f"Scheduled at {h_time_sub}")
                if h.frequency and h.frequency.lower() != "daily":
                    sub_parts.append(h.frequency.capitalize())
                items.append({
                    "id": h.id,
                    "source": "habit",
                    "category": "Habit",
                    "title": h.title,
                    "subtitle": " • ".join(sub_parts) if sub_parts else "Daily Habit",
                    "completed": is_done,
                })

        routines_stmt = select(TimelineEvent).where(
            TimelineEvent.user_id == user.id,
            TimelineEvent.type == "routine",
            TimelineEvent.status != "cancelled",
        ).order_by(TimelineEvent.start_time.asc().nulls_last())
        all_routines = (await db.execute(routines_stmt)).scalars().all()

        for rt in all_routines:
            if not any(it["title"].lower() == rt.title.lower() for it in items):
                rt_sub = to_local_time_str(rt.start_time)
                items.append({
                    "id": rt.id,
                    "source": "timeline_event",
                    "category": "Routine",
                    "title": rt.title,
                    "subtitle": f"Routine • {rt_sub}" if rt_sub else "Daily Routine",
                    "completed": rt.status == "completed",
                })

        # Speech script generation for check_in
        user_name = user.user_nickname or user.full_name or "there"
        if not items:
            speech_script = f"Hello {user_name}, this is your daily check-in call. You have no pending items right now. You are completely caught up!"
        else:
            med_names = [it['title'] for it in items if it['category'] == 'Medication']
            task_names = [it['title'] for it in items if it['category'] == 'Task']
            bill_names = [f"{it['title']} ({it['subtitle']})" for it in items if it['category'] == 'Bill']
            bday_names = [it['title'] for it in items if it['category'] == 'Birthday']
            rem_names = [f"{it['title']} ({it['subtitle']})" for it in items if it['category'] == 'Reminder']
            habit_names = [f"{it['title']} ({it['subtitle']})" for it in items if it['category'] in ('Habit', 'Routine')]

            details = []
            if med_names:
                details.append(f"Medications to take: {', '.join(med_names)}.")
            if task_names:
                details.append(f"Pending tasks: {', '.join(task_names[:4])}.")
            if bill_names:
                details.append(f"Upcoming bills: {', '.join(bill_names)}.")
            if bday_names:
                details.append(f"Upcoming birthdays: {', '.join(bday_names)}.")
            if rem_names:
                details.append(f"Reminders: {', '.join(rem_names[:3])}.")
            if habit_names:
                details.append(f"Routines and habits for today: {', '.join(habit_names[:3])}.")

            speech_script = (
                f"Hello {user_name}, this is your daily check-in call. "
                + " ".join(details)
                + " You can tick off any items you have completed on your screen, and tap End Call when finished."
            )

    else:
        # Reminder call: specific reminder window
        if item_id:
            # Check Medication
            m = await db.get(Medication, item_id)
            if m and m.user_id == user.id:
                sub_parts = []
                if getattr(m, "strength", None):
                    sub_parts.append(m.strength)
                if getattr(m, "dose_quantity", None) and getattr(m, "dose_unit", None):
                    sub_parts.append(f"{m.dose_quantity} {m.dose_unit}")
                elif m.dosage:
                    sub_parts.append(m.dosage)
                if getattr(m, "route", None):
                    sub_parts.append(m.route)
                if getattr(m, "food_instruction", None):
                    sub_parts.append(m.food_instruction)
                sub_parts.append(f"scheduled at {m.time}")
                items.append({
                    "id": m.id,
                    "source": "medication",
                    "category": "Medication",
                    "title": f"Take {m.name}" if not m.name.lower().startswith("take") else m.name,
                    "subtitle": " • ".join(sub_parts),
                    "completed": False,
                })
            # Check Task
            t = await db.get(Task, item_id)
            if t and t.user_id == user.id:
                items.append({
                    "id": t.id,
                    "source": "task",
                    "category": "Task",
                    "title": t.title,
                    "subtitle": f"Priority: {t.priority.capitalize()}",
                    "completed": t.status == "completed",
                })
            # Check Bill
            b = await db.get(Bill, item_id)
            if b and b.user_id == user.id:
                items.append({
                    "id": b.id,
                    "source": "bill",
                    "category": "Bill",
                    "title": b.name,
                    "subtitle": f"Due {to_local_time_str(b.due_date, '%b %d')} - Rs. {b.amount:g}",
                    "completed": b.is_paid,
                })
            # Check CalendarEvent
            ev = await db.get(CalendarEvent, item_id)
            if ev and ev.user_id == user.id:
                cat = "Birthday" if "birthday" in (ev.type or "").lower() else "Calendar"
                items.append({
                    "id": ev.id,
                    "source": "calendar_event",
                    "category": cat,
                    "title": ev.title,
                    "subtitle": to_local_time_str(ev.date, '%b %d at %I:%M %p') if ev.date else "Upcoming",
                    "completed": False,
                })
            # Check Reminder
            r = await db.get(Reminder, item_id)
            if r and r.user_id == user.id:
                items.append({
                    "id": r.id,
                    "source": "reminder",
                    "category": "Reminder",
                    "title": r.title,
                    "subtitle": to_local_time_str(r.time) if r.time else "Reminder",
                    "completed": r.status == "completed",
                })
            # Check TimelineEvent / Habit / Routine
            te = await db.get(TimelineEvent, item_id)
            if te and te.user_id == user.id:
                cat = "Habit" if (te.type or "").lower() == "routine" or getattr(te, "recurrence", "") == "daily" else "Timeline"
                items.append({
                    "id": te.id,
                    "source": "timeline_event",
                    "category": cat,
                    "title": te.title,
                    "subtitle": to_local_time_str(te.start_time) if te.start_time else "Scheduled",
                    "completed": te.status == "completed",
                })
            else:
                h = await db.get(Habit, item_id)
                if h and h.user_id == user.id:
                    h_sub = h.frequency or "Habit"
                    if h.time:
                        try:
                            hr, mn = map(int, h.time.split(":"))
                            h_sub = f"Scheduled at {_dt(2000, 1, 1, hr, mn).strftime('%I:%M %p')}"
                        except Exception:
                            pass
                    items.append({
                        "id": h.id,
                        "source": "habit",
                        "category": "Habit",
                        "title": h.title,
                        "subtitle": h_sub,
                        "completed": False,
                    })
                r_obj = await db.get(Routine, item_id)
                if r_obj and r_obj.user_id == user.id:
                    items.append({
                        "id": r_obj.id,
                        "source": "routine",
                        "category": "Routine",
                        "title": r_obj.title,
                        "subtitle": r_obj.schedule or "Routine",
                        "completed": False,
                    })

        # Also search for any active items (reminders, tasks, medications, habits/routines) in the surrounding time window (-15m to +45m)
        rem_win_start = now - _td(minutes=15)
        rem_win_end = now + _td(minutes=45)
        local_win_start = now_local.replace(tzinfo=None) - _td(minutes=15)
        local_win_end = now_local.replace(tzinfo=None) + _td(minutes=45)

        # 1. Other reminders in this window
        co_stmt = select(Reminder).where(
            Reminder.user_id == user.id,
            Reminder.status != "completed",
            Reminder.time >= rem_win_start,
            Reminder.time <= rem_win_end,
        )
        co_rems = (await db.execute(co_stmt)).scalars().all()
        for cr in co_rems:
            if not any(it['id'] == cr.id for it in items):
                items.append({
                    "id": cr.id,
                    "source": "reminder",
                    "category": "Reminder",
                    "title": cr.title,
                    "subtitle": to_local_time_str(cr.time) if cr.time else "Reminder",
                    "completed": cr.status == "completed",
                })

        # 2. Tasks with deadline in this window
        co_tasks_stmt = select(Task).where(
            Task.user_id == user.id,
            Task.status != "completed",
            Task.deadline.is_not(None),
            or_(
                and_(Task.deadline >= rem_win_start, Task.deadline <= rem_win_end),
                and_(Task.deadline >= local_win_start, Task.deadline <= local_win_end),
            )
        )
        co_tasks = (await db.execute(co_tasks_stmt)).scalars().all()
        for ct in co_tasks:
            if not any(it['id'] == ct.id for it in items):
                items.append({
                    "id": ct.id,
                    "source": "task",
                    "category": "Task",
                    "title": ct.title,
                    "subtitle": f"Priority: {ct.priority.capitalize()} • Due {to_local_time_str(ct.deadline) if ct.deadline else ''}",
                    "completed": ct.status == "completed",
                })

        # 3. Medications scheduled around current window (using local time)
        meds_stmt = select(Medication).where(
            Medication.user_id == user.id,
            Medication.notifications_enabled == True,
        )
        all_meds = (await db.execute(meds_stmt)).scalars().all()

        log_stmt = select(MedicationLog.medication_id).where(
            MedicationLog.user_id == user.id,
            MedicationLog.status == "taken",
            MedicationLog.taken_at >= today_start,
        )
        taken_med_ids = set((await db.execute(log_stmt)).scalars().all())

        from app.intelligence.medication_schedule import is_medication_due_on, get_all_dose_times
        for m in all_meds:
            if m.id in taken_med_ids or any(it['id'] == m.id for it in items):
                continue
            if not is_medication_due_on(m, today_local):
                continue
            if m.time:
                try:
                    d_times = get_all_dose_times(m)
                    matched_dose = False
                    for dt_str in d_times:
                        t_parts = dt_str.split(":")
                        m_hour = int(t_parts[0])
                        m_min = int(t_parts[1]) if len(t_parts) > 1 else 0
                        m_dt_local = now_local.replace(hour=m_hour, minute=m_min, second=0, microsecond=0).replace(tzinfo=None)
                        if local_win_start <= m_dt_local <= local_win_end:
                            matched_dose = True
                            break
                    if matched_dose:
                        sub_parts = []
                        if getattr(m, "strength", None):
                            sub_parts.append(m.strength)
                        if getattr(m, "dose_quantity", None) and getattr(m, "dose_unit", None):
                            sub_parts.append(f"{m.dose_quantity} {m.dose_unit}")
                        elif m.dosage:
                            sub_parts.append(m.dosage)
                        if getattr(m, "route", None):
                            sub_parts.append(m.route)
                        if getattr(m, "food_instruction", None):
                            sub_parts.append(m.food_instruction)
                        sub_parts.append(f"scheduled at {m.time}")
                        items.append({
                            "id": m.id,
                            "source": "medication",
                            "category": "Medication",
                            "title": f"Take {m.name}" if not m.name.lower().startswith("take") else m.name,
                            "subtitle": " • ".join(sub_parts),
                            "completed": False,
                        })
                except Exception:
                    pass

        # 4. Habits / Routines / Timeline Events in this window
        co_te_stmt = select(TimelineEvent).where(
            TimelineEvent.user_id == user.id,
            TimelineEvent.status != "completed",
            TimelineEvent.status != "cancelled",
        )
        all_te = (await db.execute(co_te_stmt)).scalars().all()
        for te in all_te:
            if any(it['id'] == te.id for it in items):
                continue
            if te.start_time:
                in_win = (rem_win_start <= te.start_time <= rem_win_end) or (local_win_start <= te.start_time <= local_win_end)
                if not in_win and ((te.type or "").lower() == "routine" or getattr(te, "recurrence", "") == "daily"):
                    te_today_local = now_local.replace(hour=te.start_time.hour, minute=te.start_time.minute, second=0, microsecond=0).replace(tzinfo=None)
                    if local_win_start <= te_today_local <= local_win_end:
                        in_win = True
                if in_win:
                    cat = "Habit" if (te.type or "").lower() == "routine" or getattr(te, "recurrence", "") == "daily" else "Timeline"
                    items.append({
                        "id": te.id,
                        "source": "timeline_event",
                        "category": cat,
                        "title": te.title,
                        "subtitle": to_local_time_str(te.start_time) if te.start_time else "Scheduled",
                        "completed": False,
                    })

        # 5. Calendar Events / Birthdays in this window
        co_ev_stmt = select(CalendarEvent).where(
            CalendarEvent.user_id == user.id,
            CalendarEvent.status != "cancelled",
            CalendarEvent.status != "completed",
            CalendarEvent.date.is_not(None),
            or_(
                and_(CalendarEvent.date >= rem_win_start, CalendarEvent.date <= rem_win_end),
                and_(CalendarEvent.date >= local_win_start, CalendarEvent.date <= local_win_end),
            )
        )
        co_evs = (await db.execute(co_ev_stmt)).scalars().all()
        for cev in co_evs:
            if not any(it['id'] == cev.id for it in items):
                cat = "Birthday" if "birthday" in (cev.type or "").lower() else "Calendar"
                items.append({
                    "id": cev.id,
                    "source": "calendar_event",
                    "category": cat,
                    "title": cev.title,
                    "subtitle": to_local_time_str(cev.date) if cev.date else "Upcoming",
                    "completed": False,
                })

        # 6. Title-based entity resolution if items is still empty
        import re
        clean_search_title = ""
        if title:
            clean_search_title = re.sub(r"\s*\((?:in\s+)?\d+m\)$", "", title, flags=re.IGNORECASE).strip()
            clean_search_title = re.sub(r"\s*\(now\)$", "", clean_search_title, flags=re.IGNORECASE).strip()
            clean_search_title = re.sub(r"^(?:time to take|take|reminder to|remind me to)\s+", "", clean_search_title, flags=re.IGNORECASE).strip()

        if not items and clean_search_title:
            # Check Medication by name
            med_q = select(Medication).where(
                Medication.user_id == user.id,
                or_(
                    func.lower(Medication.name) == clean_search_title.lower(),
                    func.lower(Medication.name).contains(clean_search_title.lower()),
                    func.lower(clean_search_title).contains(func.lower(Medication.name)),
                )
            )
            matched_med = (await db.execute(med_q)).scalars().first()
            if matched_med:
                sub_parts = []
                if getattr(matched_med, "strength", None):
                    sub_parts.append(matched_med.strength)
                if getattr(matched_med, "dose_quantity", None) and getattr(matched_med, "dose_unit", None):
                    sub_parts.append(f"{matched_med.dose_quantity} {matched_med.dose_unit}")
                elif matched_med.dosage:
                    sub_parts.append(matched_med.dosage)
                if getattr(matched_med, "route", None):
                    sub_parts.append(matched_med.route)
                if getattr(matched_med, "food_instruction", None):
                    sub_parts.append(matched_med.food_instruction)
                sub_parts.append(f"scheduled at {matched_med.time}")
                items.append({
                    "id": matched_med.id,
                    "source": "medication",
                    "category": "Medication",
                    "title": f"Take {matched_med.name}" if not matched_med.name.lower().startswith("take") else matched_med.name,
                    "subtitle": " • ".join(sub_parts),
                    "completed": False,
                })

            if not items:
                # Check Reminder by title
                rem_q = select(Reminder).where(
                    Reminder.user_id == user.id,
                    or_(
                        func.lower(Reminder.title) == clean_search_title.lower(),
                        func.lower(Reminder.title).contains(clean_search_title.lower()),
                        func.lower(clean_search_title).contains(func.lower(Reminder.title)),
                    )
                ).order_by(Reminder.time.desc())
                matched_rem = (await db.execute(rem_q)).scalars().first()
                if matched_rem:
                    items.append({
                        "id": matched_rem.id,
                        "source": "reminder",
                        "category": "Reminder",
                        "title": matched_rem.title,
                        "subtitle": to_local_time_str(matched_rem.time) if matched_rem.time else "Reminder",
                        "completed": False,
                    })

            if not items:
                # Check Task by title
                task_q = select(Task).where(
                    Task.user_id == user.id,
                    or_(
                        func.lower(Task.title) == clean_search_title.lower(),
                        func.lower(Task.title).contains(clean_search_title.lower()),
                        func.lower(clean_search_title).contains(func.lower(Task.title)),
                    )
                ).order_by(Task.deadline.asc().nulls_last())
                matched_task = (await db.execute(task_q)).scalars().first()
                if matched_task:
                    items.append({
                        "id": matched_task.id,
                        "source": "task",
                        "category": "Task",
                        "title": matched_task.title,
                        "subtitle": f"Priority: {matched_task.priority.capitalize()}",
                        "completed": False,
                    })

            if not items:
                # Check Bill by name
                bill_q = select(Bill).where(
                    Bill.user_id == user.id,
                    or_(
                        func.lower(Bill.name) == clean_search_title.lower(),
                        func.lower(Bill.name).contains(clean_search_title.lower()),
                        func.lower(clean_search_title).contains(func.lower(Bill.name)),
                    )
                ).order_by(Bill.due_date.asc())
                matched_bill = (await db.execute(bill_q)).scalars().first()
                if matched_bill:
                    items.append({
                        "id": matched_bill.id,
                        "source": "bill",
                        "category": "Bill",
                        "title": matched_bill.name,
                        "subtitle": f"Due {to_local_time_str(matched_bill.due_date, '%b %d')} - Rs. {matched_bill.amount:g}",
                        "completed": False,
                    })


            if not items:
                # Create a persistent scheduled Reminder in database
                import uuid as _uuid
                new_rem_id = str(_uuid.uuid4())
                new_rem = Reminder(
                    id=new_rem_id,
                    user_id=user.id,
                    title=clean_search_title,
                    type="reminder_calls",
                    time=datetime.utcnow(),
                    status="scheduled",
                )
                db.add(new_rem)
                await db.commit()
                items.append({
                    "id": new_rem.id,
                    "source": "reminder",
                    "category": "Reminder",
                    "title": clean_search_title,
                    "subtitle": "Tap checkbox to mark as completed",
                    "completed": False,
                })

        # If items still empty, add fallback item
        if not items:
            items.append({
                "id": item_id or "reminder_alert",
                "source": "reminder",
                "category": "Reminder",
                "title": clean_search_title or title or "Upcoming Reminder",
                "subtitle": "Tap checkbox to mark as completed",
                "completed": False,
            })

        def _clean_for_speech(t: str) -> str:
            t = re.sub(r"\s*\((?:in\s+)?\d+m\)$", "", t, flags=re.IGNORECASE)
            t = re.sub(r"\s*\(now\)$", "", t, flags=re.IGNORECASE)
            return t.strip()

        user_name = user.user_nickname or user.full_name or "there"
        clean_titles = [_clean_for_speech(it['title']) for it in items]

        if len(items) == 1:
            speech_script = (
                f"Hello {user_name}, this call is to remind you: {clean_titles[0]}. "
                "Please check the box on your screen once done, and end the call."
            )
        else:
            speech_script = (
                f"Hello {user_name}, this call is to remind you of your upcoming items: {', '.join(clean_titles)}. "
                "You can check off what you have completed on your screen, and tap End Call when finished."
            )

    return {
        "call_type": call_type,
        "title": title or ("ROSE Daily Check-in" if call_type == "check_in" else "ROSE Reminder"),
        "speech_script": speech_script,
        "items": items,
    }


@router.post("/complete-item")
async def complete_checklist_item(
    payload: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Mark an item as completed when ticked by the user during a check-in or reminder call.
    Immediately updates the database, cancels future scheduled reminder jobs for this item,
    and broadcasts updates so the frontend screens stay in sync.
    """
    item_id = payload.get("id")
    source = payload.get("source")
    if not item_id or not source:
        raise HTTPException(status_code=400, detail="Missing id or source")

    from core.scheduler.task_scheduler import scheduler
    from api.websocket import broadcast_domain_change
    from models.database import (
        Task, Medication, MedicationLog, Bill, CalendarEvent, Reminder, TimelineEvent
    )

    if source == "task":
        t = await db.get(Task, item_id)
        if t and t.user_id == user.id:
            t.status = "completed"
            t.completed_at = datetime.utcnow()
            scheduler.cancel_entity_jobs("task", item_id)
            await db.commit()
            await broadcast_domain_change(user.id, "tasks", "updated", item_id)
            await broadcast_domain_change(user.id, "timeline", "updated", item_id)
            return {"ok": True, "message": f"Task '{t.title}' marked as completed"}

    elif source == "medication":
        m = await db.get(Medication, item_id)
        if m and m.user_id == user.id:
            # Decrement stock if tracked
            if getattr(m, "stock_quantity", None) is not None and m.stock_quantity > 0:
                qty_deduct = 1.0
                if getattr(m, "dose_quantity", None):
                    try:
                        qty_deduct = float(m.dose_quantity)
                    except ValueError:
                        qty_deduct = 1.0
                m.stock_quantity = max(0.0, m.stock_quantity - qty_deduct)

            from app.intelligence.medication_schedule import get_all_dose_times
            all_times = get_all_dose_times(m)
            now_dt = datetime.now()
            now_min = now_dt.hour * 60 + now_dt.minute
            def _dist(t):
                try:
                    h, mn = map(int, t.split(":"))
                    return abs((h * 60 + mn) - now_min)
                except Exception:
                    return 9999
            chosen_dose_time = min(all_times, key=_dist) if all_times else m.time

            log = MedicationLog(
                id=str(uuid.uuid4()),
                medication_id=m.id,
                user_id=user.id,
                taken_at=datetime.utcnow(),
                scheduled_time=chosen_dose_time,
                status="taken",
                source="call_checklist",
                notes=f"Taken {m.name} ({m.dosage}) via Call Checklist at {datetime.now().strftime('%H:%M on %d %b %Y')}",
            )
            db.add(log)
            await db.commit()
            await broadcast_domain_change(user.id, "medication", "dose_logged", item_id, m.name)
            await broadcast_domain_change(user.id, "medications", "updated", item_id, m.name)
            await broadcast_domain_change(user.id, "timeline", "completed", item_id, m.name)
            return {"ok": True, "message": f"Medication '{m.name}' logged as taken"}

    elif source == "bill":
        b = await db.get(Bill, item_id)
        if b and b.user_id == user.id:
            from models.database import BillPayment, Expense
            from core.services.domain_services import _resolve_expense_category
            now_dt = datetime.utcnow()
            payment_amount = getattr(b, "remaining_balance", None) or b.amount
            if payment_amount <= 0:
                payment_amount = b.amount
            payment_amount = round(float(payment_amount), 2)

            # Record BillPayment
            import uuid as _uuid
            payment = BillPayment(
                id=str(_uuid.uuid4()),
                bill_id=b.id,
                user_id=user.id,
                amount=payment_amount,
                payment_date=now_dt,
                status="confirmed",
                notes="Marked paid via call checklist",
            )
            db.add(payment)

            # Create linked Expense
            expense_cat = _resolve_expense_category(b.category or b.name)
            expense = Expense(
                id=str(_uuid.uuid4()),
                user_id=user.id,
                amount=payment_amount,
                currency="INR",
                category=expense_cat,
                description=f"Bill payment: {b.name}",
                date=now_dt,
                merchant=getattr(b, "provider", None) or b.name,
                source="bill_payment",
                linked_bill_id=b.id,
                linked_payment_id=payment.id,
                idempotency_key=f"bill_pay_{b.id}_{payment.id}",
            )
            db.add(expense)
            payment.linked_expense_id = expense.id

            # Update bill status
            b.is_paid = True
            b.status = "paid"
            b.paid_at = now_dt
            b.amount_paid = round(getattr(b, "amount_paid", 0.0) + payment_amount, 2)
            b.remaining_balance = 0.0

            scheduler.cancel_entity_jobs("bill", item_id)
            await db.commit()
            await broadcast_domain_change(user.id, "bills", "updated", item_id)
            await broadcast_domain_change(user.id, "expense", "created", expense.id, expense.description)
            await broadcast_domain_change(user.id, "timeline", "updated", item_id)
            return {"ok": True, "message": f"Bill '{b.name}' marked as paid and expense of ₹{payment_amount:,.0f} created"}

    elif source == "reminder":
        r = await db.get(Reminder, item_id)
        if r and r.user_id == user.id:
            r.status = "completed"
            scheduler.cancel_entity_jobs("reminder", item_id)
            await db.commit()
            await broadcast_domain_change(user.id, "reminder", "updated", item_id)
            await broadcast_domain_change(user.id, "reminders", "updated", item_id)
            await broadcast_domain_change(user.id, "timeline", "updated", item_id)
            return {"ok": True, "message": f"Reminder '{r.title}' marked as completed"}

    elif source in ("calendar_event", "birthday"):
        c = await db.get(CalendarEvent, item_id)
        if c and c.user_id == user.id:
            c.status = "completed"
            scheduler.cancel_entity_jobs("calendar_event", item_id)
            await db.commit()
            await broadcast_domain_change(user.id, "calendar", "updated", item_id)
            await broadcast_domain_change(user.id, "timeline", "updated", item_id)
            return {"ok": True, "message": f"Event '{c.title}' marked as completed"}

    elif source in ("timeline_event", "routine", "habit"):
        from zoneinfo import ZoneInfo
        user_tz = ZoneInfo(getattr(user, "timezone", None) or "Asia/Kolkata")
        today_iso = datetime.now(user_tz).date().isoformat()

        te = await db.get(TimelineEvent, item_id)
        if te and te.user_id == user.id:
            te.status = "completed"
            scheduler.cancel_entity_jobs("timeline_event", item_id)
            # If this timeline event represents a routine/habit, also mark the Habit record completed today
            from models.database import Habit
            h_stmt = select(Habit).where(
                Habit.user_id == user.id,
                Habit.title.ilike(f"%{te.title}%")
            )
            for m_h in (await db.execute(h_stmt)).scalars().all():
                c_dates = list(set((m_h.completed_dates or []) + [today_iso]))
                m_h.completed_dates = c_dates
            await db.commit()
            await broadcast_domain_change(user.id, "timeline", "updated", item_id)
            await broadcast_domain_change(user.id, "habits", "updated", item_id)
            return {"ok": True, "message": f"Routine '{te.title}' marked as completed"}

        from models.database import Habit, Routine
        h = await db.get(Habit, item_id)
        if h and h.user_id == user.id:
            c_dates = list(set((h.completed_dates or []) + [today_iso]))
            h.completed_dates = c_dates
            scheduler.cancel_entity_jobs("habit", item_id)
            # Also mark any mirrored TimelineEvent routine completed
            te_stmt = select(TimelineEvent).where(
                TimelineEvent.user_id == user.id,
                TimelineEvent.type == "routine",
                TimelineEvent.title.ilike(f"%{h.title}%")
            )
            for m_te in (await db.execute(te_stmt)).scalars().all():
                m_te.status = "completed"
            await db.commit()
            await broadcast_domain_change(user.id, "habits", "updated", item_id)
            await broadcast_domain_change(user.id, "timeline", "updated", item_id)
            return {"ok": True, "message": f"Habit '{h.title}' marked as completed"}

        r_item = await db.get(Routine, item_id)
        if r_item and r_item.user_id == user.id:
            scheduler.cancel_entity_jobs("routine", item_id)
            await broadcast_domain_change(user.id, "timeline", "updated", item_id)
            return {"ok": True, "message": f"Routine '{r_item.title}' marked as completed"}

    # Fallback by title or category if item_id was not matched by primary key
    title = payload.get("title") or ""
    clean_title = re.sub(r"\s*\((?:in\s+)?\d+m\)$", "", title, flags=re.IGNORECASE).strip()
    clean_title = re.sub(r"\s*\(now\)$", "", clean_title, flags=re.IGNORECASE).strip()
    clean_title = re.sub(r"^(?:time to take|take|reminder to|remind me to)\s+", "", clean_title, flags=re.IGNORECASE).strip()

    if clean_title:
        # Check Medication
        if source in ("medication", "medicine") or any(w in clean_title.lower() for w in ["paracetamol", "tablet", "pill", "vitamin", "dose", "syrup"]):
            m_match = (await db.execute(
                select(Medication).where(
                    Medication.user_id == user.id,
                    or_(
                        func.lower(Medication.name) == clean_title.lower(),
                        func.lower(Medication.name).contains(clean_title.lower()),
                        func.lower(clean_title).contains(func.lower(Medication.name)),
                    )
                )
            )).scalars().first()
            if m_match:
                if getattr(m_match, "stock_quantity", None) is not None and m_match.stock_quantity > 0:
                    m_match.stock_quantity = max(0.0, m_match.stock_quantity - 1.0)
                from app.intelligence.medication_schedule import get_all_dose_times
                all_times = get_all_dose_times(m_match)
                now_dt = datetime.now()
                now_min = now_dt.hour * 60 + now_dt.minute
                def _dist2(t):
                    try:
                        h, mn = map(int, t.split(":"))
                        return abs((h * 60 + mn) - now_min)
                    except Exception:
                        return 9999
                chosen_dose_time2 = min(all_times, key=_dist2) if all_times else m_match.time

                log = MedicationLog(
                    id=str(uuid.uuid4()),
                    medication_id=m_match.id,
                    user_id=user.id,
                    taken_at=datetime.utcnow(),
                    scheduled_time=chosen_dose_time2,
                    status="taken",
                    source="call_checklist",
                    notes=f"Taken {m_match.name} via Call Checklist at {datetime.now().strftime('%H:%M on %d %b %Y')}",
                )
                db.add(log)
                scheduler.cancel_entity_jobs("medication", m_match.id)
                await db.commit()
                await broadcast_domain_change(user.id, "medication", "dose_logged", m_match.id, m_match.name)
                await broadcast_domain_change(user.id, "medications", "updated", m_match.id, m_match.name)
                await broadcast_domain_change(user.id, "timeline", "completed", m_match.id, m_match.name)
                return {"ok": True, "message": f"Medication '{m_match.name}' logged as taken"}

        # Check Reminder
        r_match = (await db.execute(
            select(Reminder).where(
                Reminder.user_id == user.id,
                or_(
                    func.lower(Reminder.title) == clean_title.lower(),
                    func.lower(Reminder.title).contains(clean_title.lower()),
                    func.lower(clean_title).contains(func.lower(Reminder.title)),
                )
            ).order_by(Reminder.time.desc())
        )).scalars().first()
        if r_match:
            r_match.status = "completed"
            scheduler.cancel_entity_jobs("reminder", r_match.id)
            await db.commit()
            await broadcast_domain_change(user.id, "reminder", "updated", r_match.id)
            await broadcast_domain_change(user.id, "reminders", "updated", r_match.id)
            await broadcast_domain_change(user.id, "timeline", "updated", r_match.id)
            return {"ok": True, "message": f"Reminder '{r_match.title}' marked as completed"}

        # Check Task
        t_match = (await db.execute(
            select(Task).where(
                Task.user_id == user.id,
                or_(
                    func.lower(Task.title) == clean_title.lower(),
                    func.lower(Task.title).contains(clean_title.lower()),
                    func.lower(clean_title).contains(func.lower(Task.title)),
                )
            ).order_by(Task.deadline.asc().nulls_last())
        )).scalars().first()
        if t_match:
            t_match.status = "completed"
            t_match.completed_at = datetime.utcnow()
            scheduler.cancel_entity_jobs("task", t_match.id)
            await db.commit()
            await broadcast_domain_change(user.id, "tasks", "updated", t_match.id)
            await broadcast_domain_change(user.id, "timeline", "updated", t_match.id)
            return {"ok": True, "message": f"Task '{t_match.title}' marked as completed"}

        # Check Bill
        b_match = (await db.execute(
            select(Bill).where(
                Bill.user_id == user.id,
                or_(
                    func.lower(Bill.name) == clean_title.lower(),
                    func.lower(Bill.name).contains(clean_title.lower()),
                    func.lower(clean_title).contains(func.lower(Bill.name)),
                )
            ).order_by(Bill.due_date.asc())
        )).scalars().first()
        if b_match:
            b_match.is_paid = True
            b_match.paid_at = datetime.utcnow()
            scheduler.cancel_entity_jobs("bill", b_match.id)
            await db.commit()
            await broadcast_domain_change(user.id, "bills", "updated", b_match.id)
            await broadcast_domain_change(user.id, "timeline", "updated", b_match.id)
            return {"ok": True, "message": f"Bill '{b_match.name}' marked as paid"}

        # Persist a completed Reminder record
        new_rem_id = str(uuid.uuid4())
        new_rem = Reminder(
            id=new_rem_id,
            user_id=user.id,
            title=clean_title,
            type="reminder_calls",
            time=datetime.utcnow(),
            status="completed",
        )
        db.add(new_rem)
        await db.commit()
        await broadcast_domain_change(user.id, "reminder", "updated", new_rem_id)
        await broadcast_domain_change(user.id, "reminders", "updated", new_rem_id)
        await broadcast_domain_change(user.id, "timeline", "updated", new_rem_id)
        return {"ok": True, "message": f"Reminder '{clean_title}' marked as completed"}

    return {"ok": False, "message": "Item not found or already completed"}


@router.post("/trigger-reminder-call")
async def trigger_reminder_call(
    payload: dict,
    user: User = Depends(get_current_user),
):
    """
    Trigger an incoming reminder or briefing call to the user right now (test or immediate call).
    """
    from api.websocket import manager

    call_type = payload.get("call_type", "reminder")
    is_briefing = payload.get("briefing") is True or call_type == "check_in"
    default_title = "ROSE Daily Briefing" if is_briefing else "ROSE Reminder Call"
    title = payload.get("title") or default_title
    item_id = payload.get("item_id")
    await manager.broadcast(
        {
            "type": "incoming_call",
            "title": title,
            "briefing": is_briefing,
            "call_type": call_type,
            "channel": "call",
            "item_id": item_id,
            "auto_open_voice": False,
        },
        target_user_id=user.id,
    )
    return {"ok": True}

