import sqlite3

conn = sqlite3.connect('rose.db')
cursor = conn.cursor()
cursor.execute("SELECT id, sender, subject, snippet, status FROM email_action_logs WHERE snippet LIKE '%documentary%'")
row = cursor.fetchone()
if row:
    print(f"Found log: ID={row[0]} | From={row[1]} | Subj={row[2]} | Status={row[4]}")
else:
    print("No documentary log found.")
conn.close()
