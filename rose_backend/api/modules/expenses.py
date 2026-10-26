"""Expenses API module."""
import uuid
import re
import calendar
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_, delete as sqldelete
from models.database import get_db, Expense, MonthlyBudget, DailyBudget, User
from api.auth import get_current_user
from core.services.record_resolver import RecordResolver  # type: ignore
from api.websocket import broadcast_domain_change
from core.services.domain_services import purge_memory_for_record

router = APIRouter()

# Category keywords for natural language expense detection
CATEGORY_KEYWORDS = {
    "Food": ["lunch", "dinner", "breakfast", "food", "coffee", "tea", "snack", "restaurant", "cafe", "pizza", "meal", "eat", "groceries", "grocery"],
    "Transport": ["bus", "train", "taxi", "uber", "ola", "auto", "fuel", "petrol", "diesel", "metro", "flight", "travel", "cab", "ride"],
    "Shopping": ["shopping", "clothes", "dress", "shirt", "shoes", "bag", "watch", "gadget", "phone", "laptop", "bought", "purchase"],
    "Bills": ["bill", "electricity", "water", "internet", "wifi", "phone bill", "rent", "gas", "subscription"],
    "Entertainment": ["movie", "cinema", "concert", "game", "netflix", "spotify", "party", "fun", "outing"],
    "Health": ["medicine", "doctor", "hospital", "pharmacy", "medical", "checkup", "vitamin"],
    "Education": ["book", "books", "course", "tuition", "fees", "fee", "stationery", "exam"],
    "Other": [],
}

