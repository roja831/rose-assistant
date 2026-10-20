"""
LangExtract Integration for ROSE - Structured extraction using Ollama.
Replaces parts of rose_extractor with LangExtract for semantic memory extraction.
"""
import os
import json
from typing import Any
from loguru import logger

try:
    import langextract as lx
    from langextract.providers.ollama import OllamaLanguageModel
    LANGEXTRACT_AVAILABLE = True
except ImportError:
    LANGEXTRACT_AVAILABLE = False
    logger.warning("LangExtract not installed. Run: pip install langextract>=1.6.0")

OLLAMA_HOST = os.environ.get("ROSE_OLLAMA_HOST", "http://127.0.0.1:11434")
# Single-model policy: ROSE runs ONE local model only. This default used to be
# "llama3.2:3b", which pulled a SECOND model into VRAM on every extraction even
# though the chat model was qwen2.5:3b. Keep it aligned with OLLAMA_MODEL.
EXTRACTION_MODEL = os.environ.get(
    "ROSE_EXTRACTION_MODEL",
    os.environ.get("OLLAMA_MODEL", "qwen2.5:3b"),
)


def _validate_memories(memories: list[dict], original_text: str) -> list[dict]:
    """
    Filter memories to only keep those that appear in the original text.
    This prevents hallucinated extractions from small models.
    A memory is valid only if it appears verbatim (case-insensitive) in the original text.
    """
    validated = []
    text_lower = original_text.lower()
    for mem in memories:
        content = mem.get("content", "")
        if not content:
            continue
        # Must appear verbatim in original text (case insensitive)
        if content.lower() in text_lower:
            validated.append(mem)
        else:
            logger.debug(f"Filtered out hallucinated memory: {content}")
    return validated


def _get_memories_from_result(result: Any) -> list[dict]:
    """Extract memories from LangExtract result."""
    memories = []
    try:
        if result is None:
            return []
        # Handle list of results
        if isinstance(result, list):
            for r in result:
                memories.extend(_get_memories_from_result(r))
            return memories
        # Handle AnnotatedDocument
        if hasattr(result, 'extractions') and result.extractions:
            for ext in result.extractions:
                attrs = {}
                if hasattr(ext, 'attributes') and ext.attributes:
                    attrs = ext.attributes if isinstance(ext.attributes, dict) else {}
                memories.append({
                    "content": ext.extraction_text if hasattr(ext, 'extraction_text') else str(ext),
                    "type": ext.extraction_class if hasattr(ext, 'extraction_class') else "fact",
                    "category": attrs.get("category") if isinstance(attrs, dict) else None
                })
        return memories
    except Exception as e:
        logger.warning(f"Error parsing LangExtract result: {e}")
        return []


def extract_memories_langextract(text: str) -> list[dict]:
    """
    Extract memories using LangExtract with Ollama.
    Returns list of memory items with content, type, and category.

    NOTE: LangExtract extraction with small models can be unreliable.
    If extraction returns mostly hallucinations, consider using rose_extractor instead.
    """
    if not LANGEXTRACT_AVAILABLE:
        return []

    try:
        prompt = """Extract ALL memorable personal facts from this text.
For each fact, determine its type:
- pattern: recurring forgetfulness or behavior ("I always forget my wallet")
- fact: personal information ("I work at TCS", "I have a dog named Max")
- preference: likes/dislikes ("I prefer green tea over coffee")
- hobby: repeated activities ("I go to the gym every Tuesday")
- person: relationship info ("My sister's birthday is March 5th")
- location: important places ("My office is in Koramangala")
- routine: daily/weekly schedule ("I wake up at 6am every day")

Extract ONLY facts that appear EXACTLY in the text below. Do NOT invent new facts.
If nothing memorable, return empty array.

TEXT: {text}

Return ONLY extractions that match the text above verbatim."""

        example = lx.data.ExampleData(
            text="I hate mornings but I love evening coffee. My brother lives in Bangalore.",
            extractions=[
                lx.data.Extraction(
                    extraction_class="preference",
                    extraction_text="hates mornings",
                    attributes={"category": "daily_routine"}
                ),
                lx.data.Extraction(
                    extraction_class="preference",
                    extraction_text="loves evening coffee",
                    attributes={"category": "beverages"}
                ),
                lx.data.Extraction(
                    extraction_class="person",
                    extraction_text="brother lives in Bangalore",
                    attributes={"category": "family"}
                ),
            ]
        )

        result = lx.extract(
            text_or_documents=text,
            prompt_description=prompt,
            examples=[example],
            model_id=EXTRACTION_MODEL,
            model_url=OLLAMA_HOST,
        )

        memories = _get_memories_from_result(result)
        return _validate_memories(memories, text)

    except Exception as e:
        logger.warning(f"LangExtract memory extraction failed: {e}")
        return []


