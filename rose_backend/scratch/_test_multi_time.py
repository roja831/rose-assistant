import re
import sys
sys.path.insert(0, ".")
from app.intelligence.medication_schedule import parse_schedule_metadata, extract_medication_name

cases = [
    "I need to take Vitamin C at 9 o'clock, 6 o'clock, 5 o'clock, three times daily",
    "on Monday, Wednesday, Friday at 9 o'clock, 6 o'clock and 1 o'clock p.m. take calcium",
    "I want to take calcium tablets on Monday and Friday I can 9 o'clock after food",
    "I need to take Vitamin C tablet daily at 9:00 a.m. and 6:00 p.m.",
    "the timing of Vitamin C tablet is 9:00 a.m.",
]

for c in cases:
    meta = parse_schedule_metadata(c)
    name = extract_medication_name(c, meta)
    print(f"CASE: {c}")
    print(f"  NAME     : {name}")
    print(f"  TIMES    : {meta['times']} (raw: {meta['time']})")
    print(f"  FREQ     : {meta['frequency']}")
    print(f"  DAYS     : {meta['days']}")
    print(f"  EXPLICIT : {meta['explicit']}")
    print("-" * 60)
