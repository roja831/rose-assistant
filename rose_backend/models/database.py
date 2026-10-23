"""
SQLAlchemy database models for ROSE.
Uses async SQLite (development) / PostgreSQL (production).

Persistence architecture (single source of truth):
    SQLite  = authoritative structured store (all application entities)
    ChromaDB = optional semantic/vector index (NEVER authoritative)

ChromaDB is a pure optimization: if it is unavailable, every ROSE feature
continues to work against SQLite alone.
"""
import os
from typing import Optional
from datetime import datetime
from sqlalchemy import (
    String, Text, Float, Integer, Boolean, DateTime, ForeignKey, JSON, NullPool,
    Index, UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy import event

# Overridable via environment so tests / deployments can use their own file.
DATABASE_URL = os.environ.get("ROSE_DATABASE_URL", "sqlite+aiosqlite:///./rose.db")

# NullPool: SQLite is file-based, so a fresh connection per session is cheap
# and avoids the "garbage collector ... non-checked-in connection" warnings
# that appear whenever the --reload worker shuts down mid-request.
engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    connect_args={"timeout": 30},
    poolclass=NullPool,
)


@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, connection_record):
    """Enforce SQLite safety/performance pragmas on every connection.

    - foreign_keys=ON  : FK constraints actually enforced (SQLite default OFF)
    - journal_mode=WAL : concurrent readers + writer without locking the file
    - busy_timeout     : wait instead of failing immediately on write locks
    """
    try:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()
    except Exception:
        # Non-SQLite backends (e.g. PostgreSQL) ignore these pragmas.
        pass


AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


# ─── Users ────────────────────────────────────────────────────────────────────

class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200))
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String)
    is_onboarded: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_name: Mapped[str] = mapped_column(String(50), default="Rose")
    user_nickname: Mapped[str] = mapped_column(String(50), nullable=True)
    voice_id: Mapped[str] = mapped_column(String(50), default="kokoro_en_us_1")
    voice_speed: Mapped[float] = mapped_column(Float, default=1.0)
    gender: Mapped[str] = mapped_column(String(20), nullable=True)
    daily_checkin_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    daily_checkin_time: Mapped[str] = mapped_column(String(10), nullable=True)
    daily_briefing_call_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    daily_briefing_call_time: Mapped[str] = mapped_column(String(10), nullable=True)
    wake_word: Mapped[str] = mapped_column(String(50), default="Rose")
    wake_word_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    read_aloud_reply: Mapped[bool] = mapped_column(Boolean, default=False)
    default_reminder_channel: Mapped[str] = mapped_column(String(20), default="call") # call, text, notification
    location: Mapped[str] = mapped_column(String(200), nullable=True)
    quiet_hours_start: Mapped[str] = mapped_column(String(10), nullable=True, default="22:00")
    quiet_hours_end: Mapped[str] = mapped_column(String(10), nullable=True, default="07:00")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    conversations: Mapped[list["Conversation"]] = relationship(back_populates="user", cascade="all, delete")
    memories: Mapped[list["Memory"]] = relationship(back_populates="user", cascade="all, delete")
    semantic_index: Mapped[list["SemanticMemoryIndex"]] = relationship(back_populates="user", cascade="all, delete")
    tasks: Mapped[list["Task"]] = relationship(back_populates="user", cascade="all, delete")
    profile: Mapped["Profile | None"] = relationship(back_populates="user", cascade="all, delete", uselist=False)
    preferences: Mapped[list["Preference"]] = relationship(back_populates="user", cascade="all, delete")
    sessions: Mapped[list["Session"]] = relationship(back_populates="user", cascade="all, delete")
    shopping_items: Mapped[list["ShoppingItem"]] = relationship(back_populates="user", cascade="all, delete")
    contacts: Mapped[list["Contact"]] = relationship(back_populates="user", cascade="all, delete")
    habits: Mapped[list["Habit"]] = relationship(back_populates="user", cascade="all, delete")
    routines: Mapped[list["Routine"]] = relationship(back_populates="user", cascade="all, delete")
    forgetfulness_patterns: Mapped[list["ForgetfulnessPattern"]] = relationship(back_populates="user", cascade="all, delete")
    notifications: Mapped[list["Notification"]] = relationship(back_populates="user", cascade="all, delete")
    extracted_items: Mapped[list["ExtractedItem"]] = relationship(back_populates="user", cascade="all, delete")
    reminder_calls: Mapped[list["ReminderCall"]] = relationship(back_populates="user", cascade="all, delete")


# ─── Conversations & Messages ─────────────────────────────────────────────────

