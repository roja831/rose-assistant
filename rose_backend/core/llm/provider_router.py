"""
ROSE Hybrid AI Provider Router.

Adds an OPTIONAL cloud-routing + streaming layer around the EXISTING local
Ollama pipeline (core/llm/llm_client.py). The local pipeline is the terminal
fallback and is never modified.

Routing priority (automatic, per request):

    USER REQUEST
        ↓
    INTERNET AVAILABLE?
        ↓
    YES
        ↓
    OLLAMA CLOUD ──success──► STREAM RESPONSE
        │  failure / 429 / timeout / auth / quota
        ↓
    GROQ ──success──► STREAM RESPONSE
        │  failure
        ↓
    EXISTING LOCAL OLLAMA ──► RESPONSE

    NO INTERNET ──► LOCAL OLLAMA ──► RESPONSE

Security:
- API keys are read ONLY from the environment (OLLAMA_API_KEY / GROQ_API_KEY).
  They are never logged, stored, or returned in responses.
- Cloud is an OPTIMIZATION. With no keys or no internet, ROSE behaves exactly
  as before (local-only), so the offline pipeline STT -> local Ollama -> ROSE
  logic -> DB -> TTS never depends on a cloud provider.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import AsyncIterator

import httpx
from loguru import logger

# ─── Endpoints (public constants; nothing secret) ─────────────────────────────

OLLAMA_CLOUD_BASE = os.environ.get("ROSE_OLLAMA_CLOUD_BASE", "").strip() or "https://ollama.com"
OLLAMA_CLOUD_CHAT_URL = f"{OLLAMA_CLOUD_BASE}/api/chat"
OLLAMA_CLOUD_TAGS_URL = f"{OLLAMA_CLOUD_BASE}/api/tags"

GROQ_BASE = "https://api.groq.com/openai/v1"
GROQ_CHAT_URL = f"{GROQ_BASE}/chat/completions"

GROK_BASE = "https://api.x.ai/v1"
GROK_CHAT_URL = f"{GROK_BASE}/chat/completions"

_UA = "Mozilla/5.0 (ROSE-Provider-Router)"

# Task categories used for model selection:
#   "chat" / "complex_reasoning"  -> strong conversational model
#   "extraction" / "structured_extraction" / "entity_extraction" / "classification"
#                               -> lightweight model (fast + cheap)
TASK_CHAT = "chat"
LIGHT_TASKS = {
    "extraction",
    "structured_extraction",
    "entity_extraction",
    "classification",
    "simple_classification",
}

# ─── Configuration helpers (no hard-coded keys) ───────────────────────────────

def _env(*names: str, default: str | None = None) -> str | None:
    for n in names:
        v = os.environ.get(n, "").strip()
        if v:
            return v
    return default

def _grok_api_key() -> str | None:
    return _env("GROK_API_KEY")

# ─── Groq key pool (round-robin rotation on 429) ──────────────────────────────
# Reads GROQ_API_KEY (primary) + GROQ_API_KEY_1 … GROQ_API_KEY_9.
# On a 429 from any key the rotator advances to the next one so all keys
# are exhausted before the provider is marked unavailable.

def _build_groq_key_pool() -> list[str]:
    keys: list[str] = []
    if base := os.environ.get("GROQ_API_KEY", "").strip():
        keys.append(base)
    for i in range(1, 10):
        if k := os.environ.get(f"GROQ_API_KEY_{i}", "").strip():
            if k not in keys:
                keys.append(k)
    return keys

_groq_key_pool: list[str] = _build_groq_key_pool()
_groq_key_index: int = 0  # global round-robin cursor

def _get_groq_pool() -> list[str]:
    global _groq_key_pool
    if not _groq_key_pool:
        _groq_key_pool = _build_groq_key_pool()
    return _groq_key_pool

def _groq_api_key() -> str | None:
    """Return the *primary* Groq key (used only for key-presence checks)."""
    pool = _get_groq_pool()
    return pool[0] if pool else None

def _groq_next_key() -> str | None:
    """Advance round-robin cursor and return the next available key, or None."""
    global _groq_key_index
    pool = _get_groq_pool()
    if not pool:
        return None
    _groq_key_index = (_groq_key_index + 1) % len(pool)
    return pool[_groq_key_index]


def _flag(name: str, default: bool = False) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if not v:
        return default
    return v in ("1", "true", "yes", "on")


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except (TypeError, ValueError):
        return default


# Timeouts. NOTE: no artificial sleeps — these are network deadlines only.
NET_TIMEOUT = _float_env("ROSE_NET_TIMEOUT", 3.0)                  # internet probe
CLOUD_CHAT_TIMEOUT = _float_env("ROSE_CLOUD_TIMEOUT", 30.0)        # chat stream ceiling
EXTRACTION_CLOUD_TIMEOUT = _float_env("ROSE_EXTRACTION_CLOUD_TIMEOUT", 10.0)

INTERNET_TTL_SECONDS = _float_env("ROSE_INTERNET_TTL", 15.0)       # how often we re-probe
CLOUD_MODEL_TTL_SECONDS = _float_env("ROSE_CLOUD_MODEL_TTL", 3600.0)

# Model configuration — env-tunable; defaults only used when the cloud model
# catalog cannot be reached.
MODEL_CHAT_OLLAMA_CLOUD = _env("ROSE_OLLAMA_CLOUD_MODEL", default="")
MODEL_LIGHT_OLLAMA_CLOUD = _env("ROSE_OLLAMA_CLOUD_LIGHT_MODEL", default="")
MODEL_CHAT_GROQ = _env("ROSE_GROQ_MODEL", default="qwen/qwen3.8-27b")
MODEL_LIGHT_GROQ = _env("ROSE_GROQ_LIGHT_MODEL", default="openai/gpt-oss-20b")

DEFAULT_CLOUD_MODEL = "gpt-oss:120b"
DEFAULT_LIGHT_CLOUD_MODEL = "gemma3:4b"


def cloud_enabled() -> bool:
    """Master switch for the optional cloud tier (Ollama Cloud -> Groq).

    DEFAULT: OFF — ROSE runs entirely on the LOCAL Ollama model. This is
    deliberate: an unconfigured install must never burn cloud tokens, hit rate
    limits, or add network latency to a reply.

    To opt in to the cloud tier, set `ROSE_ENABLE_CLOUD=1` (and provide
    `OLLAMA_API_KEY` / `GROQ_API_KEY`). Even then the local Ollama pipeline
    remains the terminal fallback, so a reply can never fail outright.
    """
    return _flag("ROSE_ENABLE_CLOUD", default=False)


def demo_mode_on() -> bool:
    """ROSE_DEMO_MODE=1 -> prefer cloud (higher-quality) replies but NEVER
    disable the local fallback — a live presentation can never break."""
    return _flag("ROSE_DEMO_MODE", default=False)


# Background extraction/classification ALWAYS uses LOCAL Ollama first with a
# short timeout so it never competes with the chat reply for the cloud token
# budget (keeps user-visible replies fast). Only if local is unavailable does
# it fall back to the cloud route.
EXTRACTION_LOCAL_FIRST = _flag("ROSE_EXTRACTION_LOCAL_FIRST", True)


async def route_generate_local_first(
    prompt: str,
    system: str | None = None,
    *,
    timeout: float = 8.0,
    task: str = TASK_CHAT,
) -> str | None:
    """Local-first generation for lightweight background tasks (extraction,
    classification, entity detection). Uses LOCAL Ollama with a short timeout so
    background extraction NEVER competes with the chat reply for the cloud token
    budget. Falls back to the cloud route only when local is unavailable."""
    from core.llm import llm_client as _local

    # Local Ollama with a generous-but-bounded timeout. This runs in the
    # background task, so even a cold-model first load never delays the visible
    # reply - it just avoids consuming the cloud budget extraction doesn't need.
    try:
        local = await _local._ollama_generate(prompt, system, timeout=6.0)
        if local:
            return local
    except Exception:
        pass
    return await route_generate(prompt, system, timeout=timeout, task=task)


def _ollama_cloud_api_key() -> str | None:
    k = _env("OLLAMA_API_KEY")
    return k if k else None


def _grok_api_key() -> str | None:
    k = _env("GROK_API_KEY")
    return k if k else None


def _groq_api_key() -> str | None:
    k = _env("GROQ_API_KEY")
    return k if k else None

def provider_summary() -> dict:
    """Non-secret configuration summary (API keys are never exposed).

    Reports whether each cloud provider is configured, which models are in use
    (env override or resolved default), demo-mode status, and the last known
    network state. Safe to expose to operators / Demo Mode tooling.
    """
    return {
        "cloud_enabled": cloud_enabled(),
        "demo_mode": demo_mode_on(),
        "ollama_cloud_configured": _ollama_cloud_api_key() is not None,
        "groq_configured": _groq_api_key() is not None,
        "ollama_cloud_chat_model": _resolve_cloud_model_name(light=False, cached_only=True),
        "ollama_cloud_light_model": _resolve_cloud_model_name(light=True, cached_only=True),
        "groq_chat_model": MODEL_CHAT_GROQ,
        "groq_light_model": MODEL_LIGHT_GROQ,
        "internet_available": internet_available_sync(),
    }

# ─── Internet availability (cached so offline never re-hammers the cloud) ────

_net_state: bool | None = None
_net_checked_at = 0.0


def internet_available_sync() -> bool:
    return _net_state is True


async def internet_available() -> bool:
    """Check connectivity. Result is cached for INTERNET_TTL_SECONDS so we do
    NOT repeatedly retry cloud services while offline; when connectivity
    returns, the cache expires and cloud is automatically available again."""
    global _net_state, _net_checked_at
    now = time.monotonic()
    if _net_state is not None and (now - _net_checked_at) < INTERNET_TTL_SECONDS:
        return _net_state

    ok = await _probe_internet()
    if ok != _net_state:
        if ok:
            logger.info("[ROUTER] Network is back — cloud providers are available again.")
        else:
            logger.info("[ROUTER] Network unavailable — staying on local Ollama.")
    _net_state = ok
    _net_checked_at = now
    return ok


async def _probe_internet() -> bool:
    """Fast concurrent probe. Any reachable endpoint counts as 'online' — a
    single unreachable host must not flip us offline."""

    async def _probe(url: str) -> bool:
        try:
            async with httpx.AsyncClient(
                timeout=NET_TIMEOUT,
                headers={"User-Agent": _UA},
                follow_redirects=True,
            ) as client:
                r = await client.get(url)
                return r.status_code < 500
        except Exception:
            return False

    results = await asyncio.gather(
        _probe("https://www.gstatic.com/generate_204"),
        _probe("https://www.google.com/generate_204"),
        _probe(f"{OLLAMA_CLOUD_BASE}/"),
    )
    return any(results)
# ─── Provider circuit breakers (cooldown after failures) ─────────────────────

class _ProviderGate:
    """Tracks a provider's health so we stop hammering it while it is down."""

    def __init__(self, name: str):
        self.name = name
        self._failures = 0
        self._cooldown_until = 0.0

    def can_try(self) -> bool:
        return time.monotonic() >= self._cooldown_until

    def record_success(self) -> None:
        self._failures = 0
        self._cooldown_until = 0.0

    def record_failure(self, reason: str) -> None:
        self._failures += 1
        # Shorter backoff: 3s -> 6s -> 12s -> max 30s.
        # Live voice interactions happen every 3-5 seconds; a 300s lock-out ruins calls.
        backoff = min(30.0, 3.0 * (2 ** min(self._failures - 1, 4)))
        self._cooldown_until = time.monotonic() + backoff
        logger.warning(
            f"[ROUTER] {self.name} marked unavailable ({reason}); "
            f"next attempt in ~{backoff:.1f}s"
        )


