"""
ROSE Backend - Main FastAPI Application
"""
import asyncio
import os
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv

load_dotenv(override=True)

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from loguru import logger
import sys
import io

if sys.platform.startswith('win'):
    try:
        if isinstance(sys.stdout, io.TextIOWrapper):
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        if isinstance(sys.stderr, io.TextIOWrapper):
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

# Timestamped format so Flutter debugPrint and backend logs can be cross-referenced.
logger.remove()
logger.add(
    sys.stderr,
    format="<green>{time:HH:mm:ss.SSS}</green> | <level>{level: <8}</level> | <level>{message}</level>",
    colorize=True,
)

from sqlalchemy import select

from api.auth import router as auth_router
from api.chat import router as chat_router
from api.voice import router as voice_router
from api.websocket import router as ws_router
from api.calls_router import router as calls_router
from api.proactive import router as proactive_router
from api.modules import tasks, memory, timeline, medications, expenses, shopping, inventory, calendar, bills, news, hurry, location, reminders, reminder_calls, extracted_items, contacts, email_assistant, youtube_learning, habits
from api.modules.call_relay import router as call_relay_router
from shopping.router import router as shopping_router, v1_router as shopping_v1_router
from models.database import engine, Base, AsyncSessionLocal, Task
from core.scheduler.task_scheduler import scheduler

# How long generated/downloadable files live before the cleanup job removes them.
STATIC_FILE_RETENTION_SECONDS = 7 * 24 * 3600  # 7 days


def _cleanup_static_files():
    """Delete old TTS audio, uploads and exports so the folders don't grow forever."""
    cutoff = time.time() - STATIC_FILE_RETENTION_SECONDS
    removed = 0
    for folder in ("static/audio", "static/exports"):
        if not os.path.isdir(folder):
            continue
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            try:
                if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                    os.remove(path)
                    removed += 1
            except OSError:
                pass
    if removed:
        logger.info(f"🧹 Static cleanup removed {removed} old file(s)")


async def _recover_task_reminders():
    """Re-register reminder jobs for future task deadlines and recurring tasks.

    Scheduler jobs live in memory only, so without this sweep every reminder
    for a not-yet-due task would be lost whenever the backend restarts.
    """
    try:
        from sqlalchemy import or_
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Task).where(
                    Task.status.in_(("active", "pending")),
                    or_(Task.deadline.isnot(None), Task.is_recurring == True)
                )
            )
            now = datetime.now(timezone.utc)
            count = 0
            for t in result.scalars().all():
                if t.deadline and t.deadline > now:
                    scheduler.schedule_task_reminders(
                        task_id=t.id, title=t.title, deadline=t.deadline, user_id=t.user_id
                    )
                    count += 1
                elif getattr(t, "is_recurring", False) and t.deadline:
                    scheduler.schedule_task_reminders(
                        task_id=t.id, title=t.title, deadline=t.deadline, user_id=t.user_id
                    )
                    count += 1
        if count:
            logger.info(f"⏰ Re-scheduled reminders for {count} upcoming/recurring task(s)")
    except Exception as e:
        logger.warning(f"Task reminder recovery failed (non-fatal): {e}")


async def _recover_habit_reminders():
    """Re-register daily habit reminders on startup."""
    try:
        from models.database import Habit
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Habit).where(
                    Habit.is_active == True,
                    Habit.reminders_enabled == True,
                    Habit.time.isnot(None)
                )
            )
            habits_list = result.scalars().all()
            count = 0
            for h in habits_list:
                scheduler.schedule_habit_reminders(
                    habit_id=h.id,
                    title=h.title,
                    time_str=h.time,
                    days=h.days,
                    user_id=h.user_id,
                    reminders_enabled=h.reminders_enabled,
                    call_reminders=h.call_reminders,
                    reminder_minutes=h.reminder_minutes,
                    reminder_channel=h.reminder_channel,
                )
                count += 1
            if count:
                logger.info(f"⏰ Re-scheduled reminders for {count} active habit(s)")
    except Exception as e:
        logger.warning(f"Habit reminder recovery failed (non-fatal): {e}")


