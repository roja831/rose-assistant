"""
Kokoro TTS — natural-sounding text-to-speech, zero API key.
Install: pip install kokoro-onnx soundfile

Fallback: pyttsx3 if Kokoro not installed.
"""
import asyncio
import uuid
import os
from loguru import logger

os.makedirs("static/audio", exist_ok=True)

VOICE_MAP = {
    "kokoro_en_us_1": "af_emma",
    "kokoro_en_us_2": "af_sofia",
    "kokoro_en_gb_1": "bf_aria",
    "kokoro_en_au_1": "af_luna",
}

# Kokoro ONNX model is large — load it once and reuse across requests.
_kokoro = None


def _get_kokoro():
    global _kokoro
    if _kokoro is None:
        from kokoro_onnx import Kokoro
        _kokoro = Kokoro("kokoro-v0_19.onnx", "voices.json")
    return _kokoro


async def synthesize_speech(text: str, voice_id: str = "kokoro_en_us_1", speed: float = 1.0) -> str:
    """
    Synthesize speech using Kokoro TTS.
    Returns path to the generated audio file.
    """
    kokoro_voice = VOICE_MAP.get(voice_id, "af_emma")
    filename = f"tts_{uuid.uuid4().hex[:8]}.wav"
    output_path = f"static/audio/{filename}"

    try:
        import soundfile as sf

        kokoro = _get_kokoro()
        # ONNX inference is CPU-bound: run it in a thread executor so the
        # event loop is not blocked for the duration of the synthesis.
        loop = asyncio.get_running_loop()
        samples, sample_rate = await loop.run_in_executor(
            None,
            lambda: kokoro.create(text, voice=kokoro_voice, speed=speed, lang="en-us"),
        )
        sf.write(output_path, samples, sample_rate)
        logger.info(f"Kokoro TTS generated: {output_path}")
        return output_path

    except ImportError:
        logger.warning("Kokoro not installed — using pyttsx3 fallback")
        return await _pyttsx3_fallback(text, output_path, speed)

    except Exception as e:
        logger.error(f"Kokoro TTS error: {e}")
        return await _pyttsx3_fallback(text, output_path, speed)


async def _pyttsx3_fallback(text: str, output_path: str, speed: float) -> str:
    """Fallback TTS using pyttsx3 (robotic but functional)."""
    try:
        import pyttsx3

        def _render():
            engine = pyttsx3.init()
            engine.setProperty("rate", int(200 * speed))
            engine.save_to_file(text, output_path.replace(".wav", ".mp3"))
            engine.runAndWait()

        # pyttsx3 is fully synchronous — keep it off the event loop.
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, _render)
        return output_path.replace(".wav", ".mp3")
    except Exception as e:
        logger.error(f"pyttsx3 fallback failed: {e}")
        # Return empty audio
        return output_path