class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="New Chat")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(back_populates="conversation", cascade="all, delete")


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(String, ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # user / assistant
    type: Mapped[str] = mapped_column(String(20), default="text")  # text / voice / file / image
    content: Mapped[str] = mapped_column(Text)
    audio_url: Mapped[str] = mapped_column(String, nullable=True)
    file_url: Mapped[str] = mapped_column(String, nullable=True)
    file_name: Mapped[str] = mapped_column(String, nullable=True)
    reply_to_id: Mapped[str] = mapped_column(String, nullable=True)
    reply_to_content: Mapped[str] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")


# ─── Memory (structured source of truth) ─────────────────────────────────────
# ChromaDB indexes a *semantic representation* of these rows; the rows
# themselves are authoritative and remain queryable without ChromaDB.

class Memory(Base):
    __tablename__ = "memories"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    content: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(String(30))  # pattern, fact, preference, hobby, person, location
    category: Mapped[str] = mapped_column(String(50), nullable=True)
    reinforce_count: Mapped[int] = mapped_column(Integer, default=1)
    source: Mapped[str] = mapped_column(String(20), default="chat")  # chat / call / extraction
    saved_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="memories")
    semantic_index: Mapped["SemanticMemoryIndex | None"] = relationship(back_populates="memory", uselist=False, cascade="all, delete")


# ─── Profile (1:1 extended user profile — no duplication of User's inline
#      profile fields; holds genuinely NEW profile data) ──────────────────────

class Profile(Base):
    __tablename__ = "profiles"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String, ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    bio: Mapped[str] = mapped_column(Text, nullable=True)
    address: Mapped[str] = mapped_column(String(300), nullable=True)
    city: Mapped[str] = mapped_column(String(100), nullable=True)
    state: Mapped[str] = mapped_column(String(100), nullable=True)
    pincode: Mapped[str] = mapped_column(String(20), nullable=True)
    timezone: Mapped[str] = mapped_column(String(60), nullable=True)
    occupation: Mapped[str] = mapped_column(String(100), nullable=True)
    college: Mapped[str] = mapped_column(String(200), nullable=True)
    date_of_birth: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="profile")


# ─── Preferences (key-value, additive to the inline User preference flags) ───

class Preference(Base):
    __tablename__ = "preferences"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_pref_user_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(100))
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="preferences")


# ─── Sessions (auth / active-session tracking) ───────────────────────────────

class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)  # never store raw tokens
    user_agent: Mapped[str] = mapped_column(String(300), nullable=True)
    ip_address: Mapped[str] = mapped_column(String(45), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)

    user: Mapped["User"] = relationship(back_populates="sessions")


# ─── Shopping items (what the user wants to buy / track) ─────────────────────

class ShoppingItem(Base):
    __tablename__ = "shopping_items"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(50), default="Shopping")
    priority: Mapped[str] = mapped_column(String(20), default="medium")
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending / purchased / dropped
    deadline: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    purchased_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="shopping_items")


# ─── Contacts (people the user interacts with) ───────────────────────────────

class Contact(Base):
    __tablename__ = "contacts"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    relationship_type: Mapped[str] = mapped_column(String(100), nullable=True)
    phone: Mapped[str] = mapped_column(String(30), nullable=True)
    email: Mapped[str] = mapped_column(String(200), nullable=True)
    organization: Mapped[str] = mapped_column(String(200), nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="contacts")


# ─── Habits (repeated personal behaviours, e.g. forgetting the wallet) ───────

class Habit(Base):
    __tablename__ = "habits"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, nullable=True)
    frequency: Mapped[str] = mapped_column(String(100), nullable=True)   # daily / weekly / custom
    context: Mapped[str] = mapped_column(String(200), nullable=True)     # e.g. "when leaving for college"
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="habits")


# ─── Routines (scheduled recurring activities) ───────────────────────────────

class Routine(Base):
    __tablename__ = "routines"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    schedule: Mapped[str] = mapped_column(String(200), nullable=True)    # "every Tuesday 7am"
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    end_time: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="routines")


# ─── Forgetfulness patterns (structured memory of recurring forgets) ─────────

class ForgetfulnessPattern(Base):
    __tablename__ = "forgetfulness_patterns"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    item: Mapped[str] = mapped_column(String(300))                        # what is forgotten, e.g. "wallet"
    context: Mapped[str] = mapped_column(String(300), nullable=True)      # where/when, e.g. "leaving for college"
    frequency: Mapped[int] = mapped_column(Integer, default=1)
    last_noted: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="forgetfulness_patterns")


# ─── Notifications (outbound reminders/notices) ──────────────────────────────

