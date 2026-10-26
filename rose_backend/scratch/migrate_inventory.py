import sqlite3

conn = sqlite3.connect("b:/Rose Final 2026/rose_backend/rose.db")
cursor = conn.cursor()
cursor.execute("PRAGMA table_info(inventory_items)")
existing = {row[1] for row in cursor.fetchall()}

new_cols = [
    ("original_name", "VARCHAR(200)"),
    ("package_size", "VARCHAR(100)"),
    ("quantity_status", "VARCHAR(30) DEFAULT 'specified'"),
    ("need_status", "VARCHAR(30) DEFAULT 'normal'"),
    ("priority", "VARCHAR(20) DEFAULT 'normal'"),
    ("notes", "VARCHAR(500)"),
    ("source", "VARCHAR(50) DEFAULT 'manual'"),
]

for name, col_def in new_cols:
    if name not in existing:
        cursor.execute(f"ALTER TABLE inventory_items ADD COLUMN {name} {col_def}")
        print(f"Added column {name}")

conn.commit()
conn.close()
print("Migration complete!")
