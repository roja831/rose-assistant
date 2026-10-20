"""
=============================================================================
ROSE - Custom Scenario & Classification Test Suite
=============================================================================
This script lets you test any user utterance against ROSE's full intelligence
pipeline (Intent Classification, Stage-1 Gemma Neural Extraction, Contextual
Corrections, Deletions, and Database Services).

HOW TO RUN:
    1. Open PowerShell or Command Prompt in the `rose_backend` directory:
         cd "b:\\Rose Final 2026\\rose_backend"
    2. Run default test cases:
         python test_custom_scenarios.py
    3. Run in interactive live mode (type your own messages in real-time):
         python test_custom_scenarios.py --interactive
        4. Automated runs clean the dedicated scenario user by default. To keep
          cumulative scenario data, pass:
            python test_custom_scenarios.py --no-clean
        5. Clean existing test data before running:
         python test_custom_scenarios.py --clean

HOW TO EDIT TEST CASES:
    Simply modify, add, or reorder the items in the `TEST_CASES` list below!
=============================================================================
"""

import os
import sys
import asyncio
import argparse
from datetime import datetime
from dotenv import load_dotenv

# Force UTF-8 encoding on standard output for Windows cp1252 consoles
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

def safe_print(*args, **kwargs):
    kwargs.setdefault("flush", True)
    try:
        print(*args, **kwargs)
    except Exception:
        safe_args = [str(a).encode("ascii", errors="replace").decode("ascii") for a in args]
        print(*safe_args, **kwargs)

# Ensure environment & paths
load_dotenv()
if "ROSE_SECRET_KEY" not in os.environ:
    os.environ["ROSE_SECRET_KEY"] = "rose-test-secret-key-classification-suite-12345"

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from models.database import (
    get_db,
    User,
    Conversation,
    Message,
    Medication,
    Task,
    Expense,
    Bill,
    InventoryItem,
    CalendarEvent,
    Reminder,
    ReminderCall,
    TimelineEvent,
    ShoppingItem,
    MonthlyBudget,
)
from app.intelligence.orchestrator import understand
from core.services.domain_services import process_actions
from sqlalchemy import select, delete


# =============================================================================
# ✍️ YOUR CUSTOM TEST CASES - EDIT / ADD / REORDER FREELY!
# =============================================================================
# You can add single statements, multi-turn dialogues, corrections, or deletions.
# Turns in the same list share conversational context (e.g. Turn 2 corrects Turn 1).
# =============================================================================
TEST_CASES = [
    # ── Scenario 1: Medication Creation, Correction & Deletion ──
    "Remind me to take one vitamin D tablet every morning at 8 AM.",
    "Change that to two tablets.",
    "Move it to 7:30 AM.",
    "Actually, make it every alternate day.",
    "Delete the vitamin D reminder.",

    # ── Scenario 2: Task Creation & Modification ──
    "I need to finish my DBMS assignment tomorrow.",
    "Make it due on Friday instead.",
    "Set a reminder for 6 PM the previous day.",
    "Change the task name to DBMS record submission.",
    "Mark the DBMS record submission as completed.",

    # ── Scenario 3: Expense Tracking ──
    "I spent 250 rupees on groceries today.",
    "Actually, it was 320 rupees.",
    "Add another 80 rupees for vegetables.",
    "What is my total grocery spending?",
    "Delete the 80 rupee vegetable expense.",

    # ── Scenario 4: Bill Management ──
    "My internet bill of 799 rupees is due on the 25th.",
    "Change the amount to 899 rupees.",
    "The due date is actually the 28th.",
    "I paid the internet bill today.",
    "Show me my unpaid bills.",

    # ── Scenario 5: Shopping List ──
    "Add milk, bread, and eggs to my shopping list.",
    "I already bought the bread.",
    "Add two packets of milk instead of one.",
    "Remove eggs from the list.",
    "What items do I still need to buy?",

    # ── Scenario 6: Contextual Follow-up ──
    "Create a task to study Python tomorrow.",
    "Make it urgent.",
    "Remind me two hours before.",
    "Change the time to 4 PM.",
    "Cancel that task.",

    # ── Scenario 7: Multiple Similar Records ──
    "Add a 100 rupee expense for food.",
    "Add another 100 rupee expense for transport.",
    "Change the food expense to 150 rupees.",
    "Delete the transport expense.",
    "How much did I spend in total?",

    # ── Scenario 8: Ambiguous Requests ──
    "Remind me to call Amma.",
    "Change the time.",
    "Delete that.",
    "Add a task to study operating systems.",
    "Delete it and keep the call reminder.",

    # ── Scenario 9: Natural Language & Manglish ──
    "Naale ravile 8 manikku enne Python padikkan remind cheyyane.",
    "Aa reminder 9 manikku maattikko.",
    "Innu 150 rupa foodinu spend cheythu.",
    "Internet bill adachu.",
    "Python task delete cheyyu.",

    # ── Scenario 10: Missing Information & Error Handling ──
    "Remind me to take my medicine.",
    "Create a bill for electricity.",
    "Add an expense.",
    "Change the amount to 500 rupees.",
    "Delete the record I just mentioned.",
]

