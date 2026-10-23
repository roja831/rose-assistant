import sqlite3

conn = sqlite3.connect('rose.db')
cursor = conn.cursor()

def add_col(table, col, col_type):
    try:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
        print(f"Added {col} to {table}")
    except Exception as e:
        print(f"{col} in {table}: {e}")

add_col('email_assistant_settings', 'app_password', 'TEXT')
add_col('email_assistant_settings', 'imap_host', "TEXT DEFAULT 'imap.gmail.com'")
add_col('email_assistant_settings', 'imap_port', 'INTEGER DEFAULT 993')
add_col('email_action_logs', 'message_id', 'TEXT')

conn.commit()
conn.close()
print("Migration finished successfully.")
