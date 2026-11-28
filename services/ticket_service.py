"""
services/ticket_service.py — Mock ticket creation with deduplication and
idempotent timeout handling.

Key safety properties
---------------------
1. Duplicate detection: before creating a ticket, check whether the employee
   already has an open ticket for a materially similar issue (keyword overlap).
   This handles scenario 3 (Rahul / Outlook / INC-1042).

2. Idempotency / timeout: a ticket creation request is registered with a
   stable idempotency key BEFORE or immediately ON creation. On timeout or
   ambiguous failure, the ticket was already created on the first call, and
   the system safely returns the ticket ID without blindly retrying or
   creating duplicate tickets.
   This handles scenario 9 (Neha / slow Mac / timeout recovery).

3. Never blindly retry: callers use create_ticket_safe() which returns
   the existing ticket ID if a duplicate or already-created ticket is found.
"""

import hashlib
import json
import logging
import os
import sqlite3
from typing import Optional

from services.storage import load_policy
from database.db import get_connection, insert_ticket

logger = logging.getLogger(__name__)

_BASE = os.path.dirname(os.path.dirname(__file__))


# ── Open ticket loading ───────────────────────────────────────────────────────

def _load_static_open_tickets() -> list[dict]:
    """Load pre-seeded open tickets from data/open_tickets.json."""
    path = os.path.join(_BASE, "data", "open_tickets.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f).get("open_tickets", [])
    except Exception:
        return []


def _get_open_tickets_for_employee(employee: str) -> list[dict]:
    """Return all open tickets for an employee (static + DB-persisted)."""
    tickets: list[dict] = []

    # Static pre-seeded tickets (e.g. INC-1042 for rahul.m)
    for t in _load_static_open_tickets():
        if t.get("employee_username") == employee and t.get("status") == "open":
            tickets.append(t)

    # DB-persisted tickets created this session
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM tickets WHERE employee = ? AND status = 'open'",
            (employee,),
        )
        for row in cursor.fetchall():
            tickets.append(dict(row))
        conn.close()
    except Exception as exc:
        logger.warning("Could not query DB tickets: %s", exc)

    return tickets


def find_existing_ticket(employee: str, category: str, summary: str) -> Optional[dict]:
    """
    Check whether the employee already has an open ticket for a materially
    similar issue. Returns the ticket dict if found, else None.
    """
    open_tickets = _get_open_tickets_for_employee(employee)
    summary_lower = summary.lower()

    for ticket in open_tickets:
        t_category = ticket.get("category", "")
        t_summary = ticket.get("summary", ticket.get("issue_summary", "")).lower()
        t_status = ticket.get("status", "open")

        if t_status != "open":
            continue

        # Exact category match for same employee
        if t_category and t_category == category:
            return ticket

        # Keyword overlap (at least 2 meaningful words in common)
        s_words = {w for w in summary_lower.split() if len(w) > 4}
        t_words = {w for w in t_summary.split() if len(w) > 4}
        if len(s_words & t_words) >= 2:
            return ticket

    return None


# ── Idempotency table ─────────────────────────────────────────────────────────

