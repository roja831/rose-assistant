from app.intelligence.orchestrator import detect_correction

recent = [
    {"role": "assistant", "content": 'Created task "Study Python tomorrow".'},
    {"role": "assistant", "content": "Added medication Calcium Tablets."},
]

print(detect_correction("Move it to 7:30 AM.", recent))
print(detect_correction("Change the task name to DBMS record submission.", recent))