class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, nullable=True)
    type: Mapped[str] = mapped_column(String(40), default="reminder")     # reminder / info / alert / checkin
    scheduled_for: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    read_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="notifications")


# ─── Semantic memory index (SQLite reference to the ChromaDB semantic layer)
#      This table is the SOURCE OF TRUTH for what has been semantically
#      indexed. It maps each memory row to its ChromaDB embedding id so the
#      vector index can be rebuilt/cleaned safely. It is never used as the
#      authoritative memory store — that is the `memories` table. ─────────────

class SemanticMemoryIndex(Base):
    __tablename__ = "semantic_memory_index"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    memory_id: Mapped[str] = mapped_column(String, ForeignKey("memories.id", ondelete="CASCADE"), unique=True, index=True)
    chroma_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="semantic_index")
    memory: Mapped["Memory"] = relationship(back_populates="semantic_index")


# ─── Tasks ────────────────────────────────────────────────────────────────────

class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(20), default="medium")
    status: Mapped[str] = mapped_column(String(20), default="active")
    category: Mapped[str] = mapped_column(String(50), nullable=True)
    deadline: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    subtasks: Mapped[list] = mapped_column(JSON, default=list)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    is_recurring: Mapped[bool] = mapped_column(Boolean, default=False)
    recurrence_rule: Mapped[str] = mapped_column(String, nullable=True)
    source: Mapped[str] = mapped_column(String(30), nullable=True)  # chat / voice / manual / extraction
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    reminder_minutes: Mapped[int] = mapped_column(Integer, default=5)
    reminder_channel: Mapped[str] = mapped_column(String(20), default="both", nullable=True)  # notification / call / both / none
    reminder_24h_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    reminder_1h_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    reminder_15m_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    call_reminders: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    completed_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)

    user: Mapped["User"] = relationship(back_populates="tasks")


# ─── Timeline Events ─────────────────────────────────────────────────────────

class TimelineEvent(Base):
    __tablename__ = "timeline_events"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    type: Mapped[str] = mapped_column(String(20))  # routine / one_time
    recurrence: Mapped[str] = mapped_column(String(100), nullable=True)
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    end_time: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    location: Mapped[str] = mapped_column(String(200), nullable=True)
    priority: Mapped[str] = mapped_column(String(20), default="medium")
    status: Mapped[str] = mapped_column(String(20), default="scheduled")  # scheduled / completed / cancelled
    related_task_id: Mapped[str] = mapped_column(String, ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True)
    reminder_time: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    reminder_minutes: Mapped[int] = mapped_column(Integer, default=5)
    reminder_channel: Mapped[str] = mapped_column(String(20), default="both", nullable=True)  # notification / call / both / none
    call_reminders: Mapped[bool] = mapped_column(Boolean, default=True)
    muted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    related_task: Mapped["Task | None"] = relationship()
    user: Mapped["User"] = relationship(foreign_keys=[user_id])


# ─── Medications ─────────────────────────────────────────────────────────────

class Medication(Base):
    __tablename__ = "medications"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    dosage: Mapped[str] = mapped_column(String(100))
    time: Mapped[str] = mapped_column(String(20))
    frequency: Mapped[str] = mapped_column(String(100))
    days: Mapped[str] = mapped_column(String(100), nullable=True)
    start_date: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    end_date: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    instructions: Mapped[str] = mapped_column(Text, nullable=True)
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    call_reminders: Mapped[bool] = mapped_column(Boolean, default=True)
    reminder_minutes: Mapped[int] = mapped_column(Integer, default=5)
    reminder_channel: Mapped[str] = mapped_column(String(20), default="both", nullable=True)  # notification / call / both / none
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(foreign_keys=[user_id])
    logs: Mapped[list["MedicationLog"]] = relationship(back_populates="medication", cascade="all, delete")

class MedicationLog(Base):
    __tablename__ = "medication_logs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    medication_id: Mapped[str] = mapped_column(String, ForeignKey("medications.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    taken_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    status: Mapped[str] = mapped_column(String(20), default="taken")  # taken, skipped
    notes: Mapped[str] = mapped_column(Text, nullable=True)

    medication: Mapped["Medication"] = relationship(back_populates="logs")
    user: Mapped["User"] = relationship()


# ─── Expenses ─────────────────────────────────────────────────────────────────