# =============================================================================
# 🎨 Display Formatting Helpers (Safe for Windows Consoles)
# =============================================================================
LINE = "=" * 70
THIN_LINE = "-" * 70

def print_header(title: str):
    safe_print(f"\n{LINE}")
    safe_print(f"  {title}")
    safe_print(f"{LINE}")

def print_turn_header(turn_idx: int, utterance: str):
    safe_print(f"\n[TURN {turn_idx}] User: \"{utterance}\"")
    safe_print(THIN_LINE)


# =============================================================================
# 🔍 Query Helper to inspect DB state for each module
# =============================================================================
async def inspect_db_state(user_id: str, module: str, db) -> list[dict]:
    results = []
    if module == "medication":
        stmt = select(Medication).where(Medication.user_id == user_id).order_by(Medication.created_at.desc())
        items = (await db.execute(stmt)).scalars().all()
        for it in items:
            results.append({
                "ID": it.id[:8],
                "Name": it.name,
                "Dosage": it.dosage or "N/A",
                "Time": it.time,
                "Freq": it.frequency,
            })
    elif module == "task":
        stmt = select(Task).where(Task.user_id == user_id).order_by(Task.created_at.desc())
        items = (await db.execute(stmt)).scalars().all()
        for it in items:
            dl = it.deadline.strftime("%Y-%m-%d %H:%M") if it.deadline else "None"
            results.append({"ID": it.id[:8], "Title": it.title, "Deadline": dl, "Status": it.status})
    elif module == "expense":
        stmt = select(Expense).where(Expense.user_id == user_id).order_by(Expense.created_at.desc())
        items = (await db.execute(stmt)).scalars().all()
        for it in items:
            results.append({"ID": it.id[:8], "Category": it.category, "Amount": f"Rs. {it.amount}", "Desc": it.description or ""})
    elif module == "bill":
        stmt = select(Bill).where(Bill.user_id == user_id).order_by(Bill.created_at.desc())
        items = (await db.execute(stmt)).scalars().all()
        for it in items:
            status_str = "Paid" if it.is_paid else "Unpaid"
            results.append({"ID": it.id[:8], "Name": it.name, "Amount": f"Rs. {it.amount}", "Status": status_str})
    elif module == "inventory":
        stmt = select(InventoryItem).where(InventoryItem.user_id == user_id).order_by(InventoryItem.created_at.desc())
        items = (await db.execute(stmt)).scalars().all()
        for it in items:
            results.append({"ID": it.id[:8], "Item": it.name, "Qty": it.quantity, "Buy Qty": it.quantity_to_buy, "Unit": it.unit})
    elif module == "calendar":
        stmt = select(CalendarEvent).where(CalendarEvent.user_id == user_id).order_by(CalendarEvent.created_at.desc())
        items = (await db.execute(stmt)).scalars().all()
        for it in items:
            dt_str = it.date.strftime("%Y-%m-%d %H:%M") if it.date else "None"
            results.append({"ID": it.id[:8], "Title": it.title, "DateTime": dt_str, "Type": it.type})
    return results