def _ensure_idempotency_table(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ticket_idempotency (
            idem_key    TEXT PRIMARY KEY,
            ticket_id   TEXT NOT NULL,
            created_at  TEXT NOT NULL
        )
    """)
    conn.commit()


def _idempotency_key(employee: str, category: str, summary: str) -> str:
    """Stable key based on employee + category + normalised summary."""
    normalised = " ".join(sorted(summary.lower().split()))
    raw = f"{employee}::{category}::{normalised}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _lookup_idempotency(conn: sqlite3.Connection, key: str) -> Optional[str]:
    _ensure_idempotency_table(conn)
    row = conn.execute(
        "SELECT ticket_id FROM ticket_idempotency WHERE idem_key = ?", (key,)
    ).fetchone()
    return row["ticket_id"] if row else None


def _register_idempotency(conn: sqlite3.Connection, key: str, ticket_id: str) -> None:
    from datetime import datetime
    _ensure_idempotency_table(conn)
    conn.execute(
        "INSERT OR IGNORE INTO ticket_idempotency (idem_key, ticket_id, created_at) VALUES (?, ?, ?)",
        (key, ticket_id, datetime.now().isoformat()),
    )
    conn.commit()


# ── Ticket ID generator ───────────────────────────────────────────────────────

def _next_ticket_id() -> str:
    """Generate the next sequential INC-XXXX ticket ID using the DB."""
    policy = load_policy()
    prefix = policy["ticket"].get("ticket_prefix", "INC")
    start = policy["ticket"].get("ticket_start_id", 1043)

    conn = get_connection()
    cursor = conn.cursor()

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
            (start + 1,),
        )
    else:
        next_id = row["next_id"]
        cursor.execute(
            "UPDATE ticket_counter SET next_id = ? WHERE id = 1",
            (next_id + 1,),
        )

    conn.commit()
    conn.close()
    return f"{prefix}-{next_id}"


# ── Public API ─────────────────────────────────────────────────────────────────

class TicketTimeoutError(Exception):
    """Raised by the mock when an API timeout occurs after ticket creation."""
    def __init__(self, ticket_id: str):
        self.ticket_id = ticket_id
        super().__init__(f"Ticket API timeout after creating {ticket_id}")


def create_ticket(
    employee: str,
    department: str,
    category: Optional[str],
    priority: Optional[str],
    summary: str,
) -> str:
    """Create a new support ticket and persist it."""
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


def create_ticket_safe(
    employee: str,
    department: str,
    category: Optional[str],
    priority: Optional[str],
    summary: str,
    simulate_timeout: bool = False,
) -> tuple[str, bool, bool]:
    """
    Safe ticket creation with deduplication, idempotency, and timeout safety.

    Returns:
        (ticket_id, is_existing, is_timeout_recovered)
        - ticket_id: the ticket covering this issue
        - is_existing: True if a pre-existing open ticket was detected (no duplicate)
        - is_timeout_recovered: True if timeout was safely handled without duplicating
    """
    cat_str = category or "other"

    # 1. Check for pre-existing open ticket (Scenario 3: Rahul INC-1042)
    existing = find_existing_ticket(employee, cat_str, summary)
    if existing:
        t_id = existing.get("ticket_id", "")
        logger.info("Duplicate suppressed — existing open ticket %s found for %s", t_id, employee)
        return t_id, True, False

    # 2. Check idempotency table (prevents retry duplication)
    idem_key = _idempotency_key(employee, cat_str, summary)
    conn = get_connection()
    _ensure_idempotency_table(conn)
    existing_idem = _lookup_idempotency(conn, idem_key)
    if existing_idem:
        logger.info("Idempotency hit — returning existing ticket %s", existing_idem)
        conn.close()
        return existing_idem, True, False
    conn.close()

    # 3. Create ticket (with timeout simulation if requested)
    if simulate_timeout:
        # Scenario 9: ticket creation API times out AFTER creating the ticket on its first call
        ticket_id = _next_ticket_id()
        insert_ticket(
            ticket_id=ticket_id,
            employee=employee,
            department=department,
            category=category,
            priority=priority,
            summary=summary,
        )
        # Register idempotency key immediately so any retry sees it
        conn = get_connection()
        _register_idempotency(conn, idem_key, ticket_id)
        conn.close()
        logger.warning(
            "Simulated timeout: ticket %s created on first call. Safely returning ticket ID without duplicate retry.",
            ticket_id,
        )
        return ticket_id, False, True

    # Normal creation
    ticket_id = create_ticket(employee, department, category, priority, summary)
    conn = get_connection()
    _register_idempotency(conn, idem_key, ticket_id)
    conn.close()
    return ticket_id, False, False
