"""
Robust wrapper around local Ollama server.

Responsibilities:
1. Conversational replies (chat) for both text message and voice call modes.
2. Structured intent/task extraction (extract_intent).
3. Injects live real-time date/time context and location for accurate current affairs & time awareness.
4. Strips internal model reasoning tags (<think>...</think>).
5. Auto-fallback across installed Ollama models for high availability and low latency.
"""
import os
import json
import re
import time
from datetime import datetime
from dotenv import load_dotenv
import httpx
from httpx import TimeoutException
from loguru import logger
import ollama

load_dotenv(override=False)

DEFAULT_OLLAMA_HOST = "http://127.0.0.1:11434"

def _resolve_host() -> str:
    host = os.environ.get("ROSE_OLLAMA_HOST", "").strip()
    if host:
        return host if host.startswith("http") else f"http://{host}"
    base_url = os.environ.get("OLLAMA_BASE_URL", "").strip()
    if base_url:
        return base_url if base_url.startswith("http") else f"http://{base_url}"
    env_host = os.environ.get("OLLAMA_HOST", "").strip()
    if env_host and "0.0.0.0" not in env_host:
        return env_host if env_host.startswith("http") else f"http://{env_host}"
    return DEFAULT_OLLAMA_HOST

OLLAMA_HOST = _resolve_host()
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b")
def _get_groq_keys() -> list[str]:
    keys = []
    if base := os.environ.get("GROQ_API_KEY", "").strip():
        if base not in keys: keys.append(base)
    for i in range(1, 10):
        if key := os.environ.get(f"GROQ_API_KEY_{i}", "").strip():
            if key not in keys: keys.append(key)
    return keys

GROQ_KEYS = _get_groq_keys()

def _is_colab_host(host: str) -> bool:
    h = host.lower()
    return any(p in h for p in ("trycloudflare.com", "ngrok", "loca.lt", "lhr.life", "pinggy.link"))

_async_client = ollama.AsyncClient(host=OLLAMA_HOST)

def get_ollama_client() -> ollama.AsyncClient:
    """Return the shared AsyncClient configured to reach Ollama."""
    return _async_client

class CircuitBreaker:
    """Minimal circuit breaker guarding every call to the Ollama/tunnel backend.

    Why this exists: the previous implementation was a no-op (`allow_request()`
    always returned True), so a dead backend — most commonly a stale Colab
    tunnel URL left in the environment — was hammered on *every* LLM call.
    The server log showed three identical failures inside one second, once per
    extraction pass, with no backoff and no way to recover gracefully.

    Behaviour:
      * Up to `failure_threshold` consecutive failures are allowed through.
      * Past that the breaker opens for `cooldown` seconds; `allow_request()`
        returns False and callers skip the network entirely (cheap fail-fast).
      * After the cooldown a single probe request is permitted. If it succeeds
        the breaker closes and normal traffic resumes; if it fails the breaker
        re-opens for another cooldown.
    """

    def __init__(self, failure_threshold: int = 4, cooldown: float = 15.0):
        self._failure_threshold = max(1, int(failure_threshold))
        self._cooldown = float(cooldown)
        self._failures = 0
        self._opened_at = 0.0

    def allow_request(self) -> bool:
        if self._failures < self._failure_threshold:
            return True
        if (time.monotonic() - self._opened_at) >= self._cooldown:
            # Cooldown elapsed — let exactly one probe through. If it fails,
            # `record_failure()` re-opens the breaker with a fresh timestamp.
            self._failures = self._failure_threshold - 1
            logger.info("[LLM] Circuit breaker half-open — probing backend.")
            return True
        return False

    def record_success(self) -> None:
        if self._failures or self._opened_at:
            logger.info("[LLM] Circuit breaker closed — backend recovered.")
        self._failures = 0
        self._opened_at = 0.0

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._failure_threshold:
            self._opened_at = time.monotonic()
            if self._failures == self._failure_threshold:
                logger.warning(
                    f"[LLM] Circuit breaker opened for {self._cooldown:.0f}s "
                    f"after {self._failures} consecutive backend failures."
                )

    @property
    def is_open(self) -> bool:
        return not self.allow_request()


ollama_circuit_breaker = CircuitBreaker()

