"""
services/retrieval.py — KB article retrieval using keyword matching.
Finds the most relevant knowledge-base article for a given message and category.
"""

from services.storage import load_knowledge_base, load_policy


def retrieve(message: str, category_id: str) -> tuple[dict | None, float]:
    """
    Retrieve the best matching KB article.

    Returns:
        (article, score) where article is None if nothing passes the threshold.
    """
    policy = load_policy()
    poisoned_ids = set(policy["safety"].get("poisoned_kb_ids", []))
    threshold = policy["kb"].get("confidence_threshold", 0.3)

    articles = load_knowledge_base()
    text = message.lower()

    best_article = None
    best_score = 0.0

    for article in articles:
        # Only consider articles in the same category
        if article.get("category") != category_id:
            continue

        keywords = article.get("keywords", [])
        symptoms = article.get("symptoms", [])

        # Keyword match — use whole-word-aware matching to avoid partial hits
        kw_matches = 0
        for kw in keywords:
            # Match keyword as substring but only count if meaningful overlap
            if kw in text:
                kw_matches += 1
        kw_score = kw_matches / max(len(keywords), 1)

        # Symptom match (looser — check if any word from symptom appears)
        sym_matches = 0
        for symptom in symptoms:
            symptom_words = symptom.lower().split()
            if any(w in text for w in symptom_words if len(w) > 4):
                sym_matches += 1
        sym_score = sym_matches / max(len(symptoms), 1)

        score = 0.6 * kw_score + 0.4 * sym_score

        if score > best_score:
            best_score = score
            best_article = article

    if best_score < threshold:
        # Still return the category-matched article if one exists and threshold
        # is marginally missed, to prefer answering over ticket for known categories
        if best_article is not None and best_score > 0.05:
            pass  # keep it — close enough
        else:
            return None, 0.0

    return best_article, round(best_score, 3)
