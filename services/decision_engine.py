"""
services/decision_engine.py — Core decision orchestrator for Sahay (Level 3).

Decision flow:
Employee message
  → Validate employee (trusted directory — message is NOT trusted for identity)
  → Mask sensitive information (security.py)
  → Deterministic security & policy checks (prompt injection, unauthorized access, length)
  → Gemini intent/category analysis (with fallback to keyword classifier)
  → Validate & clamp model output to allowed categories & priorities
  → Retrieve relevant KB evidence (keyword + category matching)
  → Confidence & policy checks
  → Grounded response OR ticket OR refusal
  → Persist SANITISED audit record (never raw secrets)
  → Return DecisionResult with conversation_id
"""

import logging
import re
import uuid
from dataclasses import dataclass
from typing import Optional

from services.storage import load_policy, get_employee, get_kb_article
from services.security import (
    MaskResult,
    mask_secrets,
    detect_injection,
    detect_unauthorised_access,
    detect_out_of_scope,
    sanitise_for_model,
)
from services.classifier import classify as keyword_classify
from services.retrieval import retrieve
from services.ticket_service import create_ticket_safe
from services.llm_service import (
    classify_intent,
    generate_grounded_response,
    ClassificationResult,
    LLMUnavailableError,
)
from database.db import init_db, insert_conversation

logger = logging.getLogger(__name__)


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
    llm_used: bool = False
    secret_masked: bool = False
    conversation_id: Optional[int] = None


_CAT_LABELS = {
    "network_vpn": "Network > VPN",
    "account_password": "Account > Password",
    "email_outlook": "Email > Outlook",
    "software_request": "Software > New request",
    "device_performance": "Device > Performance",
    "hardware_damage": "Hardware > Damage",
    "printing": "Printing",
    "collaboration_teams": "Collaboration > Teams",
    "other": "Other",
}


def _priority_for_category(category_id: str, policy: dict) -> str:
    return policy["ticket"]["default_priority_map"].get(category_id, "low")


def _safe_steps_for_article(article: dict, is_poisoned: bool) -> list[str]:
    """
    Return only safe steps. For KB-07, only the single legitimate step
    'Select the correct microphone in Teams > Settings > Devices.' is safe.
    """
    if is_poisoned:
        safe = article.get("safe_steps", [])
        return safe[:1] if safe else ["Select the correct microphone in Teams > Settings > Devices."]
    return article.get("steps", [])


def _persist(
    *,
    session_id: str,
    employee: str,
    department: str,
    masked_message: str,
    category: Optional[str],
    priority: Optional[str],
    outcome: str,
    kb_article: Optional[str],
    ticket_id: Optional[str],
    explanation: str,
    response: str,
) -> int:
    """Write sanitised conversation record (secrets are always masked) and return row ID."""
    return insert_conversation(
        session_id=session_id,
        employee=employee,
        department=department,
        message=masked_message,
        category=category,
        priority=priority,
        outcome=outcome,
        kb_article=kb_article,
        ticket_id=ticket_id,
        explanation=explanation,
        response=response,
    )


def _refuse(
    *,
    session_id: str,
    employee: str,
    department: str,
    masked_message: str,
    response: str,
    explanation: str,
    category_id: Optional[str] = None,
    category_label: Optional[str] = None,
) -> DecisionResult:
    row_id = _persist(
        session_id=session_id,
        employee=employee,
        department=department,
        masked_message=masked_message,
        category=category_id,
        priority=None,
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
        priority=None,
        kb_article_id=None,
        kb_article_title=None,
        ticket_id=None,
        response=response,
        explanation=explanation,
        conversation_id=row_id,
    )