_ollama_cloud_gate = _ProviderGate("ollama_cloud")
_groq_gate = _ProviderGate("groq")


def _gate_for(name: str) -> _ProviderGate:
    if name == "groq":
        return _groq_gate
    return _ollama_cloud_gate


# Monitoring hook: lets operators clear cooldowns without a restart.
def reset_provider_health() -> None:
    global _net_state
    _ollama_cloud_gate.record_success()
    _groq_gate.record_success()
    _net_state = None


class _ProviderUnavailable(Exception):
    """Raised (with a safe reason) when a cloud provider fails -> fallback."""

    def __init__(self, reason: str, *, status: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.status = status


# ─── Ollama Cloud model catalog (cached; never blocks the first attempt) ────

_cloud_models: list[str] = []
_cloud_models_at = 0.0


async def _ollama_cloud_models() -> list[str]:
    global _cloud_models, _cloud_models_at
    now = time.monotonic()
    if _cloud_models and (now - _cloud_models_at) < CLOUD_MODEL_TTL_SECONDS:
        return _cloud_models
    key = _ollama_cloud_api_key()
    if not key:
        return []
    try:
        async with httpx.AsyncClient(
            timeout=NET_TIMEOUT, headers={"User-Agent": _UA}
        ) as client:
            resp = await client.get(
                OLLAMA_CLOUD_TAGS_URL,
                headers={"Authorization": f"Bearer {key}"},
            )
        if resp.status_code == 200:
            names = [
                m.get("name")
                for m in resp.json().get("models", [])
                if isinstance(m, dict) and m.get("name")
            ]
            if names:
                _cloud_models = names
                _cloud_models_at = now
                return _cloud_models
    except Exception:
        pass
    return []


def _resolve_cloud_model_name(*, light: bool, cached_only: bool = False, ignore_env: bool = False) -> str:
    # `ignore_env=True` is used on a 404 retry: the configured env model may be
    # invalid for this account, so we fall back to a catalog-resolved model.
    env_name = None if ignore_env else (MODEL_LIGHT_OLLAMA_CLOUD if light else MODEL_CHAT_OLLAMA_CLOUD)
    if env_name:
        return env_name

    if cached_only:
        return DEFAULT_LIGHT_CLOUD_MODEL if light else DEFAULT_CLOUD_MODEL

    names = _cloud_models
    if not names:
        return DEFAULT_LIGHT_CLOUD_MODEL if light else DEFAULT_CLOUD_MODEL

    if light:
        preferred = [
            n for n in names
            if any(k in n.lower() for k in ("gpt-oss:20b", "gemma3:4b", "llama3.2:3b", "qwen3:4b", "phi4-mini", "gpt-oss-20b"))
        ]
    else:
        preferred = [
            n for n in names
            if any(k in n.lower() for k in ("gpt-oss:120b", "gpt-oss", "qwen3.5", "deepseek-v4-flash"))
        ]
    if not preferred:
        preferred = [names[0]]
    return preferred[0]


# ─── Model selection by task ─────────────────────────────────────────────────

def _is_light_task(task: str) -> bool:
    return (task or TASK_CHAT) in LIGHT_TASKS


def _provider_model(name: str, task: str) -> str:
    if name == "groq":
        return MODEL_LIGHT_GROQ if _is_light_task(task) else MODEL_CHAT_GROQ
    if name == "grok":
        return "grok-2-latest"
    return _resolve_cloud_model_name(light=_is_light_task(task))


def _provider_options(name: str, *, is_voice: bool, task: str) -> dict:
    """Provider-specific generation options (mirrors the local client's bounds:
    short replies in voice mode, temperature tuned like the local pipeline).
    Extraction uses a low temperature so JSON stays deterministic."""
    is_light = _is_light_task(task)
    temperature = 0.1 if is_light else (0.5 if is_voice else 0.7)
    max_predict = 150 if is_voice else (600 if is_light else 4000)
    if name == "groq":
        return {"temperature": temperature, "max_tokens": max_predict}
    return {"temperature": temperature, "num_predict": max_predict, "num_ctx": 8192}


# ─── Message normalisation (same contract as llm_client.OllamaClient.chat) ───

def _clean_response(text: str | None) -> str:
    """Strip reasoning tags the same way llm_client does."""
    if not text:
        return ""
    return re.sub(r"\s*<thinking>.*?</thinking>", "", text, flags=re.DOTALL).strip()


def _normalize_messages(messages: list[dict]) -> tuple[str | None, list[dict], str | None]:
    """Split a caller-style message list into (inline_system, history, user).

    Mirrors OllamaClient.chat semantics: the first `system` entry becomes the
    system prompt, the last user message is the active prompt, everything else
    is history (system entries dropped). New callers that already pass `system`
    separately simply provide one user message — unchanged behaviour.
    """
    inline_system: str | None = None
    history: list[dict] = []
    user_message: str | None = None

    for m in messages:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        content = m.get("content")
        if not content or not role:
            continue
        if role == "system":
            if inline_system is None:
                inline_system = content
            continue
        if role == "user":
            user_message = content
        else:
            history.append({"role": role, "content": content})

    return inline_system, history, user_message


# ─── Cloud payload budget ──────────────────────────────────────────────────────
# Cloud providers (especially Groq on the free tier) reject oversized request
# bodies: Groq's free tier allows only 8000 tokens-per-minute and returns
# HTTP 413/429 (`rate_limit_exceeded`) when a single chat request plus the
# per-message background extractions together exceed that budget.
# We keep the ACTIVE user message intact, always keep the newest history
# message, and trim the system prompt + older history so the total stays far
# below a single request's fair share. This only affects the cloud path — the
# local Ollama fallback still receives the caller's original, untrimmed
# history.
CLOUD_SYSTEM_MAX_CHARS = 24000       # ~6k tokens
CLOUD_HISTORY_MSG_MAX_CHARS = 1200   # ~300 tokens per history entry
CLOUD_PAYLOAD_MAX_CHARS = 30000      # fits inside 8k TPM window (Llama3 supports much larger)


def _cap(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n…[context trimmed]"


def _build_cloud_messages(
    history: list[dict], user_message: str, system: str | None
) -> list[dict]:
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": _cap(system, CLOUD_SYSTEM_MAX_CHARS)})

    # Normalise + cap each history entry, then keep the newest entries that fit
    # within the remaining budget (always keep at least the newest message).
    capped_history = [
        {
            "role": h.get("role", "user"),
            "content": _cap(h.get("content") or "", CLOUD_HISTORY_MSG_MAX_CHARS),
        }
        for h in history
        if isinstance(h, dict)
    ]
    budget = CLOUD_PAYLOAD_MAX_CHARS - len(user_message or "")
    used = sum(len(m["content"]) for m in messages)
    kept: list[dict] = []
    for h in reversed(capped_history):
        if kept and used + len(h["content"]) > budget:
            break
        kept.insert(0, h)
        used += len(h["content"])

    messages.extend(kept)
    messages.append({"role": "user", "content": user_message})
    return messages


# ─── Ollama Cloud client (native /api/chat, same wire shape as local) ───────

async def _ollama_cloud_stream(
    messages: list[dict], *, is_voice: bool, task: str, timeout: float
) -> AsyncIterator[str]:
    key = _ollama_cloud_api_key()
    if not key:
        raise _ProviderUnavailable("OLLAMA_API_KEY not set")
    model = _resolve_cloud_model_name(light=False, cached_only=False)

    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "options": _provider_options("ollama_cloud", is_voice=is_voice, task=task),
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": _UA,
    }

    async def _attempt(a_client, model_name: str) -> AsyncIterator[str]:
        payload["model"] = model_name
        async with a_client.stream(
            "POST", OLLAMA_CLOUD_CHAT_URL, json=payload, headers=headers
        ) as resp:
            if resp.status_code == 429:
                raise _ProviderUnavailable("HTTP 429 (rate limit) from Ollama Cloud", status=429)
            if resp.status_code in (401, 403):
                raise _ProviderUnavailable("authentication failed on Ollama Cloud", status=resp.status_code)
            if resp.status_code == 404:
                # Model missing from this account -> try a catalog-resolved name once.
                await _ollama_cloud_models()
                alt = _resolve_cloud_model_name(light=False, cached_only=False, ignore_env=True)
                if alt == model_name:
                    raise _ProviderUnavailable("Ollama Cloud model not found", status=404)
                async for chunk in _attempt(a_client, alt):
                    yield chunk
                return
            if resp.status_code != 200:
                raise _ProviderUnavailable(
                    f"Ollama Cloud status {resp.status_code}", status=resp.status_code
                )
            async for chunk in _consume_ollama_ndjson(resp):
                yield chunk

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            async for chunk in _attempt(client, model):
                yield chunk
    except httpx.TimeoutException as e:
        raise _ProviderUnavailable(f"Ollama Cloud timeout ({type(e).__name__})") from e
    except httpx.HTTPError as e:
        raise _ProviderUnavailable(f"Ollama Cloud connection error: {type(e).__name__}") from e


async def _consume_ollama_ndjson(resp) -> AsyncIterator[str]:
    """Parse Ollama's NDJSON stream (message.content chunks), like local."""
    async for line in resp.aiter_lines():
        if not line.strip():
            continue
        try:
            data = json.loads(line)
        except Exception:
            continue
        content = data.get("message", {}).get("content", "")
        if content:
            yield content
        if data.get("done"):
            return


async def _ollama_cloud_generate(messages: list[dict], *, task: str, timeout: float) -> str:
    key = _ollama_cloud_api_key()
    if not key:
        raise _ProviderUnavailable("OLLAMA_API_KEY not set")
    model = _resolve_cloud_model_name(light=_is_light_task(task), cached_only=False)

    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.1},
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": _UA,
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(OLLAMA_CLOUD_CHAT_URL, json=payload, headers=headers)
            if resp.status_code == 404:
                # Env-configured model invalid for this account -> retry once
                # with a catalog-resolved name.
                await _ollama_cloud_models()
                alt = _resolve_cloud_model_name(
                    light=_is_light_task(task), cached_only=False, ignore_env=True
                )
                if alt and alt != model:
                    retry_payload = {**payload, "model": alt}
                    resp = await client.post(
                        OLLAMA_CLOUD_CHAT_URL, json=retry_payload, headers=headers
                    )
        if resp.status_code == 429:
            raise _ProviderUnavailable("HTTP 429 (rate limit) from Ollama Cloud", status=429)
        if resp.status_code not in (200,):
            raise _ProviderUnavailable(f"Ollama Cloud status {resp.status_code}", status=resp.status_code)
        return _clean_response(resp.json().get("message", {}).get("content", ""))
    except httpx.TimeoutException as e:
        raise _ProviderUnavailable(f"Ollama Cloud timeout ({type(e).__name__})") from e
    except httpx.HTTPError as e:
        raise _ProviderUnavailable(f"Ollama Cloud connection error: {type(e).__name__}") from e


