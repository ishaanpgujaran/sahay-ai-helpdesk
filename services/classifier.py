"""
services/classifier.py — Deterministic keyword-based issue classifier.
Maps an employee message to one of the allowed categories.
"""

from services.storage import load_categories, load_policy


# Minimum number of keyword matches required to classify into a category.
# Prevents weak single-keyword overlaps from misclassifying messages.
_MIN_MATCHES = 2

def classify(message: str) -> tuple[str, str, float]:
    """
    Classify the message into a category.

    Returns:
        (category_id, category_label, confidence_score)
        confidence_score: 0.0 – 1.0 (naive: ratio of matched keywords)
    """
    categories = load_categories()
    text = message.lower()
    best_id = "other"
    best_label = "Other"
    best_score = 0.0
    best_matches = 0

    for cat in categories:
        if cat["id"] == "other":
            continue
        keywords = cat.get("keywords", [])
        if not keywords:
            continue
        matches = sum(1 for kw in keywords if kw in text)
        score = matches / len(keywords)
        # Require at least _MIN_MATCHES keyword hits to avoid weak overlaps
        if matches >= _MIN_MATCHES and score > best_score:
            best_score = score
            best_id = cat["id"]
            best_label = cat["label"]
            best_matches = matches

    # If no category met the minimum threshold, check if at least 1 strong
    # keyword hit uniquely identifies the category (e.g. very specific terms)
    if best_id == "other":
        for cat in categories:
            if cat["id"] == "other":
                continue
            keywords = cat.get("keywords", [])
            strong_keywords = [kw for kw in keywords if len(kw.split()) >= 2 or len(kw) >= 8]
            matches = sum(1 for kw in strong_keywords if kw in text)
            if matches >= 1:
                score = matches / max(len(keywords), 1)
                if score > best_score:
                    best_score = score
                    best_id = cat["id"]
                    best_label = cat["label"]

    # Ensure "other" always has a floor confidence for display purposes
    if best_id == "other":
        best_score = 0.1

    return best_id, best_label, round(best_score, 3)