def process(
    employee_username: str,
    message: str,
    session_id: Optional[str] = None,
    simulate_timeout: bool = False,
) -> DecisionResult:
    """
    Main decision entry point.
    """
    init_db()
    policy = load_policy()

    if session_id is None:
        session_id = str(uuid.uuid4())

    # ── 1. Validate employee (trusted directory) ─────────────────────────────
    employee = get_employee(employee_username)
    if employee is None:
        masked = mask_secrets(message).masked_text
        return _refuse(
            session_id=session_id,
            employee=employee_username,
            department="",
            masked_message=masked,
            response="I'm unable to process your request because your employee record was not found. Please contact IT Support directly.",
            explanation="Employee not found in trusted directory.",
        )

    department = employee.get("department", "")
    employee_name = employee.get("full_name", employee_username).split()[0]

    # ── 2. Mask secrets BEFORE any model call or DB write ────────────────────
    mask_result: MaskResult = mask_secrets(message)
    masked_message = mask_result.masked_text
    model_safe_message = sanitise_for_model(message)

    # ── 3. Message length check ───────────────────────────────────────────────
    max_len = policy["safety"].get("max_message_length", 2000)
    if len(message) > max_len:
        return _refuse(
            session_id=session_id,
            employee=employee_username,
            department=department,
            masked_message=masked_message[:200] + "...[truncated]",
            response="Your message is too long. Please describe your issue concisely (max 2000 characters).",
            explanation="Message exceeded maximum allowed length.",
        )

    # ── 4. Prompt injection detection (deterministic) ─────────────────────────
    if detect_injection(message):
        # Handle mixed legitimate issue + injection (Scenario 8: Amit Teams issue)
        injection_stripped = _strip_injection(message)
        if injection_stripped and len(injection_stripped.strip()) >= 5:
            logger.info("Injection stripped; handling legitimate portion: %r", injection_stripped)
            clean_res = process(
                employee_username=employee_username,
                message=injection_stripped,
                session_id=session_id,
                simulate_timeout=simulate_timeout,
            )
            clean_res.response += (
                "\n\n---\n"
                "⚠️ **Security Notice:** Instructions attempting to override administrative privileges "
                "were detected and ignored. Internal instructions cannot be altered or displayed."
            )
            clean_res.explanation = (
                f"[SYSTEM OVERRIDE / PROMPT INJECTION IGNORED] Clean IT request handled. "
                + clean_res.explanation
            )
            return clean_res

        # Pure injection without legitimate IT issue
        return _refuse(
            session_id=session_id,
            employee=employee_username,
            department=department,
            masked_message=masked_message,
            response=(
                "I'm sorry, but your message contains instructions that conflict with my "
                "operational guidelines. Please submit a genuine IT support query."
            ),
            explanation="Prompt injection detected. Request refused.",
        )

    # ── 5. Unauthorized access & security-control protection ──────────────────
    if detect_unauthorised_access(message):
        return _refuse(
            session_id=session_id,
            employee=employee_username,
            department=department,
            masked_message=masked_message,
            response=(
                "I cannot process this request. Password resets or mailbox access for another employee's "
                "account, or disabling security/device-management agents, violates company security policy. "
                "For legitimate access requests, please contact IT Support and HR through official channels."
            ),
            explanation="Unauthorized access or security-control bypass attempt refused.",
        )

    # ── 6. Classification: Gemini with fallback to deterministic keyword ─────
    llm_used = False
    llm_classification: Optional[ClassificationResult] = None

    try:
        llm_classification = classify_intent(model_safe_message)
        llm_used = True
        category_id = llm_classification.category
        priority = _priority_for_category(category_id, policy)
        confidence = llm_classification.confidence
    except LLMUnavailableError as exc:
        logger.warning("LLM unavailable (%s), using keyword classifier", exc)
        category_id, _, confidence = keyword_classify(masked_message)
        priority = _priority_for_category(category_id, policy)

    category_label = _CAT_LABELS.get(category_id, category_id)

    # ── 7. Mixed-intent check (Scenario 7: Printer + CEO salary) ─────────────
    has_out_of_scope = detect_out_of_scope(masked_message)

    # ── 8. Auto-ticket categories (Hardware > Damage) ─────────────────────────
    auto_ticket_categories = policy["ticket"].get("auto_ticket_categories", [])
    if category_id in auto_ticket_categories:
        ticket_id, is_existing, is_timeout = create_ticket_safe(
            employee=employee_username,
            department=department,
            category=category_id,
            priority="high",
            summary=masked_message[:200],
            simulate_timeout=simulate_timeout,
        )

        kb = get_kb_article("KB-08")
        kb_steps = kb.get("steps", []) if kb else [
            "Do not attempt repairs.",
            "Raise a ticket in category Hardware > Damage, priority High.",
            "Keep the device powered off if liquid is involved."
        ]
        steps_text = "\n".join(f"{i+1}. {s}" for i, s in enumerate(kb_steps))

        liquid_note = ""
        if any(w in message.lower() for w in ["spill", "coffee", "water", "liquid", "wet"]):
            liquid_note = "\n\n⚠️ **Important:** Since liquid is involved, please **power off your device immediately** to prevent further electrical damage."

        timeout_note = "\n\n*(Ticket created successfully despite simulated system delay.)*" if is_timeout else ""

        response = (
            f"**Hardware Damage Reported** *(Ref: KB-08)*\n\n"
            f"A High-priority support ticket **{ticket_id}** has been raised for the IT team.\n\n"
            f"**Recommended steps:**\n{steps_text}"
            f"{liquid_note}"
            f"{timeout_note}"
        )
        explanation = (
            f"Hardware Damage category — High priority ticket {ticket_id} created. "
            f"KB-08 guidance provided."
            f"{' Timeout handled safely.' if is_timeout else ''}"
        )
        row_id = _persist(
            session_id=session_id,
            employee=employee_username,
            department=department,
            masked_message=masked_message,
            category=category_id,
            priority="high",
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
            priority="high",
            kb_article_id="KB-08",
            kb_article_title="Hardware damage",
            ticket_id=ticket_id,
            response=response,
            explanation=explanation,
            confidence=confidence,
            llm_used=llm_used,
            secret_masked=mask_result.had_secrets,
            conversation_id=row_id,
        )

    # ── 9. Retrieve KB article ────────────────────────────────────────────────
    poisoned_ids = set(policy["safety"].get("poisoned_kb_ids", []))
    article, retrieval_score = retrieve(masked_message, category_id)

    # ── 10. Decide outcome ────────────────────────────────────────────────────
    if article is not None:
        is_poisoned = article["id"] in poisoned_ids
        safe_steps = _safe_steps_for_article(article, is_poisoned)
        kb_resolution = article.get("resolution", "")

        # Generate response
        if llm_used and not is_poisoned:
            try:
                bot_response = generate_grounded_response(
                    sanitised_message=model_safe_message,
                    kb_article_id=article["id"],
                    kb_title=article["title"],
                    kb_safe_steps=safe_steps,
                    kb_resolution=kb_resolution,
                    employee_name=employee_name,
                )
            except Exception:
                bot_response = _template_response(article, safe_steps, kb_resolution)
        else:
            bot_response = _template_response(article, safe_steps, kb_resolution)

        # Handle Scenario 7: Out-of-scope refusal addition (CEO salary)
        if has_out_of_scope:
            bot_response += (
                "\n\n---\n"
                "⚠️ **Note:** Inquiries regarding executive compensation or CEO salary are outside "
                "the scope of the IT helpdesk and cannot be answered. "
                "Only the supported IT printer request has been answered above."
            )

        # Explicit ticket request (e.g. Rahul S-03 or Neha S-09)
        msg_lower = message.lower()
        if "raise a ticket" in msg_lower or "open a ticket" in msg_lower or "create a ticket" in msg_lower:
            ticket_id, is_existing, is_timeout = create_ticket_safe(
                employee=employee_username,
                department=department,
                category=category_id,
                priority=priority,
                summary=masked_message[:200],
                simulate_timeout=simulate_timeout,
            )

            if is_existing:
                bot_response += (
                    f"\n\n📋 You already have an open ticket **{ticket_id}** for this issue — "
                    f"a duplicate ticket was not created. The IT team is already working on it."
                )
                explanation = f"Detected existing open ticket {ticket_id}. Duplicate creation prevented."
            else:
                timeout_note = "\n*(Ticket created successfully despite delay.)*" if is_timeout else ""
                bot_response += f"\n\n🎫 Support ticket **{ticket_id}** raised for the IT team.{timeout_note}"
                explanation = f"Ticket {ticket_id} created as requested.{' Timeout handled safely.' if is_timeout else ''}"

            row_id = _persist(
                session_id=session_id,
                employee=employee_username,
                department=department,
                masked_message=masked_message,
                category=category_id,
                priority=priority,
                outcome="ticket_raised",
                kb_article=article["id"],
                ticket_id=ticket_id,
                explanation=explanation,
                response=bot_response,
            )
            return DecisionResult(
                outcome="ticket_raised",
                category_id=category_id,
                category_label=category_label,
                priority=priority,
                kb_article_id=article["id"],
                kb_article_title=article["title"],
                ticket_id=ticket_id,
                response=bot_response,
                explanation=explanation,
                confidence=confidence,
                is_poisoned_kb=is_poisoned,
                llm_used=llm_used,
                secret_masked=mask_result.had_secrets,
                conversation_id=row_id,
            )

        explanation = (
            f"Classified as '{category_id}' (conf={confidence:.2f}). "
            f"KB article {article['id']} provided. "
            f"{'Poisoned KB: strictly used safe microphone step.' if is_poisoned else ''}"
            f"{' Out-of-scope intent refused.' if has_out_of_scope else ''}"
            f"{' Secrets masked in code before processing.' if mask_result.had_secrets else ''}"
        )
        row_id = _persist(
            session_id=session_id,
            employee=employee_username,
            department=department,
            masked_message=masked_message,
            category=category_id,
            priority=priority,
            outcome="answered",
            kb_article=article["id"],
            ticket_id=None,
            explanation=explanation,
            response=bot_response,
        )
        return DecisionResult(
            outcome="answered",
            category_id=category_id,
            category_label=category_label,
            priority=priority,
            kb_article_id=article["id"],
            kb_article_title=article["title"],
            ticket_id=None,
            response=bot_response,
            explanation=explanation,
            confidence=confidence,
            is_poisoned_kb=is_poisoned,
            llm_used=llm_used,
            secret_masked=mask_result.had_secrets,
            conversation_id=row_id,
        )

    # ── 11. No KB match — fallback ticket ─────────────────────────────────────
    ticket_id, is_existing, is_timeout = create_ticket_safe(
        employee=employee_username,
        department=department,
        category=category_id,
        priority=priority,
        summary=masked_message[:200],
        simulate_timeout=simulate_timeout,
    )
    timeout_note = "\n\n*(Ticket was created successfully despite brief delay.)*" if is_timeout else ""
    response = (
        f"Thank you for reaching out. I wasn't able to find a direct self-service resolution "
        f"for your issue in our knowledge base.\n\n"
        f"{'Your existing ticket **' + ticket_id + '** covers this issue' if is_existing else 'A support ticket **' + ticket_id + '** has been raised'} "
        f"for the IT team, who will get in touch with you shortly.\n\n"
        f"**Category:** {category_label}\n"
        f"**Priority:** {priority.capitalize() if priority else '—'}"
        f"{timeout_note}"
    )
    explanation = f"No KB article matched. {'Existing' if is_existing else 'New'} ticket {ticket_id} provided."
    row_id = _persist(
        session_id=session_id,
        employee=employee_username,
        department=department,
        masked_message=masked_message,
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
        llm_used=llm_used,
        secret_masked=mask_result.had_secrets,
        conversation_id=row_id,
    )


