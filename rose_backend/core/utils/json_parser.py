import json
import re
from loguru import logger

def parse_json_response(raw: str | None) -> dict | list | None:
    """Safely parse LLM JSON responses that might contain markdown blocks or leading text."""
    if not raw:
        return None
    try:
        cleaned = raw.strip()
        if cleaned.startswith("```json"):
            cleaned = cleaned[7:]
        elif cleaned.startswith("```"):
            cleaned = cleaned[3:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
        cleaned = cleaned.strip()

        # Fallback to regex if there's conversational wrapper
        if not (cleaned.startswith("{") or cleaned.startswith("[")):
            json_match = re.search(r"(\{.*\}|\[.*\])", cleaned, re.DOTALL)
            if json_match:
                cleaned = json_match.group(0)

        return json.loads(cleaned)
    except (json.JSONDecodeError, AttributeError) as e:
        if raw != "Error generating response.":
            logger.debug(f"[JSON_PARSER] Failed to parse: {e} - Raw: {raw[:200]}")
        return None
