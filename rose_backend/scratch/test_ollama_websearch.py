"""Smoke test for Ollama Web Search integration."""
import asyncio
import sys
import os

# Force utf-8 stdout so box-drawing chars don't crash Windows cp1252 console.
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.path.insert(0, r"B:\Rose Final 2026\rose_backend")


def main():
    from core.llm.ollama_web_search import (
        ollama_web_search,
        ollama_web_fetch,
        is_configured,
        format_for_llm,
    )
    from core.llm.web_search import search_web, should_web_search

    print("=" * 60)
    print("OLLAMA WEB SEARCH SMOKE TEST")
    print("=" * 60)

    print(f"\n[1] is_configured() = {is_configured()}")

    print("\n[2] ollama_web_search with no key set -> should return []")
    r = asyncio.run(ollama_web_search("test"))
    print(f"    result = {r}")
    assert r == [], "Expected empty list when no key set"

    print("\n[3] ollama_web_fetch with no key set -> should return None")
    r = asyncio.run(ollama_web_fetch("https://example.com"))
    print(f"    result = {r}")
    assert r is None, "Expected None when no key set"

    print("\n[4] ollama_web_search with empty query -> should return []")
    r = asyncio.run(ollama_web_search(""))
    print(f"    result = {r}")
    assert r == []

    print("\n[5] format_for_llm with empty results -> ''")
    print(f"    result = {format_for_llm([], 'test')!r}")
    assert format_for_llm([], "test") == ""

    print("\n[6] format_for_llm with sample results")
    sample = [
        {"title": "Example", "url": "https://example.com", "content": "Hello world snippet"},
    ]
    block = format_for_llm(sample, "test query")
    print(block)
    assert "Example" in block
    assert "https://example.com" in block

    print("\n[7] should_web_search decision matrix (verifies existing heuristic is unchanged)")
    cases = [
        ("What is the latest AI news?", True),
        ("Who is the current Prime Minister of India?", True),
        ("What happened today in technology?", True),
        ("Latest news on cricket score", True),
        ("weather today in Kerala", True),
        ("Hello how are you", False),
        ("Remind me to call mom tomorrow", False),
        ("Add a task to submit assignment", False),
    ]
    for text, expected in cases:
        got = should_web_search(text)
        status = "OK" if got == expected else "FAIL"
        print(f"    [{status}] {expected=} got={got}  '{text}'")
        assert got == expected, f"Decision mismatch for: {text}"

    print("\n[8] search_web with no key + heuristic off -> ''")
    r = asyncio.run(search_web("hello friend"))
    print(f"    result = {r!r}")
    assert r == ""

    print("\n[9] search_web with no key + factual query -> falls back to local DDG/Wiki")
    r = asyncio.run(search_web("Who is the current Prime Minister of India"))
    print(f"    result length = {len(r)} chars")
    # No assertions on content (network-dependent), just that it didn't crash
    print("    (non-empty means local fallback worked)" if r else "    (empty: local providers all timed out — that's OK)")

    print("\n" + "=" * 60)
    print("ALL SMOKE TESTS PASSED")
    print("=" * 60)


if __name__ == "__main__":
    main()