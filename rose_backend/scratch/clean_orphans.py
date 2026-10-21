import sqlite3

con = sqlite3.connect('rose.db')
cur = con.cursor()

# Remove aspirin / blood pressure from habits
cur.execute("DELETE FROM habits WHERE title LIKE '%aspirin%' OR title LIKE '%blood pressure%'")
print(f"Deleted {cur.rowcount} habits")

# Remove aspirin / blood pressure from tasks
cur.execute("DELETE FROM tasks WHERE title LIKE '%aspirin%' OR title LIKE '%blood pressure%'")
print(f"Deleted {cur.rowcount} tasks")

# Remove aspirin / blood pressure from timeline_events
cur.execute("DELETE FROM timeline_events WHERE title LIKE '%aspirin%' OR title LIKE '%blood pressure%'")
print(f"Deleted {cur.rowcount} timeline_events")

# Remove aspirin / blood pressure from reminder_calls
cur.execute("DELETE FROM reminder_calls WHERE title LIKE '%aspirin%' OR title LIKE '%blood pressure%'")
print(f"Deleted {cur.rowcount} reminder_calls")

# Remove aspirin / blood pressure from extracted_items
cur.execute("DELETE FROM extracted_items WHERE title LIKE '%aspirin%' OR title LIKE '%blood pressure%' OR raw_text LIKE '%aspirin%' OR raw_text LIKE '%blood pressure%'")
print(f"Deleted {cur.rowcount} extracted_items")

con.commit()
con.close()
print("Cleanup complete.")
