"""
ROSE Proactive Rule Engine - Manages user-defined proactive rules.

Stores rules like:
- "Watch Gmail for 'NBTL' keyword and call me"
- "Send location to brother on WhatsApp when I say emergency"

Rules are stored in SQLite and evaluated when notifications arrive.
"""
import json
import uuid
import sqlite3
from datetime import datetime
from typing import Any
from pathlib import Path
from loguru import logger

DB_PATH = Path(__file__).parent.parent.parent / "rose_proactive.db"


def _get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _ensure_column(conn, table: str, column: str, ddl: str) -> None:
    """Add a column to an existing table if it's missing (idempotent migration)."""
    cursor = conn.cursor()
    cursor.execute(f"PRAGMA table_info({table})")
    cols = {row[1] for row in cursor.fetchall()}
    if column not in cols:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")
        conn.commit()


def init_db():
    """Initialize proactive rules database."""
    conn = _get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS proactive_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            rule_name TEXT,
            intent_type TEXT NOT NULL,
            trigger_type TEXT,
            trigger_app TEXT,
            trigger_keyword TEXT,
            trigger_condition TEXT,
            action_type TEXT NOT NULL,
            action_contact TEXT,
            action_phone TEXT,
            action_message TEXT,
            action_tts_message TEXT,
            permissions_needed TEXT,
            channel_preference TEXT,
            repeat_interval INTEGER,
            one_shot INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1,
            last_triggered TEXT,
            trigger_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS proactive_action_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rule_id INTEGER,
            user_id TEXT NOT NULL,
            action_type TEXT NOT NULL,
            action_result TEXT,
            error_message TEXT,
            execution_time TEXT DEFAULT CURRENT_TIMESTAMP,
            details TEXT,
            FOREIGN KEY (rule_id) REFERENCES proactive_rules(id) ON DELETE SET NULL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS proactive_permissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            permission_type TEXT NOT NULL,
            granted INTEGER DEFAULT 0,
            granted_at TEXT,
            expires_at TEXT,
            is_active INTEGER DEFAULT 1
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS ix_rules_user_id ON proactive_rules(user_id)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS ix_rules_active ON proactive_rules(user_id, is_active)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS ix_logs_rule_id ON proactive_action_logs(rule_id)
    """)

    # --- Schema migration: add any columns introduced after the table was first created ---
    _ensure_column(conn, "proactive_rules", "action_phone", "action_phone TEXT")
    _ensure_column(conn, "proactive_rules", "action_tts_message", "action_tts_message TEXT")
    _ensure_column(conn, "proactive_rules", "rule_name", "rule_name TEXT")
    _ensure_column(conn, "proactive_rules", "channel_preference", "channel_preference TEXT")
    _ensure_column(conn, "proactive_rules", "repeat_interval", "repeat_interval INTEGER")
    _ensure_column(conn, "proactive_rules", "one_shot", "one_shot INTEGER DEFAULT 0")
    _ensure_column(conn, "proactive_rules", "trigger_app", "trigger_app TEXT")
    _ensure_column(conn, "proactive_rules", "trigger_keyword", "trigger_keyword TEXT")
    _ensure_column(conn, "proactive_rules", "trigger_condition", "trigger_condition TEXT")

    conn.commit()
    conn.close()
    logger.info("[PROACTIVE] Database initialized")


class ProactiveRule:
    def __init__(self, row: sqlite3.Row):
        self.id = row["id"]
        self.user_id = row["user_id"]
        self.rule_name = row["rule_name"]
        self.intent_type = row["intent_type"]
        self.trigger_type = row["trigger_type"]
        self.trigger_app = row["trigger_app"]
        self.trigger_keyword = row["trigger_keyword"]
        self.trigger_condition = json.loads(row["trigger_condition"]) if row["trigger_condition"] else None
        self.action_type = row["action_type"]
        self.action_contact = row["action_contact"]
        self.action_phone = row["action_phone"] if "action_phone" in row.keys() else None
        self.action_message = row["action_message"]
        self.action_tts_message = row["action_tts_message"] if "action_tts_message" in row.keys() else None
        self.permissions_needed = json.loads(row["permissions_needed"]) if row["permissions_needed"] else []
        
        # New fields (with fallbacks if columns missing or null)
        self.channel_preference = row["channel_preference"] if "channel_preference" in row.keys() else None
        self.repeat_interval = row["repeat_interval"] if "repeat_interval" in row.keys() else None
        self.one_shot = bool(row["one_shot"]) if "one_shot" in row.keys() and row["one_shot"] is not None else False
        
        self.is_active = bool(row["is_active"])
        self.last_triggered = row["last_triggered"]
        self.trigger_count = row["trigger_count"]
        self.created_at = row["created_at"]
        self.updated_at = row["updated_at"]

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "rule_name": self.rule_name,
            "intent_type": self.intent_type,
            "trigger": {
                "type": self.trigger_type,
                "app": self.trigger_app,
                "keyword": self.trigger_keyword,
                "condition": self.trigger_condition,
            },
            "action": {
                "type": self.action_type,
                "contact": self.action_contact,
                "phone": self.action_phone,
                "message": self.action_message,
                "tts_message": self.action_tts_message,
            },
            "permissions_needed": self.permissions_needed,
            "channel_preference": self.channel_preference,
            "repeat_interval": self.repeat_interval,
            "one_shot": self.one_shot,
            "is_active": self.is_active,
            "last_triggered": self.last_triggered,
            "trigger_count": self.trigger_count,
            "created_at": self.created_at,
        }


class RuleEngine:
    def __init__(self):
        init_db()

    def create_rule(
        self,
        user_id: str,
        intent_type: str,
        trigger: dict | None,
        action: dict,
        permissions_needed: list[str],
        rule_name: str | None = None,
        channel_preference: str | None = None,
        repeat_interval: int | None = None,
        one_shot: bool = False,
    ) -> int:
        """Create a new proactive rule. Returns rule ID."""
        conn = _get_connection()
        cursor = conn.cursor()

        trigger_type = trigger.get("type") if trigger else None
        trigger_app = trigger.get("app") if trigger else None
        trigger_keyword = trigger.get("keyword") if trigger else None
        trigger_condition = json.dumps(trigger) if trigger else None

        action_type = action.get("type")
        action_contact = action.get("contact")
        action_phone = action.get("phone")
        action_message = action.get("message")
        action_tts_message = action.get("tts_message")

        cursor.execute("""
            INSERT INTO proactive_rules
            (user_id, rule_name, intent_type, trigger_type, trigger_app, trigger_keyword,
             trigger_condition, action_type, action_contact, action_phone, action_message,
             action_tts_message, permissions_needed, channel_preference, repeat_interval, one_shot)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            user_id, rule_name, intent_type, trigger_type, trigger_app, trigger_keyword,
            trigger_condition, action_type, action_contact, action_phone, action_message,
            action_tts_message, json.dumps(permissions_needed), channel_preference,
            repeat_interval, int(one_shot)
        ))

        rule_id = cursor.lastrowid
        conn.commit()
        conn.close()
        logger.info(f"[PROACTIVE] Created rule {rule_id} for user {user_id}: {intent_type}")
        return rule_id

    def get_rule(self, rule_id: int) -> ProactiveRule | None:
        conn = _get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM proactive_rules WHERE id = ?", (rule_id,))
        row = cursor.fetchone()
        conn.close()
        return ProactiveRule(row) if row else None

    def get_user_rules(self, user_id: str, active_only: bool = True) -> list[ProactiveRule]:
        conn = _get_connection()
        cursor = conn.cursor()
        query = "SELECT * FROM proactive_rules WHERE user_id = ?"
        if active_only:
            query += " AND is_active = 1"
        query += " ORDER BY created_at DESC"
        cursor.execute(query, (user_id,))
        rows = cursor.fetchall()
        conn.close()
        return [ProactiveRule(row) for row in rows]

    def get_rules_for_notification(self, user_id: str, app: str) -> list[ProactiveRule]:
        """Get active rules that monitor a specific app's notifications."""
        conn = _get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM proactive_rules
            WHERE user_id = ? AND is_active = 1
            AND trigger_type = 'notification'
            AND (trigger_app = ? OR trigger_app = 'all')
            ORDER BY created_at DESC
        """, (user_id, app))
        rows = cursor.fetchall()
        conn.close()
        return [ProactiveRule(row) for row in rows]

    def update_rule(self, rule_id: int, updates: dict) -> bool:
        conn = _get_connection()
        cursor = conn.cursor()

        allowed_fields = {
            "rule_name", "is_active", "action_contact", "action_message",
            "action_tts_message", "trigger_keyword", "trigger_app",
        }

        set_clauses = []
        values = []
        for key, value in updates.items():
            if key in allowed_fields:
                if key == "is_active":
                    value = 1 if value else 0
                set_clauses.append(f"{key} = ?")
                values.append(value)

        if not set_clauses:
            return False

        set_clauses.append("updated_at = CURRENT_TIMESTAMP")
        values.append(rule_id)

        query = f"UPDATE proactive_rules SET {', '.join(set_clauses)} WHERE id = ?"
        cursor.execute(query, values)
        conn.commit()
        affected = cursor.rowcount
        conn.close()
        return affected > 0

    def delete_rule(self, rule_id: int) -> bool:
        conn = _get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM proactive_rules WHERE id = ?", (rule_id,))
        conn.commit()
        affected = cursor.rowcount
        conn.close()
        return affected > 0

    def trigger_rule(self, rule_id: int) -> dict:
        """Mark a rule as triggered, increment count, log action."""
        conn = _get_connection()
        cursor = conn.cursor()

        now = datetime.utcnow().isoformat()
        cursor.execute("""
            UPDATE proactive_rules
            SET last_triggered = ?, trigger_count = trigger_count + 1, updated_at = ?
            WHERE id = ?
        """, (now, now, rule_id))

        cursor.execute("SELECT * FROM proactive_rules WHERE id = ?", (rule_id,))
        row = cursor.fetchone()
        conn.commit()
        conn.close()

        if row:
            rule = ProactiveRule(row)
            logger.info(f"[PROACTIVE] Rule {rule_id} triggered: {rule.intent_type}")
            return rule.to_dict()
        return {}

    def log_action(
        self,
        rule_id: int | None,
        user_id: str,
        action_type: str,
        result: str,
        error: str | None = None,
        details: dict | None = None,
    ):
        conn = _get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO proactive_action_logs
            (rule_id, user_id, action_type, action_result, error_message, details)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (rule_id, user_id, action_type, result, error, json.dumps(details) if details else None))
        conn.commit()
        conn.close()

    def get_action_logs(self, user_id: str, limit: int = 50) -> list[dict]:
        conn = _get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM proactive_action_logs
            WHERE user_id = ?
            ORDER BY execution_time DESC
            LIMIT ?
        """, (user_id, limit))
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def check_keyword_match(self, rule: ProactiveRule, title: str, text: str) -> bool:
        """Check if notification text matches rule's keyword."""
        if not rule.trigger_keyword:
            return True
        combined = f"{title} {text}".lower()
        return rule.trigger_keyword.lower() in combined

    def set_permission(self, user_id: str, permission_type: str, granted: bool) -> bool:
        conn = _get_connection()
        cursor = conn.cursor()
        now = datetime.utcnow().isoformat()
        cursor.execute("""
            INSERT OR REPLACE INTO proactive_permissions
            (user_id, permission_type, granted, granted_at, is_active)
            VALUES (?, ?, ?, ?, ?)
        """, (user_id, permission_type, 1 if granted else 0, now, 1 if granted else 0))
        conn.commit()
        conn.close()
        logger.info(f"[PROACTIVE] Permission {permission_type} = {granted} for user {user_id}")
        return True

    def get_permissions(self, user_id: str) -> dict[str, bool]:
        conn = _get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT permission_type, granted FROM proactive_permissions
            WHERE user_id = ? AND is_active = 1
        """, (user_id,))
        rows = cursor.fetchall()
        conn.close()
        return {row["permission_type"]: bool(row["granted"]) for row in rows}


_proactive_engine: RuleEngine | None = None


def get_rule_engine() -> RuleEngine:
    global _proactive_engine
    if _proactive_engine is None:
        _proactive_engine = RuleEngine()
    return _proactive_engine
