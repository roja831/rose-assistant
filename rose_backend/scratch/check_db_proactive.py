import sqlite3

def check_db():
    conn = sqlite3.connect("brain/caa7d8bd-b26d-487c-b1c9-74035b33b298/rose.db")
    cursor = conn.cursor()
    
    print("--- RULES ---")
    cursor.execute("SELECT id, is_active, trigger_app, trigger_keyword FROM proactive_rules ORDER BY id DESC LIMIT 5")
    for row in cursor.fetchall():
        print(row)
        
    print("\n--- ACTION LOGS ---")
    cursor.execute("SELECT rule_id, action_result, error_message, details FROM proactive_action_logs ORDER BY execution_time DESC LIMIT 5")
    for row in cursor.fetchall():
        print(row)

if __name__ == "__main__":
    check_db()
