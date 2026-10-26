import sys
import os
import uuid
import asyncio
from datetime import datetime, date, timedelta
from dotenv import load_dotenv

load_dotenv()
sys.path.insert(0, os.path.abspath("."))

from models.database import (
    AsyncSessionLocal, User, Medication, MedicationLog, Task, Habit,
    TimelineEvent, Expense, Bill, BillPayment, InventoryItem,
    MonthlyBudget, DailyBudget
)
from sqlalchemy import select, delete

JERRY_USER_ID = "209b73ec-0296-47e3-928c-11cd10a4055c"

async def populate_jerry():
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(User.id == JERRY_USER_ID))).scalars().first()
        if not user:
            print("ERROR: User Jerry Tom not found!")
            return

        print(f"Found User: {user.full_name} ({user.username}) - {user.id}")

        # Update user profile attributes
        user.user_nickname = "Jerry"
        user.full_name = "Jerry Tom"
        user.is_onboarded = True
        user.default_reminder_channel = "call"

        # 1. Clean existing records for Jerry Tom so we have clean, idempotent state
        for model in [
            MedicationLog, Medication, Task, Habit, TimelineEvent,
            Expense, BillPayment, Bill, InventoryItem, MonthlyBudget, DailyBudget
        ]:
            await db.execute(delete(model).where(model.user_id == JERRY_USER_ID))
        await db.commit()
        print("Cleaned existing records for fresh student demo setup.")

        now = datetime.now()
        today = now.date()

        # ─── 2. MEDICATIONS ──────────────────────────────────────────────────
        # Vitamin C: twice daily at 5:28 a.m. and 6:30 p.m. before food
        med_vit_c = Medication(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            name="Vitamin C",
            dosage="500 mg, 1 chewable tablet",
            strength="500 mg",
            dosage_form="chewable tablet",
            dose_quantity="1",
            dose_unit="tablet",
            route="oral",
            time="05:28, 18:30",
            frequency="twice daily",
            days=None,
            food_instruction="before food",
            food_timing="30 mins before food",
            recurrence_rule="daily",
            instructions="Take 1 chewable tablet 30 minutes before breakfast and dinner for immunity.",
            notifications_enabled=True,
            call_reminders=True,
            reminder_channel="both",
            reminder_minutes=5,
            stock_quantity=30.0,
            stock_unit="tablets",
            is_active=True,
            created_at=now - timedelta(days=5),
        )
        db.add(med_vit_c)

        # Vitamin D3: Friday and Monday at 6:30 a.m. and 9:00 p.m. after food
        med_vit_d3 = Medication(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            name="Vitamin D3",
            dosage="60,000 IU, 1 capsule",
            strength="60,000 IU",
            dosage_form="capsule",
            dose_quantity="1",
            dose_unit="capsule",
            route="oral",
            time="06:30, 21:00",
            frequency="twice a week",
            days="Friday, Monday",
            food_instruction="after food",
            food_timing="after meals",
            recurrence_rule="weekly",
            instructions="Take after breakfast and dinner on Monday & Friday for bone health & energy.",
            notifications_enabled=True,
            call_reminders=True,
            reminder_channel="both",
            reminder_minutes=5,
            stock_quantity=12.0,
            stock_unit="capsules",
            is_active=True,
            created_at=now - timedelta(days=5),
        )
        db.add(med_vit_d3)

        # Neurobion Forte (Daily student cognitive/B-complex multivitamin)
        med_neuro = Medication(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            name="Neurobion Forte",
            dosage="1 tablet",
            strength="B-Complex + B12",
            dosage_form="tablet",
            dose_quantity="1",
            dose_unit="tablet",
            route="oral",
            time="08:30",
            frequency="once daily",
            days=None,
            food_instruction="after food",
            food_timing="after breakfast",
            recurrence_rule="daily",
            instructions="Daily nutritional support for study stamina and memory.",
            notifications_enabled=True,
            call_reminders=False,
            reminder_channel="notification",
            reminder_minutes=5,
            stock_quantity=28.0,
            stock_unit="tablets",
            is_active=True,
            created_at=now - timedelta(days=5),
        )
        db.add(med_neuro)

        # Dolo 650 (Paracetamol for SOS/exam fatigue)
        med_dolo = Medication(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            name="Dolo 650 (Paracetamol)",
            dosage="650 mg",
            strength="650 mg",
            dosage_form="tablet",
            dose_quantity="1",
            dose_unit="tablet",
            route="oral",
            time="14:00",
            frequency="as needed",
            days=None,
            food_instruction="after food",
            food_timing="after meals",
            recurrence_rule=None,
            instructions="Take SOS as needed for headache or fever after long study sessions.",
            notifications_enabled=True,
            call_reminders=False,
            reminder_channel="notification",
            reminder_minutes=5,
            stock_quantity=10.0,
            stock_unit="tablets",
            is_active=True,
            created_at=now - timedelta(days=5),
        )
        db.add(med_dolo)

        # Add taken logs for previous doses so adherence shows high rating
        for past_day_offset in range(1, 4):
            past_dt = now - timedelta(days=past_day_offset)
            db.add(MedicationLog(
                id=str(uuid.uuid4()),
                medication_id=med_vit_c.id,
                user_id=JERRY_USER_ID,
                scheduled_time="05:28",
                taken_at=past_dt.replace(hour=5, minute=30),
                status="taken",
                source="auto",
            ))
            db.add(MedicationLog(
                id=str(uuid.uuid4()),
                medication_id=med_vit_c.id,
                user_id=JERRY_USER_ID,
                scheduled_time="18:30",
                taken_at=past_dt.replace(hour=18, minute=35),
                status="taken",
                source="auto",
            ))
            db.add(MedicationLog(
                id=str(uuid.uuid4()),
                medication_id=med_neuro.id,
                user_id=JERRY_USER_ID,
                scheduled_time="08:30",
                taken_at=past_dt.replace(hour=8, minute=40),
                status="taken",
                source="auto",
            ))

        # ─── 3. TASKS ────────────────────────────────────────────────────────
        task1 = Task(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            title="Submit DBMS Lab Record & Viva Preparation",
            description="Complete SQL schema diagrams and writeups for Tuesday DBMS lab verification.",
            priority="high",
            status="pending",
            category="Academics",
            deadline=now.replace(hour=17, minute=0, second=0, microsecond=0) + timedelta(days=1),
            progress=65,
            reminders_enabled=True,
            reminder_channel="both",
            reminder_minutes=15,
            call_reminders=True,
            created_at=now - timedelta(days=1),
        )
        db.add(task1)

        task2 = Task(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            title="Computer Networks Mid-Term Revision",
            description="Revise OSI 7 layers, TCP 3-way handshake, subnetting exercises and routing protocols.",
            priority="high",
            status="pending",
            category="Study",
            deadline=now.replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(days=3),
            progress=30,
            reminders_enabled=True,
            reminder_channel="both",
            reminder_minutes=30,
            call_reminders=True,
            created_at=now - timedelta(days=1),
        )
        db.add(task2)

        task3 = Task(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            title="Mark Daily Attendance & Submit Portal Log",
            description="Confirm daily subject lecture attendance on college ERP student portal.",
            priority="medium",
            status="pending",
            category="Routine",
            is_recurring=True,
            recurrence_rule="daily",
            deadline=now.replace(hour=22, minute=0, second=0, microsecond=0),
            progress=0,
            reminders_enabled=True,
            reminder_channel="call",
            reminder_minutes=10,
            call_reminders=True,
            created_at=now - timedelta(days=2),
        )
        db.add(task3)

        task4 = Task(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            title="Renew Library Books (Operating System Concepts)",
            description="Take Silberschatz book to Central Library circulation desk for renewal.",
            priority="medium",
            status="pending",
            category="College",
            deadline=now.replace(hour=16, minute=0, second=0, microsecond=0) + timedelta(days=4),
            progress=0,
            reminders_enabled=True,
            reminder_channel="notification",
            reminder_minutes=60,
            call_reminders=False,
            created_at=now - timedelta(days=2),
        )
        db.add(task4)

        task5 = Task(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            title="Team Project Code Review with Batchmates",
            description="Reviewed Flutter Riverpod state management pull request for student portal app.",
            priority="low",
            status="completed",
            category="Project",
            deadline=now.replace(hour=18, minute=30, second=0, microsecond=0) - timedelta(days=1),
            completed_at=now - timedelta(days=1, hours=2),
            progress=100,
            reminders_enabled=False,
            created_at=now - timedelta(days=3),
        )
        db.add(task5)

        # ─── 4. HABITS ───────────────────────────────────────────────────────
        habit1 = Habit(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            title="Morning Deep Work & Coding (1 hr)",
            description="Solve 1 Data Structures problem on LeetCode before college lectures.",
            frequency="daily",
            time="07:00",
            days=None,
            target_count=1,
            is_flexible=False,
            is_active=True,
            context="Early morning study routine",
            reminders_enabled=True,
            reminder_minutes=5,
            reminder_channel="both",
            call_reminders=True,
            completed_dates=[(today - timedelta(days=i)).isoformat() for i in range(1, 6)],
            created_at=now - timedelta(days=10),
        )
        db.add(habit1)

        habit2 = Habit(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            title="Campus Gym & Fitness Workout",
            description="Strength training and cardio workout at the campus gym.",
            frequency="custom",
            days="Monday, Wednesday, Friday",
            time="17:30",
            target_count=1,
            is_flexible=True,
            is_active=True,
            context="Evening physical fitness and stress relief",
            reminders_enabled=True,
            reminder_minutes=15,
            reminder_channel="call",
            call_reminders=True,
            completed_dates=[(today - timedelta(days=i)).isoformat() for i in [3, 5, 7]],
            created_at=now - timedelta(days=10),
        )
        db.add(habit2)

        habit3 = Habit(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            title="Hydration Goal (3 Litres Water)",
            description="Maintain hydration during lectures and project coding.",
            frequency="daily",
            time="09:00",
            days=None,
            target_count=6,
            is_flexible=True,
            is_active=True,
            context="Health and focus during study sessions",
            reminders_enabled=True,
            reminder_minutes=5,
            reminder_channel="notification",
            call_reminders=False,
            completed_dates=[(today - timedelta(days=i)).isoformat() for i in range(1, 5)],
            created_at=now - timedelta(days=10),
        )
        db.add(habit3)

        habit4 = Habit(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            title="Review Weekly Lecture Notes & Flashcards",
            description="Active recall of semester subjects using Anki flashcards.",
            frequency="custom",
            days="Saturday, Sunday",
            time="19:00",
            target_count=1,
            is_flexible=True,
            is_active=True,
            context="Weekend exam preparation",
            reminders_enabled=True,
            reminder_minutes=10,
            reminder_channel="notification",
            call_reminders=False,
            completed_dates=[(today - timedelta(days=i)).isoformat() for i in [1, 2]],
            created_at=now - timedelta(days=10),
        )
        db.add(habit4)

        # ─── 5. TIMELINE EVENTS ──────────────────────────────────────────────
        tl_items = [
            ("Morning Deep Work & Coding", "07:00", "daily", "routine", "Study Desk"),
            ("Algorithms & Data Structures Class", "09:30", "Monday, Tuesday, Wednesday, Thursday, Friday", "routine", "Lecture Hall 3"),
            ("Operating Systems Practical Lab", "14:00", "Monday, Wednesday", "routine", "CS Lab 2"),
            ("Campus Gym & Evening Fitness", "17:30", "Monday, Wednesday, Friday", "routine", "University Sports Complex"),
            ("Mark Daily Attendance & Portal Submission", "22:00", "daily", "routine", "Hostel Room"),
        ]
        for title, t_str, rec, typ, loc in tl_items:
            hr, mn = map(int, t_str.split(":"))
            db.add(TimelineEvent(
                id=str(uuid.uuid4()),
                user_id=JERRY_USER_ID,
                title=title,
                type=typ,
                recurrence=rec,
                start_time=now.replace(hour=hr, minute=mn, second=0, microsecond=0),
                end_time=now.replace(hour=hr+1, minute=mn, second=0, microsecond=0),
                location=loc,
                priority="medium",
                status="scheduled",
                reminders_enabled=True,
                reminder_minutes=10,
                reminder_channel="both",
                call_reminders=True,
                created_at=now - timedelta(days=3),
            ))

        # ─── 6. EXPENSES ─────────────────────────────────────────────────────
        exp_list = [
            (140.0, "Food and dining", "College Canteen Meals & Fresh Lime Juice", 0, 13, 15, "UPI", "Campus Canteen"),
            (350.0, "Internet", "Hostel High-Speed Wi-Fi Monthly Contribution", 1, 11, 0, "UPI", "Hostel Network Assoc"),
            (280.0, "Education", "Practical Record Sheets & Pilot Ink Pens", 2, 16, 30, "UPI", "University Book Depot"),
            (500.0, "Transport", "Monthly College Bus Pass Renewal", 4, 9, 0, "Cash", "KSRTC Depot"),
            (750.0, "Education", "Operating System Concepts Textbook (Silberschatz)", 5, 14, 20, "Amazon Pay", "Amazon India"),
            (65.0, "Food and dining", "Evening Tea & Hot Samosas with Study Group", 1, 17, 45, "UPI", "College Tea Stall"),
            (90.0, "Education", "Seminar Project Report Printouts & Binding", 3, 12, 30, "UPI", "Campus Xerox Centre"),
        ]
        for amt, cat, desc, d_offset, h, m, pmethod, merch in exp_list:
            db.add(Expense(
                id=str(uuid.uuid4()),
                user_id=JERRY_USER_ID,
                amount=amt,
                currency="INR",
                category=cat,
                description=desc,
                date=(now - timedelta(days=d_offset)).replace(hour=h, minute=m, second=0, microsecond=0),
                merchant=merch,
                payment_method=pmethod,
                source="manual",
                created_at=now - timedelta(days=d_offset),
            ))

        # Add Monthly and Daily budgets for Jerry
        month_str = today.strftime("%Y-%m")
        db.add(MonthlyBudget(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            month=month_str,
            category="All",
            amount=8000.0,
            warning_threshold=0.8,
            created_at=now - timedelta(days=20),
        ))
        db.add(DailyBudget(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            date=today.strftime("%Y-%m-%d"),
            category="All",
            amount=300.0,
            warning_threshold=0.8,
            created_at=now,
        ))

        # ─── 7. BILLS ────────────────────────────────────────────────────────
        # Pending hostel room rent
        bill_rent = Bill(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            name="Hostel Room Rent & Mess Advance",
            amount=5000.0,
            amount_paid=0.0,
            remaining_balance=5000.0,
            due_date=datetime(now.year, now.month + 1 if now.month < 12 else 1, 10, 18, 0),
            billing_period=today.strftime("%B %Y"),
            frequency="monthly",
            category="Housing",
            provider="Campus Hostel Office",
            status="pending",
            is_paid=False,
            is_recurring=True,
            recurrence_rule="monthly",
            reminders_enabled=True,
            advance_reminder_days=7,
            call_reminders=True,
            reminder_channel="both",
            created_at=now - timedelta(days=5),
        )
        db.add(bill_rent)

        # Pending exam fee
        bill_exam = Bill(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            name="Semester Exam Registration Fee",
            amount=1500.0,
            amount_paid=0.0,
            remaining_balance=1500.0,
            due_date=datetime(now.year, now.month + 1 if now.month < 12 else 1, 15, 17, 0),
            billing_period=today.strftime("%B %Y"),
            frequency="one_time",
            category="Education",
            provider="University Exam Controller",
            status="pending",
            is_paid=False,
            is_recurring=False,
            reminders_enabled=True,
            advance_reminder_days=5,
            call_reminders=True,
            reminder_channel="both",
            created_at=now - timedelta(days=5),
        )
        db.add(bill_exam)

        # Paid Wi-Fi bill
        bill_wifi = Bill(
            id=str(uuid.uuid4()),
            user_id=JERRY_USER_ID,
            name="Hostel High-Speed Wi-Fi Bill",
            amount=350.0,
            amount_paid=350.0,
            remaining_balance=0.0,
            due_date=now - timedelta(days=1),
            paid_at=now - timedelta(days=1),
            billing_period=today.strftime("%B %Y"),
            frequency="monthly",
            category="Internet",
            provider="Hostel Network Assoc",
            status="paid",
            is_paid=True,
            is_recurring=True,
            reminders_enabled=False,
            created_at=now - timedelta(days=10),
        )
        db.add(bill_wifi)

        # ─── 8. INVENTORY / SHOPPING ITEMS ───────────────────────────────────
        inv_items = [
            ("A4 Spiral Bound Notebooks", "Stationery", 3.0, "books", "in_stock", "normal", None, "needed"),
            ("Pilot V5 Liquid Ink Pens (Blue)", "Stationery", 4.0, "pens", "in_stock", "normal", None, "needed"),
            ("Nescafe Classic Coffee Powder", "Food & Beverage", 1.0, "jar", "in_stock", "normal", None, "needed"),
            ("Milk (Nandini Blue Packet)", "Groceries", 0.0, "packets", "out_of_stock", "out_of_stock", 2.0, "needed"),
            ("A4 Practical Record Sheets", "Stationery", 12.0, "sheets", "low", "running_low", 50.0, "needed"),
            ("Sticky Notes & Page Marker Flags", "Stationery", 1.0, "pack", "in_stock", "normal", None, "needed"),
            ("Almonds & Walnut Kernels", "Food & Beverage", 250.0, "grams", "in_stock", "normal", None, "needed"),
        ]
        for name, cat, qty, unit, status, need_st, q_buy, p_st in inv_items:
            db.add(InventoryItem(
                id=str(uuid.uuid4()),
                user_id=JERRY_USER_ID,
                name=name,
                category=cat,
                quantity=qty,
                unit=unit,
                status=status,
                need_status=need_st,
                quantity_to_buy=q_buy,
                purchase_status=p_st,
                priority="high" if status in ("out_of_stock", "low") else "normal",
                source="manual",
                created_at=now - timedelta(days=3),
            ))

        await db.commit()
        print(">>> SUCCESSFULLY POPULATED ALL MODULES FOR JERRY TOM! <<<")

if __name__ == "__main__":
    asyncio.run(populate_jerry())
