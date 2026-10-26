import sys
sys.path.append("b:/Rose Final 2026/rose_backend")
import re
from app.intelligence.medication_schedule import extract_medication_name, parse_schedule_metadata

med_keywords = (
    r"tablets?|pills?|capsules?|syrups?|drops?|injections?|inhalers?|"
    r"medicines?|medications?|meds?|"
    r"calcium|paracetamol|aspirin|metformin|insulin|vitamins?|multivitamins?|"
    r"iron|antibiotics?|thyroid|blood\s+pressure|bp|sugar|atorvastatin|omeprazole|amoxicillin|cough\s+syrup|pan\s*40|dolo"
)

test_cases = [
    "I need to take Vitamin C tablets at 9 am",
    "What medicines do I have today?",
    "Show my medication list",
    "Change my Vitamin C time to 10 am",
    "Delete Vitamin C",
    "Stop taking paracetamol",
    "Remove calcium tablets",
    "I took my morning medicine",
    "I took my Vitamin C tablet"
]

for t in test_cases:
    meta = parse_schedule_metadata(t)
    name = extract_medication_name(t, meta)
    print(f"{t:45} -> Name: {name!r}, Meta: {meta}")
