"""Bills API module — full CRUD with UI-refresh broadcasts and due-date reminders."""
from fastapi import APIRouter, Depends, HTTPException, Body
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from models.database import get_db, Bill, BillPayment, Expense, User
from api.auth import get_current_user
from api.websocket import broadcast_domain_change
from core.services.domain_services import (
    purge_memory_for_record,
    generate_upcoming_recurring_bills,
    _resolve_expense_category,
)
import uuid
from datetime import datetime

router = APIRouter()


def _bill_dict(b: Bill) -> dict:
    return {
        "id": b.id,
        "name": b.name,
        "amount": b.amount,
        "amount_paid": getattr(b, "amount_paid", 0.0),
        "remaining_balance": getattr(b, "remaining_balance", b.amount),
        "due_date": b.due_date.isoformat() if b.due_date else None,
        "category": b.category,
        "provider": getattr(b, "provider", None),
        "billing_period": getattr(b, "billing_period", None),
        "status": getattr(b, "status", "paid" if b.is_paid else "pending"),
        "is_paid": b.is_paid,
        "is_recurring": getattr(b, "is_recurring", False),
        "is_estimated": getattr(b, "is_estimated", False),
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

    amt = float(data.get("amount", 0))
    bill = Bill(
        id=str(uuid.uuid4()),
        user_id=user.id,
        name=data.get("name", "Unnamed Bill"),
        amount=amt,
        amount_paid=0.0,
        remaining_balance=amt,
        due_date=due_date,
        category=data.get("category", "Other"),
        status="pending",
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
    await broadcast_domain_change(user.id, "expense", "updated", bill.id, bill.name)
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


async def _execute_bill_payment(bill_id: str, data: dict, user: User, db: AsyncSession) -> dict:
    result = await db.execute(
        select(Bill).where(Bill.id == bill_id, Bill.user_id == user.id)
    )
    bill = result.scalar_one_or_none()
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")

    bill_name = bill.name
    now_dt = datetime.utcnow()

    # Calculate payment amount
    raw_amount = data.get("amount") if data else None
    if raw_amount is not None and float(raw_amount) > 0:
        payment_amount = round(float(raw_amount), 2)
    else:
        payment_amount = getattr(bill, "remaining_balance", bill.amount)
        if payment_amount <= 0:
            payment_amount = bill.amount

    # 1. Record BillPayment
    payment = BillPayment(
        id=str(uuid.uuid4()),
        bill_id=bill.id,
        user_id=user.id,
        amount=payment_amount,
        payment_date=now_dt,
        payment_method=data.get("payment_method") if data else None,
        payment_reference=data.get("reference") if data else None,
        notes=data.get("notes") if data else None,
        status="confirmed",
    )
    db.add(payment)

    # 2. Create exactly ONE linked Expense
    expense_category = _resolve_expense_category(bill.category or bill.name)
    expense = Expense(
        id=str(uuid.uuid4()),
        user_id=user.id,
        amount=payment_amount,
        currency="INR",
        category=expense_category,
        description=f"Bill payment: {bill.name}",
        date=now_dt,
        merchant=getattr(bill, "provider", None) or bill.name,
        payment_method=data.get("payment_method") if data else None,
        source="bill_payment",
        linked_bill_id=bill.id,
        linked_payment_id=payment.id,
        idempotency_key=f"bill_pay_{bill.id}_{payment.id}",
    )
    db.add(expense)
    payment.linked_expense_id = expense.id

    # 3. Update Bill Balances & Status
    new_paid = round(getattr(bill, "amount_paid", 0.0) + payment_amount, 2)
    new_rem = round(max(0.0, bill.amount - new_paid), 2)
    bill.amount_paid = new_paid
    bill.remaining_balance = new_rem

    if new_rem <= 0:
        bill.is_paid = True
        bill.status = "paid"
        bill.paid_at = now_dt
        # Cancel upcoming reminders
        try:
            from core.scheduler.task_scheduler import scheduler as _sched
            _sched.cancel_entity_jobs("bill", bill_id)
        except Exception:
            pass

        # Auto-create next recurring bill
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
                amount_paid=0.0,
                remaining_balance=bill.amount,
                due_date=next_due,
                billing_period=next_due.strftime("%Y-%m"),
                is_paid=False,
                status="pending",
                is_recurring=True,
                category=bill.category,
                provider=getattr(bill, "provider", None),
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
    else:
        bill.is_paid = False
        bill.status = "partially_paid"

    await db.commit()
    await broadcast_domain_change(user.id, "bill", "paid" if bill.is_paid else "partially_paid", bill.id, bill_name)
    await broadcast_domain_change(
        user.id, "expense", "created", expense.id, f"Bill payment: {bill_name}"
    )

    return {
        "ok": True,
        "bill": _bill_dict(bill),
        "payment": {
            "id": payment.id,
            "amount": payment.amount,
            "payment_date": payment.payment_date.isoformat(),
            "linked_expense_id": expense.id,
        }
    }


@router.post("/{bill_id}/pay")
async def pay_bill_post(
    bill_id: str,
    data: dict = Body(default={}),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _execute_bill_payment(bill_id, data, user, db)


@router.patch("/{bill_id}/pay")
async def mark_paid_patch(
    bill_id: str,
    data: dict = Body(default={}),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _execute_bill_payment(bill_id, data, user, db)


@router.get("/{bill_id}/payments")
async def get_bill_payments(
    bill_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(BillPayment)
        .where(BillPayment.bill_id == bill_id, BillPayment.user_id == user.id)
        .order_by(BillPayment.payment_date.desc())
    )
    payments = result.scalars().all()
    return [
        {
            "id": p.id,
            "bill_id": p.bill_id,
            "amount": p.amount,
            "payment_date": p.payment_date.isoformat() if p.payment_date else None,
            "linked_expense_id": p.linked_expense_id,
            "payment_method": p.payment_method,
            "payment_reference": p.payment_reference,
            "notes": p.notes,
            "status": p.status,
        }
        for p in payments
    ]


@router.post("/recurring/generate")
async def generate_recurring(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    new_bills = await generate_upcoming_recurring_bills(db, user_id=user.id)
    await db.commit()
    for nb in new_bills:
        await broadcast_domain_change(user.id, "bill", "created", nb.id, nb.name)
    return {"generated_count": len(new_bills), "bills": [_bill_dict(b) for b in new_bills]}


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

