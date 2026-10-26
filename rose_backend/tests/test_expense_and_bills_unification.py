"""Comprehensive test suite for Expenses and Bills module unification."""
import pytest
import uuid
from datetime import datetime, timedelta
import calendar
from sqlalchemy import select

from models.database import Expense, Bill, BillPayment, MonthlyBudget, DailyBudget
from core.services.domain_services import (
    _process_expense,
    _process_budget,
    _process_bill,
    generate_upcoming_recurring_bills,
    _resolve_expense_category,
    _parse_expense_date,
)
from app.intelligence.orchestrator import (
    detect_read_query,
    detect_write_command,
    detect_multi_domain_write_commands,
)


@pytest.mark.asyncio
async def test_bill_partial_and_full_payment_flow(db_session, seeded_user):
    """Core Rule 1: A bill and an expense are NOT the same record.
    Partial payments must update balance and create exactly one linked expense each.
    """
    user, _ = seeded_user
    user_id = user.id
    
    # 1. Create a bill of ₹3,000
    create_res = await _process_bill(
        action="create",
        entities={"name": "Electricity Bill", "amount": 3000.0, "due_date": "2026-11-20"},
        user_id=user_id,
        db=db_session,
    )
    assert create_res["status"] == "success"
    bill_id = create_res["data"]["id"]
    await db_session.commit()
    
    # Verify initial bill state
    bill = (await db_session.execute(select(Bill).where(Bill.id == bill_id))).scalar_one()
    assert bill.amount == 3000.0
    assert bill.amount_paid == 0.0
    assert bill.remaining_balance == 3000.0
    assert bill.is_paid is False
    assert bill.status == "pending"
    
    # 2. Pay ₹2,000 towards the bill (Partial payment)
    pay1_res = await _process_bill(
        action="mark_paid",
        entities={"id": bill_id, "amount": 2000.0, "payment_method": "UPI"},
        user_id=user_id,
        db=db_session,
    )
    assert pay1_res["status"] == "success"
    assert "partial payment of ₹2,000" in pay1_res["message"]
    await db_session.commit()
    
    # Verify bill state after 1st payment
    await db_session.refresh(bill)
    assert bill.amount == 3000.0  # Original obligation preserved!
    assert bill.amount_paid == 2000.0
    assert bill.remaining_balance == 1000.0
    assert bill.is_paid is False
    assert bill.status == "partially_paid"
    
    # Verify exactly 1 linked expense of ₹2,000
    expenses_1 = (await db_session.execute(
        select(Expense).where(Expense.linked_bill_id == bill_id)
    )).scalars().all()
    assert len(expenses_1) == 1
    assert expenses_1[0].amount == 2000.0
    assert expenses_1[0].linked_bill_id == bill_id
    assert expenses_1[0].linked_payment_id is not None
    
    # Verify 1 BillPayment record
    payments_1 = (await db_session.execute(
        select(BillPayment).where(BillPayment.bill_id == bill_id)
    )).scalars().all()
    assert len(payments_1) == 1
    assert payments_1[0].amount == 2000.0
    assert payments_1[0].linked_expense_id == expenses_1[0].id
    
    # 3. Pay remaining ₹1,000 towards the bill (Full settlement)
    pay2_res = await _process_bill(
        action="mark_paid",
        entities={"id": bill_id, "amount": 1000.0, "payment_method": "Net Banking"},
        user_id=user_id,
        db=db_session,
    )
    assert pay2_res["status"] == "success"
    assert "fully paid" in pay2_res["message"]
    await db_session.commit()
    
    # Verify bill state after 2nd payment
    await db_session.refresh(bill)
    assert bill.amount == 3000.0
    assert bill.amount_paid == 3000.0
    assert bill.remaining_balance == 0.0
    assert bill.is_paid is True
    assert bill.status == "paid"
    
    # Verify exactly 2 linked expenses totaling ₹3,000 (NOT ₹5,000)
    expenses_2 = (await db_session.execute(
        select(Expense).where(Expense.linked_bill_id == bill_id)
    )).scalars().all()
    assert len(expenses_2) == 2
    total_spent = sum(e.amount for e in expenses_2)
    assert total_spent == 3000.0


@pytest.mark.asyncio
async def test_multi_expense_and_mixed_write_intelligence():
    """Core Rule 2: Multi-expense parsing and mixed write commands."""
    # Multi-expense
    txt_multi = "I spent ₹400 on lunch and ₹250 on dinner"
    act_multi = detect_write_command(txt_multi)
    assert isinstance(act_multi, list)
    assert len(act_multi) == 2
    assert act_multi[0]["entities"]["amount"] == 400.0
    assert act_multi[0]["entities"]["category"] == "Lunch"
    assert act_multi[1]["entities"]["amount"] == 250.0
    assert act_multi[1]["entities"]["category"] == "Dinner"
    
    # Mixed expense + bill payment
    txt_mixed = "I spent ₹500 on groceries and paid ₹2,000 for electricity"
    multi_hit = detect_multi_domain_write_commands(txt_mixed)
    assert multi_hit is not None
    assert len(multi_hit) == 2
    assert multi_hit[0]["module"] == "expense"
    assert multi_hit[0]["entities"]["amount"] == 500.0
    assert multi_hit[1]["module"] == "bill"
    assert multi_hit[1]["action"] == "mark_paid"
    assert multi_hit[1]["entities"]["amount"] == 2000.0


