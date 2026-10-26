"""
Topic Merger — detects and merges split-topic utterances.

When a user says something in half and then continues later:
  - Same topic within timeout → merge texts and respond to combined
  - Different topic → clear pending, respond to latest only
  - No pending context → just return current text

Uses lightweight keyword overlap for speed; LLM only when ambiguous.
"""
import re
import time
from loguru import logger


def detect_and_merge(
    current_text: str,
    pending_topic: str | None,
    pending_context: str,
    last_topic_timestamp: float,
    timeout_seconds: float = 30.0,
) -> tuple[str, bool, str | None, str]:
    """Synchronous topic detection and merging.

    Returns (final_text, was_merged, new_pending_topic, new_pending_context).

    Logic:
    1. If current_text looks incomplete (trailing conjunction, very short) →
       store as pending and return empty string (wait for more).
    2. If there's pending context and it's within timeout:
       a. Same topic → merge
       b. Different topic → discard pending, use current only
    3. No pending → return current text as-is.
    """
    now = time.time()

    # If current text is trivially empty, no-op
    if not current_text or not current_text.strip():
        return current_text, False, pending_topic, pending_context

    text = current_text.strip()

    # Check if there's a pending utterance within timeout
    has_pending = (
        pending_context
        and pending_topic
        and (now - last_topic_timestamp) < timeout_seconds
    )

    if has_pending:
        # Check topic similarity
        similarity = _topic_similarity(pending_context, text)
        if similarity > 0.25:
            # Same topic — merge
            merged = f"{pending_context} {text}"
            logger.info(f"[TOPIC_MERGE] Merged (sim={similarity:.2f}): {merged[:100]}")
            return merged, True, None, ""
        else:
            # Different topic — respond to latest only
            logger.info(
                f"[TOPIC_MERGE] Different topic (sim={similarity:.2f}), "
                f"discarding pending: {pending_context[:60]}"
            )
            return text, False, None, ""

    # Check if current text looks incomplete
    if _looks_incomplete(text):
        topic = _extract_topic_key(text)
        logger.info(f"[TOPIC_MERGE] Incomplete utterance, storing: {text[:80]}")
        return "", False, topic, text

    # No pending, text is complete — return as-is
    return text, False, None, ""


def _looks_incomplete(text: str) -> bool:
    """Heuristic: does the text look like the user stopped mid-sentence?"""
    raw = text.strip()
    if not raw:
        return False

    has_terminal_punct = raw.endswith(("?", "!", "."))
    clean_text = raw.rstrip(".!?")
    clean_lower = clean_text.lower().strip()
    words = clean_text.split()

    # Common standalone greetings, answers, affirmations, and voice check-ins are NEVER incomplete
    standalone_phrases = {
        "hello", "hi", "hey", "hello hello", "hello, hello", "hi there", "hey there",
        "good morning", "good afternoon", "good evening", "good night",
        "yes", "yeah", "yep", "yup", "no", "nope", "sure", "ok", "okay",
        "fine", "alright", "right", "exactly", "correct", "definitely",
        "thanks", "thank you", "bye", "goodbye", "see you", "see ya",
        "i agree", "i see", "got it", "understood", "cool", "nice",
        "what", "why", "who", "when", "where", "how", "pardon", "sorry",
        "are you hearing", "are you there", "can you hear me", "can you hear",
        "right now", "testing",
    }
    if clean_lower in standalone_phrases:
        return False

    # Explicit questions or exclamations are complete
    if raw.endswith(("?", "!")):
        return False

    trailing = words[-1].lower() if words else ""
    incomplete_endings = {
        "and", "but", "or", "so", "because", "when", "if", "then",
        "with", "for", "to", "at", "in", "on", "by", "from",
        "also", "like", "that", "which", "who", "where", "about",
    }
    if trailing in incomplete_endings:
        return True

    # Very short fragment (< 3 words) without terminal punctuation that isn't a known phrase
    if len(words) < 3 and not has_terminal_punct:
        return True

    return False


def _topic_similarity(text1: str, text2: str) -> float:
    """Fast keyword overlap score between two texts. Range [0, 1]."""
    tokens1 = _tokenize(text1)
    tokens2 = _tokenize(text2)

    if not tokens1 or not tokens2:
        return 0.0

    overlap = len(tokens1 & tokens2)
    union = len(tokens1 | tokens2)
    return overlap / union if union > 0 else 0.0


def _tokenize(text: str) -> set[str]:
    """Extract meaningful tokens (3+ char words, lowered)."""
    return {t.lower() for t in re.findall(r"[a-zA-Z]{3,}", text)}


def _extract_topic_key(text: str) -> str:
    """Extract a short topic key from text for comparison."""
    tokens = sorted(_tokenize(text))
    return " ".join(tokens[:5])