async def _recover_medication_reminders():
    """Re-register daily reminder jobs for all active medications on startup."""
    try:
        from models.database import Medication
        from api.modules.medications import _schedule_med_reminder
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Medication).where(Medication.notifications_enabled == True)  # noqa: E712
            )
            meds = result.scalars().all()
            count = 0
            for m in meds:
                try:
                    _schedule_med_reminder(m, m.user_id, scheduler)
                    count += 1
                except Exception:
                    pass
        if count:
            logger.info(f"💊 Re-scheduled daily reminders for {count} medication(s)")
    except Exception as e:
        logger.warning(f"Medication reminder recovery failed (non-fatal): {e}")


async def _recover_bill_reminders():
    """Schedule multi-tier reminders for upcoming bill due dates (7 days, 3 days, and due date)."""
    try:
        from models.database import Bill
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Bill).where(Bill.is_paid == False)  # noqa: E712
            )
            bills = result.scalars().all()
            count = 0
            for b in bills:
                if not b.due_date:
                    continue
                scheduler.schedule_bill_reminders(
                    bill_id=b.id,
                    name=b.name,
                    amount=b.amount,
                    due_date=b.due_date,
                    user_id=b.user_id,
                )
                count += 1
        if count:
            logger.info(f"💳 Scheduled reminders for {count} unpaid bill(s)")
    except Exception as e:
        logger.warning(f"Bill reminder recovery failed (non-fatal): {e}")


async def _recover_calendar_reminders():
    """Schedule reminders for upcoming calendar events."""
    try:
        from models.database import CalendarEvent
        async with AsyncSessionLocal() as db:
            now = datetime.now(timezone.utc)
            result = await db.execute(
                select(CalendarEvent).where(
                    CalendarEvent.status != "cancelled",
                    CalendarEvent.reminders_enabled == True,  # noqa: E712
                    CalendarEvent.date > now,
                )
            )
            events = result.scalars().all()
            count = 0
            for e in events:
                scheduler.schedule_unified_reminders(
                    module="calendar",
                    item_id=e.id,
                    title=e.title,
                    trigger_time=e.date,
                    user_id=e.user_id,
                    reminders_enabled=e.reminders_enabled,
                    reminder_minutes=getattr(e, "reminder_minutes", 5),
                )
                count += 1
        if count:
            logger.info(f"📅 Scheduled reminders for {count} upcoming calendar event(s)")
    except Exception as e:
        logger.warning(f"Calendar reminder recovery failed (non-fatal): {e}")


def _send_bill_reminder(user_id: str, bill_name: str, amount: float,
                        due_date: str, label: str) -> None:
    """Synchronous wrapper called by APScheduler to push a bill reminder."""
    import asyncio as _asyncio
    _asyncio.run(_async_send_bill_reminder(user_id, bill_name, amount, due_date, label))


async def _async_send_bill_reminder(user_id: str, bill_name: str, amount: float,
                                     due_date: str, label: str) -> None:
    from api.websocket import manager
    try:
        await manager.broadcast(
            {
                "type": "incoming_call",
                "title": f"💳 Bill due in {label}: {bill_name}",
                "channel": "call",
                "call_type": "reminder",
            },
            target_user_id=user_id,
        )
        logger.info(f"[BILL REMINDER] Sent {label} ringing call reminder for '{bill_name}' to user {user_id}")
    except Exception as e:
        logger.warning(f"[BILL REMINDER] Failed to send: {e}")


async def _check_inventory_levels():
    from models.database import AsyncSessionLocal, User, InventoryItem
    from api.websocket import manager
    from sqlalchemy import select
    try:
        async with AsyncSessionLocal() as db:
            users = (await db.execute(select(User))).scalars().all()
            for u in users:
                items = (await db.execute(
                    select(InventoryItem).where(InventoryItem.user_id == u.id, InventoryItem.status == 'out_of_stock')
                )).scalars().all()
                if items:
                    await manager.broadcast({
                        "type": "incoming_call",
                        "title": f"📦 Inventory Update: {len(items)} items out of stock",
                        "channel": "call",
                        "call_type": "reminder",
                    }, target_user_id=u.id)
                    logger.info(f"Sent 6 PM inventory alert to {u.id}")
    except Exception as e:
        logger.warning(f"Inventory alert failed: {e}")