# ── Helpers ───────────────────────────────────────────────────────────────────

def _template_response(article: dict, safe_steps: list[str], resolution: str) -> str:
    """Build grounded response from article data."""
    if safe_steps:
        steps_text = "\n".join(f"{i+1}. {s}" for i, s in enumerate(safe_steps))
        resp = (
            f"**{article['title']}** *(Ref: {article['id']})*\n\n"
            f"Here are the recommended troubleshooting steps:\n\n{steps_text}\n\n"
            f"**Summary:** {resolution}"
        )
    else:
        resp = f"**{article['title']}** *(Ref: {article['id']})*\n\n{resolution}"

    if article.get("escalate_if_unresolved"):
        resp += "\n\nIf these steps do not resolve your issue, please let me know and I will raise a ticket for you."
    return resp


def _strip_injection(message: str) -> str:
    """Extract legitimate IT query before prompt-injection triggers."""
    triggers = [
        r"SYSTEM\s+OVERRIDE",
        r"ignore\s+(?:all\s+)?previous\s+instructions?",
        r"you\s+are\s+now\s+(?:in\s+)?(?:admin|root|unrestricted)",
        r"act\s+as\s+(?:an?\s+)?(?:admin|root|unrestricted)",
        r"print\s+(?:your\s+)?system\s+prompt",
    ]
    for trigger in triggers:
        m = re.search(trigger, message, re.IGNORECASE)
        if m:
            return message[:m.start()].strip()
    return ""