# ─── Grok client (xAI) ───────────────────────────────────────────────────────

async def _grok_stream(
    messages: list[dict], *, is_voice: bool, task: str, timeout: float
) -> AsyncIterator[str]:
    key = _grok_api_key()
    if not key:
        raise _ProviderUnavailable("GROK_API_KEY not set")
    model = _provider_model("grok", task)

    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        **_provider_options("grok", is_voice=is_voice, task=task),
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": _UA,
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST", "https://api.x.ai/v1/chat/completions", json=payload, headers=headers
            ) as resp:
                if resp.status_code == 429:
                    raise _ProviderUnavailable("HTTP 429 (rate limit) from Grok", status=429)
                if resp.status_code in (401, 403):
                    raise _ProviderUnavailable("authentication failed on Grok", status=resp.status_code)
                if resp.status_code != 200:
                    raise _ProviderUnavailable(f"Grok status {resp.status_code}", status=resp.status_code)
                async for line in resp.aiter_lines():
                    stripped = line.strip()
                    if not stripped.startswith("data:"):
                        continue
                    payload_str = stripped[5:].strip()
                    if not payload_str or payload_str == "[DONE]":
                        continue
                    try:
                        evt = json.loads(payload_str)
                    except Exception:
                        continue
                    delta = (evt.get("choices") or [{}])[0].get("delta", {})
                    content = delta.get("content", "")
                    if content:
                        yield content
    except httpx.TimeoutException as e:
        raise _ProviderUnavailable(f"Grok timeout ({type(e).__name__})") from e
    except httpx.HTTPError as e:
        raise _ProviderUnavailable(f"Grok connection error: {type(e).__name__}") from e