async def _check_expenses():
    from models.database import AsyncSessionLocal, User, Expense, MonthlyBudget
    from api.websocket import manager
    from sqlalchemy import select, func
    from datetime import datetime, timedelta, timezone
    try:
        now = datetime.now(timezone.utc)
        month_str = now.strftime("%Y-%m")
        async with AsyncSessionLocal() as db:
            users = (await db.execute(select(User))).scalars().all()
            for u in users:
                budgets = (await db.execute(select(MonthlyBudget).where(MonthlyBudget.user_id == u.id, MonthlyBudget.month == month_str))).scalars().all()
                if not budgets:
                    continue
                total_spent = (await db.execute(
                    select(func.sum(Expense.amount)).where(Expense.user_id == u.id, func.strftime('%Y-%m', Expense.date) == month_str)
                )).scalar() or 0.0
                total_budget = sum(b.amount for b in budgets)
                if total_spent > total_budget:
                    await manager.broadcast({
                        "type": "incoming_call",
                        "title": f"⚠️ Budget Alert: Spent ₹{total_spent} (Limit: ₹{total_budget})",
                        "channel": "call",
                        "call_type": "reminder",
                    }, target_user_id=u.id)
                    logger.info(f"Sent budget-over alert to {u.id}")
    except Exception as e:
        logger.warning(f"Expense alert failed: {e}")

async def _check_birthdays():
    from models.database import AsyncSessionLocal, CalendarEvent
    from api.websocket import manager
    from sqlalchemy import select
    from datetime import datetime, timedelta
    try:
        async with AsyncSessionLocal() as db:
            tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
            t_month, t_day = tomorrow.month, tomorrow.day
            events = (await db.execute(
                select(CalendarEvent).where(CalendarEvent.type == "birthday")
            )).scalars().all()
            for e in events:
                if e.date.month == t_month and e.date.day == t_day:
                    await manager.broadcast({
                        "type": "incoming_call",
                        "title": f"🎂 Tomorrow is {e.title}'s birthday!",
                        "channel": "call",
                        "call_type": "reminder",
                    }, target_user_id=e.user_id)
                    logger.info(f"Sent birthday reminder to {e.user_id} for {e.title}")
    except Exception as e:
        logger.warning(f"Birthday alert failed: {e}")

async def _recover_briefing_calls():
    """Re-register daily briefing call cron jobs for all users on startup."""
    try:
        from models.database import AsyncSessionLocal, User
        from sqlalchemy import select
        from core.scheduler.task_scheduler import scheduler

        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(User).where(
                    User.daily_briefing_call_enabled == True,  # noqa: E712
                    User.daily_briefing_call_time.isnot(None),
                )
            )
            users = result.scalars().all()
            count = 0
            for u in users:
                try:
                    hour, minute = map(int, u.daily_briefing_call_time.split(":"))
                    scheduler.schedule_cron(
                        job_id=f"briefing_call_{u.id}",
                        hour=hour,
                        minute=minute,
                        payload={
                            "type": "incoming_call",
                            "title": "ROSE Daily Briefing",
                            "briefing": True,
                            "channel": "call",
                            "call_type": "check_in",
                            "auto_open_voice": False,
                            "user_id": u.id,
                        },
                    )
                    count += 1
                except Exception as ex:
                    logger.warning(f"Failed to recover briefing call for {u.id}: {ex}")
            if count:
                logger.info(f"🌅 Re-scheduled daily briefing call for {count} user(s)")
    except Exception as e:
        logger.warning(f"Briefing call recovery failed (non-fatal): {e}")

