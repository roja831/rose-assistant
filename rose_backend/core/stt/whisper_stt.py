"""
Whisper STT — transcribes audio using local Whisper model.
No API key required.

Concurrency notes (IMPORTANT):
- Whisper's model object is NOT safe to call concurrently. A **threading.Lock**
  inside the executor worker serialises real inference, so even when an asyncio
  task is cancelled mid-flight (e.g. the client barges in and disconnects and
  the abandoned executor thread keeps running) a new transcription can never
  overlap the model with a zombie call.
- Each worker deletes its OWN temporary file after decoding, so a cancelled
  request can never unlink a file another request is still reading.
- `language=None` lets Whisper auto-detect; the app supports Malayalam /
  Manglish voice input, which would be mangled by `language="en"`.
- Fast decoding (`beam_size=1`, `best_of=1`, no previous-text conditioning)
  roughly halves CPU latency and prevents Whisper's known repetition loops on
  short voice clips. Set `ROSE_WHISPER_MODEL=tiny|base|base.en|small` to trade
  accuracy for speed.
"""
import asyncio
import os
import tempfile
import threading

from loguru import logger

WHISPER_MODEL_NAME = (os.environ.get("ROSE_WHISPER_MODEL", "base") or "base").strip()
_WHISPER_TEMP_DIR = tempfile.gettempdir()

_model = None
_model_load_lock = threading.Lock()
_inference_lock = threading.Lock()  # serialises model.transcribe() calls


def _get_model():
    """Load the Whisper model exactly once, thread-safely."""
    global _model
    if _model is None:
        with _model_load_lock:
            if _model is None:
                import whisper

                _model = whisper.load_model(WHISPER_MODEL_NAME)
                logger.info(f"Whisper model loaded: {WHISPER_MODEL_NAME}")
    return _model


def _transcribe_worker(temp_path: str) -> str:
    """Blocking transcription; runs in a thread-pool executor.

    Owns the full lifecycle of `temp_path` (decode → unlink). This way a
    cancelled asyncio task never deletes a file another thread is reading.
    """
    try:
        model = _get_model()
        with _inference_lock:
            result = model.transcribe(
                temp_path,
                language=None,  # auto-detect (Malayalam / Manglish safe)
                fp16=False,     # CPU
                beam_size=1,
                best_of=1,
                condition_on_previous_text=False,  # prevents repetition loops
                initial_prompt="English and Malayalam conversation with AI assistant Rose about tasks, habits, reminders, inventory, expenses, bills, and medications.",
            )
        text = result.get("text", "").strip()
        return text or ""
    except Exception as e:
        logger.error(f"Whisper transcription error: {e}")
        return "[Could not transcribe audio]"
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass


async def warmup() -> None:
    """Preload the Whisper model so the first voice turn doesn't pay the
    model-load cost (several seconds on CPU). Safe to call at startup; it is
    non-blocking (runs inside an executor thread)."""
    if _model is not None:
        return
    try:
        import whisper  # noqa: F401
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, _get_model)
        logger.info("Whisper warm-up complete")
    except Exception as e:
        logger.warning(f"Whisper warm-up skipped: {e}")


async def transcribe_audio(audio_bytes: bytes) -> str:
    """Transcribe audio bytes (WAV/MP4/M4A/WebM…) to text."""
    # Fail fast when the optional dependency is missing.
    try:
        import whisper  # noqa: F401
    except ImportError:
        return "[Voice transcription unavailable — please install openai-whisper]"

    # Extension is irrelevant to Whisper (ffmpeg detects the actual codec), but
    # ".wav" is the canonical case for our own encoder.
    with tempfile.NamedTemporaryFile(
        suffix=".wav", dir=_WHISPER_TEMP_DIR, delete=False
    ) as f:
        f.write(audio_bytes)
        temp_path = f.name

    # Run the (thread-serialised) CPU-bound transcription in the executor so the
    # async event loop — and every other request — is never blocked.
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _transcribe_worker, temp_path)