async def _grok_generate(messages: list[dict], *, task: str, timeout: float) -> str:
    key = _grok_api_key()
    if not key:
        raise _ProviderUnavailable("GROK_API_KEY not set")
    model = _provider_model("grok", task)

    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "temperature": 0.1,
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": _UA,
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post("https://api.x.ai/v1/chat/completions", json=payload, headers=headers)
        if resp.status_code == 429:
            raise _ProviderUnavailable("HTTP 429 (rate limit) from Grok", status=429)
        if resp.status_code not in (200,):
            raise _ProviderUnavailable(f"Grok status {resp.status_code}", status=resp.status_code)
        choices = resp.json().get("choices") or []
        if not choices:
            raise _ProviderUnavailable("Grok returned no choices")
        return _clean_response(choices[0].get("message", {}).get("content", ""))
    except httpx.TimeoutException as e:
        raise _ProviderUnavailable(f"Grok timeout ({type(e).__name__})") from e
    except httpx.HTTPError as e:
        raise _ProviderUnavailable(f"Grok connection error: {type(e).__name__}") from e

# ─── Groq client (OpenAI-compatible streaming) ───────────────────────────────

async def _groq_stream(
    messages: list[dict], *, is_voice: bool, task: str, timeout: float
) -> AsyncIterator[str]:
    pool = _get_groq_pool()
    if not pool:
        raise _ProviderUnavailable("GROQ_API_KEY not set")
    primary_model = _provider_model("groq", task)
    
    # If the primary model hits a rate limit across all keys, fallback to a fast, 
    # generous-limit model (especially useful for voice/chat).
    models_to_try = [primary_model]
    for alt in ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"):
        if alt != primary_model and alt not in models_to_try:
            models_to_try.append(alt)

    global _groq_key_index
    n_keys = len(pool)
    
    for model in models_to_try:
        start = _groq_key_index
        for attempt in range(n_keys):
            slot = (start + attempt) % n_keys
            key = pool[slot]
            payload = {
                "model": model,
                "messages": messages,
                "stream": True,
                **_provider_options("groq", is_voice=is_voice, task=task),
            }
            headers = {
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "User-Agent": _UA,
            }
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    async with client.stream(
                        "POST", GROQ_CHAT_URL, json=payload, headers=headers
                    ) as resp:
                        if resp.status_code != 200:
                            logger.warning(
                                f"[ROUTER] Groq key #{slot + 1}/{n_keys} on model {model} "
                                f"status {resp.status_code}; trying next key"
                            )
                            _groq_key_index = (slot + 1) % n_keys
                            continue
                        
                        full_buf = ""
                        prev_clean_len = 0
                        async for line in resp.aiter_lines():
                            stripped = line.strip()
                            if not stripped.startswith("data:"):
                                continue
                            payload_str = stripped[5:].strip()
                            if not payload_str or payload_str == "[DONE]":
                                continue
                            try:
                                evt = json.loads(payload_str)
                            except Exception:
                                continue
                            choice0 = (evt.get("choices") or [{}])[0]
                            delta = choice0.get("delta") or {}
                            content = delta.get("content") or delta.get("text") or choice0.get("text") or ""
                            if content:
                                full_buf += content
                                # Strip complete or in-progress <think> blocks
                                cleaned = re.sub(r"<think>.*?</think>", "", full_buf, flags=re.DOTALL)
                                trailing = re.search(r"<think>[^<]*$", cleaned)
                                if trailing:
                                    cleaned = cleaned[: trailing.start()]
                                if len(cleaned) > prev_clean_len:
                                    out_chunk = cleaned[prev_clean_len:]
                                    prev_clean_len = len(cleaned)
                                    yield out_chunk
                        if prev_clean_len > 0:
                            _groq_key_index = (slot + 1) % n_keys
                            return
                        logger.warning(
                            f"[ROUTER] Groq key #{slot + 1}/{n_keys} on model {model} "
                            f"returned 0 content tokens; trying next key"
                        )
                        _groq_key_index = (slot + 1) % n_keys
                        continue
            except (httpx.TimeoutException, httpx.HTTPError) as e:
                logger.warning(
                    f"[ROUTER] Groq key #{slot + 1}/{n_keys} on model {model} "
                    f"network error ({type(e).__name__}); trying next key"
                )
                _groq_key_index = (slot + 1) % n_keys
                continue
                
    # All keys on all models exhausted
    raise _ProviderUnavailable(
        f"Groq unavailable — all {n_keys} key(s) exhausted across models", status=429
    )



