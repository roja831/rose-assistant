import sqlite3

con = sqlite3.connect("rose.db")
cur = con.cursor()
tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
print("Existing tables:", tables)

if "bills" in tables:
    cur.execute("PRAGMA table_info(bills)")
    print("Bills cols:", [c[1] for c in cur.fetchall()])

if "expenses" in tables:
    cur.execute("PRAGMA table_info(expenses)")
    print("Expenses cols:", [c[1] for c in cur.fetchall()])

if "monthly_budgets" in tables:
    cur.execute("PRAGMA table_info(monthly_budgets)")
    print("MonthlyBudgets cols:", [c[1] for c in cur.fetchall()])
