"""What the fetch engine needs from an HTTP layer, and nothing more.

The stack sits behind a small structural type rather than being imported directly. That keeps
every layer above testable with no network, and it keeps ``lncrawl-scraper`` an optional extra
so validating a spec does not need a TLS impersonation library.

Two methods, because rendering a page in a browser and making a request are different enough
that a flag on one call would hide it: a render has no method, no body and no headers to send.

A fetcher whose requests can be cancelled may say so in `cancelled`, the errors it raises then. It
is read when it is there, since most fetchers have no such thing.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

__all__ = ["FetchError", "Fetched", "Fetcher", "NoSuchPage", "cancelled_by"]


class FetchError(Exception):
    """A request could not be made, or `page:` named a document not yet fetched."""


class NoSuchPage(FetchError):
    """What was asked has no such page, which is an answer and not a failure to get one.

    Its own class because a walk that goes on until a page runs dry ends here (format section
    6.9), and must not end at a page that was refused or never reached.
    """


class Fetched:
    """One response, reduced to what a spec can read."""

    __slots__ = ("url", "text", "headers", "status")

    def __init__(
        self,
        url: str,
        text: str,
        headers: Mapping[str, str] | None = None,
        status: int = 200,
    ) -> None:
        self.url = url
        self.text = text
        self.headers = dict(headers or {})
        self.status = status

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Fetched({self.url!r}, {self.status}, {len(self.text)} chars)"


def cancelled_by(fetcher: Any) -> tuple[type[BaseException], ...]:
    """The errors *fetcher* raises for a request that was cancelled, which no failure is."""
    return tuple(getattr(fetcher, "cancelled", ()))


class Fetcher(Protocol):  # pragma: no cover - a structural type
    """What the fetch engine needs from an HTTP layer."""

    def fetch(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        form: Mapping[str, Any] | None = None,
        json: Any = None,
        data: bytes | None = None,
        encoding: str | None = None,
    ) -> Fetched: ...

    def render(self, url: str, *, wait_for: str | None = None) -> Fetched: ...