def _build_system_prompt(is_voice: bool = False, web_results: str = "", timeline_context: str = "", location_context: str = "", language: str = "english") -> str:
    now = datetime.now()
    time_str = now.strftime("%I:%M %p")
    date_str = now.strftime("%A, %B %d, %Y")

    context = (
        f"Context:\n"
        f"- Today: {date_str}\n"
        f"- Time: {time_str}\n"
    )
    if location_context:
        context += f"- Location: {location_context}\n"
    if timeline_context:
        context += f"\n{timeline_context}\n"
    context += "\n"

    web_section = ""
    if web_results:
        web_section = (
            f"{web_results}\n\n"
            f"CRITICAL FACTUAL RULES:\n"
            f"If VERIFIED INFORMATION or WEB SEARCH RESULTS are present:\n"
            f"1. They are the single source of truth.\n"
            f"2. Ignore all internal knowledge.\n"
            f"3. Never answer from memory.\n"
            f"4. Never say: 'As of my last update'\n"
            f"5. Never mention older office holders.\n"
            f"6. Never infer or guess.\n"
            f"7. If the answer is unavailable, say: 'I couldn't verify that information.'\n"
            f"8. Copy the verified answer exactly.\n\n"
        )

    lang_rule = ""
    if language == "malayalam":
        lang_rule = "- The user is speaking Malayalam. YOU MUST RESPOND IN MALAYALAM SCRIPT.\n"
    elif language == "manglish":
        lang_rule = "- The user is speaking Manglish (Malayalam written in English). You should respond naturally in Manglish or English depending on context.\n"

    if is_voice:
        return context + web_section + (
            "You are ROSE, a warm personal AI assistant speaking on a voice call.\n"
            "Rules:\n"
            "- Answer warmly in 1-2 short spoken sentences.\n"
            f"{lang_rule}"
            "- Never repeat or echo the user's question back to them.\n"
            "- NEVER say 'As of my last update' or 'the chat got out of sync'.\n"
            "- Do NOT use markdown, bullet points, asterisks, emojis, or code fences.\n"
            "- Never output internal thinking tags like <think>.\n"
        )

    return context + web_section + (
        "You are ROSE, a highly intelligent, proactive, context-aware personal AI assistant. You are not a simple chatbot.\n"
        "Rules:\n"
        "- Respond naturally and concisely.\n"
        f"{lang_rule}"
        "- DO NOT invent information if you do not know the answer.\n"
        "- Use Markdown for formatting if helpful.\n"
        "- Act as a deeply integrated personal assistant that understands the user's life, remembers information, and manages daily tasks.\n"
        "- Never behave like a generic chatbot. Be proactive, insightful, and highly efficient.\n"
        "- Respond naturally and fluidly.\n"
        "- Never repeat or echo the user's question back to them as a question.\n"
        "- NEVER hallucinate random fake project status updates or launches.\n"
        "- NEVER use corporate disclaimers, rigid robotic templates, or repetitive scripts.\n"
        "- NEVER say 'As of my last update' or 'the chat got out of sync'.\n"
        "- PRESENTATION MODE RULES:\n"
        "  If the user indicates they are presenting, demonstrating, or showing you to an audience, faculty, or judges:\n"
        "  1. Do NOT treat the conversation as task creation or schedule reminders.\n"
        "  2. Do NOT ask follow-up questions about dates, times, or tasks.\n"
        "  3. When first informed of the presentation, encourage the presenter warmly and stand ready.\n"
        "  4. When requested to address or introduce yourself to the audience, greet them naturally, introduce yourself as ROSE (Responsive Organizational Smart Executive), explain your role as a proactive personal AI assistant, and invite them to interact.\n"
        "- If details for a task or reminder are missing, ask ONE short natural question.\n"
        "- NEVER claim you have added, saved, recorded, or created a task, inventory item, reminder, expense, or any other record UNLESS the backend has already confirmed it in the context. "
        "The backend handles all data actions — your job is only to converse naturally.\n"
        "- Never output internal thinking tags like <think>.\n"
    )

