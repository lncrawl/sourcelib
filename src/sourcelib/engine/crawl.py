"""The state one crawl carries, shared by its four stages.

One instance per crawl. The spec is shared by every crawl of its host and never mutated, so
everything per-crawl lives here and nothing is looked up ambiently.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sourcelib.core.document import DEFAULT_PARSER, Document
from sourcelib.core.template import NoValue, placeholders_in
from sourcelib.core.urls import origin_of
from sourcelib.engine.hooks import Context, HookRegistry
from sourcelib.engine.report import Report, WrongAddress
from sourcelib.engine.vars import VarCache
from sourcelib.extract import extract
from sourcelib.items import Row, read_rows
from sourcelib.net.client import Client
from sourcelib.net.protocol import Fetcher, FetchError
from sourcelib.net.wrappers import SessionFetcher
from sourcelib.spec.model import Extractor, ItemList, Request, SourceSpec

__all__ = ["KINDS", "Crawl"]

#: The row and novel fields whose name selects a default pipe (section 8.8).
KINDS = {
    name: name
    for name in (
        "title",
        "cover",
        "authors",
        "tags",
        "synopsis",
        "alt_titles",
        "translators",
        "url",
        "body",
    )
}


class Crawl:
    """One crawl of one host with one resolved spec."""

    def __init__(
        self,
        spec: SourceSpec,
        fetcher: Fetcher,
        report: Report | None = None,
        hooks: Mapping[str, tuple[Callable[..., Any], str]] | None = None,
        toc_pages: int | None = None,
    ) -> None:
        self.spec = spec
        #: A cap on chapter-list pages, for a trial rather than a crawl.
        self.toc_pages = toc_pages
        self.report = report or Report()
        self.origin = origin_of(str(spec.base_url or ""))
        self.documents: dict[str, Document] = {}
        #: What the alternatives of each stage's `from` failed with.
        self.failures: dict[str, list[Exception]] = {}
        #: What each stage's request rendered against, which its fields' `const`s share.
        self.contexts: dict[str, dict[str, Any]] = {}
        self.hooks = dict(hooks or {})
        self.vars = VarCache(spec.vars, self.origin, self._fetch_for_var, spec.pipes)
        # `ctx.session` is the unwrapped fetcher: a `check_response` hook making its own request
        # would otherwise be diagnosed by itself.
        self.ctx = Context(fetcher, spec, self.vars)
        session = self._session_fetcher(fetcher)
        self.client = self._client(session, spec.headers)
        # A header built from a var cannot go with the request that var is read from.
        plain = {
            name: value
            for name, value in spec.headers.items()
            if not any(path.startswith("vars.") for path, _ in placeholders_in(value))
        }
        self._var_client = self._client(session, plain)

    def _client(self, fetcher: Fetcher, headers: Mapping[str, str]) -> Client:
        return Client(
            fetcher,
            parser=self.parser,
            headers=headers,
            encoding=self.spec.encoding,
            pipes=self.spec.pipes,
        )

    @classmethod
    def load(
        cls,
        spec: SourceSpec,
        fetcher: Fetcher,
        root: Path | None = None,
        report: Report | None = None,
        toc_pages: int | None = None,
    ) -> Crawl:
        bound = HookRegistry(root).bind(spec.hooks) if (root and spec.hooks) else {}
        return cls(spec, fetcher, report, bound, toc_pages=toc_pages)

    @property
    def parser(self) -> str:
        return self.spec.parser or DEFAULT_PARSER

    def _session_fetcher(self, fetcher: Fetcher) -> Fetcher:
        check, check_ctx = self.hook("check_response")
        login, login_ctx = self.hook("login")
        if check is None and login is None:
            return fetcher
        return SessionFetcher(fetcher, check, login, check_ctx or login_ctx)

    def hook(self, point: str):
        """The function bound to *point*, and a context labelled with its owner."""
        entry = self.hooks.get(point)
        if entry is None:
            return None, None
        function, owner = entry
        return function, self.ctx.for_owner(owner)

    def hooked(self, point: str, value: Any, document: Document | None) -> Any:
        """Run a transform-shaped hook, or return *value* unchanged when none is bound."""
        function, ctx = self.hook(point)
        if function is None:
            return value
        return function(value, document, ctx)

    def for_chapter(self, novel_url: str = "") -> Crawl:
        """A view of this crawl for one chapter of the novel at *novel_url*.

        Chapters download in parallel, so what a chapter reads and fetches must not land where
        another can see it. Everything a novel shares, hooks' state included, stays shared.
        """
        view = copy.copy(self)
        view.documents = dict(self.documents)
        view.failures = dict(self.failures)
        view.contexts = dict(self.contexts)
        view.vars = self.vars.for_chapter(novel_url)
        view.ctx = Context(self.ctx.session, self.spec, view.vars, self.ctx.state)
        return view

    def _fetch_for_var(self, request: Request) -> Document:
        return self._var_client.fetch(request, {"origin": self.origin, "vars": {}})

    def context(self, stage: str) -> dict[str, Any]:
        return self.contexts.get(stage) or {"origin": self.origin, "vars": self.vars}

    def run(
        self,
        stage: str,
        request: Request | None,
        default_url: str | None = None,
        yields: Callable[[Document], bool] | None = None,
        **placeholders: Any,
    ) -> Document:
        """Perform a stage's request and remember what it produced."""
        context = {"origin": self.origin, "vars": self.vars, **placeholders}
        self.contexts[stage] = context
        failures = self.failures[stage] = []

        function, hook_ctx = self.hook(f"{stage}.request")
        if function is not None:
            # A request hook replaces the whole fetch, which is how a site speaking a protocol
            # nothing here models still produces a document.
            # A search has no address of its own to pass, so it passes what is being looked for.
            document = function(default_url or placeholders.get("query", ""), hook_ctx)
        else:
            with self._address_checked():
                document = self.client.fetch(
                    request or Request(), context, self.documents, default_url, yields, failures
                )
        self.documents[stage] = document
        self.vars.offer(stage, document)
        return document

    @contextmanager
    def _address_checked(self) -> Iterator[None]:
        """Name the address where a request lacks a value that is read from it."""
        try:
            yield
        except (NoValue, FetchError) as error:
            missing = self._missing_from_address(error)
            if missing is None:
                raise
            raise WrongAddress(missing) from error

    def _missing_from_address(self, error: Exception) -> str | None:
        """The var `on: url` that *error* is about, or every alternative of a `from` that failed."""
        cause = error.__cause__
        errors = cause.exceptions if isinstance(cause, ExceptionGroup) else (error,)
        names = []
        for each in errors:
            root, _, path = each.path.partition(".") if isinstance(each, NoValue) else ("", "", "")
            name = path.split(".", 1)[0]
            declared = self.spec.vars.get(name) if root == "vars" else None
            if declared is None or declared.on != "url":
                return None
            names.append(name)
        return names[0]

    def cause(self, stage: str) -> ExceptionGroup | None:
        """Why alternatives of a stage failed, for the error of one that came out empty.

        The page that was used in their place has no list, and the refusal of the others is then
        the reason worth knowing.
        """
        failures = self.failures.get(stage)
        return ExceptionGroup("alternatives in `from` failed", failures) if failures else None

    def pages(
        self,
        stage: str,
        request: Request | None,
        default_url: str | None = None,
        count_items: Callable[[Document], int] | None = None,
        limit: int | None = None,
    ) -> list[Document]:
        """Every page of a stage that has run, starting with the one it fetched."""
        with self._address_checked():
            pages, truncated = self.client.pages(
                self.documents[stage],
                request or Request(),
                self.context(stage),
                count_items,
                limit,
                default_url,
                self.documents,
            )
        if truncated:
            self.report.truncated.append(stage)
        return pages

    def extract(self, spec: Extractor, document: Document, stage: str, kind: str = "") -> Any:
        return extract(spec, document, None, kind or None, self.spec.pipes, self.context(stage))

    def rows(
        self,
        item_list: ItemList,
        document: Document,
        required: Sequence[str] = (),
        stage: str = "toc",
        start: int = 0,
    ) -> tuple[list[Row], int]:
        return read_rows(
            item_list,
            document,
            required=required,
            kinds=KINDS,
            pipes=self.spec.pipes,
            start=start,
            parser=self.parser,
            context=self.context(stage),
        )
