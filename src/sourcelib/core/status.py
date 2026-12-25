"""Whether a novel is still going, read from whatever words a site uses (section 7.4)."""

from __future__ import annotations

import re
import unicodedata

__all__ = ["STATUSES", "WORDS", "parse_status"]

#: The words of section 7.4, by the value they stand for.
WORDS: dict[str, tuple[str, ...]] = {
    "ongoing": (
        "ongoing",
        "on going",
        "on-going",
        "in progress",
        "releasing",
        "publishing",
        "active",
        "en curso",
        "em andamento",
        "en cours",
        "berjalan",
        "devam ediyor",
        "đang tiến hành",
        "đang ra",
        "в процессе",
        "продолжается",
        "активен",
        "连载",
        "連載",
        "연재",
    ),
    "completed": (
        "completed",
        "complete",
        "finished",
        "ended",
        "completado",
        "finalizado",
        "completo",
        "concluído",
        "terminé",
        "tamat",
        "tamamlandı",
        "hoàn thành",
        "завершен",
        "завершён",
        "завершено",
        "完结",
        "完結",
        "已完成",
        "完本",
        "완결",
    ),
    "hiatus": (
        "hiatus",
        "on hold",
        "on-hold",
        "paused",
        "pausado",
        "en pause",
        "tạm ngưng",
        "заморожен",
        "приостановлен",
        "休刊",
        "휴재",
    ),
    "cancelled": (
        "cancelled",
        "canceled",
        "dropped",
        "discontinued",
        "abandoned",
        "cancelado",
        "abandonné",
        "đã dừng",
        "заброшен",
    ),
}

STATUSES: tuple[str, ...] = tuple(WORDS)

_VALUES = {word: status for status, words in WORDS.items() for word in words}


def _pattern(word: str) -> str:
    # A script written without spaces has no word edges. Elsewhere only a letter extends a word,
    # because markup often leaves a count against it, as in "101Completed".
    spaced = word[0] < "\u3000"
    return rf"(?<![^\W\d_]){re.escape(word)}(?![^\W\d_])" if spaced else re.escape(word)


_WORD = re.compile(
    "|".join(_pattern(word) for word in sorted(_VALUES, key=len, reverse=True)), re.IGNORECASE
)


def parse_status(value: str) -> str | None:
    """The status *value* names first, or None where it names none."""
    # Vietnamese and Turkish pages often carry accents as separate characters.
    found = _WORD.search(" ".join(unicodedata.normalize("NFC", value).split()))
    return _VALUES.get(found.group().lower()) if found else None