@router.get("")
async def get_expenses(
    days: int | None = None,
    category: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    query = select(Expense).where(Expense.user_id == user.id)
    if days:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        query = query.where(Expense.date >= cutoff)
    if category:
        query = query.where(Expense.category == category)
    query = query.order_by(Expense.date.desc())
    
    result = await db.execute(query)
    expenses = result.scalars().all()
    
    return [
        {
            "id": e.id,
            "amount": e.amount,
            "category": e.category,
            "description": e.description,
            "spent_at": e.date.isoformat(),
            "created_at": e.created_at.isoformat(),
            "linked_bill_id": e.linked_bill_id,
            "linked_payment_id": getattr(e, "linked_payment_id", None),
        }
        for e in expenses
    ]

@router.post("", status_code=201)
async def create_expense(
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        raw_amount = float(data.get("amount", 0.0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid amount")

    if raw_amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be positive")
        
    amount = round(raw_amount, 2)
    category = data.get("category") or "Other"
    description = (data.get("description") or "").strip()
    idempotency_key = data.get("idempotency_key")
    linked_bill_id = data.get("linked_bill_id")

    spent_at = datetime.now(timezone.utc)
    if data.get("spent_at"):
        try:
            spent_at = datetime.fromisoformat(str(data["spent_at"]).replace("Z", "+00:00"))
        except ValueError:
            pass

    # RecordResolver duplicate & idempotency check
    resolution = await RecordResolver.resolve_expense(
        db=db,
        user_id=user.id,
        amount=amount,
        description=description,
        category=category,
        idempotency_key=idempotency_key,
        linked_bill_id=linked_bill_id,
        date=spent_at,
    )

    if resolution.status == "duplicate" and resolution.existing_record:
        existing = resolution.existing_record
        return {
            "id": existing.id,
            "amount": existing.amount,
            "category": existing.category,
            "description": existing.description,
            "spent_at": existing.date.isoformat() if existing.date else None,
            "created_at": existing.created_at.isoformat() if existing.created_at else None,
            "status": "already_exists",
            "message": resolution.message,
        }
            
    expense = Expense(
        id=str(uuid.uuid4()),
        user_id=user.id,
        amount=amount,
        category=category,
        description=description,
        date=spent_at,
        idempotency_key=idempotency_key,
        linked_bill_id=linked_bill_id,
    )
    db.add(expense)
    await db.commit()
    await db.refresh(expense)
    await broadcast_domain_change(user.id, "expense", "created", expense.id, expense.description or expense.category)
    
    return {
        "id": expense.id,
        "amount": expense.amount,
        "category": expense.category,
        "description": expense.description,
        "spent_at": expense.date.isoformat() if expense.date else None,
        "created_at": expense.created_at.isoformat() if expense.created_at else None,
    }

@router.delete("/{expense_id}", status_code=204)
async def delete_expense(
    expense_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(Expense).where(Expense.id == expense_id, Expense.user_id == user.id))
    expense = result.scalar_one_or_none()
    if not expense:
        raise HTTPException(status_code=404, detail="Expense not found")
    deleted_title = expense.description or expense.category
    # Purge stale AI memory before commit so both changes are atomic
    await purge_memory_for_record(user.id, "expense", deleted_title, db)
    await db.execute(sqldelete(Expense).where(Expense.id == expense_id))
    await db.commit()
    await broadcast_domain_change(user.id, "expense", "deleted", expense_id, deleted_title)
    return {"ok": True}


@router.patch("/{expense_id}")
async def update_expense(
    expense_id: str,
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update an expense from the module UI or an AI action."""
    result = await db.execute(
        select(Expense).where(Expense.id == expense_id, Expense.user_id == user.id)
    )
    expense = result.scalar_one_or_none()
    if not expense:
        raise HTTPException(status_code=404, detail="Expense not found")

    old_desc = expense.description or expense.category
    if "amount" in data:
        try:
            amount = round(float(data["amount"]), 2)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Invalid amount")
        if amount <= 0:
            raise HTTPException(status_code=400, detail="Amount must be positive")
        expense.amount = amount
    if "category" in data:
        expense.category = str(data["category"] or "Other")
    if "description" in data:
        expense.description = str(data["description"] or "").strip()
    if "spent_at" in data:
        try:
            expense.date = datetime.fromisoformat(str(data["spent_at"]).replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid spent_at date")

    # Purge stale AI memory before commit so both changes are atomic
    await purge_memory_for_record(user.id, "expense", old_desc, db)
    await db.commit()
    await db.refresh(expense)
    await broadcast_domain_change(user.id, "expense", "updated", expense.id, expense.description or expense.category)
    return {
        "id": expense.id,
        "amount": expense.amount,
        "category": expense.category,
        "description": expense.description,
        "spent_at": expense.date.isoformat() if expense.date else None,
        "created_at": expense.created_at.isoformat() if expense.created_at else None,
    }

@router.get("/summary")
async def get_expense_summary(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today_start - timedelta(days=today_start.weekday())
    month_start = today_start.replace(day=1)
    
    result = await db.execute(select(Expense).where(Expense.user_id == user.id).order_by(Expense.date.desc()))
    all_expenses = result.scalars().all()
    
    today_total = sum(e.amount for e in all_expenses if e.date >= today_start)
    week_total = sum(e.amount for e in all_expenses if e.date >= week_start)
    month_total = sum(e.amount for e in all_expenses if e.date >= month_start)
    
    category_breakdown = {}
    for e in all_expenses:
        if e.date >= month_start:
            category_breakdown[e.category] = category_breakdown.get(e.category, 0.0) + e.amount
            
    last_week_start = week_start - timedelta(days=7)
    last_week_total = sum(e.amount for e in all_expenses if last_week_start <= e.date < week_start)
    
    insight = None
    if last_week_total > 0 and week_total > last_week_total * 1.2:
        pct = int(((week_total - last_week_total) / last_week_total) * 100)
        insight = f"You've spent {pct}% more this week than last week."
    elif last_week_total > 0 and week_total < last_week_total * 0.8:
        pct = int(((last_week_total - week_total) / last_week_total) * 100)
        insight = f"Great job! You've spent {pct}% less this week than last week."
        
    return {
        "today_total": round(today_total, 2),
        "week_total": round(week_total, 2),
        "month_total": round(month_total, 2),
        "last_week_total": round(last_week_total, 2),
        "category_breakdown": {k: round(v, 2) for k, v in sorted(category_breakdown.items(), key=lambda x: x[1], reverse=True)},
        "insight": insight,
        "total_expenses": len(all_expenses)
    }

@router.get("/budgets")
async def list_budgets(
    month: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    query = select(MonthlyBudget).where(MonthlyBudget.user_id == user.id)
    if month:
        query = query.where(MonthlyBudget.month == month)
    query = query.order_by(MonthlyBudget.month.desc())
    
    result = await db.execute(query)
    budgets = result.scalars().all()
    
    return [
        {
            "id": b.id,
            "month": b.month,
            "category": b.category,
            "amount": b.amount,
            "created_at": b.created_at.isoformat()
        }
        for b in budgets
    ]

@router.post("/budgets", status_code=201)
async def set_budget(
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    month = data.get("month")
    if not month:
        raise HTTPException(status_code=400, detail="Month YYYY-MM is required")
        
    category = data.get("category") or "All"
    amount = float(data.get("amount", 0.0))
    
    result = await db.execute(
        select(MonthlyBudget).where(
            MonthlyBudget.user_id == user.id,
            MonthlyBudget.month == month,
            MonthlyBudget.category == category
        )
    )
    existing = result.scalar_one_or_none()
    if existing:
        existing.amount = amount
        await db.commit()
        await db.refresh(existing)
        await broadcast_domain_change(user.id, "expense", "budget_updated", existing.id, existing.category)
        return {
            "id": existing.id,
            "month": existing.month,
            "category": existing.category,
            "amount": existing.amount,
            "created_at": existing.created_at.isoformat()
        }
        
    budget = MonthlyBudget(
        id=str(uuid.uuid4()),
        user_id=user.id,
        month=month,
        category=category,
        amount=amount
    )
    db.add(budget)
    await db.commit()
    await db.refresh(budget)
    await broadcast_domain_change(user.id, "expense", "budget_created", budget.id, budget.category)
    
    return {
        "id": budget.id,
        "month": budget.month,
        "category": budget.category,
        "amount": budget.amount,
        "created_at": budget.created_at.isoformat()
    }

@router.delete("/budgets/{budget_id}", status_code=204)
async def delete_budget(
    budget_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(MonthlyBudget).where(MonthlyBudget.id == budget_id, MonthlyBudget.user_id == user.id))
    budget = result.scalar_one_or_none()
    if not budget:
        raise HTTPException(status_code=404, detail="Budget not found")
        
    await db.execute(sqldelete(MonthlyBudget).where(MonthlyBudget.id == budget_id))
    await db.commit()
    await broadcast_domain_change(user.id, "expense", "budget_deleted", budget_id, budget.category)
    return {"ok": True}

@router.get("/budgets/daily")
async def get_daily_budgets(
    date: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    query = select(DailyBudget).where(DailyBudget.user_id == user.id)
    if date:
        query = query.where(DailyBudget.date == date)
    query = query.order_by(DailyBudget.date.desc())
    
    result = await db.execute(query)
    budgets = result.scalars().all()
    
    return [
        {
            "id": b.id,
            "date": b.date,
            "category": b.category,
            "amount": b.amount,
            "warning_threshold": getattr(b, "warning_threshold", 0.8),
            "created_at": b.created_at.isoformat() if b.created_at else None,
        }
        for b in budgets
    ]

@router.post("/budgets/daily", status_code=201)
async def set_daily_budget(
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    target_date = data.get("date") or "DEFAULT"
    category = data.get("category") or "All"
    amount = float(data.get("amount", 0.0))
    warning_threshold = float(data.get("warning_threshold", 0.8))

    result = await db.execute(
        select(DailyBudget).where(
            DailyBudget.user_id == user.id,
            DailyBudget.date == target_date,
            DailyBudget.category == category
        )
    )
    existing = result.scalar_one_or_none()
    if existing:
        existing.amount = amount
        existing.warning_threshold = warning_threshold
        existing.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(existing)
        await broadcast_domain_change(user.id, "expense", "daily_budget_updated", existing.id, existing.category)
        return {
            "id": existing.id,
            "date": existing.date,
            "category": existing.category,
            "amount": existing.amount,
            "warning_threshold": existing.warning_threshold,
            "created_at": existing.created_at.isoformat() if existing.created_at else None,
        }

    budget = DailyBudget(
        id=str(uuid.uuid4()),
        user_id=user.id,
        date=target_date,
        category=category,
        amount=amount,
        warning_threshold=warning_threshold,
    )
    db.add(budget)
    await db.commit()
    await db.refresh(budget)
    await broadcast_domain_change(user.id, "expense", "daily_budget_created", budget.id, budget.category)

    return {
        "id": budget.id,
        "date": budget.date,
        "category": budget.category,
        "amount": budget.amount,
        "warning_threshold": budget.warning_threshold,
        "created_at": budget.created_at.isoformat() if budget.created_at else None,
    }

@router.delete("/budgets/daily/{budget_id}", status_code=204)
async def delete_daily_budget(
    budget_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await db.execute(select(DailyBudget).where(DailyBudget.id == budget_id, DailyBudget.user_id == user.id))
    budget = result.scalar_one_or_none()
    if not budget:
        raise HTTPException(status_code=404, detail="Daily budget not found")

    await db.execute(sqldelete(DailyBudget).where(DailyBudget.id == budget_id))
    await db.commit()
    await broadcast_domain_change(user.id, "expense", "daily_budget_deleted", budget_id, budget.category)
    return {"ok": True}

@router.get("/analytics")
async def get_expense_analytics(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_key = now.strftime("%Y-%m")
    month_start = today_start.replace(day=1)
    
    result = await db.execute(select(Expense).where(Expense.user_id == user.id).order_by(Expense.date.asc()))
    all_expenses = result.scalars().all()
    
    # Last 7 days daily totals
    daily_totals = {}
    for i in range(7):
        day = (today_start - timedelta(days=6 - i)).strftime("%Y-%m-%d")
        daily_totals[day] = 0.0
    for e in all_expenses:
        day_str = e.date.strftime("%Y-%m-%d")
        if day_str in daily_totals:
            daily_totals[day_str] = round(daily_totals[day_str] + e.amount, 2)
            
    # Last 6 months monthly totals
    monthly_totals = {}
    for i in range(6):
        month_num = now.month - i
        year_num = now.year
        while month_num <= 0:
            month_num += 12
            year_num -= 1
        key = f"{year_num}-{month_num:02d}"
        monthly_totals[key] = 0.0
    monthly_totals = dict(sorted(monthly_totals.items()))
    for e in all_expenses:
        key = e.date.strftime("%Y-%m")
        if key in monthly_totals:
            monthly_totals[key] = round(monthly_totals[key] + e.amount, 2)
            
    # Days in current month for daily budget computation
    days_in_month = calendar.monthrange(now.year, now.month)[1]

    # Category breakdown for this month and today
    category_breakdown = {}
    today_breakdown = {}
    for e in all_expenses:
        if e.date >= month_start:
            category_breakdown[e.category] = round(category_breakdown.get(e.category, 0.0) + e.amount, 2)
        if e.date >= today_start:
            today_breakdown[e.category] = round(today_breakdown.get(e.category, 0.0) + e.amount, 2)
            
    # Budget vs Actual for this month
    b_result = await db.execute(select(MonthlyBudget).where(MonthlyBudget.user_id == user.id, MonthlyBudget.month == month_key))
    budgets = b_result.scalars().all()
    
    budget_vs_actual = []
    for b in budgets:
        if b.category == "All":
            actual = sum(e.amount for e in all_expenses if e.date >= month_start)
            today_actual = sum(e.amount for e in all_expenses if e.date >= today_start)
        else:
            actual = category_breakdown.get(b.category, 0.0)
            today_actual = today_breakdown.get(b.category, 0.0)
        pct = round(actual / b.amount * 100, 1) if b.amount > 0 else 0.0
        daily_budget = round(b.amount / days_in_month, 2) if days_in_month > 0 else 0.0
        budget_vs_actual.append({
            "category": b.category,
            "budget": b.amount,
            "actual": round(actual, 2),
            "remaining": round(b.amount - actual, 2),
            "percentage_used": pct,
            "over_budget": actual > b.amount,
            "daily_budget": daily_budget,
            "today_actual": round(today_actual, 2),
        })

    # Explicit Daily Budget
    today_str = now.strftime("%Y-%m-%d")
    daily_b_result = await db.execute(
        select(DailyBudget).where(
            DailyBudget.user_id == user.id,
            or_(DailyBudget.date == today_str, DailyBudget.date == "DEFAULT")
        ).order_by(DailyBudget.date.desc())
    )
    daily_b = daily_b_result.scalars().first()
    today_spent = sum(e.amount for e in all_expenses if e.date >= today_start)
    daily_limit = daily_b.amount if daily_b else (round(budgets[0].amount / days_in_month, 2) if budgets and days_in_month > 0 else 0.0)

    daily_budget_info = {
        "amount": daily_limit,
        "spent": round(today_spent, 2),
        "remaining": round(daily_limit - today_spent, 2) if daily_limit > 0 else 0.0,
        "percentage_used": round((today_spent / daily_limit) * 100, 1) if daily_limit > 0 else 0.0,
        "over_budget": today_spent > daily_limit if daily_limit > 0 else False,
        "is_set": daily_b is not None,
    }
        
    return {
        "daily_totals": daily_totals,
        "monthly_totals": monthly_totals,
        "category_breakdown": category_breakdown,
        "budget_vs_actual": budget_vs_actual,
        "daily_budget": daily_budget_info,
        "days_in_month": days_in_month,
        "month": month_key
    }

