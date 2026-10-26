"""
ROSE YouTube Learning - 100% Local AI Video Engine
Runs strictly via local Ollama models (NO cloud fallback).
Optimized for RTX 3050 (4GB VRAM) laptop hardware.
"""
import os
import re
import json
import base64
import asyncio
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime
import httpx
from loguru import logger

from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import TranscriptsDisabled, NoTranscriptFound

from core.services.youtube_vector_store import index_video_chunks, search_video_content

OLLAMA_BASE_URL = (
    os.environ.get("ROSE_OLLAMA_HOST")
    or os.environ.get("OLLAMA_BASE_URL")
    or "http://127.0.0.1:11434"
).rstrip("/")

# Target local models for RTX 3050 (4GB VRAM limit):
# Text: qwen2.5:0.5b (ultra lightweight, fast) or gemma3:4b
# Vision: gemma3:4b (multimodal vision support)
VISION_CAPABLE_MODELS = ["gemma3:4b", "llava", "moondream", "llama3.2-vision"]


def extract_video_id(url_or_id: str) -> Optional[str]:
    """Extract YouTube 11-character video ID from any valid YouTube URL or raw ID."""
    clean = url_or_id.strip()
    if re.match(r"^[a-zA-Z0-9_-]{11}$", clean):
        return clean

    patterns = [
        r"(?:v=|\/v\/|embed\/|shorts\/|youtu\.be\/|\/e\/|watch\?v=|\&v=)([a-zA-Z0-9_-]{11})",
        r"^([a-zA-Z0-9_-]{11})$",
    ]
    for pattern in patterns:
        match = re.search(pattern, clean)
        if match:
            return match.group(1)
    return None


def format_timestamp(seconds: float) -> str:
    """Convert float seconds to MM:SS or HH:MM:SS format."""
    total_sec = int(seconds)
    hours = total_sec // 3600
    minutes = (total_sec % 3600) // 60
    secs = total_sec % 60
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


async def check_local_ollama_status() -> Dict[str, Any]:
    """Inspect local Ollama daemon and discover installed local models."""
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            resp = await client.get(f"{OLLAMA_BASE_URL}/api/tags")
            if resp.status_code == 200:
                models = [m.get("name", "") for m in resp.json().get("models", [])]
                vision_models = [m for m in models if any(v in m.lower() for v in VISION_CAPABLE_MODELS)]
                text_models = [m for m in models if m not in vision_models]
                return {
                    "available": True,
                    "host": OLLAMA_BASE_URL,
                    "all_models": models,
                    "text_models": text_models or models,
                    "vision_models": vision_models,
                    "has_vision": len(vision_models) > 0,
                    "preferred_text": "qwen2.5:0.5b" if any("qwen2.5:0.5b" in m for m in models) else (models[0] if models else None),
                    "preferred_vision": vision_models[0] if vision_models else None,
                }
    except Exception as e:
        logger.warning(f"[YOUTUBE_LOCAL] Ollama daemon unavailable at {OLLAMA_BASE_URL}: {e}")

    return {
        "available": False,
        "host": OLLAMA_BASE_URL,
        "all_models": [],
        "text_models": [],
        "vision_models": [],
        "has_vision": False,
        "preferred_text": None,
        "preferred_vision": None,
        "error": "Ollama is not running locally. Please start the Ollama desktop app or daemon on your computer.",
    }


async def call_local_ollama_text(
    prompt: str,
    system_prompt: str = "You are a concise, helpful academic assistant.",
    model: Optional[str] = None,
    timeout: float = 65.0,
) -> str:
    """Generate text using strictly local Ollama (NO cloud fallback)."""
    ollama_status = await check_local_ollama_status()
    if not ollama_status["available"]:
        raise RuntimeError(
            "Local AI model unavailable: Ollama daemon is offline. Please launch Ollama on your PC and retry. (Zero cloud fallback policy)"
        )

    # Model selection: prefer qwen2.5:0.5b for speed and low VRAM on RTX 3050
    selected_model = model or ollama_status["preferred_text"] or "qwen2.5:0.5b"

    payload = {
        "model": selected_model,
        "prompt": prompt,
        "system": system_prompt,
        "stream": False,
        "options": {
            "temperature": 0.2,
            "num_predict": 1024,
        },
    }

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{OLLAMA_BASE_URL}/api/generate", json=payload)
            if resp.status_code == 200:
                result = resp.json().get("response", "").strip()
                if result:
                    return result
                raise RuntimeError("Local model returned empty response.")
            else:
                raise RuntimeError(f"Ollama error HTTP {resp.status_code}: {resp.text}")
    except httpx.TimeoutException:
        raise RuntimeError(
            f"Local model '{selected_model}' timed out after {int(timeout)}s. Ensure GPU is idle and retry."
        )
    except Exception as e:
        raise RuntimeError(f"Local AI inference failed on '{selected_model}': {e}")