def extract_task_langextract(text: str) -> dict | None:
    """Extract task details using LangExtract."""
    if not LANGEXTRACT_AVAILABLE:
        return None

    try:
        prompt = """Extract task information from this text.
Return the task details as a JSON extraction with extraction_class='task'."""

        example = lx.data.ExampleData(
            text="remind me to submit the assignment by tomorrow 5pm",
            extractions=[
                lx.data.Extraction(
                    extraction_class="task",
                    extraction_text="Submit assignment",
                    attributes={
                        "priority": "high",
                        "deadline": "tomorrow by 5pm",
                        "category": "Work"
                    }
                )
            ]
        )

        result = lx.extract(
            text_or_documents=text,
            prompt_description=prompt,
            examples=[example],
            model_id=EXTRACTION_MODEL,
            model_url=OLLAMA_HOST,
        )

        if result and hasattr(result, 'extractions') and result.extractions:
            ext = result.extractions[0]
            attrs = ext.attributes if hasattr(ext, 'attributes') and ext.attributes else {}
            if isinstance(attrs, dict):
                return {
                    "title": ext.extraction_text,
                    "priority": attrs.get("priority", "medium"),
                    "deadline": attrs.get("deadline"),
                    "category": attrs.get("category", "Other"),
                }

    except Exception as e:
        logger.warning(f"LangExtract task extraction failed: {e}")

    return None


def extract_expense_langextract(text: str) -> dict | None:
    """Extract expense details using LangExtract."""
    if not LANGEXTRACT_AVAILABLE:
        return None

    try:
        prompt = """Extract expense information from this text.
Include amount, category, description, merchant if mentioned.
Return as a JSON extraction with extraction_class='expense'."""

        example = lx.data.ExampleData(
            text="spent 500 rupees on petrol at the shell station",
            extractions=[
                lx.data.Extraction(
                    extraction_class="expense",
                    extraction_text="500 rupees on petrol",
                    attributes={
                        "amount": 500,
                        "category": "Transport",
                        "merchant": "Shell station"
                    }
                )
            ]
        )

        result = lx.extract(
            text_or_documents=text,
            prompt_description=prompt,
            examples=[example],
            model_id=EXTRACTION_MODEL,
            model_url=OLLAMA_HOST,
        )

        if result and hasattr(result, 'extractions') and result.extractions:
            ext = result.extractions[0]
            attrs = ext.attributes if hasattr(ext, 'attributes') and ext.attributes else {}
            if isinstance(attrs, dict):
                return {
                    "amount": attrs.get("amount", 0),
                    "category": attrs.get("category", "Other"),
                    "description": ext.extraction_text,
                    "merchant": attrs.get("merchant"),
                }

    except Exception as e:
        logger.warning(f"LangExtract expense extraction failed: {e}")

    return None


def extract_medication_langextract(text: str) -> dict | None:
    """Extract medication details using LangExtract."""
    if not LANGEXTRACT_AVAILABLE:
        return None

    try:
        prompt = """Extract medication information from this text.
Include medicine name, dosage, frequency, time, and any instructions.
Return as a JSON extraction with extraction_class='medication'."""

        example = lx.data.ExampleData(
            text="take metformin 500mg twice daily after meals",
            extractions=[
                lx.data.Extraction(
                    extraction_class="medication",
                    extraction_text="Metformin 500mg twice daily after meals",
                    attributes={
                        "name": "Metformin",
                        "dosage": "500mg",
                        "frequency": "twice daily",
                        "instructions": "after meals"
                    }
                )
            ]
        )

        result = lx.extract(
            text_or_documents=text,
            prompt_description=prompt,
            examples=[example],
            model_id=EXTRACTION_MODEL,
            model_url=OLLAMA_HOST,
        )

        if result and hasattr(result, 'extractions') and result.extractions:
            ext = result.extractions[0]
            attrs = ext.attributes if hasattr(ext, 'attributes') and ext.attributes else {}
            if isinstance(attrs, dict):
                return {
                    "name": attrs.get("name", ""),
                    "dosage": attrs.get("dosage", ""),
                    "frequency": attrs.get("frequency", "daily"),
                    "instructions": attrs.get("instructions"),
                }

    except Exception as e:
        logger.warning(f"LangExtract medication extraction failed: {e}")

    return None


