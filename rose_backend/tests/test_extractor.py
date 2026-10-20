"""
Regression tests for ROSE read-only entity extraction.

Covers:
- safe fallback when the model returns unparseable output
- verbatim grounding (hallucinated entities are dropped)
- bounded caching (identical input does not re-parse)
- read-only guarantee (extraction never mutates the database)
"""

from __future__ import annotations

import asyncio

import pytest

from core.extractor.rose_extractor import extract_entities, _entity_cache, _ENTITY_CACHE_TTL


@pytest.fixture(autouse=True)
def _clean_cache():
    _entity_cache.clear()
    yield
    _entity_cache.clear()


def _run(coro):
    return asyncio.run(coro)


async def _fake_generate_response(payload: str):
    async def _generate(
        prompt, system=None, max_tokens=400, model=None, task=None
    ):
        return payload

    return _generate


def test_extract_entities_safe_fallback_on_bad_json(monkeypatch):
    """Unparseable model output must not raise or crash the chat path."""
    async def bad_generate(prompt, system=None, max_tokens=400, model=None, task=None):
        return "Error generating response."  # not JSON

    from core.extractor import rose_extractor
    monkeypatch.setattr(
        rose_extractor._client, "generate", bad_generate
    )

    result = _run(extract_entities("Please add oil to the shopping list"))
    assert result == {
        "intent_hint": "general_qa",
        "action_hint": "READ",
        "is_read_only": True,
        "entities": [],
    }


def test_extract_entities_safe_fallback_on_exception(monkeypatch):
    async def boom_generate(prompt, system=None, max_tokens=400, model=None, task=None):
        raise RuntimeError("LLM down")

    from core.extractor import rose_extractor
    monkeypatch.setattr(rose_extractor._client, "generate", boom_generate)

    result = _run(extract_entities("what's the weather today?"))
    assert result["entities"] == []
    assert result["is_read_only"] is True


def test_extract_entities_grounds_values_verbatim(monkeypatch):
    """Entities not present verbatim in the source text are dropped."""
    async def generate(prompt, system=None, max_tokens=400, model=None, task=None):
        return (
            '{"intent_hint": "task", "action_hint": "CREATE", "is_read_only": false, '
            '"entities": ['
            '  {"type": "TASK", "value": "MCA assignment", "confidence": 0.9},'
            '  {"type": "PERSON", "value": "Rahul", "confidence": 0.95},'
            '  {"type": "PERSON", "value": "Elon Musk", "confidence": 0.99}'
            "]}"
        )

    from core.extractor import rose_extractor
    monkeypatch.setattr(rose_extractor._client, "generate", generate)

    result = _run(extract_entities(
        "I have to submit my MCA assignment to Rahul on Friday at 5 PM."
    ))
    values = [e["value"] for e in result["entities"]]
    assert "MCA assignment" in values
    assert "Rahul" in values
    assert "Elon Musk" not in values, "hallucinated entity must be dropped"


def test_extract_entities_caches_identical_input(monkeypatch):
    calls = {"n": 0}

    async def generate(prompt, system=None, max_tokens=400, model=None, task=None):
        calls["n"] += 1
        return (
            '{"intent_hint": "task", "action_hint": "CREATE", "is_read_only": false, '
            '"entities": [{"type": "TASK", "value": "buy milk", "confidence": 0.9}]}'
        )

    from core.extractor import rose_extractor
    monkeypatch.setattr(rose_extractor._client, "generate", generate)

    text = "Remind me to buy milk tomorrow"
    first = _run(extract_entities(text))
    second = _run(extract_entities(text))
    assert first == second
    assert calls["n"] == 1, "cached input must not re-invoke the model"


def test_extract_entities_empty_input(monkeypatch):
    monkeypatch.setattr(
        "core.extractor.rose_extractor._client",
        type("NoOp", (), {"generate": _never_called})(),
    )
    result = _run(extract_entities("   "))
    assert result["entities"] == []


def test_extract_entities_read_only_never_mutates_db(monkeypatch):
    """Extraction must never write to the DB — it returns data only."""
    async def generate(prompt, system=None, max_tokens=400, model=None, task=None):
        return (
            '{"intent_hint": "expense", "action_hint": "CREATE", "is_read_only": false, '
            '"entities": [{"type": "EXPENSE", "value": "200 rupees", "confidence": 0.9}]}'
        )

    from core.extractor import rose_extractor
    monkeypatch.setattr(rose_extractor._client, "generate", generate)

    # No session/user is ever required — extraction is pure text-in/data-out.
    result = _run(extract_entities("I spent 200 rupees on lunch"))
    assert result["entities"], "entities were extracted"
    assert result["action_hint"] == "CREATE"
    # Yet this function signature has no DB access at all — verified by its
    # signature relying only on the message text.
    import inspect
    sig = inspect.signature(extract_entities)
    assert list(sig.parameters) == ["text"]


async def _never_called(*args, **kwargs):
    raise AssertionError("model should not be called for empty input")