# =============================================================================
# 🚀 Single Turn Execution Engine
# =============================================================================
async def execute_turn(turn_idx: int, utterance: str, user_id: str, conv_id: str, db) -> dict:
    print_turn_header(turn_idx, utterance)

    # Step 1: Understand (Intelligence / Gemma / Stage 0A / Stage 0B)
    plans = await understand(user_id, conv_id, utterance, db)

    if not plans:
        safe_print("  [CLASSIFICATION] -> General Chat / No Action Plan Produced")
        reply = "I understand. How else can I assist you?"
        # Store in conversation
        msg_u = Message(id=str(os.urandom(8).hex()), conversation_id=conv_id, role="user", content=utterance)
        msg_a = Message(id=str(os.urandom(8).hex()), conversation_id=conv_id, role="assistant", content=reply)
        db.add(msg_u)
        db.add(msg_a)
        await db.commit()
        return {"status": "chat", "plans": []}

    primary = plans[0]
    intent_type = primary.get("rose_intent")
    module = primary.get("module") or "general"
    action = primary.get("action") or "chat"
    entities = primary.get("entities", {})
    is_correction = primary.get("_is_correction", False)

    safe_print(f"  [STAGE 1 RESULT]")
    safe_print(f"    * Rose Intent  : {intent_type}")
    safe_print(f"    * Target Module: {module.upper() if module else 'GENERAL'}")
    safe_print(f"    * Action       : {action.upper()} {'(Correction/Amendment)' if is_correction else ''}")
    safe_print(f"    * Entities     : {entities}")

    # Step 2: Execute domain action (if ready)
    extracted_actions = []
    for p in plans:
        if p.get("status") == "READY" and p.get("rose_intent") == "MODULE_ACTION":
            extracted_actions.append({
                "module": p["module"],
                "action": p.get("action", "create"),
                "entities": p.get("entities", {}),
            })

    reply = "Action completed."
    domain_res = None
    if extracted_actions:
        domain_res = await process_actions(extracted_actions, user_id, db, raw_user_text=utterance)
        await db.commit()

        successes = domain_res.get("success", [])
        pending = domain_res.get("pending_confirmation", [])
        errors = domain_res.get("errors", [])

        if successes:
            reply = successes[0].get("message", "Success")
            safe_print(f"  [DOMAIN SERVICE] -> SUCCESS: {reply}")
        elif pending:
            reply = pending[0].get("message", "Confirmation needed.")
            safe_print(f"  [DOMAIN SERVICE] -> PENDING CONFIRMATION: {reply}")
        elif errors:
            reply = f"Error: {errors}"
            safe_print(f"  [DOMAIN SERVICE] -> ERROR: {errors}")
    else:
        safe_print("  [DOMAIN SERVICE] -> Non-module intent (conversational or informational)")

    safe_print(f"  [ROSE SAYS]      : \"{reply}\"")

    # Step 3: Inspect resulting database table
    if module and module != "general":
        records = await inspect_db_state(user_id, module, db)
        safe_print(f"  [CURRENT DB STATE - {module.upper()} (Total: {len(records)})]")
        if records:
            for r in records:
                details = ", ".join(f"{k}: {v}" for k, v in r.items() if k != "ID")
                safe_print(f"    -> [{r['ID']}] {details}")
        else:
            safe_print("    (Table is currently empty)")

    # Step 4: Add to Conversation history for multi-turn context
    msg_u = Message(id=str(os.urandom(8).hex()), conversation_id=conv_id, role="user", content=utterance)
    msg_a = Message(id=str(os.urandom(8).hex()), conversation_id=conv_id, role="assistant", content=reply)
    db.add(msg_u)
    db.add(msg_a)
    await db.commit()

    return {
        "status": "success",
        "plans": plans,
        "reply": reply,
        "domain_result": domain_res,
    }