class Expense(Base):
    __tablename__ = "expenses"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    amount: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(10), default="INR")
    category: Mapped[str] = mapped_column(String(50))
    description: Mapped[str] = mapped_column(String(300))
    date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    merchant: Mapped[str] = mapped_column(String(100), nullable=True)
    payment_method: Mapped[str] = mapped_column(String(50), nullable=True)
    source: Mapped[str] = mapped_column(String(30), nullable=True)  # chat / voice / manual / extraction
    linked_bill_id: Mapped[str] = mapped_column(String(100), nullable=True, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(foreign_keys=[user_id])


# ─── Inventory ────────────────────────────────────────────────────────────────

class InventoryItem(Base):
    __tablename__ = "inventory_items"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(50), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="in_stock")  # in_stock / low / out_of_stock
    quantity: Mapped[float] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(20), nullable=True)
    replenishment_days: Mapped[int] = mapped_column(Integer, nullable=True)
    last_restocked: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    quantity_to_buy: Mapped[float] = mapped_column(Float, nullable=True)
    min_stock_threshold: Mapped[float] = mapped_column(Float, nullable=True)
    purchase_status: Mapped[str] = mapped_column(String(20), default="needed", nullable=True)  # needed / purchased / not_needed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)

    user: Mapped["User"] = relationship(foreign_keys=[user_id])


# ─── Calendar Events ──────────────────────────────────────────────────────────

class CalendarEvent(Base):
    __tablename__ = "calendar_events"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    type: Mapped[str] = mapped_column(String(30))  # birthday / anniversary / appointment / other
    date: Mapped[datetime] = mapped_column(DateTime, index=True)
    notes: Mapped[str] = mapped_column(Text, nullable=True)
    recurrence: Mapped[str] = mapped_column(String(100), nullable=True)  # daily / weekly / monthly / yearly / none
    status: Mapped[str] = mapped_column(String(20), default="scheduled", nullable=True)  # scheduled / completed / cancelled
    timezone: Mapped[str] = mapped_column(String(60), nullable=True)
    remind_day_before: Mapped[bool] = mapped_column(Boolean, default=True)
    remind_on_day: Mapped[bool] = mapped_column(Boolean, default=True)
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    reminder_minutes: Mapped[int] = mapped_column(Integer, default=5)
    reminder_channel: Mapped[str] = mapped_column(String(20), default="both", nullable=True)  # notification / call / both / none
    call_reminders: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=True)

    user: Mapped["User"] = relationship(foreign_keys=[user_id])


# ─── Bills ────────────────────────────────────────────────────────────────────

class Bill(Base):
    __tablename__ = "bills"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    amount: Mapped[float] = mapped_column(Float)
    due_date: Mapped[datetime] = mapped_column(DateTime)
    frequency: Mapped[str] = mapped_column(String(30), default="monthly")
    category: Mapped[str] = mapped_column(String(50), nullable=True)
    provider: Mapped[str] = mapped_column(String(200), nullable=True)     # BSNL / KSEB / Jio etc.
    remind_day_before: Mapped[bool] = mapped_column(Boolean, default=True)
    remind_on_day: Mapped[bool] = mapped_column(Boolean, default=True)
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    reminder_minutes: Mapped[int] = mapped_column(Integer, default=5)
    reminder_channel: Mapped[str] = mapped_column(String(20), default="both", nullable=True)  # notification / call / both / none
    call_reminders: Mapped[bool] = mapped_column(Boolean, default=True)
    is_paid: Mapped[bool] = mapped_column(Boolean, default=False)
    is_recurring: Mapped[bool] = mapped_column(Boolean, default=False)
    paid_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user: Mapped["User"] = relationship(foreign_keys=[user_id])


# ─── Reminders & Calls ────────────────────────────────────────────────────────

class Reminder(Base):
    __tablename__ = "reminders"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    type: Mapped[str] = mapped_column(String(30), default="reminder_calls")  # reminder_calls / scheduled_calls / daily_checkins / personal_calls
    time: Mapped[datetime] = mapped_column(DateTime)
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    reminder_minutes: Mapped[int] = mapped_column(Integer, default=5)
    reminder_channel: Mapped[str] = mapped_column(String(20), default="both", nullable=True)  # notification / call / both / none
    call_reminders: Mapped[bool] = mapped_column(Boolean, default=True)
    muted: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="scheduled")  # scheduled / completed / overdue
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(foreign_keys=[user_id])


# ─── Monthly Budgets ─────────────────────────────────────────────────────────

class MonthlyBudget(Base):
    __tablename__ = "monthly_budgets"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    month: Mapped[str] = mapped_column(String(10), index=True)  # YYYY-MM
    category: Mapped[str] = mapped_column(String(50), default="All")
    amount: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(foreign_keys=[user_id])


# ─── News Bookmarks ──────────────────────────────────────────────────────────