async def call_local_ollama_vision(
    prompt: str,
    image_b64: str,
    model: Optional[str] = None,
    timeout: float = 85.0,
) -> Optional[str]:
    """Analyze a single video frame using a local vision-capable model (NO cloud fallback)."""
    ollama_status = await check_local_ollama_status()
    if not ollama_status["available"] or not ollama_status["has_vision"]:
        logger.info("[YOUTUBE_LOCAL] No local vision model available. Skipping visual analysis.")
        return None

    selected_model = model or ollama_status["preferred_vision"]

    payload = {
        "model": selected_model,
        "prompt": prompt,
        "images": [image_b64],
        "stream": False,
        "options": {
            "temperature": 0.2,
            "num_predict": 300,
        },
    }

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{OLLAMA_BASE_URL}/api/generate", json=payload)
            if resp.status_code == 200:
                return resp.json().get("response", "").strip()
    except Exception as e:
        logger.warning(f"[YOUTUBE_LOCAL] Local vision analysis failed: {e}")
    return None


async def fetch_video_metadata(video_id: str) -> Dict[str, Any]:
    """Fetch video title, author/channel, and thumbnail using YouTube oEmbed without downloading video."""
    video_url = f"https://www.youtube.com/watch?v={video_id}"
    oembed_url = f"https://www.youtube.com/oembed?url={video_url}&format=json"

    meta = {
        "title": f"YouTube Video ({video_id})",
        "channel": "YouTube Creator",
        "thumbnail_url": f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg",
        "duration_seconds": 0,
    }

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(oembed_url)
            if resp.status_code == 200:
                data = resp.json()
                meta["title"] = data.get("title", meta["title"])
                meta["channel"] = data.get("author_name", meta["channel"])
                meta["thumbnail_url"] = data.get("thumbnail_url", meta["thumbnail_url"])
    except Exception as e:
        logger.debug(f"[YOUTUBE_LOCAL] oEmbed fetch failed: {e}")

    return meta


