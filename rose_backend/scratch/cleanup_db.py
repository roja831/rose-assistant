import sqlite3
import uuid

def migrate():
    con = sqlite3.connect('rose.db')
    cur = con.cursor()

    # 1. Migrate Amma's birthday from bills to calendar_events
    cur.execute("SELECT id, user_id, name, due_date FROM bills WHERE name LIKE '%birthday%'")
    rows = cur.fetchall()
    for r in rows:
        b_id, u_id, b_name, b_due = r
        print("Migrating bill to calendar:", b_name)
        cal_id = str(uuid.uuid4())
        cur.execute(
            """INSERT INTO calendar_events (
                id, user_id, title, type, date, created_at, status,
                remind_day_before, remind_on_day, reminders_enabled, reminder_minutes, call_reminders
            ) VALUES (?, ?, ?, ?, ?, datetime('now'), 'scheduled', 1, 1, 1, 5, 1)""",
            (cal_id, u_id, "Amma's Birthday", "birthday", b_due or "2026-10-25 12:00:00")
        )
        cur.execute("DELETE FROM bills WHERE id = ?", (b_id,))

    # 2. Clean up dummy shopping item
    cur.execute("DELETE FROM inventory_items WHERE LOWER(name) IN ('shopping', 'products', 'groceries', 'shopping with groceries')")
    print("Deleted dummy inventory items, rows affected:", cur.rowcount)

    # 3. Clean up and rename malformed inventory items
    cur.execute("UPDATE inventory_items SET name = 'Milk', quantity = 0.0, quantity_to_buy = 3.0, unit = 'packets', status = 'to_buy' WHERE name LIKE '%milk%'")
    print("Updated milk inventory, rows affected:", cur.rowcount)

    cur.execute("UPDATE inventory_items SET name = 'Flour', quantity = 0.0, quantity_to_buy = 2.0, unit = 'packets', status = 'out_of_stock' WHERE name LIKE '%floor%' OR name LIKE '%flour%'")
    print("Updated flour inventory, rows affected:", cur.rowcount)

    con.commit()
    con.close()
    print("Migration complete!")

if __name__ == '__main__':
    migrate()
