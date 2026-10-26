import asyncio
import os
os.environ.setdefault("ROSE_SECRET_KEY", "test_key_for_unification_e2e_12345")
import sys
sys.stdout.reconfigure(encoding="utf-8")
import uuid
from datetime import datetime, date, timedelta

# Ensure python path
sys.path.insert(0, os.path.abspath("."))

from models.database import (
    AsyncSessionLocal,
    Bill,
    BillPayment,
    Expense,
    MonthlyBudget,
    DailyBudget,
    User,
)
from app.intelligence.orchestrator import detect_read_query, detect_write_command, detect_multi_domain_write_commands
from core.services.domain_services import (
    process_actions,
    generate_upcoming_recurring_bills,
    _process_bill,
    _process_expense,
    _process_budget,
)
from sqlalchemy import select


async def run_all_tests():
    print("==================================================")
    print("RUNNING COMPREHENSIVE E2E UNIFICATION TEST SUITE")
    print("==================================================")

    # 1. Test Natural Language & Intent Detections
    print("\n--- Test 1: NL Intent & Guards Detection ---")

    # Guard 1: Budget read with "do not change"
    q1 = "My monthly budget is ₹20,000. How much have I spent? Do not change the budget"
    hit1 = detect_read_query(q1)
    w_hit1 = detect_write_command(q1)
    print(f"Q: '{q1}'")
    print(f"  detect_read_query: {hit1}")
    print(f"  detect_write_command: {w_hit1}")
    assert hit1 is not None and hit1["module"] == "expense", f"Guard 1 failed: {hit1}"
    assert w_hit1 is None, f"Guard 1 write triggered! {w_hit1}"
    print("  [PASS] Guard 1: Budget read with 'do not change' guarded correctly.")

    # Guard 2: Bill read with "do not mark as paid"
    q2 = "How much is my electricity bill? Do not mark it as paid"
    hit2 = detect_read_query(q2)
    w_hit2 = detect_write_command(q2)
    print(f"Q: '{q2}'")
    print(f"  detect_read_query: {hit2}")
    print(f"  detect_write_command: {w_hit2}")
    assert hit2 is not None and hit2["module"] == "bill", f"Guard 2 failed: {hit2}"
    assert w_hit2 is None, f"Guard 2 write triggered! {w_hit2}"
    print("  [PASS] Guard 2: Bill read with 'do not mark as paid' guarded correctly.")

    # Guard 3: Unpaid bill statement
    q3 = "I received my electricity bill today, but I have not paid it yet"
    w_hit3 = detect_write_command(q3)
    print(f"Q: '{q3}'")
    print(f"  detect_write_command: {w_hit3}")
    assert w_hit3 is not None and w_hit3["module"] == "bill" and w_hit3["action"] == "create", f"Guard 3 failed: {w_hit3}"
    print("  [PASS] Guard 3: Unpaid bill statement creates bill reminder and does NOT pay.")

    # Multi-expense detection
    q4 = "I spent ₹400 on lunch and ₹250 on dinner"
    w_hit4 = detect_write_command(q4)
    print(f"Q: '{q4}'")
    print(f"  detect_write_command: {w_hit4}")
    assert isinstance(w_hit4, list) and len(w_hit4) == 2, f"Multi-expense detection failed: {w_hit4}"
    assert w_hit4[0]["entities"]["amount"] == 400.0 and w_hit4[0]["entities"]["category"].lower() == "lunch"
    assert w_hit4[1]["entities"]["amount"] == 250.0 and w_hit4[1]["entities"]["category"].lower() == "dinner"
    print("  [PASS] Multi-expense parsed correctly into 2 discrete actions.")

    # Mixed expense + bill payment
    q5 = "I spent ₹500 on groceries and paid ₹2,000 for electricity"
    multi_hit = detect_multi_domain_write_commands(q5)
    print(f"Q: '{q5}'")
    print(f"  detect_multi_domain_write_commands: {multi_hit}")
    assert multi_hit is not None and len(multi_hit) == 2, f"Mixed actions failed: {multi_hit}"
    modules = {h["module"] for h in multi_hit}
    assert "expense" in modules and "bill" in modules, f"Modules missing: {modules}"
    print("  [PASS] Mixed actions (expense + bill pay) split across domains correctly.")

    # Partial bill payment detection
    q6 = "I paid ₹2,000 towards my ₹3,000 electricity bill"
    w_hit6 = detect_write_command(q6)
    print(f"Q: '{q6}'")
    print(f"  detect_write_command: {w_hit6}")
    assert w_hit6 is not None and w_hit6["action"] == "mark_paid" and w_hit6["entities"]["amount"] == 2000.0
    print("  [PASS] Partial payment parsed towards bill.")

    # Budget setting command
    q7 = "Set my monthly budget to ₹20,000"
    w_hit7 = detect_write_command(q7)
    print(f"Q: '{q7}'")
    print(f"  detect_write_command: {w_hit7}")
    assert w_hit7 is not None and w_hit7["entities"].get("is_budget") is True and w_hit7["entities"]["amount"] == 20000.0
    print("  [PASS] Monthly budget command parsed without creating expense.")

    # Daily budget setting command
    q8 = "Set my daily budget to ₹500"
    w_hit8 = detect_write_command(q8)
    print(f"Q: '{q8}'")
    print(f"  detect_write_command: {w_hit8}")
    assert w_hit8 is not None and w_hit8["entities"].get("budget_type") == "daily" and w_hit8["entities"]["amount"] == 500.0
    print("  [PASS] Daily budget command parsed.")

    # 2. Database & Domain Service Execution Tests
    print("\n--- Test 2: Partial Payments & Balance Arithmetic ---")
    user_id = f"test_user_{uuid.uuid4().hex[:8]}"

    async with AsyncSessionLocal() as db:
        test_u = User(
            id=user_id,
            full_name="Test User",
            username=f"user_{uuid.uuid4().hex[:6]}",
            email=f"{user_id}@example.com",
            hashed_password="fake_password_hash",
        )
        db.add(test_u)
        await db.commit()

        # Create a test bill of ₹3,000
        bill_id = str(uuid.uuid4())
        bill = Bill(
            id=bill_id,
            user_id=user_id,
            name="Electricity Bill",
            amount=3000.0,
            amount_paid=0.0,
            remaining_balance=3000.0,
            due_date=datetime.utcnow() + timedelta(days=10),
            billing_period="2026-10",
            status="pending",
            is_paid=False,
            is_recurring=True,
            category="Utilities",
        )
        db.add(bill)
        await db.commit()

        # Step 2a: Pay ₹2,000 towards the ₹3,000 bill
        pay1_res = await _process_bill(
            action="mark_paid",
            entities={"name": "Electricity Bill", "amount": 2000.0},
            user_id=user_id,
            db=db,
        )
        await db.commit()
        print(f"Payment 1 Result: {pay1_res}")
        assert pay1_res["status"] == "success"
        d1 = pay1_res["data"]
        assert d1["amount_paid"] == 2000.0
        assert d1["remaining_balance"] == 1000.0
        assert d1["status"] == "partially_paid"

        # Verify exactly ONE linked expense exists for ₹2,000
        exps = (await db.execute(select(Expense).where(Expense.linked_bill_id == bill_id))).scalars().all()
        assert len(exps) == 1, f"Expected 1 linked expense, got {len(exps)}"
        assert exps[0].amount == 2000.0
        assert exps[0].linked_payment_id is not None
        print(f"  [PASS] Partial Payment 1: ₹2,000 paid, ₹1,000 remaining, status=partially_paid, 1 linked expense created.")

        # Step 2b: Pay remaining ₹1,000
        pay2_res = await _process_bill(
            action="mark_paid",
            entities={"name": "Electricity Bill", "amount": 1000.0},
            user_id=user_id,
            db=db,
        )
        await db.commit()
        print(f"Payment 2 Result: {pay2_res}")
        assert pay2_res["status"] == "success"
        d2 = pay2_res["data"]
        assert d2["amount_paid"] == 3000.0
        assert d2["remaining_balance"] == 0.0
        assert d2["status"] == "paid"

        # Verify exactly TWO linked expenses exist totaling ₹3,000
        exps = (await db.execute(select(Expense).where(Expense.linked_bill_id == bill_id))).scalars().all()
        assert len(exps) == 2, f"Expected 2 linked expenses, got {len(exps)}"
        total_exp = sum(e.amount for e in exps)
        assert total_exp == 3000.0, f"Total expenses should be 3000.0, got {total_exp}"
        print(f"  [PASS] Partial Payment 2: ₹1,000 paid, remaining=0.0, status=paid, total expenses = ₹3,000 (NOT ₹5,000).")

        # Verify BillPayment history
        payments = (await db.execute(select(BillPayment).where(BillPayment.bill_id == bill_id))).scalars().all()
        assert len(payments) == 2, f"Expected 2 BillPayments, got {len(payments)}"
        print(f"  [PASS] BillPayment table has 2 audit records.")

    # 3. Test Recurring Bill 7-Day Advance Generation
    print("\n--- Test 3: 7-Day Advance Recurring Bill Generator ---")
    async with AsyncSessionLocal() as db:
        # Create a recurring bill from previous cycle (e.g. 25 days ago)
        rec_bill = Bill(
            id=str(uuid.uuid4()),
            user_id=user_id,
            name="Broadband Fiber",
            amount=1499.0,
            amount_paid=1499.0,
            remaining_balance=0.0,
            due_date=datetime.utcnow() - timedelta(days=25),
            billing_period="2026-09",
            status="paid",
            is_paid=True,
            is_recurring=True,
            category="Utilities",
        )
        db.add(rec_bill)
        await db.commit()

        # Run generator
        generated = await generate_upcoming_recurring_bills(db, user_id=user_id)
        await db.commit()
        print(f"Generated {len(generated)} bills.")
        assert len(generated) >= 1, "Expected recurring bill to be generated 5 days before next due date"
        gen = next(b for b in generated if b.name == "Broadband Fiber")
        assert gen.billing_period == "2026-10", f"Expected period 2026-10, got {gen.billing_period}"
        assert gen.amount == 1499.0
        assert gen.remaining_balance == 1499.0
        assert gen.status == "pending"
        print(f"  [PASS] Recurring bill generated 7 days in advance for period {gen.billing_period}.")

        # Idempotency check: running again must generate 0 duplicates
        generated2 = await generate_upcoming_recurring_bills(db, user_id=user_id)
        assert len(generated2) == 0, f"Generator must be idempotent, but generated: {len(generated2)}"
        print(f"  [PASS] Generator is strictly idempotent.")

    # 4. Test Daily Budget & Spending Limit Warnings
    print("\n--- Test 4: Daily Budget & Spending Limit Warnings ---")
    async with AsyncSessionLocal() as db:
        # Set daily budget of ₹500
        b_res = await _process_budget(
            action="create",
            entities={"is_budget": True, "budget_type": "daily", "amount": 500.0, "warning_threshold": 0.8},
            user_id=user_id,
            db=db,
        )
        await db.commit()
        assert b_res["status"] == "success"
        print(f"Daily budget set: {b_res}")

        # Add expense of ₹450 (which is 90% of ₹500, above 80% warning threshold)
        exp_res = await _process_expense(
            action="create",
            entities={"amount": 450.0, "category": "Food", "description": "Buffet lunch"},
            user_id=user_id,
            db=db,
        )
        await db.commit()
        print(f"Expense creation result: {exp_res}")
        assert exp_res["status"] == "success"
        assert exp_res.get("warning") is not None, "Expected warning alert when spending 90% of daily budget"
        print(f"  [PASS] Daily budget warning generated: {exp_res['warning']}")

    print("\n==================================================")
    print("ALL TESTS PASSED SUCCESSFULLY! FULL UNIFICATION CONFIRMED!")
    print("==================================================")


if __name__ == "__main__":
    asyncio.run(run_all_tests())