@pytest.mark.asyncio
async def test_relative_date_parsing_for_expenses(db_session, seeded_user):
    """Core Rule 2: Relative dates (yesterday, today) assigned accurately."""
    user, _ = seeded_user
    user_id = user.id
    
    res_yesterday = await _process_expense(
        action="create",
        entities={"amount": 250.0, "category": "Food", "description": "Snacks", "date": "yesterday"},
        user_id=user_id,
        db=db_session,
    )
    assert res_yesterday["status"] == "success"
    exp_id = res_yesterday["data"]["id"]
    exp = (await db_session.execute(select(Expense).where(Expense.id == exp_id))).scalar_one()
    
    expected_yesterday = (datetime.utcnow() - timedelta(days=1)).date()
    assert exp.date.date() == expected_yesterday


@pytest.mark.asyncio
async def test_guards_and_non_interference():
    """Core Rule 2: Non-interference guards ensure read queries and bill creations
    never overwrite budgets or mark bills as paid.
    """
    # Guard 1: Monthly budget read with "do not change"
    q1 = "My monthly budget is ₹20,000. How much have I spent? Do not change the budget"
    read1 = detect_read_query(q1)
    assert read1 is not None
    assert read1["module"] == "expense"
    assert read1["action"] == "read"
    assert read1["entities"].get("is_budget") is True
    # Ensure write command does not trigger
    assert detect_write_command(q1) is None
    
    # Guard 2: Bill read with "do not mark as paid"
    q2 = "How much is my electricity bill? Do not mark it as paid"
    read2 = detect_read_query(q2)
    assert read2 is not None
    assert read2["module"] == "bill"
    assert read2["action"] == "read"
    assert detect_write_command(q2) is None
    
    # Guard 3: Bill notification / creation with "have not paid yet"
    q3 = "I received my electricity bill of ₹1,500 today, but I have not paid it yet"
    write3 = detect_write_command(q3)
    assert write3 is not None
    assert write3["module"] == "bill"
    assert write3["action"] == "create"
    assert write3["action"] != "mark_paid"
    assert write3["entities"]["amount"] == 1500.0


@pytest.mark.asyncio
async def test_budget_management_monthly_and_daily(db_session, seeded_user):
    """Core Rule 3: Monthly & Daily budget management, warnings and queries."""
    user, _ = seeded_user
    user_id = user.id
    now = datetime.utcnow()
    month_key = now.strftime("%Y-%m")
    
    # 1. Set monthly budget of ₹20,000
    res_m = await _process_budget(
        action="create",
        entities={"is_budget": True, "budget_type": "monthly", "amount": 20000.0},
        user_id=user_id,
        db=db_session,
    )
    assert res_m["status"] == "success"
    
    # 2. Increase monthly budget by ₹2,000
    res_rel = await _process_budget(
        action="update",
        entities={"is_budget": True, "budget_type": "monthly", "amount": 2000.0, "is_relative": True},
        user_id=user_id,
        db=db_session,
    )
    assert res_rel["status"] == "success"
    
    mb = (await db_session.execute(
        select(MonthlyBudget).where(MonthlyBudget.user_id == user_id, MonthlyBudget.month == month_key)
    )).scalar_one()
    assert mb.amount == 22000.0
    
    # 3. Set daily budget of ₹500
    res_d = await _process_budget(
        action="create",
        entities={"is_budget": True, "budget_type": "daily", "amount": 500.0, "date": "today"},
        user_id=user_id,
        db=db_session,
    )
    assert res_d["status"] == "success"
    
    # 4. Record expense of ₹450 (triggers warning threshold or limit)
    res_exp = await _process_expense(
        action="create",
        entities={"amount": 450.0, "category": "Food", "description": "Lunch"},
        user_id=user_id,
        db=db_session,
    )
    assert res_exp["status"] == "success"
    assert ("Warning" in res_exp.get("message", "") or "Alert" in res_exp.get("message", ""))
    
    # 5. Query daily budget remaining
    read_d = await _process_budget(
        action="read",
        entities={"is_budget": True, "budget_type": "daily"},
        user_id=user_id,
        db=db_session,
    )
    assert read_d["status"] == "success"
    assert read_d["data"]["today_spent"] >= 450.0
    assert "remaining" in read_d["data"]


@pytest.mark.asyncio
async def test_recurring_bill_7_day_advance_generation(db_session, seeded_user):
    """Core Rule 4: 7-day advance generation for recurring bills with month lengths."""
    user, _ = seeded_user
    user_id = user.id
    now = datetime.utcnow()
    
    # Create recurring bill whose previous period was 25 days ago (so next due is in ~5-6 days)
    due_date = now - timedelta(days=25)
    bill = Bill(
        id=str(uuid.uuid4()),
        user_id=user_id,
        name="Broadband WiFi",
        amount=1200.0,
        amount_paid=0.0,
        remaining_balance=1200.0,
        due_date=due_date,
        billing_period=due_date.strftime("%Y-%m"),
        is_paid=False,
        is_recurring=True,
        status="pending",
    )
    db_session.add(bill)
    await db_session.commit()
    
    # Run recurring bill generation
    new_bills = await generate_upcoming_recurring_bills(db_session, user_id=user_id)
    assert len(new_bills) == 1
    generated = new_bills[0]
    assert generated.name == "Broadband WiFi"
    assert generated.amount == 1200.0
    assert generated.is_recurring is True
    assert generated.status == "pending"
    assert generated.amount_paid == 0.0
    assert generated.remaining_balance == 1200.0
    
    # Verify next due date is exactly 1 month ahead
    if due_date.month == 12:
        assert generated.due_date.month == 1
        assert generated.due_date.year == due_date.year + 1
    else:
        assert generated.due_date.month == due_date.month + 1
        
    # Running generation again immediately must be IDEMPOTENT (no duplicate bills)
    rerun_bills = await generate_upcoming_recurring_bills(db_session, user_id=user_id)
    assert len(rerun_bills) == 0
