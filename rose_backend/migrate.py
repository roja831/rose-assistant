import sqlite3

try:
    conn = sqlite3.connect('rose.db')
    cursor = conn.cursor()
    
    queries = [
        "ALTER TABLE tasks ADD COLUMN reminders_enabled BOOLEAN DEFAULT 1;",
        "ALTER TABLE tasks ADD COLUMN reminder_minutes INTEGER DEFAULT 5;",
        "ALTER TABLE medications ADD COLUMN reminder_minutes INTEGER DEFAULT 5;",
        "ALTER TABLE timeline_events ADD COLUMN reminders_enabled BOOLEAN DEFAULT 1;",
        "ALTER TABLE timeline_events ADD COLUMN reminder_minutes INTEGER DEFAULT 5;",
        "ALTER TABLE users ADD COLUMN location VARCHAR DEFAULT NULL;"
    ]
    
    for query in queries:
        try:
            cursor.execute(query)
            print(f'Success: {query}')
        except sqlite3.OperationalError as e:
            print(f'Skipped (maybe already exists?): {query} - {e}')
            
    conn.commit()
    conn.close()
except Exception as e:
    print(f'Error: {e}')
