"""Scratch: live web-search stability test (network required)."""
import asyncio
import sys
sys.path.insert(0, "B:/Rose Final 2026/rose_backend")

from core.llm.web_search import search_web


async def main():
    queries = [
        "who is the president of India",
        "highest mountain in the world",
        "when was the Eiffel Tower built",
        "current prime minister of kerala",
    ]
    for q in queries:
        lengths = []
        for _ in range(3):
            block = await search_web(q)
            lengths.append(len(block))
        print(q, "->", lengths, "OK" if max(lengths) > 100 else "EMPTY")


asyncio.run(main())
print("LIVE_SEARCH_STABILITY_DONE")