def extract_habit_langextract(text: str) -> dict | None:
    """Extract habit details using LangExtract."""
    if not LANGEXTRACT_AVAILABLE:
        return None

    try:
        prompt = """Extract habit or recurring behavior information from this text.
Include title, description, frequency, and context.
Return as a JSON extraction with extraction_class='habit'."""

        example = lx.data.ExampleData(
            text="I go to the gym every Tuesday evening",
            extractions=[
                lx.data.Extraction(
                    extraction_class="habit",
                    extraction_text="go to the gym",
                    attributes={
                        "title": "Gym",
                        "description": "go to the gym",
                        "frequency": "weekly",
                        "context": "Tuesday evening"
                    }
                )
            ]
        )

        result = lx.extract(
            text_or_documents=text,
            prompt_description=prompt,
            examples=[example],
            model_id=EXTRACTION_MODEL,
            model_url=OLLAMA_HOST,
        )

        if result and hasattr(result, 'extractions') and result.extractions:
            ext = result.extractions[0]
            attrs = ext.attributes if hasattr(ext, 'attributes') and ext.attributes else {}
            if isinstance(attrs, dict):
                return {
                    "title": attrs.get("title", ext.extraction_text),
                    "description": attrs.get("description", ext.extraction_text),
                    "frequency": attrs.get("frequency", "daily"),
                    "context": attrs.get("context"),
                }

    except Exception as e:
        logger.warning(f"LangExtract habit extraction failed: {e}")

    return None


def extract_reminder_langextract(text: str) -> dict | None:
    """Extract reminder details using LangExtract."""
    if not LANGEXTRACT_AVAILABLE:
        return None

    try:
        prompt = """Extract explicit reminder request from this text.
Include title, scheduled_time, reason, and category.
Return as a JSON extraction with extraction_class='reminder'."""

        example = lx.data.ExampleData(
            text="remind me at 5pm to call mom",
            extractions=[
                lx.data.Extraction(
                    extraction_class="reminder",
                    extraction_text="call mom",
                    attributes={
                        "title": "Call mom",
                        "scheduled_time": "5:00 PM today",
                        "reason": "call mom",
                        "category": "personal"
                    }
                )
            ]
        )

        result = lx.extract(
            text_or_documents=text,
            prompt_description=prompt,
            examples=[example],
            model_id=EXTRACTION_MODEL,
            model_url=OLLAMA_HOST,
        )

        if result and hasattr(result, 'extractions') and result.extractions:
            ext = result.extractions[0]
            attrs = ext.attributes if hasattr(ext, 'attributes') and ext.attributes else {}
            if isinstance(attrs, dict):
                return {
                    "title": attrs.get("title", ext.extraction_text),
                    "scheduled_time": attrs.get("scheduled_time"),
                    "reason": attrs.get("reason"),
                    "category": attrs.get("category", "reminder"),
                }

    except Exception as e:
        logger.warning(f"LangExtract reminder extraction failed: {e}")

    return None


async def extract_all_langextract(text: str, user_context: dict | None = None) -> dict:
    """
    Main extraction entrypoint using LangExtract.
    Tries each extraction type and returns combined results (multi-category).
    """
    if not LANGEXTRACT_AVAILABLE:
        return {"intent": "general", "data": None, "memories": []}

    memories = extract_memories_langextract(text)

    task = extract_task_langextract(text)
    expense = extract_expense_langextract(text)
    medication = extract_medication_langextract(text)
    habit = extract_habit_langextract(text)
    reminder = extract_reminder_langextract(text)

    result = {
        "intent": "general",
        "data": None,
        "memories": memories,
        "all_detections": []
    }

    if task: result["all_detections"].append({"category": "task", "data": task})
    if expense: result["all_detections"].append({"category": "expense", "data": expense})
    if medication: result["all_detections"].append({"category": "medication", "data": medication})
    if habit: result["all_detections"].append({"category": "habit", "data": habit})
    if reminder: result["all_detections"].append({"category": "reminder", "data": reminder})

    # Keep backward compatible single intent for old callers if they exist
    if task:
        result["intent"] = "task"
        result["data"] = task
    elif expense:
        result["intent"] = "expense"
        result["data"] = expense
    elif medication:
        result["intent"] = "medication"
        result["data"] = medication
    elif habit:
        result["intent"] = "habit"
        result["data"] = habit
    elif reminder:
        result["intent"] = "reminder"
        result["data"] = reminder
    elif memories:
        result["intent"] = "memory"

    return result
