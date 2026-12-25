"""A fetched page, readable as markup or as JSON.

Separate from the extractor so `net` can build and compare documents without depending on
extraction, which would close a cycle.
"""

from __future__ import annotations

import json as jsonlib
import warnings
from collections.abc import Mapping
from typing import Any

from bs4 import BeautifulSoup, Tag, XMLParsedAsHTMLWarning

from sourcelib.core.transform import DEFAULT_PARSER, uniform_newlines

__all__ = ["DEFAULT_PARSER", "Document"]


class Document:
    """A fetched document and what an extractor needs to know about it."""

    __slots__ = ("url", "node", "text", "headers", "_parsed")

    def __init__(
        self,
        url: str = "",
        node: Tag | None = None,
        text: str = "",
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self.url = url
        self.node = node
        self.text = text
        self.headers = {str(k).lower(): v for k, v in (headers or {}).items()}
        self._parsed: Any = None

    @classmethod
    def from_html(
        cls,
        markup: str,
        url: str = "",
        parser: str = DEFAULT_PARSER,
        headers: Mapping[str, str] | None = None,
    ) -> Document:
        with warnings.catch_warnings():
            # A feed is a legitimate source document and lxml reads one correctly; the warning
            # would otherwise print a paragraph per page.
            warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
            node = BeautifulSoup(uniform_newlines(markup), parser)
        return cls(url=url, node=node, text=markup, headers=headers)

    @classmethod
    def from_json(
        cls, payload: Any, url: str = "", headers: Mapping[str, str] | None = None
    ) -> Document:
        document = cls(url=url, text=jsonlib.dumps(payload), headers=headers)
        document._parsed = payload
        return document

    @property
    def parsed(self) -> Any:
        """The body decoded as JSON, or None when it is not JSON."""
        if self._parsed is None and self.text:
            try:
                self._parsed = jsonlib.loads(self.text)
            except ValueError:
                self._parsed = None
        return self._parsed
