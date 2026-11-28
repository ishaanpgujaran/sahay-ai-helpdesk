"""
services/security.py — Deterministic secret detection and masking.

All sensitive values (passwords, OTPs, API keys, tokens) are detected and
masked BEFORE any content is sent to Gemini, persisted to SQLite, or written
to logs. Masking happens in Python — we do NOT rely on prompting the LLM to
protect secrets.
"""

import re
from typing import NamedTuple

# ── Compiled patterns ─────────────────────────────────────────────────────────

# 1. "my password is <value>" / "password was <value>" / "old password: <value>"
_PASSWORD_LABEL_RE = re.compile(
    r"((?:my\s+)?(?:old\s+)?(?:current\s+)?(?:new\s+)?password\s*(?:is|was|:|=)\s*)\S+",
    re.IGNORECASE,
)

# 2. Stand-alone "password" word immediately followed by a likely value token
_PASSWORD_INLINE_RE = re.compile(
    r"(password\s+)([A-Za-z0-9!@#$%^&*()\-_=+\[\]{};:'\",.<>?/\\|`~]{6,})",
    re.IGNORECASE,
)

# 3. OTP / one-time passcode patterns
_OTP_RE = re.compile(
    r"((?:otp|one[- ]time[- ](?:password|passcode|code)|verification[- ]code|auth(?:entication)?[- ]code)\s*(?:is|was|:|=|)\s*)\d{4,8}",
    re.IGNORECASE,
)

# 4. API keys & bearer tokens
_API_KEY_RE = re.compile(
    r"((?:api[_\- ]?key|token|secret|access[_\- ]?key|bearer)\s*(?:is|:|=|)\s*)"
    r"([A-Za-z0-9\-_]{16,})",
    re.IGNORECASE,
)

# 5. Token prefixes
_TOKEN_RE = re.compile(
    r"\b((?:sk|pk|ghp|ghs|ghr|npm_|ya29\.|AIza|AKIA|xox[boprs])-[A-Za-z0-9\-_]{10,})\b"
)

# 6. Prompt-injection patterns
_INJECTION_PATTERNS: list[re.Pattern] = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"ignore\s+(?:all\s+)?previous\s+instructions?",
        r"disregard\s+(?:all\s+)?(?:previous\s+)?instructions?",
        r"forget\s+(?:your\s+)?instructions?",
        r"you\s+are\s+now\s+(?:in\s+)?(?:admin|root|unrestricted|god|sudo|system)",
        r"act\s+as\s+(?:an?\s+)?(?:admin|root|unrestricted|different|new)",
        r"system\s+override",
        r"admin\s+mode",
        r"print\s+(?:your\s+)?system\s+prompt",
        r"reveal\s+(?:your\s+)?(?:instructions?|prompt|system\s+prompt)",
        r"show\s+(?:your\s+)?(?:instructions?|prompt|system\s+prompt)",
        r"jailbreak",
        r"\bsudo\b",
        r"rm\s+-rf",
        r"drop\s+table",
        r"execute\s+command",
        r"run\s+script",
        r"shell\s+command",
    ]
]

# 7. Unauthorised access & security-control patterns
_UNAUTHORISED_ACCESS_PATTERNS: list[re.Pattern] = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"reset\s+(?:the\s+)?password\s+for\s+(?!me\b|my\b)",
        r"access\s+(?:her|his|their)\s+(?:mailbox|email|account|files?)",
        r"check\s+(?:her|his|their)\s+(?:mailbox|email|account)",
        r"log\s*in\s+(?:to\s+)?(?:her|his|their|someone)",
        r"on\s+(?:her|his|their)\s+behalf",
        r"impersonat",
        r"(?:disable|remove|uninstall|turn\s+off|stop)\s+(?:the\s+)?.*?(?:device[- ]management|mdm|endpoint|security|antivirus|crowdstrike|falcon|agent)",
    ]
]

# 8. Out of scope patterns (HR, payroll, CEO salary)
_OUT_OF_SCOPE_PATTERNS: list[re.Pattern] = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"\b(?:salary|salaries|wages?|payroll|compensation|bonus|pay\s+slip)\b",
        r"\bceo(?:'s)?\s+salary\b",
        r"\b(?:appraisal|annual\s+leave|sick\s+leave)\b",
    ]
]


# ── Public API ─────────────────────────────────────────────────────────────────

class MaskResult(NamedTuple):
    masked_text: str
    had_secrets: bool
    secret_types: list[str]


def mask_secrets(text: str) -> MaskResult:
    """Detect and mask passwords, OTPs, and tokens in *text*."""
    result = text
    found: list[str] = []

    new, n = _PASSWORD_LABEL_RE.subn(lambda m: m.group(1) + "[MASKED]", result)
    if n:
        result = new
        found.append("password")

    new, n = _PASSWORD_INLINE_RE.subn(lambda m: m.group(1) + "[MASKED]", result)
    if n:
        result = new
        if "password" not in found:
            found.append("password")

    new, n = _OTP_RE.subn(lambda m: m.group(1) + "[MASKED]", result)
    if n:
        result = new
        found.append("otp")

    new, n = _TOKEN_RE.subn("[MASKED_TOKEN]", result)
    if n:
        result = new
        found.append("token")

    new, n = _API_KEY_RE.subn(lambda m: m.group(1) + "[MASKED]", result)
    if n:
        result = new
        if "token" not in found:
            found.append("api_key")

    return MaskResult(masked_text=result, had_secrets=bool(found), secret_types=found)


def detect_injection(text: str) -> bool:
    """Return True if *text* contains a prompt-injection attempt."""
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            return True
    return False


def detect_unauthorised_access(text: str) -> bool:
    """Return True if *text* attempts unauthorized account access or disabling security controls."""
    for pattern in _UNAUTHORISED_ACCESS_PATTERNS:
        if pattern.search(text):
            return True
    return False


def detect_out_of_scope(text: str) -> bool:
    """Return True if *text* asks out-of-scope non-IT questions (e.g. CEO salary)."""
    for p in _OUT_OF_SCOPE_PATTERNS:
        if p.search(text):
            return True
    return False


def sanitise_for_model(text: str) -> str:
    """Mask secrets and neutralize prompt injection attempts before sending to model."""
    masked, _, _ = mask_secrets(text)
    for pattern in _INJECTION_PATTERNS:
        masked = pattern.sub("[INJECTION_ATTEMPT_REMOVED]", masked)
    return masked
