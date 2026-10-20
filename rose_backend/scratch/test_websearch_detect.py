"""Scratch verification for web-search detection consistency."""
import sys
sys.path.insert(0, "B:/Rose Final 2026/rose_backend")

from core.llm.web_search import should_web_search as canonical
from core.llm.llm_client import _should_web_search as internal

facts = [
    "when was the Eiffel Tower built",
    "how many people live in Japan",
    "who is the president of India",
    "what is the capital of Australia",
    "why did the stock market drop today",
    "how tall is the Burj Khalifa",
    "difference between RAM and ROM",
    "latest news on cricket world cup",
    "who founded Apple",
    "how far is the moon from earth",
    "what year did world war 2 end",
    "who is the chief minister of kerala",
    "highest mountain in the world",
    "capital of france",
    "first president of india",
    "biggest city in the world",
    "population of china",
    "longest river in the world",
    "founder of microsoft",
    "when did india get independence",
]
casual = [
    "hi", "hello", "thanks", "bye", "call me at 5pm", "remind me to buy milk",
    "how are you", "how is your day", "set a reminder for tomorrow",
    "add a task to finish report", "ok", "yes please",
]

bad = 0
for q in facts:
    c, i = canonical(q), internal(q)
    if not c or not i:
        bad += 1
        print(f"MISS -> {q} | canonical={c} internal={i}")
for q in casual:
    c, i = canonical(q), internal(q)
    if c or i:
        bad += 1
        print(f"FALSE+ -> {q} | canonical={c} internal={i}")

print(f"DETECTOR_CHECK bad={bad}")
assert bad == 0, f"{bad} detection failures"
print("DETECTORS CONSISTENT OK")