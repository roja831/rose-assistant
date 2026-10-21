import sqlite3

con = sqlite3.connect('rose.db')
cur = con.cursor()
cur.execute("""
    DELETE FROM memories 
    WHERE (LOWER(content) LIKE '%aspirin%' OR LOWER(content) LIKE '%blood pressure%')
""")
con.commit()
print(f"Cleaned {cur.rowcount} test memory entries from rose.db")
con.close()