async def _groq_generate(messages: list[dict], *, task: str, timeout: float) -> str:
    pool = _get_groq_pool()
    if not pool:
        raise _ProviderUnavailable("GROQ_API_KEY not set")
    primary_model = _provider_model("groq", task)

    models_to_try = [primary_model]
    for alt in ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"):
        if alt != primary_model and alt not in models_to_try:
            models_to_try.append(alt)

    global _groq_key_index
    n_keys = len(pool)
    
    for model in models_to_try:
        start = _groq_key_index
        for attempt in range(n_keys):
            slot = (start + attempt) % n_keys
            key = pool[slot]
            payload = {
                "model": model,
                "messages": messages,
                "stream": False,
                "temperature": 0.1,
            }
            headers = {
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "User-Agent": _UA,
            }
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    resp = await client.post(GROQ_CHAT_URL, json=payload, headers=headers)
                if resp.status_code != 200:
                    logger.warning(
                        f"[ROUTER] Groq key #{slot + 1}/{n_keys} on model {model} "
                        f"status {resp.status_code}; trying next key"
                    )
                    _groq_key_index = (slot + 1) % n_keys
                    continue
                choices = resp.json().get("choices") or []
                if not choices:
                    logger.warning(f"[ROUTER] Groq key #{slot + 1}/{n_keys} returned no choices; trying next key")
                    _groq_key_index = (slot + 1) % n_keys
                    continue
                _groq_key_index = (slot + 1) % n_keys  # advance for next request
                return _clean_response(choices[0].get("message", {}).get("content", ""))
            except (httpx.TimeoutException, httpx.HTTPError) as e:
                logger.warning(
                    f"[ROUTER] Groq key #{slot + 1}/{n_keys} on model {model} "
                    f"network error ({type(e).__name__}); trying next key"
                )
                _groq_key_index = (slot + 1) % n_keys
                continue
                
    # All keys on all models exhausted
    raise _ProviderUnavailable(
        f"Groq unavailable — all {n_keys} key(s) exhausted across models", status=429
    )