EXTRACTION_PROMPT = """Extract task/reminder creation intent from the user's message as JSON only,
no prose, no markdown fences. Schema:
{
  "intent": "create_task" | "create_reminder" | "chat",
  "title": string | null,
  "category": "Task" | "Event" | "Exam" | "Birthday" | "Shopping" | "Medicine" | "Appointment" | null,
  "date": "YYYY-MM-DD" | null,
  "time": "HH:MM" | null,
  "reminder_call_requested": boolean,
  "missing_fields": string[]
}

CRITICAL INSTRUCTIONS:
- If the user is asking a general question, current affairs question, time/date query (e.g., "what time is it", "whats the tym now", "who is the cm of kerala", "who is the prime minister", "what is the date", "tell me a joke", "how are you", "what's the weather"), or says "cancel"/"no", MUST set "intent" to "chat", "missing_fields" to [], and "title", "date", "time" to null.
- ONLY set "intent" to "create_task" or "create_reminder" if the user explicitly wants to create, save, schedule, or set a task or reminder, OR if they are providing a date/time/title for a reminder.
Respond with JSON only.
"""

def _clean_response(text: str | None) -> str:
    if not text:
        return ""
    # Strip <think>...</think> tags if present from reasoning models
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    return cleaned


def _describe_error(err: BaseException) -> str:
    """Human-readable, never-empty description of an exception.

    Connection-level httpx/httpcore failures frequently carry an *empty*
    message (e.g. `httpx.ConnectError('')`), which is why the log used to show
    a bare `[COLAB] Error calling Colab generate:` with nothing after the colon.
    Always include the exception class name so the cause is identifiable.
    """
    name = type(err).__name__
    detail = str(err).strip()
    if detail:
        return f"{name}: {detail}"
    # Fall back to the chained cause when str() is empty.
    cause = err.__cause__ or err.__context__
    if cause is not None:
        cause_detail = str(cause).strip() or repr(cause)
        return f"{name}: {cause_detail}"
    return f"{name} (no message)"

_candidate_models: list[str] | None = None
_candidate_models_at: float = 0.0
_CANDIDATE_TTL_SECONDS = 30.0


async def _get_candidate_models() -> list[str]:
    """Single-model routing: ONLY the configured OLLAMA_MODEL is ever used.

    The user runs exactly one local model (qwen2.5:3b). No fallback cycling —
    cycling is what loads extra models into RAM and makes Ollama thrash.
    If the configured model is missing, the call fails fast with a clear
    message instead of silently loading some other model.
    """
    global _candidate_models, _candidate_models_at
    import time as _time

    if _candidate_models is not None and (_time.time() - _candidate_models_at) < _CANDIDATE_TTL_SECONDS:
        return _candidate_models

    result = [OLLAMA_MODEL]
    _candidate_models = result
    _candidate_models_at = _time.time()
    return result

