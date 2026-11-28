"""
services/classifier.py — Deterministic keyword-based issue classifier.
Maps an employee message to one of the allowed categories.
"""

from services.storage import load_categories


def classify(message: str) -> tuple[str, str, float]:
    """
    Classify the message into an allowed category.

    Returns:
        (category_id, category_label, confidence_score)
    """
    categories = load_categories()
    text = message.lower()

    # Specific anchor keywords that strongly signal a single category
    _ANCHOR_MAP = {
        "teams": "collaboration_teams",
        "vpn": "network_vpn",
        "outlook": "email_outlook",
        "printer": "printing",
        "print": "printing",
        "password": "account_password",
        "locked": "account_password",
        "spill": "hardware_damage",
        "spilled": "hardware_damage",
        "coffee": "hardware_damage",
        "damage": "hardware_damage",
        "flickering": "hardware_damage",
        "software": "software_request",
        "license": "software_request",
    }

    # First check multi-keyword overlap across categories
    best_id = "other"
    best_label = "Other"
    best_score = 0.0

    for cat in categories:
        if cat["id"] == "other":
            continue
        keywords = cat.get("keywords", [])
        if not keywords:
            continue
        matches = sum(1 for kw in keywords if kw in text)
        score = matches / max(len(keywords), 1)
        if matches >= 2 and score > best_score:
            best_score = score
            best_id = cat["id"]
            best_label = cat["label"]

    # If no 2-match category found, check specific anchor keywords
    if best_id == "other":
        for word, cat_id in _ANCHOR_MAP.items():
            if word in text:
                for cat in categories:
                    if cat["id"] == cat_id:
                        return cat["id"], cat["label"], 0.75

    # Check 1-match strong keywords
    if best_id == "other":
        for cat in categories:
            if cat["id"] == "other":
                continue
            keywords = cat.get("keywords", [])
            for kw in keywords:
                if (len(kw.split()) >= 2 or len(kw) >= 7) and kw in text:
                    return cat["id"], cat["label"], 0.65

    if best_id == "other":
        best_score = 0.1

    return best_id, best_label, round(best_score, 3)