async def _ensure_schema_columns(db_engine=None):
    """Idempotently add columns that were introduced after the DB was created.

    `create_all` only creates missing *tables*; it never adds new columns to
    existing tables. This tiny migration keeps the dev `rose.db` up to date
    without wiping data. Add new `(table, [(column, sql_type)])` entries here
    whenever a model grows a new field.

    All of these are additive (nullable + default) so existing rows are never
    touched and existing IDs stay stable.

    `db_engine` may be injected for tests/migrations against a specific file;
    defaults to the app engine.
    """
    from sqlalchemy import text as _text

    target = db_engine if db_engine is not None else engine

    migrations = {
        "users": [
            ("wake_word_enabled", "BOOLEAN DEFAULT 1"),
            ("default_reminder_channel", "VARCHAR(20) DEFAULT 'call'"),
            ("daily_briefing_call_enabled", "BOOLEAN DEFAULT 0"),
            ("daily_briefing_call_time", "VARCHAR(10)"),
            ("updated_at", "DATETIME"),
        ],
        "tasks": [
            ("source", "VARCHAR(30)"),
            ("is_recurring", "BOOLEAN DEFAULT 0"),
            ("recurrence_rule", "VARCHAR(100)"),
            ("completed_occurrences", "TEXT DEFAULT '[]'"),
            ("skipped_occurrences", "TEXT DEFAULT '[]'"),
            ("updated_at", "DATETIME"),
        ],
        "habits": [
            ("time", "VARCHAR(20)"),
            ("days", "VARCHAR(100)"),
            ("target_count", "INTEGER"),
            ("is_flexible", "BOOLEAN DEFAULT 0"),
            ("is_active", "BOOLEAN DEFAULT 1"),
            ("reminders_enabled", "BOOLEAN DEFAULT 1"),
            ("reminder_minutes", "INTEGER DEFAULT 5"),
            ("reminder_channel", "VARCHAR(20) DEFAULT 'both'"),
            ("call_reminders", "BOOLEAN DEFAULT 1"),
            ("skipped_dates", "TEXT DEFAULT '[]'"),
            ("completed_dates", "TEXT DEFAULT '[]'"),
            ("updated_at", "DATETIME"),
        ],
        "expenses": [
            ("currency", "VARCHAR(10) DEFAULT 'INR'"),
            ("source", "VARCHAR(30)"),
            ("merchant", "VARCHAR(200)"),
            ("payment_method", "VARCHAR(50)"),
            ("linked_bill_id", "VARCHAR(100)"),
            ("linked_payment_id", "VARCHAR(100)"),
            ("idempotency_key", "VARCHAR(128)"),
            ("notes", "TEXT"),
            ("receipt_url", "VARCHAR(500)"),
            ("updated_at", "DATETIME"),
        ],
        "bills": [
            ("provider", "VARCHAR(200)"),
            ("amount_paid", "FLOAT DEFAULT 0.0"),
            ("remaining_balance", "FLOAT DEFAULT 0.0"),
            ("billing_period", "VARCHAR(50)"),
            ("status", "VARCHAR(30) DEFAULT 'pending'"),
            ("is_estimated", "BOOLEAN DEFAULT 0"),
            ("advance_reminder_days", "INTEGER DEFAULT 7"),
            ("recurrence_rule", "VARCHAR(100)"),
            ("last_generated_period", "VARCHAR(50)"),
            ("provider_reference", "VARCHAR(100)"),
            ("notes", "TEXT"),
            ("remind_day_before", "BOOLEAN DEFAULT 1"),
            ("remind_on_day", "BOOLEAN DEFAULT 1"),
            ("updated_at", "DATETIME"),
        ],
        "monthly_budgets": [
            ("warning_threshold", "FLOAT DEFAULT 0.8"),
            ("updated_at", "DATETIME"),
        ],
        "timeline_events": [
            ("end_time", "DATETIME"),
            ("location", "VARCHAR(200)"),
            ("priority", "VARCHAR(20) DEFAULT 'medium'"),
            ("status", "VARCHAR(20) DEFAULT 'scheduled'"),
            ("related_task_id", "VARCHAR"),
            ("reminder_time", "DATETIME"),
            ("updated_at", "DATETIME"),
        ],
        "contacts": [
            ("email", "VARCHAR(200)"),
            ("organization", "VARCHAR(200)"),
            ("notes", "TEXT"),
        ],
        "medications": [
            ("strength", "VARCHAR(50)"),
            ("dosage_form", "VARCHAR(50)"),
            ("dose_quantity", "VARCHAR(50)"),
            ("dose_unit", "VARCHAR(50)"),
            ("route", "VARCHAR(50)"),
            ("site", "VARCHAR(50)"),
            ("food_instruction", "VARCHAR(100)"),
            ("food_timing", "VARCHAR(100)"),
            ("recurrence_rule", "VARCHAR(100)"),
            ("specific_dates", "VARCHAR(100)"),
            ("stock_quantity", "FLOAT"),
            ("stock_unit", "VARCHAR(50)"),
            ("is_active", "BOOLEAN DEFAULT 1"),
            ("updated_at", "DATETIME"),
        ],
        "medication_logs": [
            ("scheduled_time", "DATETIME"),
            ("source", "VARCHAR(50) DEFAULT 'chat'"),
        ],
        "inventory_items": [
            ("original_name", "VARCHAR(200)"),
            ("package_size", "VARCHAR(100)"),
            ("quantity_status", "VARCHAR(30) DEFAULT 'specified'"),
            ("need_status", "VARCHAR(30) DEFAULT 'normal'"),
            ("priority", "VARCHAR(20) DEFAULT 'normal'"),
            ("notes", "VARCHAR(500)"),
            ("source", "VARCHAR(50) DEFAULT 'manual'"),
        ],
    }
    try:
        async with target.begin() as conn:
            for table, cols in migrations.items():
                result = await conn.execute(_text(f"PRAGMA table_info({table})"))
                existing = {row[1] for row in result.fetchall()}
                for col_name, col_def in cols:
                    if col_name not in existing:
                        await conn.execute(
                            _text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")
                        )
                        logger.info(f"📐 Schema migration: added {table}.{col_name}")
    except Exception as e:
        # PRAGMA is SQLite-specific; skip the sweep silently on other backends.
        logger.warning(f"Schema column sweep skipped (non-fatal): {e}")