def fetch_video_details_sync(video_id: str) -> Dict[str, Any]:
    """Extract full video metadata (title, channel, duration, description, chapters, tags) using yt-dlp."""
    try:
        import yt_dlp
        ydl_opts = {
            "skip_download": True,
            "quiet": True,
            "no_warnings": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
            return {
                "title": info.get("title") or f"YouTube Video ({video_id})",
                "uploader": info.get("uploader") or info.get("channel") or "YouTube Creator",
                "duration": int(info.get("duration") or 0),
                "description": info.get("description") or "",
                "chapters": info.get("chapters") or [],
                "tags": info.get("tags") or [],
                "thumbnail_url": info.get("thumbnail") or f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg",
            }
    except Exception as e:
        logger.warning(f"[YOUTUBE_LOCAL] yt-dlp details extraction warning for {video_id}: {e}")
        return {
            "title": f"YouTube Video ({video_id})",
            "uploader": "YouTube Creator",
            "duration": 0,
            "description": "",
            "chapters": [],
            "tags": [],
            "thumbnail_url": f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg",
        }


def fetch_youtube_transcript_sync(
    video_id: str,
    preferred_languages: List[str] = ["en", "ml", "hi"],
) -> Tuple[List[Dict[str, Any]], str]:
    """
    Fetch subtitles/transcripts using youtube-transcript-api.
    Supports English, Malayalam, Hindi, and auto-generated captions.
    Falls back to yt-dlp subtitle extraction if needed.
    """
    # 1. Try youtube-transcript-api (both class & instance interface across versions)
    try:
        api = YouTubeTranscriptApi() if hasattr(YouTubeTranscriptApi, "list") else None
        
        # Get transcript list
        transcript_list = None
        if api and hasattr(api, "list"):
            try:
                transcript_list = api.list(video_id)
            except Exception as e:
                logger.debug(f"[YOUTUBE_LOCAL] api.list failed: {e}")
                
        if transcript_list is None and hasattr(YouTubeTranscriptApi, "list_transcripts"):
            try:
                transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)
            except Exception as e:
                logger.debug(f"[YOUTUBE_LOCAL] list_transcripts failed: {e}")

        if transcript_list is not None:
            chosen_transcript = None
            chosen_lang = "en"
            
            # Check find_transcript first
            for lang in preferred_languages:
                try:
                    if hasattr(transcript_list, "find_transcript"):
                        chosen_transcript = transcript_list.find_transcript([lang])
                        chosen_lang = lang
                        break
                except Exception:
                    pass

            # Try manual transcripts
            if not chosen_transcript and hasattr(transcript_list, "find_manually_created_transcript"):
                for lang in preferred_languages:
                    try:
                        chosen_transcript = transcript_list.find_manually_created_transcript([lang])
                        chosen_lang = lang
                        break
                    except Exception:
                        pass

            # Try generated transcripts
            if not chosen_transcript and hasattr(transcript_list, "find_generated_transcript"):
                for lang in preferred_languages:
                    try:
                        chosen_transcript = transcript_list.find_generated_transcript([lang])
                        chosen_lang = f"{lang} (auto)"
                        break
                    except Exception:
                        pass

            # Fallback to any transcript in list
            if not chosen_transcript:
                for t in transcript_list:
                    chosen_transcript = t
                    chosen_lang = getattr(t, "language_code", "auto")
                    break

            if chosen_transcript:
                raw_snippets = chosen_transcript.fetch()
                formatted = []
                for s in raw_snippets:
                    txt = getattr(s, "text", None) if not isinstance(s, dict) else s.get("text")
                    st = getattr(s, "start", 0.0) if not isinstance(s, dict) else s.get("start", 0.0)
                    dur = getattr(s, "duration", 0.0) if not isinstance(s, dict) else s.get("duration", 0.0)
                    if txt and str(txt).strip():
                        formatted.append({
                            "text": str(txt).strip().replace("\n", " "),
                            "start": round(float(st), 2),
                            "duration": round(float(dur), 2),
                        })
                if formatted:
                    logger.info(f"[YOUTUBE_LOCAL] Successfully fetched {len(formatted)} transcript segments in {chosen_lang}")
                    return formatted, chosen_lang

    except Exception as e:
        logger.warning(f"[YOUTUBE_LOCAL] youtube_transcript_api failed: {e}")

    # Direct fetch attempt with youtube-transcript-api if available
    try:
        api = YouTubeTranscriptApi() if hasattr(YouTubeTranscriptApi, "fetch") else None
        if api and hasattr(api, "fetch"):
            for lang in preferred_languages:
                try:
                    raw_snippets = api.fetch(video_id, languages=[lang])
                    formatted = []
                    for s in raw_snippets:
                        txt = getattr(s, "text", None) if not isinstance(s, dict) else s.get("text")
                        st = getattr(s, "start", 0.0) if not isinstance(s, dict) else s.get("start", 0.0)
                        dur = getattr(s, "duration", 0.0) if not isinstance(s, dict) else s.get("duration", 0.0)
                        if txt and str(txt).strip():
                            formatted.append({
                                "text": str(txt).strip().replace("\n", " "),
                                "start": round(float(st), 2),
                                "duration": round(float(dur), 2),
                            })
                    if formatted:
                        logger.info(f"[YOUTUBE_LOCAL] Direct api.fetch returned {len(formatted)} segments in {lang}")
                        return formatted, lang
                except Exception:
                    pass
    except Exception as e:
        logger.debug(f"[YOUTUBE_LOCAL] direct fetch failed: {e}")

    # Fallback: yt-dlp subtitle extraction (parse json3 subtitles)
    try:
        import yt_dlp
        import urllib.request
        ydl_opts = {
            "skip_download": True,
            "quiet": True,
            "no_warnings": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
            subs = info.get("subtitles") or {}
            auto_subs = info.get("automatic_captions") or {}

            for lang in preferred_languages:
                entries = subs.get(lang) or auto_subs.get(lang) or []
                json3_entry = next((e for e in entries if e.get("ext") == "json3"), None)
                if json3_entry and "url" in json3_entry:
                    req = urllib.request.Request(
                        json3_entry["url"],
                        headers={"User-Agent": "Mozilla/5.0"}
                    )
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        sub_data = json.loads(resp.read().decode("utf-8"))
                        events = sub_data.get("events", [])
                        formatted = []
                        for ev in events:
                            segs = ev.get("segs", [])
                            line = "".join([s.get("utf8", "") for s in segs]).strip()
                            if line and line != "\n":
                                start_s = round(ev.get("tStartMs", 0) / 1000.0, 2)
                                dur_s = round(ev.get("dDurationMs", 0) / 1000.0, 2)
                                formatted.append({
                                    "text": line.replace("\n", " "),
                                    "start": start_s,
                                    "duration": dur_s,
                                })
                        if formatted:
                            logger.info(f"[YOUTUBE_LOCAL] yt-dlp json3 extracted {len(formatted)} subtitle segments in {lang}")
                            return formatted, f"{lang} (yt-dlp)"
    except Exception as e:
        logger.warning(f"[YOUTUBE_LOCAL] yt-dlp subtitle fallback failed: {e}")

    return [], "none"


def extract_video_keyframes_sync(
    video_id: str,
    duration_seconds: int = 0,
    max_frames: int = 4,
) -> List[Dict[str, Any]]:
    """
    Sample key video frames (slides, charts, diagrams, on-screen text) across the video timeline.
    Uses official video timeline snapshots (0.jpg, 1.jpg, 2.jpg, 3.jpg) and downscaled images.
    Preserves RTX 3050 4GB VRAM.
    """
    frames_dir = os.path.join("static", "youtube_frames", video_id)
    os.makedirs(frames_dir, exist_ok=True)

    extracted = []
    dur = duration_seconds if duration_seconds > 0 else 300

    # Keyframe timeline sampling: 0% (intro), 25%, 50%, 75%
    keyframe_plan = [
        {"id": "0", "ratio": 0.0, "filename": "frame_0.jpg", "url": f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg"},
        {"id": "1", "ratio": 0.25, "filename": "frame_1.jpg", "url": f"https://img.youtube.com/vi/{video_id}/1.jpg"},
        {"id": "2", "ratio": 0.50, "filename": "frame_2.jpg", "url": f"https://img.youtube.com/vi/{video_id}/2.jpg"},
        {"id": "3", "ratio": 0.75, "filename": "frame_3.jpg", "url": f"https://img.youtube.com/vi/{video_id}/3.jpg"},
    ][:max_frames]

    import urllib.request
    from PIL import Image

    for kf in keyframe_plan:
        filepath = os.path.join(frames_dir, kf["filename"])
        ts_sec = int(dur * kf["ratio"])
        try:
            req = urllib.request.Request(kf["url"], headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                img_data = resp.read()
                if len(img_data) > 500:
                    with open(filepath, "wb") as f:
                        f.write(img_data)

                    # Optimize / downscale to max 640px to preserve VRAM
                    try:
                        with Image.open(filepath) as im:
                            if im.width > 640:
                                new_h = int(im.height * (640 / im.width))
                                im_resized = im.resize((640, new_h), Image.Resampling.LANCZOS)
                                im_resized.save(filepath, "JPEG", quality=85)
                    except Exception:
                        pass

                    extracted.append({
                        "timestamp": ts_sec,
                        "timestamp_str": format_timestamp(ts_sec),
                        "image_path": f"/static/youtube_frames/{video_id}/{kf['filename']}",
                        "filepath": filepath,
                    })
        except Exception as e:
            logger.debug(f"[YOUTUBE_LOCAL] Failed fetching keyframe {kf['filename']}: {e}")

    logger.info(f"[YOUTUBE_LOCAL] Extracted {len(extracted)} keyframes for {video_id}")
    return extracted


def chunk_transcript(segments: List[Dict[str, Any]], max_words: int = 500) -> List[Dict[str, Any]]:
    """Group timestamped transcript segments into manageable chunks."""
    if not segments:
        return []

    chunks = []
    curr_words: List[str] = []
    chunk_start = segments[0].get("start", 0.0)
    curr_duration = 0.0

    for seg in segments:
        text = seg.get("text", "").strip()
        words = text.split()
        if not words:
            continue

        if len(curr_words) + len(words) > max_words and curr_words:
            chunk_end = seg.get("start", chunk_start + curr_duration)
            chunk_text = " ".join(curr_words)
            chunks.append({
                "start": chunk_start,
                "end": chunk_end,
                "timestamp_str": format_timestamp(chunk_start),
                "text": chunk_text,
                "type": "transcript",
            })
            curr_words = []
            chunk_start = seg.get("start", 0.0)

        curr_words.extend(words)
        curr_duration = seg.get("duration", 0.0)

    if curr_words:
        chunk_end = chunk_start + curr_duration
        chunks.append({
            "start": chunk_start,
            "end": chunk_end,
            "timestamp_str": format_timestamp(chunk_start),
            "text": " ".join(curr_words),
            "type": "transcript",
        })

    return chunks


async def run_video_pipeline(
    video_id: str,
    user_id: str,
    db_session_factory,
):
    """
    Complete asynchronous video analysis pipeline using 100% Local AI.
    Updates SQLite video record progressively.
    """
    logger.info(f"[YOUTUBE_LOCAL] Starting local pipeline for video: {video_id}")

    async def update_status(
        status: str,
        progress: float,
        message: str,
        error: Optional[str] = None,
        extra_fields: Optional[Dict[str, Any]] = None,
    ):
        async with db_session_factory() as db:
            from models.database import YouTubeVideo
            video = await db.get(YouTubeVideo, video_id)
            if video:
                video.status = status
                video.progress = progress
                video.progress_message = message
                if error is not None:
                    video.error_message = error
                elif status == "completed":
                    video.error_message = None
                if extra_fields:
                    for k, v in extra_fields.items():
                        setattr(video, k, v)
                await db.commit()

    try:
        # Step 1: Check Local Ollama
        await update_status("fetching_transcript", 0.10, "Verifying local Ollama model status...")
        ollama_status = await check_local_ollama_status()
        if not ollama_status["available"]:
            raise RuntimeError(
                "Local AI (Ollama) is not running on your computer. Please start Ollama and retry. Cloud fallback is strictly disabled."
            )

        # Step 2: Extract Transcript
        await update_status("fetching_transcript", 0.20, "Extracting video transcript and subtitles...")
        loop = asyncio.get_running_loop()
        segments, lang = await loop.run_in_executor(
            None, fetch_youtube_transcript_sync, video_id, ["en", "ml", "hi"]
        )

        if not segments:
            logger.info(f"[YOUTUBE_LOCAL] Subtitles disabled for {video_id}. Falling back to chapters and creator description.")
            video_details = await loop.run_in_executor(None, fetch_video_details_sync, video_id)
            segments = []

            # 1. Chapters
            for ch in video_details.get("chapters", []):
                start = float(ch.get("start_time", 0))
                end = float(ch.get("end_time", start + 30))
                title_ch = ch.get("title", "")
                if title_ch:
                    segments.append({
                        "text": f"Chapter: {title_ch}",
                        "start": round(start, 2),
                        "duration": round(max(5.0, end - start), 2),
                    })

            # 2. Description sections / paragraphs
            desc_text = video_details.get("description", "").strip()
            if desc_text:
                paragraphs = [p.strip() for p in desc_text.split("\n\n") if len(p.strip()) > 10]
                cur_start = 0.0
                step = (video_details.get("duration") or 300) / max(1, len(paragraphs))
                for p in paragraphs[:20]:
                    clean_p = " ".join(p.split())
                    segments.append({
                        "text": clean_p,
                        "start": round(cur_start, 2),
                        "duration": round(step, 2),
                    })
                    cur_start += step

            # 3. Tags & title overview fallback if still empty
            if not segments:
                tags = video_details.get("tags", [])
                segments.append({
                    "text": f"Video Title: {video_details.get('title')}. Creator: {video_details.get('uploader')}. "
                            f"Keywords: {', '.join(tags[:15]) if tags else 'None'}",
                    "start": 0.0,
                    "duration": float(video_details.get("duration") or 60),
                })

            lang = "metadata & creator notes"

        total_duration = int(segments[-1].get("start", 0) + segments[-1].get("duration", 0)) if segments else 0
        if total_duration == 0 and "video_details" in locals():
            total_duration = video_details.get("duration") or 0
        await update_status(
            "extracting_frames",
            0.35,
            f"Transcript extracted ({len(segments)} segments, language: {lang}). Sampling key visual frames...",
            extra_fields={"transcript_json": segments, "language": lang, "duration_seconds": total_duration},
        )

        # Step 3: Extract Visual Frames
        keyframes = await loop.run_in_executor(
            None, extract_video_keyframes_sync, video_id, total_duration, 5
        )

        # Step 4: Analyze Visual Frames with Local Vision Model (if installed)
        frames_data = []
        if keyframes:
            if ollama_status["has_vision"]:
                await update_status("analyzing_visuals", 0.45, "Analyzing slides & on-screen content with local vision model...")
                vision_prompt = (
                    "Describe this video frame concisely. Identify any lecture slides, diagrams, charts, code snippets, or on-screen text."
                )
                for kf in keyframes:
                    try:
                        with open(kf["filepath"], "rb") as f:
                            img_b64 = base64.b64encode(f.read()).decode("utf-8")
                        v_desc = await call_local_ollama_vision(vision_prompt, img_b64, model=ollama_status["preferred_vision"])
                        frames_data.append({
                            "timestamp": kf["timestamp"],
                            "timestamp_str": kf["timestamp_str"],
                            "image_path": kf["image_path"],
                            "description": v_desc or "Visual frame captured from video.",
                        })
                    except Exception as e:
                        logger.debug(f"[YOUTUBE_LOCAL] Frame description error: {e}")
                        frames_data.append({
                            "timestamp": kf["timestamp"],
                            "timestamp_str": kf["timestamp_str"],
                            "image_path": kf["image_path"],
                            "description": "Visual frame captured from video.",
                        })
            else:
                for kf in keyframes:
                    frames_data.append({
                        "timestamp": kf["timestamp"],
                        "timestamp_str": kf["timestamp_str"],
                        "image_path": kf["image_path"],
                        "description": "Visual frame captured (Local vision model not installed in Ollama).",
                    })

        # Step 5: Chunk & Summarize
        await update_status("summarizing", 0.60, "Dividing transcript into chunks and summarizing locally...")
        chunks = chunk_transcript(segments, max_words=600)
        chunk_summaries = []

        text_model = ollama_status["preferred_text"]
        for idx, ch in enumerate(chunks[:8]):  # Process up to 8 chunks for efficiency on 4GB VRAM
            ch_prompt = (
                f"Summarize this section of the video transcript ({ch['timestamp_str']}) in 2-3 concise bullet points. "
                f"Preserve key concepts and definitions:\n\n{ch['text']}"
            )
            try:
                c_sum = await call_local_ollama_text(
                    ch_prompt,
                    system_prompt="You are a precise study assistant summarizing a video chunk.",
                    model=text_model,
                    timeout=45.0,
                )
                chunk_summaries.append(f"[{ch['timestamp_str']}] {c_sum}")
            except Exception as e:
                logger.warning(f"[YOUTUBE_LOCAL] Chunk {idx} summarize warning: {e}")
                chunk_summaries.append(f"[{ch['timestamp_str']}] {ch['text'][:200]}...")

        # Step 6: Master Synthesis (Short, Medium, Detailed, Key Points, Study Kit)
        await update_status("summarizing", 0.80, "Synthesizing master summary, study notes, and MCQs locally...")
        all_chunk_text = "\n\n".join(chunk_summaries)

        # Include visual frame summaries if available
        visual_context = ""
        if frames_data:
            visual_notes = [f"- [{f['timestamp_str']}] Visual observation: {f['description']}" for f in frames_data if f['description']]
            if visual_notes:
                visual_context = "\n\nKey Visual Frames Detected:\n" + "\n".join(visual_notes[:5])

        master_prompt = f"""You are an expert educational AI studying this YouTube video.
Transcript summaries by timestamp:
{all_chunk_text}
{visual_context}

Generate a comprehensive learning packet strictly in valid JSON format matching this schema:
{{
  "short_summary": "1-2 paragraphs giving a quick, punchy executive summary of the entire video.",
  "medium_summary": "3-5 structured paragraphs detailing the main topics covered with timestamps [MM:SS].",
  "detailed_summary": "In-depth comprehensive study notes explaining each major concept, findings, practical examples, and conclusions with timestamps.",
  "key_points": ["Key point 1 with [MM:SS] timestamp", "Key point 2", "Key point 3", "Key point 4", "Key point 5"],
  "study_kit": {{
    "flashcards": [
      {{"question": "Core question on video concept?", "answer": "Clear explanation", "timestamp": "01:20"}},
      {{"question": "Second important concept?", "answer": "Explanation", "timestamp": "04:15"}},
      {{"question": "Third important concept?", "answer": "Explanation", "timestamp": "07:30"}}
    ],
    "mcqs": [
      {{
        "question": "What is the primary topic discussed in the video?",
        "options": ["Option A", "Option B", "Option C", "Option D"],
        "answer": "A",
        "explanation": "Detailed explanation referencing the video content."
      }},
      {{
        "question": "Which principle was emphasized regarding the core subject?",
        "options": ["Principle 1", "Principle 2", "Principle 3", "Principle 4"],
        "answer": "B",
        "explanation": "Explanation based on transcript."
      }}
    ],
    "glossary": [
      {{"term": "Key Term 1", "definition": "Clear concise definition from the video"}},
      {{"term": "Key Term 2", "definition": "Definition"}}
    ]
  }}
}}
Return ONLY valid JSON."""

        try:
            raw_json = await call_local_ollama_text(
                master_prompt,
                system_prompt="You generate rigorous study materials strictly in JSON format.",
                model=text_model,
                timeout=75.0,
            )
            # Clean JSON formatting
            cleaned = raw_json.strip()
            if "```" in cleaned:
                match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
                if match:
                    cleaned = match.group(1)
                else:
                    cleaned = cleaned.replace("```json", "").replace("```", "").strip()

            analysis_data = json.loads(cleaned)
        except Exception as e:
            logger.warning(f"[YOUTUBE_LOCAL] JSON parse fallback: {e}")
            analysis_data = {
                "short_summary": "\n".join(chunk_summaries[:2]),
                "medium_summary": "\n\n".join(chunk_summaries[:4]),
                "detailed_summary": "\n\n".join(chunk_summaries),
                "key_points": [c.split("] ")[-1][:120] for c in chunk_summaries[:5]],
                "study_kit": {
                    "flashcards": [{"question": f"Topic at {c.split(']')[0]}]", "answer": c.split('] ')[-1][:200], "timestamp": c.split(']')[0].lstrip('[')} for c in chunk_summaries[:3]],
                    "mcqs": [],
                    "glossary": [],
                },
            }

        # Step 7: Index into ChromaDB Vector Store
        await update_status("indexing", 0.95, "Indexing video content into local ChromaDB semantic store...")
        vector_chunks = list(chunks)
        for f in frames_data:
            if f.get("description"):
                vector_chunks.append({
                    "start": float(f["timestamp"]),
                    "end": float(f["timestamp"] + 10),
                    "timestamp_str": f["timestamp_str"],
                    "text": f"Visual observation at [{f['timestamp_str']}]: {f['description']}",
                    "type": "visual_frame",
                })
        index_video_chunks(video_id, vector_chunks, video_title=video_id)

        # Step 8: Complete
        def _to_clean_str(val: Any, default: str = "") -> str:
            if val is None:
                return default
            if isinstance(val, str):
                return val.strip() or default
            if isinstance(val, list):
                return "\n\n".join(str(x) for x in val)
            if isinstance(val, dict):
                lines = []
                for k, v in val.items():
                    if isinstance(v, (dict, list)):
                        lines.append(f"### {k.replace('_', ' ').title()}\n{json.dumps(v, indent=2)}")
                    else:
                        lines.append(f"### {k.replace('_', ' ').title()}\n{v}")
                return "\n\n".join(lines) if lines else default
            return str(val)

        def _to_clean_list(val: Any) -> list:
            if isinstance(val, list):
                return val
            if isinstance(val, str):
                try:
                    p = json.loads(val)
                    if isinstance(p, list):
                        return p
                except Exception:
                    pass
                return [val] if val.strip() else []
            return []

        def _to_clean_dict(val: Any) -> dict:
            if isinstance(val, dict):
                return val
            if isinstance(val, str):
                try:
                    p = json.loads(val)
                    if isinstance(p, dict):
                        return p
                except Exception:
                    pass
            return {}

        raw_study_kit = _to_clean_dict(analysis_data.get("study_kit"))
        raw_detailed = analysis_data.get("detailed_summary")
        if isinstance(raw_detailed, dict) and not raw_study_kit:
            raw_study_kit = raw_detailed

        extra_final = {
            "visual_frames_json": _to_clean_list(frames_data),
            "short_summary": _to_clean_str(analysis_data.get("short_summary"), "Summary completed locally."),
            "medium_summary": _to_clean_str(analysis_data.get("medium_summary"), "\n\n".join(chunk_summaries[:4])),
            "detailed_summary": _to_clean_str(raw_detailed, "\n\n".join(chunk_summaries)),
            "key_points_json": _to_clean_list(analysis_data.get("key_points")),
            "study_kit_json": raw_study_kit,
        }
        await update_status("completed", 1.0, "Analysis complete! Local AI ready for study & Q&A.", extra_fields=extra_final)
        logger.info(f"[YOUTUBE_LOCAL] Successfully completed analysis for video: {video_id}")

    except Exception as e:
        logger.error(f"[YOUTUBE_LOCAL] Pipeline failed for {video_id}: {e}")
        await update_status("failed", 0.0, "Analysis failed.", error=str(e))


async def answer_video_query(
    video_id: str,
    question: str,
    db_session_factory,
) -> Dict[str, Any]:
    """
    Answer a question regarding the video using local semantic retrieval + video metadata + local Ollama text model.
    References exact timestamps [MM:SS] and handles greetings and overarching questions intelligently.
    """
    ollama_status = await check_local_ollama_status()
    if not ollama_status["available"]:
        raise RuntimeError("Local AI (Ollama) is offline. Please launch Ollama and retry.")

    # 1. Load video metadata from SQLite for global context
    video_title = "Video"
    video_channel = ""
    video_summary = ""
    video_key_points = []
    video_study_kit = {}

    if db_session_factory:
        try:
            async with db_session_factory() as session:
                from models.database import YouTubeVideo
                video = await session.get(YouTubeVideo, video_id)
                if video:
                    video_title = video.title or "Video"
                    video_channel = video.channel or ""
                    video_summary = video.detailed_summary or video.medium_summary or video.short_summary or ""
                    video_key_points = video.key_points_json or []
                    video_study_kit = video.study_kit_json or {}
        except Exception as e:
            logger.warning(f"[YOUTUBE_LOCAL] Failed to load video metadata for Q&A: {e}")

    # 2. Retrieve most relevant context from ChromaDB
    matches = search_video_content(video_id, question, top_k=5)
    sources = []
    context_parts = []

    for m in matches:
        t_str = m.get("timestamp_str", "00:00")
        snippet = m.get("text", "")
        sources.append({
            "timestamp": t_str,
            "seconds": int(m.get("start", 0)),
            "snippet": snippet[:150],
        })
        context_parts.append(f"[{t_str}] {snippet}")

    transcript_context = "\n\n".join(context_parts) if context_parts else "No specific snippet match."

    # Build key points text if available
    key_points_text = ""
    if video_key_points:
        kp_list = video_key_points if isinstance(video_key_points, list) else [str(video_key_points)]
        key_points_text = "\n".join(f"- {kp}" for kp in kp_list[:6])

    # Check for study kit questions if user asks for questions
    study_questions = []
    if isinstance(video_study_kit, dict):
        for mcq in video_study_kit.get("mcqs", []):
            if isinstance(mcq, dict) and "question" in mcq:
                study_questions.append(mcq["question"])
        for fc in video_study_kit.get("flashcards", []):
            if isinstance(fc, dict) and "front" in fc:
                study_questions.append(fc["front"])
    study_q_text = "\n".join(f"- {q}" for q in study_questions[:5]) if study_questions else ""

    prompt = f"""You are the ROSE AI personal learning assistant for this YouTube video.

VIDEO DETAILS:
Title: {video_title}
Channel: {video_channel}

VIDEO OVERVIEW / SUMMARY:
{video_summary or "Educational video on this topic."}

KEY POINTS DISCUSSED:
{key_points_text or "See transcript excerpts below."}

PRE-GENERATED STUDY QUESTIONS:
{study_q_text or "N/A"}

RELEVANT TRANSCRIPT & VISUAL EXCERPTS (with timestamps):
{transcript_context}

USER QUESTION / INPUT:
{question}

INSTRUCTIONS:
1. If the user gives a greeting (e.g. "hlo", "hi", "hello", "hey"):
   - Greet them warmly as their ROSE AI study assistant for "{video_title}".
   - Briefly summarize what the video explains in 1-2 friendly sentences.
   - Invite them to ask questions, explore key takeaways, or ask for quiz questions.
2. If the user asks for "important questions", "questions from this video", "quiz", or "what to study":
   - Provide a clear, structured list of the most important conceptual and practical questions covered by this video.
   - Reference the relevant timestamps where each question or concept is discussed.
3. If the user asks about a specific topic, concept, or person:
   - Provide a clear, thorough answer grounded directly in the video overview and transcript excerpts above.
   - Cite timestamps like [MM:SS] whenever referencing points from the video.
4. Tone: Helpful, articulate, encouraging tutor.
5. NEVER say "I cannot provide an answer without the video content" or ask the user to share the video; you already have the full video title, summary, key points, and transcript excerpts above!"""

    answer = await call_local_ollama_text(
        prompt,
        system_prompt="You are an expert video tutor grounded in the video's content, summary, and timestamps.",
        model=ollama_status["preferred_text"],
        timeout=60.0,
    )

    return {
        "answer": answer,
        "sources": sources,
    }


async def analyze_youtube_video_for_chat(
    video_id: str,
    user_prompt: Optional[str] = None,
    preferred_model: Optional[str] = None,
) -> str:
    """
    Analyze a YouTube video directly for the in-chat experience using local Ollama.
    Works whether captions are enabled or disabled (auto-extracting creator documentation).
    Returns formatted Markdown ready to be streamed or returned in chat.
    """
    ollama_status = await check_local_ollama_status()
    if not ollama_status["available"]:
        return (
            "⚠️ **Local AI Offline**: Ollama is not running on your computer. "
            "Please start the Ollama desktop app or daemon (`ollama serve`) to analyze this YouTube video."
        )

    model_name = preferred_model or ollama_status["preferred_text"] or "qwen2.5:0.5b"
    loop = asyncio.get_running_loop()

    # 1. Fetch metadata and details
    video_details = await loop.run_in_executor(None, fetch_video_details_sync, video_id)
    segments, lang = await loop.run_in_executor(
        None, fetch_youtube_transcript_sync, video_id, ["en", "ml", "hi"]
    )

    title = video_details.get("title") or f"YouTube Video ({video_id})"
    uploader = video_details.get("uploader") or "YouTube Creator"
    duration = video_details.get("duration") or 0
    dur_str = f"{duration // 60}:{duration % 60:02d}" if duration else "Unknown duration"
    description = video_details.get("description") or ""
    chapters = video_details.get("chapters") or []

    # Format transcript or description content
    if segments:
        lines = []
        for s in segments[:100]:
            st = s.get("start", 0)
            m = int(st // 60)
            sec = int(st % 60)
            lines.append(f"[{m:02d}:{sec:02d}] {s.get('text', '')}")
        content_text = "\n".join(lines)
    else:
        chapter_lines = []
        for ch in chapters:
            st = ch.get("start_time", 0)
            m = int(st // 60)
            sec = int(st % 60)
            chapter_lines.append(f"[{m:02d}:{sec:02d}] {ch.get('title', '')}")

        content_text = (
            f"Chapters:\n" + ("\n".join(chapter_lines) if chapter_lines else "None provided.") + "\n\n"
            f"Creator Description & Notes:\n{description[:3000]}"
        )

    # Clean user prompt to extract specific questions if any
    user_query = ""
    if user_prompt:
        import re
        clean_q = re.sub(
            r"(?:https?:\/\/)?(?:www\.)?(?:youtube\.com\/(?:watch\?v=|shorts\/|embed\/)|youtu\.be\/)[a-zA-Z0-9_-]{11}[^\s]*",
            "",
            user_prompt,
            flags=re.IGNORECASE,
        ).strip()
        clean_q = re.sub(r"^(analyze|summarize|explain|what is|tell me about|check this)\s*", "", clean_q, flags=re.IGNORECASE).strip()
        if clean_q:
            user_query = clean_q

    prompt = f"""You are ROSE, an expert AI assistant. Provide a structured, insightful, and clear analysis of this YouTube video based on its verified content.

VIDEO INFORMATION:
- Title: {title}
- Channel / Creator: {uploader}
- Duration: {dur_str}
- Subtitles Available: {'Yes' if segments else 'Disabled by creator (analyzed via creator documentation, chapters & components)'}

{f"USER'S QUESTION / FOCUS: {user_query}" if user_query else "TASK: Provide a comprehensive, structured overview and analysis of this video."}

VIDEO CONTENT / TRANSCRIPT / DOCUMENTATION:
{content_text[:3500]}

Respond in clean, beautifully formatted Markdown:
1. 🎬 **Overview**: A crisp 2-sentence executive summary of the video's core theme or project.
2. 🔑 **Key Takeaways & Concepts**: 3-5 clear bullet points detailing the main components, principles, code, or arguments.
3. ⏱️ **Key Highlights & Breakdown**: Outline key topics or timestamps covered.
4. 💡 **Practical Takeaway**: Actionable conclusion or advice for someone applying or studying this material.
"""

    try:
        response = await call_local_ollama_text(
            prompt=prompt,
            system_prompt="You are ROSE, an intelligent, helpful academic and technical AI assistant. Always respond concisely and clearly in Markdown.",
            model=model_name,
            timeout=60.0,
        )

        header = f"### 📺 [{title}](https://www.youtube.com/watch?v={video_id})\n*by {uploader} • {dur_str}*\n\n"
        return header + response.strip()
    except Exception as e:
        logger.error(f"[YOUTUBE_LOCAL] In-chat video analysis error: {e}")
        return (
            f"### 📺 [{title}](https://www.youtube.com/watch?v={video_id})\n*by {uploader} • {dur_str}*\n\n"
            f"**Overview**: {description[:350]}...\n\n"
            f"*(Notice: Local AI inference timed out: {e})*"
        )

