import sqlite3

conn = sqlite3.connect('rose.db')
cursor = conn.cursor()
fake_senders = [
    'prof.sharma@university.edu',
    'alex.hr@techcorp.io',
    'billing@cloudservices.com',
]
cursor.execute(
    "DELETE FROM email_action_logs WHERE sender IN (?, ?, ?)",
    fake_senders,
)
conn.commit()
print(f"Deleted {cursor.rowcount} fake demo rows.")
conn.close()