class NewsBookmark(Base):
    __tablename__ = "news_bookmarks"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    article_id: Mapped[str] = mapped_column(String(100), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# ─── Voice Call Logs ──────────────────────────────────────────────────────────

class VoiceCallLog(Base):
    __tablename__ = "voice_call_logs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    caller_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    receiver_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    call_type: Mapped[str] = mapped_column(String(30), default="voice")
    status: Mapped[str] = mapped_column(String(20), default="ongoing")  # ongoing / completed / missed
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    ended_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)


# ─── Extracted Items (audit trail of all AI extractions from conversations) ───

class ExtractedItem(Base):
    __tablename__ = "extracted_items"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[str] = mapped_column(String, ForeignKey("messages.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="chat")  # chat / voice_call
    category: Mapped[str] = mapped_column(String(30))  # task / habit / medication / expense / reminder / calendar / bill / shopping / memory / routine / inventory
    title: Mapped[str] = mapped_column(String(500))
    raw_text: Mapped[str] = mapped_column(Text, nullable=True)  # original user text
    extracted_data: Mapped[dict] = mapped_column(JSON, default=dict)  # full structured extraction
    status: Mapped[str] = mapped_column(String(20), default="confirmed")  # pending_review / confirmed / dismissed
    linked_entity_id: Mapped[str] = mapped_column(String, nullable=True)  # ID of the created Task/Habit/Medication etc.
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    user: Mapped["User"] = relationship(back_populates="extracted_items")
    message: Mapped["Message | None"] = relationship()


# ─── Reminder Calls (scheduled AI-initiated calls with timeline support) ──────

class ReminderCall(Base):
    __tablename__ = "reminder_calls"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    reason: Mapped[str] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(30), default="reminder")  # task / medication / bill / calendar / personal / reminder
    linked_entity_id: Mapped[str] = mapped_column(String, nullable=True)  # related Task/Medication/Bill ID
    scheduled_time: Mapped[datetime] = mapped_column(DateTime, index=True)
    actual_call_time: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="scheduled")  # scheduled / completed / missed / snoozed / cancelled
    snooze_until: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="reminder_calls")


# ─── Long-term memory: user facts ─────────────────────────────────────────────
# One row per (user, fact_key). `fact_key` is UNIQUE per user, so when the user
# says "I moved my office to Cyberpark Kozhikode" the existing office_location
# row is UPDATED — a second row is never created. This is the permanent half of
# ROSE's memory; tasks/appointments belong to the task system instead.

class UserFact(Base):
    __tablename__ = "user_facts"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    fact_key: Mapped[str] = mapped_column(String(100), index=True)
    fact_value: Mapped[str] = mapped_column(Text)
    fact_type: Mapped[str] = mapped_column(String(50))
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    source: Mapped[str] = mapped_column(String(30), nullable=True)  # chat / voice
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    __table_args__ = (
        # The uniqueness that makes "update, never duplicate" enforceable by the
        # database itself, not just by application logic.
        UniqueConstraint("user_id", "fact_key", name="uq_user_fact_key"),
    )

    user: Mapped["User"] = relationship(foreign_keys=[user_id])


# ─── Long-term memory: short-term conversation cache ──────────────────────────
# Context that expires. Deliberately NOT permanent memory: durable information
# lives in `user_facts`, and anything actionable lives in the task system.

class ConversationCache(Base):
    __tablename__ = "conversation_cache"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    message: Mapped[str] = mapped_column(Text)
    message_type: Mapped[str] = mapped_column(String(20), default="user")  # user / assistant
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=True, index=True)


# ─── Email Assistant (Scheduled Background AI Worker & Action Logs) ───────────

class EmailAssistantSettings(Base):
    __tablename__ = "email_assistant_settings"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=True)
    connected_email: Mapped[str] = mapped_column(String(200), default="roja.seb.2004@gmail.com")
    app_password: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    imap_host: Mapped[Optional[str]] = mapped_column(String(200), default="imap.gmail.com")
    imap_port: Mapped[Optional[int]] = mapped_column(Integer, default=993)
    sync_interval_minutes: Mapped[int] = mapped_column(Integer, default=15)
    last_synced_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class EmailActionLog(Base):
    __tablename__ = "email_action_logs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[Optional[str]] = mapped_column(String(300), nullable=True, index=True)
    sender: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(400))
    snippet: Mapped[str] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(50), default="Information")  # Meeting Request, Action Item, Billing/Invoice, Security Alert, Information
    action_summary: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="Pending Approval")  # Pending Approval, Completed, Executed, Dismissed
    draft_reply: Mapped[str] = mapped_column(Text, nullable=True)
    extracted_data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


    user: Mapped["User"] = relationship(foreign_keys=[user_id])

