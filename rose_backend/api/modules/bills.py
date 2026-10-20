"""Bills API module — full CRUD with UI-refresh broadcasts and due-date reminders."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from models.database import get_db, Bill, User
from api.auth import get_current_user
from api.websocket import broadcast_domain_change
from core.services.domain_services import purge_memory_for_record
import uuid
from datetime import datetime

router = APIRouter()


def _bill_dict(b: Bill) -> dict:
    return {
        "id": b.id,
        "name": b.name,
        "amount": b.amount,
        "due_date": b.due_date.isoformat() if b.due_date else None,
        "category": b.category,
        "is_paid": b.is_paid,
        "is_recurring": getattr(b, "is_recurring", False),
        "paid_at": b.paid_at.isoformat() if b.paid_at else None,
    }


@router.get("")
async def get_bills(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Bill).where(Bill.user_id == user.id).order_by(Bill.due_date)
    )
    return [_bill_dict(b) for b in result.scalars().all()]


@router.post("", status_code=201)
async def create_bill(
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new bill. due_date should be ISO format."""
    due_date = None
    if data.get("due_date"):
        try:
            # allow time as well
            due_date = datetime.fromisoformat(str(data["due_date"]).replace("Z", "+00:00"))
        except ValueError:
            pass

    bill = Bill(
        id=str(uuid.uuid4()),
        user_id=user.id,
        name=data.get("name", "Unnamed Bill"),
        amount=float(data.get("amount", 0)),
        due_date=due_date,
        category=data.get("category", "Other"),
        is_paid=False,
        is_recurring=bool(data.get("is_recurring", False)),
    )
    db.add(bill)
    await db.commit()
    await db.refresh(bill)

    if due_date:
        from core.scheduler.task_scheduler import scheduler
        scheduler.schedule_bill_reminders(
            bill_id=bill.id,
            name=bill.name,
            amount=bill.amount,
            due_date=due_date,
            user_id=user.id,
        )

    await broadcast_domain_change(user.id, "bill", "created", bill.id, bill.name)
    return _bill_dict(bill)


@router.patch("/{bill_id}")
async def update_bill(
    bill_id: str,
    data: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Bill).where(Bill.id == bill_id, Bill.user_id == user.id)
    )
    bill = result.scalar_one_or_none()
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    for k in ("name", "amount", "category"):
        if k in data:
            setattr(bill, k, data[k])
            
    if "is_recurring" in data:
        bill.is_recurring = bool(data["is_recurring"])
        
    if "due_date" in data and data["due_date"]:
        try:
            bill.due_date = datetime.fromisoformat(str(data["due_date"]).replace("Z", "+00:00"))
        except ValueError:
            pass
    await db.commit()
    
    if bill.due_date and not bill.is_paid:
        from core.scheduler.task_scheduler import scheduler
        scheduler.schedule_bill_reminders(
            bill_id=bill.id,
            name=bill.name,
            amount=bill.amount,
            due_date=bill.due_date,
            user_id=user.id,
        )
    await broadcast_domain_change(user.id, "bill", "updated", bill.id, bill.name)
    return _bill_dict(bill)


@router.patch("/{bill_id}/pay")
async def mark_paid(
    bill_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Bill).where(Bill.id == bill_id, Bill.user_id == user.id)
    )
    bill = result.scalar_one_or_none()
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    bill_name = bill.name
    expense_record_id = None
    
    if not bill.is_paid:
        bill.is_paid = True
        bill.paid_at = datetime.utcnow()
        
        # ── Auto-create an Expense entry (Idempotent: linked_bill_id) ─────────
        from models.database import Expense
        existing_exp = (await db.execute(
            select(Expense).where(Expense.linked_bill_id == bill.id, Expense.user_id == user.id)
        )).scalars().first()

        if not existing_exp:
            _bill_cat_map = {
                "electricity": "Utilities", "electric": "Utilities",
                "water": "Utilities", "gas": "Utilities", "internet": "Utilities",
                "wifi": "Utilities", "broadband": "Utilities",
                "phone": "Utilities", "mobile": "Utilities", "recharge": "Utilities",
                "rent": "Housing", "house": "Housing",
                "insurance": "Insurance",
                "emi": "Loan", "loan": "Loan",
                "school": "Education", "college": "Education", "fees": "Education",
                "tv": "Entertainment", "streaming": "Entertainment",
            }
            bill_name_lower = bill.name.lower()
            expense_category = next(
                (v for k, v in _bill_cat_map.items() if k in bill_name_lower),
                "Bills"
            )
            expense = Expense(
                id=str(uuid.uuid4()),
                user_id=user.id,
                amount=round(float(bill.amount), 2),
                currency="INR",
                category=expense_category,
                description=f"Bill payment: {bill.name}",
                date=datetime.utcnow(),
                merchant=getattr(bill, "provider", None) or bill.name,
                payment_method=None,
                source="bill_auto_link",
                linked_bill_id=bill.id,
                idempotency_key=f"bill_pay_{bill.id}",
            )
            db.add(expense)
            expense_record_id = expense.id
        
        # ── Auto-create next recurring bill ───────────────────────────────────
        if getattr(bill, 'is_recurring', False) and bill.due_date:
            next_due = bill.due_date
            if next_due.month == 12:
                next_due = next_due.replace(year=next_due.year + 1, month=1)
            else:
                import calendar
                _, last_day = calendar.monthrange(next_due.year, next_due.month + 1)
                new_day = min(next_due.day, last_day)
                next_due = next_due.replace(month=next_due.month + 1, day=new_day)
            
            new_bill = Bill(
                id=str(uuid.uuid4()),
                user_id=user.id,
                name=bill.name,
                amount=bill.amount,
                due_date=next_due,
                is_paid=False,
                is_recurring=True,
                category=bill.category
            )
            db.add(new_bill)
            
            try:
                from core.scheduler.task_scheduler import scheduler
                scheduler.schedule_bill_reminders(
                    bill_id=new_bill.id,
                    name=new_bill.name,
                    amount=new_bill.amount,
                    due_date=next_due,
                    user_id=user.id,
                )
            except Exception:
                pass
            
    await db.commit()
    
    # Cancel upcoming reminders for this bill
    try:
        from core.scheduler.task_scheduler import scheduler as _sched
        _sched.cancel_entity_jobs("bill", bill_id)
    except Exception:
        pass
    await broadcast_domain_change(user.id, "bill", "paid", bill.id, bill_name)
    if expense_record_id:
        await broadcast_domain_change(
            user.id, "expense", "created", expense_record_id, f"Bill payment: {bill_name}"
        )
    return {"ok": True}


@router.delete("/{bill_id}")
async def delete_bill(
    bill_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Bill).where(Bill.id == bill_id, Bill.user_id == user.id)
    )
    bill = result.scalar_one_or_none()
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    bill_name = bill.name
        
    # Cancel scheduled reminders
    try:
        from core.scheduler.task_scheduler import scheduler as _sched
        _sched.cancel_entity_jobs("bill", bill_id)
    except Exception:
        pass

    # Purge stale AI memory INSIDE this transaction (before commit)
    await purge_memory_for_record(user.id, "bill", bill_name, db)
    await db.delete(bill)
    await db.commit()
    await broadcast_domain_change(user.id, "bill", "deleted", bill_id, bill_name)
    return {"ok": True}

