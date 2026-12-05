"""Query-text helpers shared by search (``GET /v1/search``) and the free-text basket.

Kept apart from both so :mod:`app.services.search` can reuse the basket's word forms
(:mod:`app.services.basket_match`) without a circular import.
"""

from __future__ import annotations

MAX_TOKENS = 8
"""Tokens of a query that are matched; the rest are ignored."""


def like_escape(value: str) -> str:
    """Escape ``\\``, ``%`` and ``_`` for a ``LIKE ... ESCAPE '\\'`` pattern."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def normalize_query(q: str) -> str:
    """Collapse whitespace; the result is what is matched and ranked."""
    return " ".join(q.split())


__all__ = ["MAX_TOKENS", "like_escape", "normalize_query"]