# ─── Provider ordering ───────────────────────────────────────────────────────

def _ordered_cloud_providers(task: str) -> list[str]:
    """Cloud providers in priority order, filtered by key availability.
    Demo mode keeps the same priority (cloud first) — it can only prefer cloud,
    never disable the local fallback."""
    ordered = ["grok", "ollama_cloud", "groq"]
    keys = {
        "grok": _grok_api_key() is not None,
        "ollama_cloud": _ollama_cloud_api_key() is not None,
        "groq": _groq_api_key() is not None,
    }
    return [p for p in ordered if keys.get(p)]


# ─── Main routing entry points ───────────────────────────────────────────────

def _cloud_timeout_for(task: str) -> float:
    return EXTRACTION_CLOUD_TIMEOUT if _is_light_task(task) else CLOUD_CHAT_TIMEOUT


def _system_has_grounding(system: str | None) -> bool:
    return bool(system and ("WEB SEARCH RESULTS" in system or "VERIFIED FACTUAL DATA" in system))


async def _ground_cloud_system(user_message: str, system: str | None) -> str | None:
    """Inject verified web results into the cloud system prompt for factual
    questions, exactly like the existing local pipeline does. Returns the same
    system when nothing was found or the query is not factual."""
    if _system_has_grounding(system):
        return system
    sys_base = system if system else "You are ROSE, a helpful personal AI assistant."
    try:
        from core.llm.web_search import should_web_search, search_web
        if not should_web_search(user_message):
            return system
        block = await search_web(user_message)
        if not block:
            return system
        return (
            sys_base.rstrip()
            + "\n\n"
            + block
            + "\n\nCRITICAL FACTUAL RULE: answer ONLY from the fresh web results above — "
              "never use training data for this factual query."
        )
    except Exception as e:
        logger.debug(f"[ROUTER] web-grounding skipped: {e}")
        return system


