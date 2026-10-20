import sqlite3

con = sqlite3.connect('rose.db')
cur = con.cursor()
cur.execute("SELECT id FROM calendar_events WHERE title LIKE '%Amma%' ORDER BY rowid ASC")
rows = [r[0] for r in cur.fetchall()]
if len(rows) > 1:
    for extra_id in rows[1:]:
        cur.execute("DELETE FROM calendar_events WHERE id = ?", (extra_id,))
con.commit()
print("Deduplicated calendar events. Current rows:")
for r in cur.execute("SELECT id, title, type, date FROM calendar_events WHERE title LIKE '%Amma%'"):
    print(r)
con.close()
