"""What the fetch engine needs from an HTTP layer, and nothing more.

The stack sits behind a small structural type rather than being imported directly. That keeps
every layer above testable with no network, and it keeps ``lncrawl-scraper`` an optional extra
so validating a spec does not need a TLS impersonation library.

Two methods, because rendering a page in a browser and making a request are different enough
that a flag on one call would hide it: a render has no method, no body and no headers to send.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from sourcelib.core.document import DEFAULT_PARSER, Document

__all__ = ["FetchError", "Fetched", "Fetcher", "as_document"]


class FetchError(Exception):
    """A request could not be made, or `page:` named a document not yet fetched."""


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
        encoding: str | None = None,
    ) -> Fetched: ...

    def render(self, url: str, *, wait_for: str | None = None) -> Fetched: ...


def as_document(response: Fetched, parser: str = DEFAULT_PARSER) -> Document:
    """Parse a response into the document every layer above reads."""
    return Document.from_html(
        response.text, url=response.url, parser=parser, headers=response.headers
    )