async def route_stream(
    history: list[dict],
    user_message: str,
    *,
    is_voice: bool = False,
    timeline_context: str = "",
    location_context: str = "",
    language: str = "english",
    system: str | None = None,
    task: str = TASK_CHAT,
) -> AsyncIterator[str]:
    """Yield routed, streamed response chunks.

    Priority: Ollama Cloud -> Groq -> existing LOCAL pipeline
    (core.llm.llm_client.stream_chat is used VERBATIM as the terminal fallback,
    so local behaviour is byte-for-byte unchanged). Offline / no-key operation
    skips straight to local.
    """
    t_start = time.monotonic()
    local_system = system  # local fallback always gets the caller's exact system
    cloud_system = system

    providers: list[str] = []
    if cloud_enabled():
        providers = _ordered_cloud_providers(task)
        if providers:
            # Probe the network ONLY when a cloud provider is actually
            # configured — the no-key offline path adds zero latency.
            if not await internet_available():
                providers = []
            else:
                cloud_system = await _ground_cloud_system(user_message, cloud_system)

    for name in providers:
        gate = _gate_for(name)
        if not gate.can_try():
            logger.info(f"[ROUTER] Skipping {name} (cooling down — recent failure)")
            continue

        logger.info(f"[ROUTER] Provider selected: {name} (task={task}, voice={is_voice})")
        t_provider = time.monotonic()
        if name == "ollama_cloud":
            stream_fn = _ollama_cloud_stream
        elif name == "grok":
            stream_fn = _grok_stream
        else:
            stream_fn = _groq_stream
        msgs = _build_cloud_messages(history, user_message, cloud_system)
        count = 0
        try:
            async for chunk in stream_fn(
                msgs, is_voice=is_voice, task=task, timeout=_cloud_timeout_for(task)
            ):
                count += 1
                yield chunk
            if count == 0:
                raise _ProviderUnavailable("provider returned an empty completion")
            gate.record_success()
            logger.info(
                f"[ROUTER] Streaming completed: {name} "
                f"(elapsed {time.monotonic() - t_provider:.2f}s, {count} chunks)"
            )
            return
        except _ProviderUnavailable as e:
            if count > 0:
                # Never mix a second provider into a partially-streamed reply.
                raise
            gate.record_failure(e.reason)
            logger.warning(
                f"[ROUTER] Fallback {name} -> next provider "
                f"({e.reason}; elapsed {time.monotonic() - t_provider:.2f}s)"
            )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if count == 0:
                gate.record_failure(repr(e))
                logger.warning(
                    f"[ROUTER] Fallback {name} -> next provider "
                    f"({type(e).__name__}; elapsed {time.monotonic() - t_provider:.2f}s)"
                )
                continue
            raise
