import sqlite3
import os

def main():
    db_path = "B:\\Rose Final 2026\\rose_backend\\rose.db"
    print(f"Checking SQLite database file at: {db_path}")
    if not os.path.exists(db_path):
        print("Database file does not exist!")
        return
        
    print("Attempting to open database file in read-write mode...")
    try:
        conn = sqlite3.connect(db_path, timeout=2)
        cursor = conn.cursor()
        print("Successfully connected. Executing PRAGMA journal_mode...")
        cursor.execute("PRAGMA journal_mode")
        mode = cursor.fetchone()
        print(f"Current journal mode: {mode}")
        
        print("Attempting a write operation (creating a test table)...")
        cursor.execute("CREATE TABLE IF NOT EXISTS _test_lock (id INTEGER PRIMARY KEY)")
        conn.commit()
        print("Successfully committed write transaction!")
        
        print("Cleaning up test table...")
        cursor.execute("DROP TABLE _test_lock")
        conn.commit()
        print("Successfully committed drop transaction!")
        
        conn.close()
        print("Database is NOT locked and is fully writable!")
    except sqlite3.OperationalError as e:
        print(f"SQLite OperationalError: {e}")
        if "locked" in str(e).lower():
            print("WARNING: The database is locked by an external process or GUI tool!")
    except Exception as e:
        print(f"Unexpected error: {e}")

if __name__ == "__main__":
    main()
