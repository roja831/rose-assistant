"""
In-memory rolling conversation history for low-latency voice calls.

The old per-turn path re-queried the database for the full message history and
rebuilt the (expensive) memory/task system prompt on *every* user utterance.
For a real-time voice call that serialises work that should be happening in
parallel. This module keeps the last N turns and the per-call system prompt in
RAM so each turn only appends and reads from memory.

It also caches the voice-call system prompt (which involves DB queries for
memories and active tasks) so it is only built once per call.
"""
from dataclasses import dataclass, field
import time


_MAX_TURNS = 40
_MAX_SESSIONS = 200


@dataclass
class ConversationSession:
    conversation_id: str
    history: list[dict] = field(default_factory=list)  # {"role", "content"}
    system_prompt: str | None = None
    last_access: float = 0.0
    # Topic continuity tracking (for merge-or-switch logic)
    pending_topic: str | None = None      # Topic key from incomplete utterance
    pending_context: str = ""              # Accumulated text for pending topic
    last_topic_timestamp: float = 0.0     # When was the last utterance stored


_sessions: dict[str, ConversationSession] = {}


def get_session(conversation_id: str) -> ConversationSession:
    s = _sessions.get(conversation_id)
    if s is None:
        # Bound the cache so long-running processes don't leak memory.
        if len(_sessions) >= _MAX_SESSIONS:
            oldest = min(_sessions.values(), key=lambda x: x.last_access)
            _sessions.pop(oldest.conversation_id, None)
        s = ConversationSession(conversation_id=conversation_id)
        _sessions[conversation_id] = s
    s.last_access = time.time()
    return s


def append_turn(conversation_id: str, role: str, content: str) -> None:
    s = get_session(conversation_id)
    s.history.append({"role": role, "content": content})
    if len(s.history) > _MAX_TURNS:
        s.history = s.history[-_MAX_TURNS:]
    s.last_access = time.time()


def get_history(conversation_id: str, limit: int = _MAX_TURNS) -> list[dict]:
    s = get_session(conversation_id)
    return s.history[-limit:]


def set_system_prompt(conversation_id: str, prompt: str) -> None:
    s = get_session(conversation_id)
    s.system_prompt = prompt


def get_system_prompt(conversation_id: str) -> str | None:
    return get_session(conversation_id).system_prompt


def clear_session(conversation_id: str) -> None:
    """Start a fresh call: drop any cached history/prompt for this id."""
    _sessions.pop(conversation_id, None)