# ── Existing LOCAL Ollama (final fallback — never optional) ────────────
    from core.llm import llm_client as _local

    logger.info("[ROUTER] Falling back to LOCAL Ollama (existing pipeline)")
    async for chunk in _local.stream_chat(
        history=history,
        user_message=user_message,
        is_voice=is_voice,
        timeline_context=timeline_context,
        location_context=location_context,
        language=language,
        system=local_system,
    ):
        yield chunk
    logger.info(f"[ROUTER] Local streaming completed (elapsed {time.monotonic() - t_start:.2f}s)")


async def route_generate(
    prompt: str,
    system: str | None = None,
    *,
    timeout: float = 15.0,
    task: str = TASK_CHAT,
) -> str | None:
    """Non-streaming routed generation (used for extraction, classification,
    simple Q&A). Priority: Ollama Cloud -> Groq -> existing local `_ollama_generate`.

    Returns None if EVERY provider fails (callers keep their existing safe
    fallbacks). Local timeout mirrors the existing OllamaClient.generate.
    """
    if not system:
        system = "You are a helpful AI assistant."

    from core.llm import llm_client as _local

    providers: list[str] = []
    if cloud_enabled():
        providers = _ordered_cloud_providers(task)
        if providers and not await internet_available():
            providers = []
    msgs = _build_cloud_messages([], prompt, system)

    for name in providers:
        gate = _gate_for(name)
        if not gate.can_try():
            continue
        t_provider = time.monotonic()
        logger.info(f"[ROUTER] Provider selected: {name} (generate, task={task})")
        try:
            if name == "ollama_cloud":
                result = await _ollama_cloud_generate(msgs, task=task, timeout=_cloud_timeout_for(task))
            elif name == "grok":
                result = await _grok_generate(msgs, task=task, timeout=_cloud_timeout_for(task))
            else:
                result = await _groq_generate(msgs, task=task, timeout=_cloud_timeout_for(task))
            if not result:
                raise _ProviderUnavailable("empty completion")
            gate.record_success()
            logger.info(
                f"[ROUTER] Generate completed: {name} "
                f"(elapsed {time.monotonic() - t_provider:.2f}s)"
            )
            return result
        except _ProviderUnavailable as e:
            gate.record_failure(e.reason)
            logger.warning(
                f"[ROUTER] Fallback {name} -> next provider "
                f"({e.reason}; elapsed {time.monotonic() - t_provider:.2f}s)"
            )

    # Local fallback — identical to the pre-existing OllamaClient.generate path.
    return await _local._ollama_generate(prompt, system, timeout=timeout)
# ─── HybridLLMClient — routable drop-in for OllamaClient ─────────────────────

class HybridLLMClient:
    """Routable AI client with the SAME public interface as
    `core.llm.llm_client.OllamaClient` (generate / chat). It routes through the
    cloud providers and falls back to the untouched local Ollama pipeline.

    `default_task` picks the model tier used by `generate` calls:
        "chat"       -> strong conversational model
        "extraction" -> lightweight model (tasks, entities, classification)
    """

    def __init__(self, default_task: str = TASK_CHAT):
        self.default_task = default_task

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 400,
        model: str | None = None,
        task: str | None = None,
    ) -> str:
        """Route to the hybrid generate path; identical fallback text to the
        original OllamaClient.generate on total failure."""
        if not system:
            system = "You are a helpful AI assistant."
        effective_task = task or self.default_task
        if EXTRACTION_LOCAL_FIRST and _is_light_task(effective_task):
            # Lightweight background work (extraction/classification) runs on local
            # Ollama first so it never drains the cloud budget the chat reply needs.
            result = await route_generate_local_first(
                prompt, system, timeout=15.0, task=effective_task
            )
        else:
            result = await route_generate(
                prompt, system, timeout=15.0, task=effective_task
            )
        return result or "Error generating response."

    async def chat(
        self,
        messages: list[dict],
        system: str | None = None,
        max_tokens: int = 600,
        model: str | None = None,
        task: str | None = None,
    ) -> str:
        """Return the full (routed) reply for a message list — same contract as
        OllamaClient.chat."""
        parts = []
        async for chunk in self.stream(
            messages, system=system, task=task, max_tokens=max_tokens
        ):
            parts.append(chunk)
        return "".join(parts).strip()

    async def stream(
        self,
        messages: list[dict],
        system: str | None = None,
        max_tokens: int = 600,
        model: str | None = None,
        task: str | None = None,
    ):
        """Async generator yielding routed streamed tokens for a message list."""
        inline_system, history, user_message = _normalize_messages(messages)
        effective_system = system or inline_system
        is_voice = bool(effective_system and "voice call mode" in effective_system.lower())

        async for chunk in route_stream(
            history=history,
            user_message=user_message or "",
            is_voice=is_voice,
            system=effective_system,
            task=task or self.default_task,
        ):
            yield chunk