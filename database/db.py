"""
database/db.py — SQLite persistence layer for Sahay.
Initializes the database on first run and provides CRUD helpers.
"""

import sqlite3
import os
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "sahay.db")
DB_PATH = os.path.normpath(DB_PATH)


def get_connection() -> sqlite3.Connection:
    """Return a connection with row_factory set to sqlite3.Row."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create tables if they do not already exist."""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.executescript("""
        CREATE TABLE IF NOT EXISTS conversations (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id  TEXT NOT NULL,
            employee    TEXT NOT NULL,
            department  TEXT NOT NULL DEFAULT '',
            message     TEXT NOT NULL,
            category    TEXT,
            priority    TEXT,
            outcome     TEXT NOT NULL,
            kb_article  TEXT,
            ticket_id   TEXT,
            explanation TEXT,
            response    TEXT,
            created_at  TEXT NOT NULL
        );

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

    conn.commit()
    conn.close()


def insert_conversation(
    session_id: str,
    employee: str,
    department: str,
    message: str,
    category: str | None,
    priority: str | None,
    outcome: str,
    kb_article: str | None,
    ticket_id: str | None,
    explanation: str,
    response: str,
) -> int:
    """Insert a conversation record and return the new row id."""
    conn = get_connection()
    cursor = conn.cursor()
    now = datetime.now().isoformat()
    cursor.execute(
        """
        INSERT INTO conversations
            (session_id, employee, department, message, category, priority,
             outcome, kb_article, ticket_id, explanation, response, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session_id, employee, department, message, category, priority,
            outcome, kb_article, ticket_id, explanation, response, now,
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
    category: str | None,
    priority: str | None,
    summary: str,
) -> None:
    """Insert a new ticket record."""
    conn = get_connection()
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


def get_all_conversations() -> list[dict]:
    """Return all conversation rows as a list of dicts, newest first."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM conversations ORDER BY created_at DESC")
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows


def get_conversation_stats() -> dict:
    """Return aggregate counts for the dashboard."""
    conn = get_connection()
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