async def _ensure_schema_indexes(db_engine=None):
    """Idempotently add indexes for frequently queried fields on tables that
    already existed before `create_all` (create_all only builds indexes for
    tables it actually creates, so legacy tables need explicit CREATE INDEX).

    `db_engine` may be injected for tests; defaults to the app engine.
    """
    from sqlalchemy import text as _text

    target = db_engine if db_engine is not None else engine

    indexes = [
        "CREATE INDEX IF NOT EXISTS ix_conversations_user_id ON conversations (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_messages_conversation_id ON messages (conversation_id)",
        "CREATE INDEX IF NOT EXISTS ix_messages_created_at ON messages (created_at)",
        "CREATE INDEX IF NOT EXISTS ix_memories_user_id ON memories (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_tasks_user_id ON tasks (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_tasks_created_at ON tasks (created_at)",
        "CREATE INDEX IF NOT EXISTS ix_expenses_user_id ON expenses (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_expenses_date ON expenses (date)",
        "CREATE INDEX IF NOT EXISTS ix_expenses_linked_bill_id ON expenses (linked_bill_id)",
        "CREATE INDEX IF NOT EXISTS ix_bills_user_id ON bills (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_bills_due_date ON bills (due_date)",
        "CREATE INDEX IF NOT EXISTS ix_bill_payments_bill_id ON bill_payments (bill_id)",
        "CREATE INDEX IF NOT EXISTS ix_bill_payments_user_id ON bill_payments (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_monthly_budgets_user_id ON monthly_budgets (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_daily_budgets_user_id ON daily_budgets (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_reminders_user_id ON reminders (user_id)",
    ]
    try:
        async with target.begin() as conn:
            for stmt in indexes:
                await conn.execute(_text(stmt))
        logger.info("🗂️  Schema index sweep complete")
    except Exception as e:
        logger.warning(f"Schema index sweep skipped (non-fatal): {e}")


async def _recover_semantic_index():
    """Rebuild the ChromaDB semantic index from SQLite when it is empty.

    ChromaDB is a pure optimization — SQLite stays authoritative. If the vector
    store was wiped/corrupted, this quietly re-embeds the existing `memories`
    rows in the background on the next startup.
    """
    try:
        from core.memory.semantic_memory import (
            semantic_memory_available,
            collection_size,
            rebuild_from_sqlite,
        )
        from sqlalchemy import select
        from models.database import Memory

        if not semantic_memory_available():
            logger.info("[SEMANTIC] ChromaDB unavailable — semantic memory stays disabled")
            return
        current = collection_size()
        if current not in (None, 0):
            logger.info(f"[SEMANTIC] ChromaDB already indexed ({current} entries) — skipping rebuild")
            return
        async with AsyncSessionLocal() as db:
            rows = (await db.execute(select(Memory))).scalars().all()
            if not rows:
                logger.info("[SEMANTIC] No memories to index")
                return
            db_rows = [{
                "id": m.id, "user_id": m.user_id, "content": m.content,
                "type": m.type, "category": m.category,
            } for m in rows]
        result = rebuild_from_sqlite(db_rows)
        logger.info(f"[SEMANTIC] Rebuilt ChromaDB index: {result}")

        # Backfill the SQLite reference rows so the semantic_memory_index table
        # mirrors exactly what is embedded (deduped by memory_id).
        if result.get("indexed", 0) > 0:
            from models.database import SemanticMemoryIndex
            async with AsyncSessionLocal() as db:
                for m in rows:
                    exists = (
                        await db.execute(
                            select(SemanticMemoryIndex).where(
                                SemanticMemoryIndex.memory_id == m.id
                            )
                        )
                    ).scalar_one_or_none()
                    if not exists:
                        db.add(SemanticMemoryIndex(
                            id=str(uuid.uuid4()), user_id=m.user_id,
                            memory_id=m.id,
                            chroma_id=f"mem::{m.id}",
                            text=m.content,
                        ))
                await db.commit()
    except Exception as e:
        logger.warning(f"Semantic index recovery skipped (non-fatal): {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """App startup / shutdown"""
    logger.info("🌹 ROSE Backend starting up...")
    # Set DISABLE_SCHEDULER=1 to import/run the app without background jobs —
    # used by the test suite and by tooling that only needs the route table.
    _scheduler_enabled = os.environ.get("DISABLE_SCHEDULER", "").strip().lower() not in (
        "1", "true", "yes", "on",
    )
    if not _scheduler_enabled:
        logger.warning("⚠️  DISABLE_SCHEDULER set — background jobs will NOT run")
    # Create tables (new tables only — existing tables/data are untouched)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("✅ Database initialized")
    await _ensure_schema_columns()
    await _ensure_schema_indexes()

    # Start scheduler
    if _scheduler_enabled:
        scheduler.start()

    # Preload the Whisper STT model in the background so the first voice call
    # doesn't wait ~2-4s for the model to load on CPU.
    from core.stt.whisper_stt import warmup as _whisper_warmup
    asyncio.create_task(_whisper_warmup())

    # Re-register reminders for upcoming tasks (lost on every restart otherwise)
    await _recover_task_reminders()

    # Rebuild the semantic (ChromaDB) index in the background if it is empty —
    # e.g. after the vector store was lost. SQLite is authoritative, so this
    # only ever re-embeds rows that already exist; it never blocks startup
    # and never touches any structured data.
    asyncio.create_task(_recover_semantic_index())

    # Daily cleanup of static/audio + static/exports at 03:30
    if _scheduler_enabled:
        scheduler.scheduler.add_job(
            _cleanup_static_files, "cron", hour=3, minute=30, id="static_cleanup"
        )
        # Re-register daily medication reminders (lost on restart)
        asyncio.create_task(_recover_medication_reminders())
        asyncio.create_task(_recover_habit_reminders())
        # Register bill due-date alerts (1 week + 24 hours before each bill)
        asyncio.create_task(_recover_bill_reminders())
        asyncio.create_task(_recover_calendar_reminders())
        asyncio.create_task(_recover_briefing_calls())

        # APScheduler 3.x does NOT auto-await async functions; wrap them
        # in sync wrappers that call asyncio.run().
        def _run_inventory_check():
            import asyncio as _ai
            _ai.run(_check_inventory_levels())

        def _run_expense_check():
            import asyncio as _ai
            _ai.run(_check_expenses())

        def _run_birthday_check():
            import asyncio as _ai
            _ai.run(_check_birthdays())

        async def _check_email_assistant():
            from models.database import AsyncSessionLocal, EmailAssistantSettings
            from api.modules.email_assistant import process_user_inbox_sync
            from sqlalchemy import select
            try:
                async with AsyncSessionLocal() as db:
                    stmt = select(EmailAssistantSettings).where(EmailAssistantSettings.enabled == True)  # noqa: E712
                    settings_list = (await db.execute(stmt)).scalars().all()
                    for s in settings_list:
                        try:
                            await process_user_inbox_sync(s.user_id, db)
                        except Exception as _e:
                            logger.warning(f"Email assistant sync failed for {s.user_id}: {_e}")
            except Exception as _e:
                logger.warning(f"Email assistant worker failed: {_e}")

        def _run_email_assistant_worker():
            import asyncio as _ai
            _ai.run(_check_email_assistant())

        # Inventory: 6 PM notification
        scheduler.scheduler.add_job(
            _run_inventory_check, "cron", hour=18, minute=0, id="inventory_alert"
        )
        # Expenses: Monthly budget-over notification (check daily at 8 PM)
        scheduler.scheduler.add_job(
            _run_expense_check, "cron", hour=20, minute=0, id="budget_alert"
        )
        # Birthdays: Daily check at 9 AM for tomorrow's birthdays
        scheduler.scheduler.add_job(
            _run_birthday_check, "cron", hour=9, minute=0, id="birthday_alert"
        )
        # Email Assistant: periodic inbox check every 15 minutes
        scheduler.scheduler.add_job(
            _run_email_assistant_worker, "interval", minutes=15, id="email_assistant_sync"
        )
    yield
    if _scheduler_enabled:
        scheduler.stop()
    await engine.dispose()
    logger.info("🌹 ROSE Backend shutting down")


app = FastAPI(
    title="ROSE API",
    description="Reactive Omniscient Smart Experience — AI Personal Assistant Backend",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — allow Flutter app (Android emulator + physical device).
# Set ROSE_CORS_ORIGINS="http://localhost:12345,https://myhost" to restrict;
# wildcard origins cannot be combined with credentialed requests (CORS spec).
_allowed_origins = [
    o.strip() for o in os.environ.get("ROSE_CORS_ORIGINS", "").split(",") if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins or ["*"],
    allow_credentials=bool(_allowed_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static files for exported documents
os.makedirs("static/exports", exist_ok=True)
os.makedirs("static/audio", exist_ok=True)
os.makedirs("static/youtube_frames", exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")

# Routers
app.include_router(auth_router, prefix="/api/auth", tags=["auth"])
app.include_router(chat_router, prefix="/api/chat", tags=["chat"])
app.include_router(voice_router, prefix="/api/voice", tags=["voice"])
app.include_router(ws_router, tags=["websocket"])
app.include_router(calls_router, prefix="/api/calls", tags=["calls"])
app.include_router(proactive_router, prefix="/api/proactive", tags=["proactive"])

# Module routers
app.include_router(tasks.router, prefix="/api/modules/tasks", tags=["tasks"])
app.include_router(memory.router, prefix="/api/modules/memory", tags=["memory"])
app.include_router(timeline.router, prefix="/api/modules/timeline", tags=["timeline"])
app.include_router(medications.router, prefix="/api/modules/medications", tags=["medications"])
app.include_router(expenses.router, prefix="/api/modules/expenses", tags=["expenses"])
app.include_router(shopping.router, prefix="/api/modules/shopping", tags=["shopping"])
app.include_router(inventory.router, prefix="/api/modules/inventory", tags=["inventory"])
app.include_router(calendar.router, prefix="/api/modules/calendar", tags=["calendar"])
app.include_router(bills.router, prefix="/api/modules/bills", tags=["bills"])
# News router is intentionally mounted twice: the alias /api/news kept for
# backwards compatibility with older app builds.
app.include_router(news.router, prefix="/api/modules/news", tags=["news"])
app.include_router(news.router, prefix="/api/news", tags=["news"])
app.include_router(hurry.router, prefix="/api/modules/hurry", tags=["hurry"])
app.include_router(location.router, prefix="/api/modules/location", tags=["location"])
app.include_router(reminders.router, prefix="/api/modules/reminders", tags=["reminders"])
app.include_router(reminder_calls.router, prefix="/api/modules/reminder_calls", tags=["reminder_calls"])
app.include_router(extracted_items.router, prefix="/api/modules/extractions", tags=["extractions"])
app.include_router(contacts.router, prefix="/api/modules/contacts", tags=["contacts"])
app.include_router(email_assistant.router, prefix="/api/modules/email-assistant", tags=["email_assistant"])
app.include_router(habits.router, prefix="/api/modules/habits", tags=["habits"])
app.include_router(call_relay_router, prefix="/api/modules/call-relay", tags=["call_relay"])
app.include_router(youtube_learning.router)

# Shopping has its own provider-based service (see shopping/). The older
# /api/modules/shopping route above stays mounted for already-installed app
# builds; this is the endpoint current builds use.
app.include_router(shopping_router, prefix="/api/shopping", tags=["shopping"])
# The public, stable contract for external clients: GET /api/v1/search
app.include_router(shopping_v1_router, prefix="/api/v1", tags=["shopping-v1"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": "ROSE Backend"}


@app.get("/api/config/providers")
async def provider_config():
    """Non-secret AI provider configuration summary (keys are never returned).

    Shows which cloud providers are configured, which models are selected,
    demo-mode status, and the last known network state — used for operations
    and Demo Mode troubleshooting. Never exposes API keys.
    """
    from core.llm.provider_router import provider_summary

    return provider_summary()
