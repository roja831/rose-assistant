import sqlite3

con = sqlite3.connect('rose.db')
cur = con.cursor()
print("TASKS:")
for r in cur.execute("SELECT id, user_id, title, status, deadline FROM tasks WHERE title LIKE '%aspirin%' OR title LIKE '%blood pressure%'").fetchall():
    print(" ", r)

print("HABITS:")
for r in cur.execute("SELECT id, user_id, title, description, context FROM habits WHERE title LIKE '%aspirin%' OR title LIKE '%blood pressure%'").fetchall():
    print(" ", r)

print("TIMELINE:")
for r in cur.execute("SELECT id, user_id, title, type, start_time FROM timeline_events WHERE title LIKE '%aspirin%' OR title LIKE '%blood pressure%'").fetchall():
    print(" ", r)

con.close()
