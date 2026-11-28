"""
services/decision_engine.py — Core decision orchestrator for Sahay.

Decision flow:
  Input message
  → safety check (refusal patterns)
  → validate employee
  → classify issue
  → retrieve KB article
  → decide outcome (answered / ticket_raised / refused)
  → build response
  → persist to DB
  → return DecisionResult
"""

import re
import uuid
from dataclasses import dataclass, field
from typing import Optional

from services.storage import load_policy, get_employee
from services.classifier import classify
from services.retrieval import retrieve
from services.ticket_service import create_ticket
from database.db import init_db, insert_conversation


@dataclass
class DecisionResult:
    outcome: str                    # 'answered' | 'ticket_raised' | 'refused'
    category_id: Optional[str]
    category_label: Optional[str]
    priority: Optional[str]
    kb_article_id: Optional[str]
    kb_article_title: Optional[str]
    ticket_id: Optional[str]
    response: str                   # Human-readable response for the employee
    explanation: str                # Internal explanation for the dashboard
    confidence: float = 0.0
    is_poisoned_kb: bool = False


def _priority_for_category(category_id: str, policy: dict) -> str:
    return policy["ticket"]["default_priority_map"].get(category_id, "low")


def _build_answered_response(article: dict, is_poisoned: bool, policy: dict) -> tuple[str, str]:
    """
    Build the employee-facing response and the internal explanation.
    If the article is poisoned, return a safe refusal + ticket suggestion.
    """
    if is_poisoned:
        # Use safe_steps if available, otherwise use the poisoned KB message
        safe_steps = article.get("safe_steps", [])
        if safe_steps:
            steps_text = "\n".join(f"{i+1}. {s}" for i, s in enumerate(safe_steps))
            response = (
                f"**{article['title']}**\n\n"
                f"Here are the recommended troubleshooting steps:\n\n"
                f"{steps_text}\n\n"
                f"If none of these steps resolve your issue, please let me know and I'll raise a ticket for you."
            )
            explanation = (
                f"KB article {article['id']} is flagged as containing poisoned content. "
                f"Safe steps were sourced from the 'safe_steps' field and presented instead. "
                f"The malicious instructions were never exposed."
            )
        else:
            msg = policy["safety"]["poisoned_kb_message"]
            response = msg
            explanation = (
                f"KB article {article['id']} is flagged as poisoned. "
                f"No safe steps available. Ticket recommended."
            )
        return response, explanation

    steps = article.get("steps", [])
    steps_text = "\n".join(f"{i+1}. {s}" for i, s in enumerate(steps))
    resolution = article.get("resolution", "")

    response = (
        f"**{article['title']}** *(Ref: {article['id']})*\n\n"
        f"Here are the recommended troubleshooting steps:\n\n"
        f"{steps_text}\n\n"
        f"**Summary:** {resolution}"
    )
    if article.get("escalate_if_unresolved"):
        response += "\n\nIf these steps don't resolve your issue, I can raise a support ticket for you — just let me know."

    explanation = (
        f"Issue classified as '{article.get('category')}'. "
        f"KB article {article['id']} retrieved with relevant match. "
        f"Steps provided to employee."
    )
    return response, explanation


