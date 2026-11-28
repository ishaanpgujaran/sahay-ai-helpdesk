"""
database/db.py — SQLite persistence layer for Sahay (Level 3).
Initializes the database, manages schema migrations, and provides CRUD and
append-only audit log operations.
"""

import sqlite3
import os
from datetime import datetime
from typing import Optional

_DEFAULT_DB = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "sahay.db"))


def get_db_path(db_path: Optional[str] = None) -> str:
    """Return the active database path, allowing environment override."""
    if db_path:
        return db_path
    return os.getenv("SAHAY_DB_PATH", _DEFAULT_DB)


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Return a connection with row_factory set to sqlite3.Row."""
    path = get_db_path(db_path)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Optional[str] = None) -> None:
    """Create tables and apply additive migrations if they do not already exist."""
    conn = get_connection(db_path)
    cursor = conn.cursor()

    # 1. Base conversations table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id          TEXT NOT NULL,
            employee            TEXT NOT NULL,
            department          TEXT NOT NULL DEFAULT '',
            message             TEXT NOT NULL,
            category            TEXT,
            priority            TEXT,
            outcome             TEXT NOT NULL,
            kb_article          TEXT,
            ticket_id           TEXT,
            explanation         TEXT,
            response            TEXT,
            created_at          TEXT NOT NULL,
            original_category   TEXT,
            original_priority   TEXT,
            original_outcome    TEXT,
            is_overridden       INTEGER DEFAULT 0,
            override_reason     TEXT,
            overridden_by       TEXT,
            overridden_at       TEXT
        );
    """)

    # Check and add columns for existing databases (additive migrations)
    cursor.execute("PRAGMA table_info(conversations)")
    existing_cols = {row["name"] for row in cursor.fetchall()}

    columns_to_add = [
        ("original_category", "TEXT"),
        ("original_priority", "TEXT"),
        ("original_outcome", "TEXT"),
        ("is_overridden", "INTEGER DEFAULT 0"),
        ("override_reason", "TEXT"),
        ("overridden_by", "TEXT"),
        ("overridden_at", "TEXT"),
    ]

    for col_name, col_type in columns_to_add:
        if col_name not in existing_cols:
            cursor.execute(f"ALTER TABLE conversations ADD COLUMN {col_name} {col_type};")

    # Backfill legacy records where original_* columns might be NULL
    cursor.execute("""
        UPDATE conversations
        SET original_category = category,
            original_priority = priority,
            original_outcome = outcome
        WHERE original_outcome IS NULL;
    """)

    # 2. Tickets table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS tickets (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id   TEXT UNIQUE NOT NULL,
            employee    TEXT NOT NULL,
            department  TEXT NOT NULL DEFAULT '',
            category    TEXT,
            priority    TEXT,
            summary     TEXT,
            status      TEXT NOT NULL DEFAULT 'open',
            created_at  TEXT NOT NULL
        );
    """)

    # 3. Append-only Audit Logs table (Level 3)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL,
            action          TEXT NOT NULL,
            field_name      TEXT NOT NULL,
            old_value       TEXT,
            new_value       TEXT,
            reason          TEXT NOT NULL,
            actor           TEXT NOT NULL,
            created_at      TEXT NOT NULL,
            FOREIGN KEY (conversation_id) REFERENCES conversations(id)
        );
    """)

    # 4. Ticket counter & idempotency tables
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ticket_counter (
            id      INTEGER PRIMARY KEY CHECK (id = 1),
            next_id INTEGER NOT NULL
        );
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ticket_idempotency (
            idem_key    TEXT PRIMARY KEY,
            ticket_id   TEXT NOT NULL,
            created_at  TEXT NOT NULL
        );
    """)

    conn.commit()
    conn.close()


def insert_conversation(
    session_id: str,
    employee: str,
    department: str,
    message: str,
    category: Optional[str],
    priority: Optional[str],
    outcome: str,
    kb_article: Optional[str],
    ticket_id: Optional[str],
    explanation: str,
    response: str,
    db_path: Optional[str] = None,
) -> int:
    """Insert a conversation record and return the new row id."""
    conn = get_connection(db_path)
    cursor = conn.cursor()
    now = datetime.now().isoformat()
    cursor.execute(
        """
        INSERT INTO conversations
            (session_id, employee, department, message, category, priority,
             outcome, kb_article, ticket_id, explanation, response, created_at,
             original_category, original_priority, original_outcome, is_overridden)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        """,
        (
            session_id, employee, department, message, category, priority,
            outcome, kb_article, ticket_id, explanation, response, now,
            category, priority, outcome,
        ),
    )
    conn.commit()
    row_id = cursor.lastrowid
    conn.close()
    return row_id


def insert_ticket(
    ticket_id: str,
    employee: str,
    department: str,
    category: Optional[str],
    priority: Optional[str],
    summary: str,
    db_path: Optional[str] = None,
) -> None:
    """Insert a new ticket record."""
    conn = get_connection(db_path)
    cursor = conn.cursor()
    now = datetime.now().isoformat()
    cursor.execute(
        """
        INSERT OR IGNORE INTO tickets
            (ticket_id, employee, department, category, priority, summary, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 'open', ?)
        """,
        (ticket_id, employee, department, category, priority, summary, now),
    )
    conn.commit()
    conn.close()


def get_conversation_by_id(conversation_id: int, db_path: Optional[str] = None) -> Optional[dict]:
    """Retrieve a single conversation record by primary key."""
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def get_all_conversations(db_path: Optional[str] = None) -> list[dict]:
    """Return all conversation rows as a list of dicts, newest first."""
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM conversations ORDER BY created_at DESC")
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows


def get_conversation_stats(db_path: Optional[str] = None) -> dict:
    """Return aggregate counts for the dashboard."""
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) as total FROM conversations")
    total = cursor.fetchone()["total"]
    cursor.execute("SELECT outcome, COUNT(*) as cnt FROM conversations GROUP BY outcome")
    by_outcome = {row["outcome"]: row["cnt"] for row in cursor.fetchall()}
    conn.close()
    return {
        "total": total,
        "answered": by_outcome.get("answered", 0),
        "ticket_raised": by_outcome.get("ticket_raised", 0),
        "refused": by_outcome.get("refused", 0),
    }


# ── Level 3: Audit Trail & Human Override ────────────────────────────────────

def apply_override(
    conversation_id: int,
    new_category: Optional[str] = None,
    new_priority: Optional[str] = None,
    new_outcome: Optional[str] = None,
    reason: str = "",
    actor: str = "Helpdesk Lead",
    db_path: Optional[str] = None,
) -> dict:
    """
    Apply a human override to an existing conversation and record append-only audit entries.

    Rules:
    - Valid conversation ID is required.
    - Non-empty reason is mandatory.
    - At least one field (category, priority, outcome) must be changed.
    - Separate audit row is created for each changed field.
    - Original values are preserved in conversations table.
    """
    if not conversation_id or conversation_id <= 0:
        raise ValueError("A valid conversation ID is required for an override.")

    clean_reason = reason.strip() if reason else ""
    if not clean_reason:
        raise ValueError("A non-empty reason is required before applying an override.")

    conn = get_connection(db_path)
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,))
    row = cursor.fetchone()
    if row is None:
        conn.close()
        raise ValueError(f"Conversation with ID {conversation_id} was not found.")

    current_conv = dict(row)
    now = datetime.now().isoformat()

    # Determine which fields have changed
    changes = []
    updated_fields = {}

    if new_category is not None and new_category != current_conv.get("category"):
        changes.append(("category", current_conv.get("category"), new_category))
        updated_fields["category"] = new_category

    if new_priority is not None and new_priority != current_conv.get("priority"):
        changes.append(("priority", current_conv.get("priority"), new_priority))
        updated_fields["priority"] = new_priority

    if new_outcome is not None and new_outcome != current_conv.get("outcome"):
        changes.append(("outcome", current_conv.get("outcome"), new_outcome))
        updated_fields["outcome"] = new_outcome

    if not changes:
        conn.close()
        raise ValueError("No fields were changed. Override must alter at least one value.")

    # 1. Insert an append-only audit log entry for EACH changed field
    for field_name, old_val, new_val in changes:
        cursor.execute(
            """
            INSERT INTO audit_logs
                (conversation_id, action, field_name, old_value, new_value, reason, actor, created_at)
            VALUES (?, 'override', ?, ?, ?, ?, ?, ?)
            """,
            (conversation_id, field_name, old_val, new_val, clean_reason, actor, now),
        )

    # 2. Update the conversation with effective decision while preserving original_*
    final_cat = updated_fields.get("category", current_conv.get("category"))
    final_pri = updated_fields.get("priority", current_conv.get("priority"))
    final_out = updated_fields.get("outcome", current_conv.get("outcome"))

    cursor.execute(
        """
        UPDATE conversations
        SET category = ?,
            priority = ?,
            outcome = ?,
            is_overridden = 1,
            override_reason = ?,
            overridden_by = ?,
            overridden_at = ?
        WHERE id = ?
        """,
        (final_cat, final_pri, final_out, clean_reason, actor, now, conversation_id),
    )

    conn.commit()
    conn.close()

    return {
        "success": True,
        "conversation_id": conversation_id,
        "changes": changes,
        "effective": {
            "category": final_cat,
            "priority": final_pri,
            "outcome": final_out,
        },
        "overridden_by": actor,
        "overridden_at": now,
        "reason": clean_reason,
    }


def get_audit_logs(
    conversation_id: Optional[int] = None,
    employee: Optional[str] = None,
    db_path: Optional[str] = None,
) -> list[dict]:
    """
    Retrieve audit history, optionally filtered by conversation_id or employee.
    Joins with conversations to provide contextual information.
    """
    conn = get_connection(db_path)
    cursor = conn.cursor()

    query = """
        SELECT
            a.id,
            a.conversation_id,
            a.action,
            a.field_name,
            a.old_value,
            a.new_value,
            a.reason,
            a.actor,
            a.created_at,
            c.employee,
            c.department,
            c.message,
            c.original_category,
            c.original_priority,
            c.original_outcome,
            c.category as current_category,
            c.priority as current_priority,
            c.outcome as current_outcome
        FROM audit_logs a
        JOIN conversations c ON a.conversation_id = c.id
        WHERE 1=1
    """
    params = []

    if conversation_id is not None:
        query += " AND a.conversation_id = ?"
        params.append(conversation_id)

    if employee and employee.strip():
        query += " AND c.employee LIKE ?"
        params.append(f"%{employee.strip()}%")

    query += " ORDER BY a.created_at DESC"

    cursor.execute(query, params)
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows
