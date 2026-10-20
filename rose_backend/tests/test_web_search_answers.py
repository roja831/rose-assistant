"""Regression tests for direct factual answers ("who is the CM of Kerala").

The user reported the raw, truncated Wikipedia text:
    "[Wikipedia: Chief Minister of Kerala] ... the state's [Wikipedia: 2026
     Kerala Legislative Assembly election] as the Chief Minister. This is"

Cause: `get_direct_answer` joined the first two result lines verbatim (mixed
topics, source markers kept) and cut at 400 characters mid-sentence.

These tests pin the fixed behaviour: markers stripped, a single topic, a
complete sentence naming the answer, and a safe empty return (LLM fallback)
when no snippet actually answers the question.
"""

from __future__ import annotations

import asyncio

from core.llm.web_search import get_direct_answer


BLOCK = """━━━ FRESH WEB SEARCH RESULTS for 'chief minister kerala 2026' (retrieved Sunday 20 Sep 2026 at 11:00 AM) ━━━
Use ONLY the verified information below. Ignore your training data for this topic.
If the answer is not present above, say honestly: 'I couldn't verify that right now.'

Live Web Search Results:
- Chief Minister of Kerala - Wikipedia
  The Chief Minister of Kerala is the head of government of the Indian state of Kerala. As per the Constitution of India, the state's governor is the state's nominal head.

Wikipedia Reference:
- [Wikipedia: Chief Minister of Kerala] The Chief Minister of Kerala is the head of government of the Indian state of Kerala. As per the Constitution of India, the state's governor is the state's nominal head while the chief minister holds real executive power.
- [Wikipedia: 2026 Kerala Legislative Assembly election] The Election Commission of India announced the schedule for the Kerala Legislative Assembly election on 15 March 2026. This is
- [Wikipedia: Pinarayi Vijayan] Pinarayi Vijayan is an Indian politician who has been the Chief Minister of Kerala since 2016.

Latest News Headlines:
- Kerala Chief Minister Pinarayi Vijayan inaugurates new bypass road in Pala
"""


def test_direct_answer_names_the_person_without_markers_or_truncation():
    answer = asyncio.run(get_direct_answer("who is the CM of Kerala", BLOCK))
    assert "Pinarayi Vijayan" in answer
    assert "[Wikipedia" not in answer
    assert "Election Commission" not in answer
    assert not answer.endswith("...")
    assert answer.endswith(".")
    # A complete sentence, not a fragment glued to another topic.
    assert answer.lower().count("chief minister of kerala") == 1


def test_direct_answer_never_cuts_mid_sentence():
    long_snippet = (
        "Live Web Search Results:\n"
        "- [Wikipedia: Kerala] Kerala, a state on the Malabar Coast of India, was formed "
        "on 1 November 1956, following the passage of the States Reorganisation Act, by "
        "combining Malayalam-speaking regions of the erstwhile regions of Cochin, "
        "Malabar, South Canara, and Travancore, and the state is bordered by Karnataka to "
        "the north and north east, Tamil Nadu to the east and south, and the Lakshadweep Sea "
        "to the west, with Thiruvananthapuram as its capital."
    )
    answer = asyncio.run(get_direct_answer("what is Kerala", long_snippet))
    assert answer.endswith(".")
    assert not answer.endswith("...")
    assert len(answer) <= 320


def test_direct_answer_prefers_the_office_sentence_over_election_news():
    """A politician named in election news must not beat the office sentence."""
    block = (
        "Live Web Search Results:\n"
        "- The results, declared in early May 2026, ended Pinarayi Vijayan's decade-long rule.\n"
        "Wikipedia Reference:\n"
        "- [Wikipedia: Pinarayi Vijayan] Pinarayi Vijayan is an Indian politician who "
        "has been the Chief Minister of Kerala since 2016, and he previously served as "
        "the Secretary of the Communist Party of India (Marxist)."
    )
    answer = asyncio.run(get_direct_answer("who is the CM of Kerala", block))
    assert "Chief Minister" in answer
    assert "ended" not in answer
    assert "Pinarayi Vijayan" in answer


def test_direct_answer_returns_empty_when_no_one_is_named():
    """Unusable snippet -> "" so the caller falls back to the grounded LLM."""
    block = (
        "Wikipedia Reference:\n"
        "- [Wikipedia: Chief Minister of Kerala] The Chief Minister of Kerala is the head "
        "of government of the Indian state of Kerala and the leader of the state legislature."
    )
    assert asyncio.run(get_direct_answer("who is the CM of Kerala", block)) == ""


def test_direct_answer_handles_block_without_results():
    """A block with only headers yields "" (no live search is triggered)."""
    block = "Wikipedia Reference:\nLatest News Headlines:\nLive Web Search Results:"
    assert asyncio.run(get_direct_answer("who is the CM of Kerala", block)) == ""


