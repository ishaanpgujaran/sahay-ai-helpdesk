"""
services/ticket_service.py — Mock ticket creation service.
Generates INC-XXXX ticket IDs using an atomic SQLite counter.
"""

import sqlite3
import os
from services.storage import load_policy
from database.db import get_connection, insert_ticket

_BASE = os.path.dirname(os.path.dirname(__file__))
_COUNTER_DB = os.path.join(_BASE, "sahay.db")


def _next_ticket_id() -> str:
    """Generate the next sequential INC-XXXX ticket ID using the DB."""
    policy = load_policy()
    prefix = policy["ticket"].get("ticket_prefix", "INC")
    start = policy["ticket"].get("ticket_start_id", 1043)

    conn = get_connection()
    cursor = conn.cursor()

    # Create a counter table if it doesn't exist
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ticket_counter (
            id      INTEGER PRIMARY KEY CHECK (id = 1),
            next_id INTEGER NOT NULL
        )
    """)

    cursor.execute("SELECT next_id FROM ticket_counter WHERE id = 1")
    row = cursor.fetchone()

    if row is None:
        next_id = start
        cursor.execute(
            "INSERT INTO ticket_counter (id, next_id) VALUES (1, ?)",
            (start + 1,)
        )
    else:
        next_id = row["next_id"]
        cursor.execute(
            "UPDATE ticket_counter SET next_id = ? WHERE id = 1",
            (next_id + 1,)
        )

    conn.commit()
    conn.close()
    return f"{prefix}-{next_id}"


def create_ticket(
    employee: str,
    department: str,
    category: str | None,
    priority: str | None,
    summary: str,
) -> str:
    """
    Create a new support ticket and persist it.

    Returns:
        ticket_id (e.g. 'INC-1043')
    """
    ticket_id = _next_ticket_id()
    insert_ticket(
        ticket_id=ticket_id,
        employee=employee,
        department=department,
        category=category,
        priority=priority,
        summary=summary,
    )
    return ticket_id