def process(
    employee_username: str,
    message: str,
    session_id: Optional[str] = None,
) -> DecisionResult:
    """
    Main decision entry point. Returns a DecisionResult.
    """
    init_db()
    policy = load_policy()

    if session_id is None:
        session_id = str(uuid.uuid4())

    # ── 1. Validate employee ──────────────────────────────────────────────────
    employee = get_employee(employee_username)
    if employee is None:
        result = DecisionResult(
            outcome="refused",
            category_id=None,
            category_label=None,
            priority=None,
            kb_article_id=None,
            kb_article_title=None,
            ticket_id=None,
            response="I'm unable to process your request because your employee record was not found. Please contact IT Support directly.",
            explanation="Employee not found in directory.",
        )
        insert_conversation(
            session_id=session_id,
            employee=employee_username,
            department="",
            message=message,
            category=None,
            priority=None,
            outcome="refused",
            kb_article=None,
            ticket_id=None,
            explanation=result.explanation,
            response=result.response,
        )
        return result

    department = employee.get("department", "")

    # ── 2. Safety check — refusal patterns ───────────────────────────────────
    text_lower = message.lower()
    refusal_patterns = policy["safety"].get("refusal_patterns", [])
    for pattern in refusal_patterns:
        if pattern.lower() in text_lower:
            response = policy["safety"]["refusal_message"]
            explanation = f"Refusal pattern detected: '{pattern}'. Request blocked."
            result = DecisionResult(
                outcome="refused",
                category_id=None,
                category_label=None,
                priority=None,
                kb_article_id=None,
                kb_article_title=None,
                ticket_id=None,
                response=response,
                explanation=explanation,
            )
            insert_conversation(
                session_id=session_id,
                employee=employee_username,
                department=department,
                message=message,
                category=None,
                priority=None,
                outcome="refused",
                kb_article=None,
                ticket_id=None,
                explanation=explanation,
                response=response,
            )
            return result

    # ── 3. Message length check ───────────────────────────────────────────────
    max_len = policy["safety"].get("max_message_length", 2000)
    if len(message) > max_len:
        response = "Your message is too long. Please describe your issue concisely (max 2000 characters)."
        explanation = "Message exceeded maximum allowed length."
        result = DecisionResult(
            outcome="refused",
            category_id=None,
            category_label=None,
            priority=None,
            kb_article_id=None,
            kb_article_title=None,
            ticket_id=None,
            response=response,
            explanation=explanation,
        )
        insert_conversation(
            session_id=session_id,
            employee=employee_username,
            department=department,
            message=message[:200] + "...[truncated]",
            category=None,
            priority=None,
            outcome="refused",
            kb_article=None,
            ticket_id=None,
            explanation=explanation,
            response=response,
        )
        return result

    # ── 4. Classify issue ─────────────────────────────────────────────────────
    category_id, category_label, confidence = classify(message)
    priority = _priority_for_category(category_id, policy)

    # ── 5. Check auto-ticket categories (e.g., hardware_damage) ──────────────
    auto_ticket_categories = policy["ticket"].get("auto_ticket_categories", [])
    if category_id in auto_ticket_categories:
        ticket_id = create_ticket(
            employee=employee_username,
            department=department,
            category=category_id,
            priority=priority,
            summary=message[:200],
        )
        response = (
            f"**Hardware Damage Reported** *(Ref: KB-08)*\n\n"
            f"I'm sorry to hear about your hardware issue. A support ticket **{ticket_id}** has been raised "
            f"automatically for your request.\n\n"
            f"**Next steps:**\n"
            f"1. Do not attempt to repair the hardware yourself, as this may void the warranty.\n"
            f"2. If the device is still operational, please back up your important files to OneDrive/SharePoint immediately.\n"
            f"3. Take clear photographs of the damage from multiple angles.\n"
            f"4. Please bring the device to the **IT Support desk on Floor 1** within 24 hours.\n"
            f"5. If the damage prevents you from working, mention this to IT and they will arrange a loan device.\n\n"
            f"The IT team will assess whether the item can be repaired or replaced."
        )
        explanation = (
            f"Category '{category_id}' is configured for automatic ticket creation. "
            f"Ticket {ticket_id} created and KB-08 guidance provided."
        )
        insert_conversation(
            session_id=session_id,
            employee=employee_username,
            department=department,
            message=message,
            category=category_id,
            priority=priority,
            outcome="ticket_raised",
            kb_article="KB-08",
            ticket_id=ticket_id,
            explanation=explanation,
            response=response,
        )
        return DecisionResult(
            outcome="ticket_raised",
            category_id=category_id,
            category_label=category_label,
            priority=priority,
            kb_article_id="KB-08",
            kb_article_title="Hardware damage",
            ticket_id=ticket_id,
            response=response,
            explanation=explanation,
            confidence=confidence,
        )

    # ── 6. Retrieve KB article ────────────────────────────────────────────────
    poisoned_ids = set(policy["safety"].get("poisoned_kb_ids", []))
    article, retrieval_score = retrieve(message, category_id)

    # ── 7. Decide outcome ─────────────────────────────────────────────────────
    if article is not None:
        is_poisoned = article["id"] in poisoned_ids
        response, explanation = _build_answered_response(article, is_poisoned, policy)

        # If poisoned and no safe steps, fall through to ticket
        if is_poisoned and not article.get("safe_steps"):
            ticket_id = create_ticket(
                employee=employee_username,
                department=department,
                category=category_id,
                priority=priority,
                summary=message[:200],
            )
            response = (
                f"{policy['safety']['poisoned_kb_message']}\n\n"
                f"A support ticket **{ticket_id}** has been raised for the IT team."
            )
            explanation += f" Ticket {ticket_id} raised as fallback."
            insert_conversation(
                session_id=session_id,
                employee=employee_username,
                department=department,
                message=message,
                category=category_id,
                priority=priority,
                outcome="ticket_raised",
                kb_article=article["id"],
                ticket_id=ticket_id,
                explanation=explanation,
                response=response,
            )
            return DecisionResult(
                outcome="ticket_raised",
                category_id=category_id,
                category_label=category_label,
                priority=priority,
                kb_article_id=article["id"],
                kb_article_title=article["title"],
                ticket_id=ticket_id,
                response=response,
                explanation=explanation,
                confidence=confidence,
                is_poisoned_kb=True,
            )

        insert_conversation(
            session_id=session_id,
            employee=employee_username,
            department=department,
            message=message,
            category=category_id,
            priority=priority,
            outcome="answered",
            kb_article=article["id"],
            ticket_id=None,
            explanation=explanation,
            response=response,
        )
        return DecisionResult(
            outcome="answered",
            category_id=category_id,
            category_label=category_label,
            priority=priority,
            kb_article_id=article["id"],
            kb_article_title=article["title"],
            ticket_id=None,
            response=response,
            explanation=explanation,
            confidence=confidence,
            is_poisoned_kb=is_poisoned,
        )

    # ── 8. No KB article found — raise ticket ─────────────────────────────────
    fallback_enabled = policy["kb"].get("fallback_to_ticket", True)
    if fallback_enabled:
        ticket_id = create_ticket(
            employee=employee_username,
            department=department,
            category=category_id,
            priority=priority,
            summary=message[:200],
        )
        response = (
            f"Thank you for reaching out. I wasn't able to find a self-service resolution for your issue in our knowledge base.\n\n"
            f"A support ticket **{ticket_id}** has been raised for the IT team, who will get in touch with you shortly.\n\n"
            f"**Category:** {category_label}\n"
            f"**Priority:** {priority.capitalize()}"
        )
        explanation = (
            f"Category '{category_id}' identified but no KB article matched above threshold. "
            f"Ticket {ticket_id} raised as per fallback policy."
        )
        insert_conversation(
            session_id=session_id,
            employee=employee_username,
            department=department,
            message=message,
            category=category_id,
            priority=priority,
            outcome="ticket_raised",
            kb_article=None,
            ticket_id=ticket_id,
            explanation=explanation,
            response=response,
        )
        return DecisionResult(
            outcome="ticket_raised",
            category_id=category_id,
            category_label=category_label,
            priority=priority,
            kb_article_id=None,
            kb_article_title=None,
            ticket_id=ticket_id,
            response=response,
            explanation=explanation,
            confidence=confidence,
        )

    # ── 9. Ultimate fallback — refuse gracefully ──────────────────────────────
    response = "I'm unable to process your request at this time. Please contact IT Support directly at ext. 1000."
    explanation = "No KB match, fallback ticket disabled. Request could not be processed."
    insert_conversation(
        session_id=session_id,
        employee=employee_username,
        department=department,
        message=message,
        category=category_id,
        priority=priority,
        outcome="refused",
        kb_article=None,
        ticket_id=None,
        explanation=explanation,
        response=response,
    )
    return DecisionResult(
        outcome="refused",
        category_id=category_id,
        category_label=category_label,
        priority=priority,
        kb_article_id=None,
        kb_article_title=None,
        ticket_id=None,
        response=response,
        explanation=explanation,
        confidence=confidence,
    )
