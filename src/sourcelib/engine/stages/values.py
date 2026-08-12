"""Coercions the stages share when turning extracted values into model fields."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from sourcelib.items import Row

__all__ = ["as_int", "as_strings", "extras", "text"]


def text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return " ".join(str(v) for v in value if v)
    return str(value)


def as_strings(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    stripped = str(value).strip()
    return [stripped] if stripped else []


def as_int(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def extras(row: Row | Mapping[str, Any], named: Collection[str]) -> dict[str, Any]:
    """Whatever a row carries beyond the fields the stage names.

    Accepts a plain mapping as well as a Row, because a hook returns dicts.
    """
    fields = row.fields if isinstance(row, Row) else row
    return {k: v for k, v in fields.items() if k not in named}
