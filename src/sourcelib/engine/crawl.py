"""The state one crawl carries, shared by its four stages.

One instance per crawl. The spec is shared by every crawl of its host and never mutated, so
everything per-crawl lives here and nothing is looked up ambiently.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from sourcelib.core.document import DEFAULT_PARSER, Document
from sourcelib.core.urls import origin_of
from sourcelib.engine.hooks import Context, HookRegistry
from sourcelib.engine.report import Report
from sourcelib.engine.vars import VarCache
from sourcelib.items import Row, read_rows
from sourcelib.net.paginate import DEFAULT_WORKERS
from sourcelib.net.protocol import Fetcher
from sourcelib.net.request import run_request
from sourcelib.net.wrappers import RenderingFetcher, SessionFetcher
from sourcelib.spec.model import ItemList, Request, SourceSpec

__all__ = ["KINDS", "Crawl"]

#: Which default pipe each named field takes (section 6.4).
KINDS = {
    "title": "title",
    "cover": "cover",
    "authors": "authors",
    "tags": "tags",
    "synopsis": "synopsis",
    "url": "url",
    "body": "body",
}


def no_request() -> Request:
    """A stage's default request: no address, so `default_url` is used verbatim.

    Not `{"get": url}`, which would send an address read off a page through the template
    renderer a second time and read the site's own braces as placeholders.
    """
    return Request.model_validate({})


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
        self._contexts: dict[str, dict[str, Any]] = {}
        self.fetcher = fetcher
        self.vars = VarCache(spec.vars, self.origin, self._fetch_for_var)
        self.hooks = dict(hooks or {})
        # `ctx.session` is the unwrapped fetcher: a `check_response` hook making its own request
        # would otherwise be diagnosed by itself.
        self.ctx = Context(fetcher, spec, self.vars.as_mapping())
        # Wrapped last, so `ctx` exists to pass to either hook.
        self.fetcher = self._session_fetcher(fetcher)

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

    def context(self, **extra: Any) -> dict[str, Any]:
        base: dict[str, Any] = {"origin": self.origin, "vars": self.vars.as_mapping()}
        base.update({k: v for k, v in extra.items() if v is not None})
        return base

    def context_of(self, stage: str) -> dict[str, Any]:
        """What a `const` in *stage* renders against: the context that stage's request used."""
        return dict(self._contexts.get(stage) or self.context())

    def pager(self, request: Any) -> tuple[Fetcher, int]:
        """The fetcher pagination should use, and how many pages may be in flight.

        A request that renders has to keep rendering; `walk_pages` only calls `fetch`. One at a
        time, because each page is a browser page load.
        """
        if not getattr(request, "render", False):
            return self.fetcher, DEFAULT_WORKERS
        return RenderingFetcher(self.fetcher, getattr(request, "wait_for", None)), 1

    def _fetch_for_var(self, request: Request) -> Document:
        return run_request(
            request,
            self.fetcher,
            {"origin": self.origin, "vars": {}},
            cache={},
            parser=self.parser,
            spec_headers=self.spec.headers,
            spec_encoding=self.spec.encoding,
        )

    def run(
        self,
        stage: str,
        request: Any,
        default_url: str | None = None,
        yields: Callable[[Document], bool] | None = None,
        **ctx: Any,
    ) -> Document:
        context = self.context(**ctx)
        self._contexts[stage] = context

        function, hook_ctx = self.hook(f"{stage}.request")
        if function is not None:
            # A request hook replaces the whole fetch, which is how a site speaking a protocol
            # nothing here models still produces a document.
            document = function(default_url or "", hook_ctx)
        else:
            document = run_request(
                request,
                self.fetcher,
                context,
                cache=self.documents,
                default_url=default_url,
                parser=self.parser,
                spec_headers=self.spec.headers,
                spec_encoding=self.spec.encoding,
                yields=yields,
            )
        self.documents[stage] = document
        self.vars.offer(stage, document)
        return document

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
            context=self.context_of(stage),
        )