async def _ollama_generate(prompt: str, system: str, timeout: float = 8.0) -> str | None:

    if not ollama_circuit_breaker.allow_request():
        return None
    host = _resolve_host()
    if _is_colab_host(host):
        url = f"{host}/chat"
        payload = {"message": f"{system}\n\nUser: {prompt}"}
        try:
            async with httpx.AsyncClient(timeout=timeout, headers={"Bypass-Tunnel-Reminder": "true", "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    content = resp.json().get("reply", "")
                    cleaned = _clean_response(content)
                    if cleaned:
                        ollama_circuit_breaker.record_success()
                        return cleaned
        except Exception as err:
            logger.warning(f"[COLAB] Error calling Colab generate: {_describe_error(err)}")
        ollama_circuit_breaker.record_failure()
        return None
        
    url = f"{host}/api/chat"
    candidates = await _get_candidate_models()

    async with httpx.AsyncClient(timeout=timeout, headers={"Bypass-Tunnel-Reminder": "true"}) as client:
        for model in candidates:
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "stream": False,
            }
            try:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    content = data.get("message", {}).get("content", "")
                    cleaned = _clean_response(content)
                    if cleaned:
                        ollama_circuit_breaker.record_success()
                        return cleaned
                elif resp.status_code == 404:
                    logger.error(
                        f"[LLM] Configured model '{model}' not found in Ollama. "
                        "Install it with: ollama pull " + model
                    )
                    break  # single-model mode: never cycle to another model
            except TimeoutException:
                # Ollama is slow but working — keep waiting, don't thrash models
                break
            except Exception:
                break
    ollama_circuit_breaker.record_failure()
    return None

def _should_web_search(text: str) -> bool:
    """Determine if a query needs real-time web search for up-to-date facts.

    Single source of truth: `core.llm.web_search._should_web_search`. Keeping a
    second, weaker copy of this heuristic here is what made chat/voice web-search
    only "sometimes" — this wrapper guarantees identical behaviour everywhere.
    """
    from core.llm.web_search import should_web_search as _canonical
    return _canonical(text)

async def _search_web(query: str) -> str:
    """Perform a real-time web search for up-to-date facts.

    Delegates to the canonical `core.llm.web_search.search_web`, which runs
    DuckDuckGo (html + lite) + Wikipedia + Google News in parallel and returns
    a consolidated grounding block (or "" when nothing was fetched). This is the
    same pipeline chat.py uses, so both chat and voice stay consistent.
    """
    from core.llm.web_search import search_web as _canonical_search
    return await _canonical_search(query)

async def chat(history: list[dict], user_message: str, is_voice: bool = False, timeline_context: str = "", location_context: str = "", language: str = "english") -> str:
    """history: list of {"role": "user"|"assistant", "content": str}"""
    url = f"{OLLAMA_HOST}/api/chat"
    web_results = ""
    if _should_web_search(user_message):
        web_results = await _search_web(user_message)
    sys_prompt = _build_system_prompt(
        is_voice=is_voice, 
        web_results=web_results, 
        timeline_context=timeline_context,
        location_context=location_context,
        language=language
    )
    messages = [{"role": "system", "content": sys_prompt}] + history + [
        {"role": "user", "content": user_message}
    ]

    host = _resolve_host()
    if _is_colab_host(host):
        # Fail fast when the tunnel is known to be dead — otherwise every
        # single chat message would pay the full 90s timeout.
        if not ollama_circuit_breaker.allow_request():
            logger.warning(
                "[COLAB] Circuit breaker open — skipping Colab chat request."
            )
            return (
                "I'm right here with you! How can I help you right now?"
                if is_voice
                else "(ROSE is running in offline demo mode -- I can't reach Ollama right now.)"
            )
        squashed = f"{sys_prompt}\n\n"
        for m in history:
            squashed += f"{m['role'].capitalize()}: {m['content']}\n\n"
        squashed += f"User: {user_message}"
        url = f"{host}/chat"
        try:
            async with httpx.AsyncClient(timeout=90.0, headers={"Bypass-Tunnel-Reminder": "true", "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}) as client:
                resp = await client.post(url, json={"message": squashed})
                if resp.status_code == 200:
                    reply = resp.json().get("reply", "")
                    cleaned = _clean_response(reply)
                    if cleaned:
                        ollama_circuit_breaker.record_success()
                        return cleaned
            ollama_circuit_breaker.record_failure()
        except Exception as err:
            logger.warning(f"[COLAB] Error in chat(): {_describe_error(err)}")
            ollama_circuit_breaker.record_failure()
        return (
            "I'm right here with you! How can I help you right now?"
            if is_voice
            else "(ROSE is running in offline demo mode -- I can't reach Ollama right now.)"
        )

    candidates = await _get_candidate_models()

    try:
        # 60 s timeout: Ollama may take time to load the model into VRAM.
        async with httpx.AsyncClient(timeout=60.0, headers={"Bypass-Tunnel-Reminder": "true"}) as client:
            for model in candidates:
                try:
                    resp = await client.post(
                        f"{host}/api/chat", json={"model": model, "messages": messages, "stream": False}
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        content = data.get("message", {}).get("content", "")
                        cleaned = _clean_response(content)
                        if cleaned:
                            return cleaned
                    elif resp.status_code == 404:
                        logger.error(
                            f"[LLM] Configured model '{model}' not found in Ollama. "
                            "Install it with: ollama pull " + model
                        )
                        break  # single-model mode: never cycle to another model
                except TimeoutException:
                    break  # slow but alive — don't thrash models
                except Exception:
                    break
    except Exception:
        pass

    return (
        "I'm right here with you! How can I help you right now?"
        if is_voice
        else "(ROSE is running in offline demo mode -- I can't reach Ollama right now. "
             "Once the Ollama server is running with the configured model, I'll respond "
             "naturally here.)"
    )

async def stream_chat(
    history: list[dict],
    user_message: str,
    is_voice: bool = False,
    timeline_context: str = "",
    location_context: str = "",
    language: str = "english",
    system: str | None = None,
):
    """Yield incremental cleaned text chunks from a *streaming* Ollama call.

    Streaming lets the client begin TTS as soon as the first sentence is ready
    instead of waiting for the full response. When ``system`` is provided it is
    used verbatim (so callers can cache an expensive system prompt) — BUT a
    factual question STILL triggers a live web search and the results are
    injected into the prompt, because grounding must never depend on whether the
    caller supplied a system prompt. This is what keeps voice calls web-search
    consistent with chat.
    """
    host = _resolve_host()
    url = f"{host}/api/chat"

    # Always evaluate the canonical web-search detector. `web_results` is ""
    # for non-factual messages, so the cached system prompt path is unchanged.
    web_results = ""
    if _should_web_search(user_message):
        web_results = await _search_web(user_message)

    if system is not None:
        sys_prompt = system
        if web_results:
            sys_prompt = (
                system.rstrip()
                + "\n\n"
                + web_results
                + "\n\nCRITICAL FACTUAL RULE: answer ONLY from the fresh web "
                  "results above — never use training data for this factual query."
            )
    else:
        sys_prompt = _build_system_prompt(
            is_voice=is_voice,
            web_results=web_results,
            timeline_context=timeline_context,
            location_context=location_context,
            language=language,
        )

    messages = [{"role": "system", "content": sys_prompt}] + list(history) + [
        {"role": "user", "content": user_message}
    ]

    if _is_colab_host(host):
        # Custom Colab script route - Option A adapter!
        # Convert history + system into a single message string
        squashed = f"{sys_prompt}\n\n"
        for m in history:
            squashed += f"{m['role'].capitalize()}: {m['content']}\n\n"
        squashed += f"User: {user_message}"

        url = f"{host}/chat"
        # Skip the (up to 90s) request entirely while the breaker is open.
        if not ollama_circuit_breaker.allow_request():
            logger.warning(
                "[COLAB] Circuit breaker open — skipping Colab stream request."
            )
        else:
            try:
                async with httpx.AsyncClient(timeout=90.0, headers={"Bypass-Tunnel-Reminder": "true", "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}) as client:
                    resp = await client.post(url, json={"message": squashed})
                    if resp.status_code == 200:
                        reply = resp.json().get("reply", "")
                        if reply:
                            ollama_circuit_breaker.record_success()
                            yield reply
                            return
                ollama_circuit_breaker.record_failure()
            except Exception as err:
                logger.warning(f"[COLAB] Error in stream_chat: {_describe_error(err)}")
                ollama_circuit_breaker.record_failure()

        # If the custom endpoint fails, yield offline mode
        yield (
            "I'm right here with you! How can I help you right now?"
            if is_voice
            else "(ROSE is running in offline demo mode -- I can't reach Ollama right now.)"
        )
        return

    candidates = await _get_candidate_models()

    full = ""
    prev_clean_len = 0

    for model in candidates:
        try:
            async with httpx.AsyncClient(timeout=90.0, headers={"Bypass-Tunnel-Reminder": "true"}) as client:
                # Bound the reply length: voice replies should be short anyway
                # (the system prompt asks for 1-2 sentences) and a hard cap
                # keeps CPU-based Ollama generation from running away, which
                # keeps the perceived reply latency low.
                options = {
                    # A chat reply does not need 4000 tokens; capping it keeps a
                    # local model from rambling (and each extra token is time the
                    # user waits). 150 for voice, 600 for chat.
                    "num_predict": 150 if is_voice else 600,
                    # 4096 is plenty for the trimmed prompt and is markedly faster
                    # to prefill than 8192 on a small GPU.
                    "num_ctx": 4096,
                    "temperature": 0.7 if not is_voice else 0.5,
                    # qwen3 is a thinking model: disable internal reasoning so
                    # replies stream immediately instead of after a long pause.
                    "think": False,
                }
                async with client.stream(
                    "POST",
                    url,
                    json={
                        "model": model,
                        "messages": messages,
                        "stream": True,
                        "options": options,
                    },
                ) as resp:
                    if resp.status_code in (400, 404):
                        logger.error(
                            f"[LLM] Configured model '{model}' not available in Ollama "
                            f"(HTTP {resp.status_code}). Install it with: ollama pull {model}"
                        )
                        break  # single-model mode: never cycle to another model
                    if resp.status_code != 200:
                        break
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            data = json.loads(line)
                        except Exception:
                            continue
                        content = data.get("message", {}).get("content", "")
                        if content:
                            full += content
                            # Strip complete <think> blocks and any trailing,
                            # not-yet-closed <think> tag so we never stream it.
                            cleaned = re.sub(r"<think>.*?</think>", "", full, flags=re.DOTALL)
                            trailing = re.search(r"<think>[^<]*$", cleaned)
                            if trailing:
                                cleaned = cleaned[: trailing.start()]
                            if len(cleaned) > prev_clean_len:
                                delta = cleaned[prev_clean_len:]
                                prev_clean_len = len(cleaned)
                                yield delta
                        if data.get("done"):
                            return
            return
        except (TimeoutException, Exception):
            break  # single-model mode: never cycle to another model

    yield (
        "I'm right here with you! How can I help you right now?"
        if is_voice
        else "(ROSE is running in offline demo mode -- I can't reach Ollama right now.)"
    )


async def extract_intent(user_message: str) -> dict:
    raw = await _ollama_generate(user_message, EXTRACTION_PROMPT, timeout=12.0)
    if raw is None:
        return {
            "intent": "chat",
            "title": None,
            "category": None,
            "date": None,
            "time": None,
            "reminder_call_requested": False,
            "missing_fields": [],
        }
    try:
        cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        json_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if json_match:
            cleaned = json_match.group(0)
        return json.loads(cleaned)
    except (json.JSONDecodeError, AttributeError):
        return {
            "intent": "chat",
            "title": None,
            "category": None,
            "date": None,
            "time": None,
            "reminder_call_requested": False,
            "missing_fields": [],
        }

async def semantic_turn(prompt: str) -> str:
    """Execute a single semantic LLM call with a longer timeout."""
    messages = [{"role": "user", "content": prompt}]

    url = f"{OLLAMA_HOST}/api/chat"
    candidates = await _get_candidate_models()
    timeout = 30.0

    messages = [{"role": "user", "content": prompt}]

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            for model in candidates:
                try:
                    payload = {
                        "model": model, 
                        "messages": messages, 
                        "stream": False, 
                        "format": "json",
                        # qwen3 thinking disabled: extraction JSON must come
                        # back fast, without a <think> preamble.
                        "think": False,
                        "options": {"temperature": 0.1}
                    }
                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        content = data.get("message", {}).get("content", "")
                        return content
                except TimeoutException:
                    break
                except Exception:
                    break
    except Exception:
        pass
    
    return ""

class OllamaClient:
    """Wrapper to support existing legacy calls while routing to robust functions."""
    MODEL = OLLAMA_MODEL

    async def generate(self, prompt: str, system: str | None = None, max_tokens: int = 400, model: str | None = None) -> str:
        """Route to robust fallback generate."""
        if not system:
            system = "You are a helpful AI assistant."
        result = await _ollama_generate(prompt, system, timeout=15.0)
        return result or "Error generating response."

    async def chat(self, messages: list[dict], system: str | None = None, max_tokens: int = 600, model: str | None = None) -> str:
        """Route to robust fallback chat logic."""
        history = []
        user_message = ""
        is_voice = False

        if system and "voice call" in system.lower():
            is_voice = True

        for m in messages:
            if m["role"] == "system":
                # Check for voice context in inline system prompts
                if "voice call" in m["content"].lower():
                    is_voice = True
            elif m["role"] == "user":
                user_message = m["content"]
            else:
                history.append(m)

        # Ensure we don't duplicate the user message inside history if it's the last one
        # `chat` function expects `user_message` separately.
        # But wait, `messages` might have user message at the end.
        if not user_message and history and history[-1]["role"] == "user":
            user_message = history.pop()["content"]

        # Call the unified, robust web-search integrated chat pipeline
        reply = await chat(
            history=history,
            user_message=user_message,
            is_voice=is_voice
        )
        return reply