def test_direct_answer_drops_truncated_snippet_and_falls_back():
    """A provider-cut snippet ('... Chief Minister V. D.') is not shown raw."""
    block = (
        "Live Web Search Results:\n"
        "- The Kerala Cabinet Ministers List 2026 consists of Chief Minister V. D."
    )
    assert asyncio.run(get_direct_answer("who is the CM of Kerala", block)) == ""


def test_office_question_falls_back_to_llm_when_snippet_unusable(monkeypatch):
    """No usable snippet must never produce an empty assistant reply."""
    import api.chat as chat_mod

    async def _no_direct_answer(_text, _block=None):
        return ""

    async def _fake_chat(messages, system=None, **kwargs):
        return "The Chief Minister of Kerala is Pinarayi Vijayan."

    monkeypatch.setattr(chat_mod, "get_direct_answer", _no_direct_answer)
    monkeypatch.setattr(chat_mod._llm, "chat", _fake_chat)

    ctx = {
        "user_content": "who is the CM of Kerala",
        "is_pure_office_q": True,
        "search_intent": True,
        "search_block": "Live Web Search Results:\n- Kerala CM Pinarayi Vijayan ...",
        "llm_messages": [{"role": "user", "content": "who is the CM of Kerala"}],
        "grounded_system": "system prompt",
        "module_action_result": None,
        "is_proactive": False,
        "proactive_intent": None,
    }
    reply = asyncio.run(chat_mod._generate_ai_response(ctx))
    assert reply == "The Chief Minister of Kerala is Pinarayi Vijayan."


def test_office_question_uses_snippet_when_it_names_someone(monkeypatch):
    """A usable snippet is returned directly (no LLM round-trip)."""
    import api.chat as chat_mod

    async def _no_chat(*args, **kwargs):
        raise AssertionError("the LLM must not be called for a clean snippet")

    monkeypatch.setattr(chat_mod._llm, "chat", _no_chat)

    ctx = {
        "user_content": "who is the CM of Kerala",
        "is_pure_office_q": True,
        "search_intent": True,
        "search_block": BLOCK,
        "llm_messages": [],
        "grounded_system": "system prompt",
        "module_action_result": None,
        "is_proactive": False,
        "proactive_intent": None,
    }
    reply = asyncio.run(chat_mod._generate_ai_response(ctx))
    assert "Pinarayi Vijayan" in reply
    assert "[Wikipedia" not in reply


def test_direct_answer_rejects_descriptive_blurb_without_a_person():
    """A truncated office description must not be served as an answer."""
    block = (
        "Wikipedia Reference:\n"
        "- [Wikipedia: President of the United States] The president of the United "
        "States is the head of state and head of government of the United States, "
        "indirectly elected to a four-year term via the Electoral."
    )
    assert asyncio.run(get_direct_answer("who is the president of America", block)) == ""


def test_direct_answer_rejects_media_results_that_share_the_word():
    """'The American President' (1995 film) is not an answer about the office."""
    block = (
        "Live Web Search Results:\n"
        "- The American President is a 1995 American political romantic comedy drama "
        "film directed and produced by Rob Reiner and written by Aaron Sorkin."
    )
    assert asyncio.run(get_direct_answer("who is the president of America", block)) == ""


def test_result_line_strips_publisher_attribution_but_keeps_content():
    from core.llm.web_search import _clean_result_line

    assert _clean_result_line(
        "TN bypolls: row takes centre stage as CM Vijay hit campaign trail - The New Indian Express."
    ) == "TN bypolls: row takes centre stage as CM Vijay hit campaign trail"

    assert _clean_result_line(
        "President Trump Extends Drug Pricing to Every Medicaid Program in America - The White House (.gov)."
    ) == "President Trump Extends Drug Pricing to Every Medicaid Program in America"

    # A dash clause carrying real content is preserved.
    keep = "New Delhi is the capital of India - it is the seat of government."
    assert _clean_result_line(keep) == keep


def test_office_question_detection_is_short_question_only():
    from api.chat import _is_pure_office_question

    assert _is_pure_office_question("who is the CM of Kerala") is True
    assert _is_pure_office_question("who is the cm of kerala?") is True
    assert _is_pure_office_question("who is the chief minister of Kerala") is True
    # Compound questions must go to the LLM instead of a one-line snippet.
    assert _is_pure_office_question("who is the CM of Kerala and what did he do") is False
    assert _is_pure_office_question("who is the CM of Kerala? and when was he elected?") is False
    # Unrelated chat is never treated as an office question.
    assert _is_pure_office_question("remind me to call mom at 5pm") is False