# =============================================================================
# 🧹 Clean Test Records Helper
# =============================================================================
async def clean_user_data(user_id: str, db):
    safe_print("  [CLEANUP] Purging prior test records for clean test run...")
    for model in [
        ReminderCall, Reminder, TimelineEvent, Medication, Task, Expense, Bill,
        InventoryItem, ShoppingItem, CalendarEvent, MonthlyBudget,
    ]:
        await db.execute(delete(model).where(model.user_id == user_id))
    conversation_ids = select(Conversation.id).where(Conversation.user_id == user_id)
    await db.execute(delete(Message).where(Message.conversation_id.in_(conversation_ids)))
    await db.execute(delete(Conversation).where(Conversation.user_id == user_id))
    await db.commit()
    safe_print("  [CLEANUP] Done. Clean state ready.")


# =============================================================================
# 🏁 Main Test Suite Runner
# =============================================================================
async def main():
    parser = argparse.ArgumentParser(description="ROSE Classification & Scenario Test Runner")
    parser.add_argument("--interactive", "-i", action="store_true", help="Launch interactive prompt to enter commands live")
    parser.add_argument("--clean", "-c", action="store_true", help="Clean test data before running")
    parser.add_argument("--no-clean", action="store_true", help="Keep data from earlier automated runs")
    args = parser.parse_args()

    if args.clean and args.no_clean:
        parser.error("--clean and --no-clean cannot be used together")

    print_header("ROSE INTELLIGENCE & SCENARIO TEST SUITE")

    async for db in get_db():
        # 1. Resolve or create user
        user_id = "rose-scenario-test-user"
        stmt_u = select(User).where(User.id == user_id)
        u = (await db.execute(stmt_u)).scalars().first()
        if not u:
            safe_print("Creating dedicated scenario test user...")
            u = User(id=user_id, username="rose-scenario-test", full_name="Rose Scenario Test", email="rose-scenario-test@rose.local", hashed_password="pw")
            db.add(u)
            await db.commit()

        user_id = u.id

        # Automated runs are clean by default and never target a real account.
        if args.clean or (not args.interactive and not args.no_clean):
            await clean_user_data(user_id, db)

        conv_id = f"test-suite-conv-{os.urandom(4).hex()}"

        # 2. Ensure test conversation
        db.add(Conversation(id=conv_id, user_id=user_id, title="Scenario Test Suite"))
        await db.commit()

        safe_print(f"  Active User: {u.full_name or u.username} ({user_id})")
        safe_print(f"  Session ID : {conv_id}")

        # 4. Mode Selection
        if args.interactive:
            print_header("INTERACTIVE MODE (Type 'exit', 'quit', or 'q' to end)")
            turn = 1
            while True:
                try:
                    user_input = input(f"\n[Turn {turn}] Enter utterance > ").strip()
                except (EOFError, KeyboardInterrupt):
                    break

                if not user_input or user_input.lower() in ("exit", "quit", "q"):
                    safe_print("\nExiting interactive mode. Goodbye!")
                    break

                await execute_turn(turn, user_input, user_id, conv_id, db)
                turn += 1
        else:
            print_header(f"RUNNING {len(TEST_CASES)} AUTOMATED TEST CASES")
            for idx, utterance in enumerate(TEST_CASES, start=1):
                await execute_turn(idx, utterance, user_id, conv_id, db)

            print_header("TEST RUN COMPLETED SUCCESSFULLY!")
            safe_print("  You can add more test cases in `TEST_CASES` or run with:")
            safe_print("    python test_custom_scenarios.py --interactive")
        break


if __name__ == "__main__":
    asyncio.run(main())
