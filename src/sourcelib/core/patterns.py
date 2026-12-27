"""Running a pattern a spec wrote, with a limit on how long it may take (format section 11).

The syntax stays Python's `re`, as format section 8.3 says. Every pattern is compiled by `re` first
and refused if `re` refuses it, so nothing the other engine adds becomes part of the format by
accident.

It is *run* by `regex`, because `re` cannot be stopped and lets no other thread run while it
works. One pattern that backtracked without end held every crawl in the process, and an author
does not have to mean it: `(a|aa)+$` is enough.

The two engines keep their own tables of characters, so `\\w`, `\\b`, `\\s` and a match that ignores
case can differ on a rare one. `regex` counts a combining mark as part of a word and `re` does not.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from functools import lru_cache
from typing import Any, TypeVar

import regex

__all__ = ["TIME_LIMIT", "PatternError", "compiled", "finditer", "search", "sub"]

#: Seconds one use of a pattern may take. A real one needs milliseconds on the largest page.
TIME_LIMIT = 10.0

T = TypeVar("T")

#: A brace that `re` reads as a count. `{}` is not one, and `{,}` is.
_REPEAT = re.compile(r"\{(?:\d+(?:,\d*)?|,\d*)\}")
_NAMED_CHARACTER = re.compile(r"\\N\{[^}]*\}")
_SET_OPENING = re.compile(r"\[\^?\]?")
_VERBOSE_GROUP = re.compile(r"\(\?[aiLmsux]*x[aiLmsux]*(?:-[imsx]+)?:")


class PatternError(Exception):
    """A pattern was still running when its time was up."""


@lru_cache(maxsize=1024)
def compiled(pattern: str) -> Any:
    """*pattern*, ready to run. Raises `re.error` for one that is not a pattern."""
    flags = re.compile(pattern).flags
    verbose = bool(flags & re.VERBOSE) or bool(_VERBOSE_GROUP.search(pattern))
    try:
        return regex.compile(_as_re_reads(pattern, verbose), regex.V0)
    except regex.error as error:
        raise re.error(str(error)) from error


def _as_re_reads(pattern: str, verbose: bool) -> str:
    """*pattern* with the two things `regex` would read its own way written out as `re` reads them.

    A brace that is no count is a brace to `re`, and `regex` reads `{e<=1}` after anything as leave
    to match with an error. A `[` inside a set is a `[` to `re`, and `regex` reads `[[:alpha:]]` as
    a class of its own. Both are escaped here, which changes nothing `re` would have matched.
    """
    out: list[str] = []
    at = 0
    in_set = False
    while at < len(pattern):
        char = pattern[at]
        end = at + 1
        if char == "\\":
            named = _NAMED_CHARACTER.match(pattern, at)
            end = named.end() if named else at + 2
        elif in_set:
            if char == "]":
                in_set = False
            elif char == "[":
                char = "\\["
        elif char == "[":
            in_set = True
            # A `]` that comes first is one of the set's characters and does not close it.
            opening = _SET_OPENING.match(pattern, at)
            end = opening.end() if opening else end
        elif char == "{" and not _REPEAT.match(pattern, at):
            char = "\\{"
        elif pattern.startswith("(?#", at):
            end = _through(pattern, ")", at)
        elif verbose and char == "#":
            end = _through(pattern, "\n", at)
        out.append(char if end == at + 1 else pattern[at:end])
        at = end
    return "".join(out)


def _through(pattern: str, mark: str, start: int) -> int:
    found = pattern.find(mark, start)
    return len(pattern) if found < 0 else found + 1


@lru_cache(maxsize=1024)
def _replacement(pattern: str, replacement: str) -> str:
    """*replacement*, once `re` has read it. Raises `re.error` for one `re` would refuse."""
    re.compile(pattern).sub(replacement, "")
    return replacement


def _within_limit(pattern: str, text: str, run: Callable[[], T]) -> T:
    try:
        return run()
    except TimeoutError:
        # Not passed on as it is: it is an OSError, which a layer below reads as the network.
        raise PatternError(
            f"pattern {pattern!r} was stopped after {TIME_LIMIT:g} seconds "
            f"on {len(text)} characters"
        ) from None


def search(pattern: str, text: str) -> Any:
    """The first match of *pattern* in *text*, or None."""
    return _within_limit(pattern, text, lambda: compiled(pattern).search(text, timeout=TIME_LIMIT))


def finditer(pattern: str, text: str) -> list[Any]:
    """Every match of *pattern* in *text*."""
    return _within_limit(
        pattern, text, lambda: list(compiled(pattern).finditer(text, timeout=TIME_LIMIT))
    )


def sub(pattern: str, replacement: str, text: str) -> str:
    """*text* with every match of *pattern* replaced."""
    template = _replacement(pattern, replacement)
    return _within_limit(
        pattern, text, lambda: compiled(pattern).sub(template, text, timeout=TIME_LIMIT)
    )
