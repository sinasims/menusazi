"""Normalisation helpers for the free-text list fields on Product.

`tags` and `allergens` are JSONField lists, but over time they have also held
plain strings, Python list literals ("['محبوب']") and even nested versions of
those ("[\"['محبوب']\"]").  Everything entering or leaving those fields goes
through `normalize_terms` so the same value never gets quoted twice.
"""
import ast
import re

_SEPARATOR = re.compile(r'[,،]')  # ASCII comma and Persian comma


def normalize_terms(value):
    """Return a clean ``list[str]`` from any legacy representation.

    Accepts a list/tuple/set, a comma-separated string, a JSON/Python list
    literal string, or a nested combination of those.  Quotes and extra
    whitespace around individual terms are removed; empty terms are dropped.
    """
    if value is None:
        return []

    if isinstance(value, (list, tuple, set)):
        result = []
        for item in value:
            result.extend(normalize_terms(item))
        return result

    text = str(value).strip()
    if not text:
        return []

    # Legacy rows may contain a list literal *as a string*.  Parse it safely
    # (ast.literal_eval never executes code) and flatten the result.
    if text.startswith('[') and text.endswith(']'):
        try:
            parsed = ast.literal_eval(text)
        except (ValueError, SyntaxError):
            parsed = None
        if isinstance(parsed, (list, tuple, set)):
            return normalize_terms(parsed)

    result = []
    for part in _SEPARATOR.split(text):
        term = part.strip().strip('"').strip("'").strip()
        if term:
            result.append(term)
    return result


def terms_to_text(value):
    """Comma-separated text for a form input, from any legacy representation."""
    return ', '.join(normalize_terms(value))
