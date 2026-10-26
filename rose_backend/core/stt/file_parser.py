"""
File parser — extracts text from PDF, DOCX, PPTX, images.
No API key required.
"""
import io
from loguru import logger


async def parse_file(file_bytes: bytes, filename: str) -> str:
    """Extract text content from uploaded files."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    if ext == "pdf":
        return await _parse_pdf(file_bytes)
    elif ext in ("doc", "docx"):
        return await _parse_docx(file_bytes)
    elif ext in ("ppt", "pptx"):
        return await _parse_pptx(file_bytes)
    elif ext in ("txt", "md", "csv"):
        return file_bytes.decode("utf-8", errors="ignore")
    elif ext in ("jpg", "jpeg", "png", "webp"):
        return await _parse_image(file_bytes)
    else:
        return f"[File type .{ext} — content extraction not supported]"


async def _parse_pdf(data: bytes) -> str:
    try:
        from pdfminer.high_level import extract_text
        return extract_text(io.BytesIO(data)) or "[PDF has no extractable text]"
    except Exception as e:
        logger.error(f"PDF parse error: {e}")
        return "[Could not extract PDF text]"


async def _parse_docx(data: bytes) -> str:
    try:
        from docx import Document
        doc = Document(io.BytesIO(data))
        return "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    except Exception as e:
        logger.error(f"DOCX parse error: {e}")
        return "[Could not extract DOCX text]"


async def _parse_pptx(data: bytes) -> str:
    try:
        from pptx import Presentation
        prs = Presentation(io.BytesIO(data))
        text_parts = []
        for slide in prs.slides:
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text.strip():
                    text_parts.append(shape.text)
        return "\n".join(text_parts) or "[PPT has no extractable text]"
    except Exception as e:
        logger.error(f"PPTX parse error: {e}")
        return "[Could not extract PPTX text]"


# Cached resolved vision model name (e.g. gemma3:4b, llava).
_vision_model: str | None = None


async def _resolve_vision_model() -> str | None:
    """Pick an installed Ollama model that supports image input."""
    global _vision_model
    if _vision_model is not None:
        return _vision_model

    try:
        from core.llm.llm_client import get_ollama_client
        resp = await get_ollama_client().list()
        if isinstance(resp, dict):
            raw_models = resp.get("models", [])
        else:
            raw_models = getattr(resp, "models", [])
        installed = set()
        for m in raw_models:
            if isinstance(m, dict):
                name = m.get("name") or m.get("model")
            else:
                name = getattr(m, "model", None)
            if name:
                installed.add(name)

        candidates = [
            "gemma3:4b", "gemma3", "llava", "llama3.2-vision",
            "bakllava", "qwen2.5vl", "qwen2-vl", "minicpm-v",
        ]
        for base in candidates:
            for inst in installed:
                if inst == base or inst.startswith(base + ":"):
                    _vision_model = inst
                    logger.info(f"Resolved vision model: {inst}")
                    return inst

        # Fallback: any gemma3 / vl / vision model already present
        for inst in installed:
            if inst.startswith("gemma3") or "vl" in inst.lower() or "vision" in inst.lower():
                _vision_model = inst
                logger.info(f"Resolved vision model (fallback): {inst}")
                return inst
    except Exception as e:
        logger.warning(f"Could not list Ollama models for vision: {e}")

    _vision_model = ""
    return None


def _optimize_image_for_vision(data: bytes, max_dim: int = 800) -> bytes:
    """Resize high-res photos to standard vision size for local Ollama.
    This speeds up local Ollama vision inference (gemma3:4b) from ~100s down to ~10-20s
    while preserving document readability.
    """
    try:
        from PIL import Image, ImageFile
        import io
        ImageFile.LOAD_TRUNCATED_IMAGES = True
        img = Image.open(io.BytesIO(data))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        w, h = img.size
        if max(w, h) > max_dim:
            img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=80, optimize=True)
        return out.getvalue()
    except Exception as e:
        logger.warning(f"Could not resize image for vision: {e}")
        return data


async def _parse_image(data: bytes) -> str:
    """Use Ollama's vision capabilities to describe the image."""
    model = await _resolve_vision_model()
    if not model:
        return "[Image received — no vision model installed. Install one with: ollama pull gemma3]"
    try:
        import base64
        from core.llm.llm_client import get_ollama_client
        optimized = _optimize_image_for_vision(data)
        encoded = base64.b64encode(optimized).decode()
        logger.info(f"Sending optimized image ({len(optimized)} bytes, down from {len(data)}) to vision model: {model}")
        response = await get_ollama_client().chat(
            model=model,
            messages=[{
                "role": "user",
                "content": "Briefly describe this image and transcribe the key visible text clearly and concisely.",
                "images": [encoded],
            }],
            options={
                "num_predict": 280,
                "temperature": 0.2,
            },
        )
        return response["message"]["content"]
    except Exception as e:
        logger.warning(f"Image parse error with model {model}: {e}")
        return "[Could not describe the image at this time]"
