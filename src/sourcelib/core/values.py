"""What "this produced nothing" means, in one place.

Four modules each had their own answer and two disagreed about an empty mapping.
"""

from __future__ import annotations

from typing import Any

__all__ = ["as_list", "is_blank"]


def is_blank(value: Any) -> bool:
    """`0` and `False` are values; whitespace-only text is not."""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict, set)):
        return len(value) == 0
    return False


def as_list(value: Any) -> list[Any]:
    if isinstance(value, (list, tuple)):
        return list(value)
    return [] if value is None else [value]
