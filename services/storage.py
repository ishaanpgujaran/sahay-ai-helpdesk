"""
services/storage.py — JSON config and data loaders (cached at import time).
"""

import json
import os

_BASE = os.path.dirname(os.path.dirname(__file__))


def _load(relative_path: str) -> dict | list:
    full_path = os.path.join(_BASE, relative_path)
    with open(full_path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_categories() -> list[dict]:
    return _load("config/categories.json")["categories"]


def load_policy() -> dict:
    return _load("config/policy.json")


def load_knowledge_base() -> list[dict]:
    return _load("data/knowledge_base.json")["articles"]


def load_directory() -> list[dict]:
    return _load("data/directory.json")["employees"]


def get_employee(username: str) -> dict | None:
    for emp in load_directory():
        if emp["username"] == username:
            return emp
    return None


def get_kb_article(article_id: str) -> dict | None:
    for article in load_knowledge_base():
        if article["id"] == article_id:
            return article
    return None
