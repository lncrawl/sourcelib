"""Named values a spec reads once and reuses, per format sections 5.5 and 10.1.

Each var is cached for the lifetime of what it reads, and evaluation is single-flight: a var
backed by its own request would otherwise be fetched once per worker thread, which is a good way
to be rate-limited on the first page of every crawl.

Chapters download in parallel, so a chapter-scoped var belongs to one chapter's own view of the
cache. Sharing it would hand one chapter the value read from another's page, which reads as
intermittent site trouble rather than as a caching bug.
"""

from __future__ import annotations

import copy
import threading
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from sourcelib.core.document import Document
from sourcelib.extract import extract
from sourcelib.spec.model import Request, Var

__all__ = ["VarCache", "VarError"]


class VarError(Exception):
    """A var could not be evaluated, or was read where its scope does not reach."""


class VarCache(Mapping[str, Any]):
    """A crawl's vars, evaluated on first access. This is what templates see as `{vars.*}`."""

    def __init__(
        self,
        declared: Mapping[str, Var],
        origin: str,
        fetch_document: Callable[[Request], Document] | None = None,
        pipes: Mapping[str, Any] | None = None,
    ) -> None:
        self.declared = dict(declared)
        self.origin = origin
        self.pipes = pipes
        self._fetch_document = fetch_document
        self._session = _Scope()
        self._novel = _Scope()
        self._chapter = _Scope()
        self._documents: dict[str, Document] = {}
        self._starting = threading.Lock()

    # -- what the vars read ----------------------------------------------------------- #

    def begin_novel(self, url: str) -> None:
        """Start a novel, discarding anything scoped to the previous one."""
        self._documents = {"url": Document(url=url, text=url)}
        self._novel = _Scope()
        self._chapter = _Scope()

    def for_chapter(self, novel_url: str = "") -> VarCache:
        """A view for one chapter: its own chapter-scoped values, everything else shared.

        *novel_url* starts the novel where none was read, as when an app downloads a chapter it
        stored earlier.
        """
        with self._starting:
            if novel_url and "url" not in self._documents:
                self.begin_novel(novel_url)
        view = copy.copy(self)
        view._chapter = _Scope()
        view._documents = {k: v for k, v in self._documents.items() if k != "chapter"}
        return view

    def offer(self, stage: str, document: Document) -> None:
        """Record a stage document so a var reading it need not fetch its own."""
        self._documents[stage] = document

    # -- reading ---------------------------------------------------------------------- #

    def __getitem__(self, name: str) -> Any:
        """The value of one var, evaluated at most once per scope."""
        spec = self._declared(name)
        scope = self._scope_of(spec)
        with scope.locks[name]:
            if name not in scope.values:
                scope.values[name] = self._evaluate(name, spec)
            return scope.values[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self.declared)

    def __len__(self) -> int:
        return len(self.declared)

    def __contains__(self, name: object) -> bool:
        return name in self.declared

    def renew_stale(self, used: Mapping[str, Any]) -> bool:
        """Re-evaluate the vars in *used* that declare `renew`, and whether any value changed.

        *used* holds the values the refused request was built from. When a credential expires
        every request in flight is refused at once, so a var another thread has already replaced
        is left alone and only the first thread asks for a new one.
        """
        changed = False
        for name, stale in used.items():
            spec = self._declared(name)
            if not spec.renew:
                continue
            scope = self._scope_of(spec)
            with scope.locks[name]:
                if scope.values.get(name) == stale:
                    scope.values[name] = self._evaluate(name, spec)
                changed = changed or scope.values.get(name) != stale
        return changed

    # -- internals -------------------------------------------------------------------- #

    def _declared(self, name: str) -> Var:
        spec = self.declared.get(name)
        if spec is None:
            raise VarError(f"unknown var {name!r}; declared: {sorted(self.declared) or 'none'}")
        return spec

    def _scope_of(self, spec: Var) -> _Scope:
        if isinstance(spec.on, Request):
            return self._session
        return self._chapter if spec.on == "chapter" else self._novel

    def _evaluate(self, name: str, spec: Var) -> Any:
        if isinstance(spec.on, Request):
            if self._fetch_document is None:
                raise VarError(f"var {name!r} needs its own request, but no fetcher was given")
            document = self._fetch_document(spec.on)
        else:
            found = self._documents.get(spec.on)
            if found is None and spec.const is None:
                raise VarError(
                    f"var {name!r} reads the {spec.on} page, which has not been fetched yet"
                )
            document = found or Document()
        return extract(spec, document, pipes=self.pipes, context={"origin": self.origin})


class _Scope:
    """The values cached for one lifetime, with a lock for each.

    The lock table is a defaultdict: creating an entry is a single dict operation, so two threads
    asking for the same name get the same lock.
    """

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.locks: defaultdict[str, threading.RLock] = defaultdict(threading.RLock)
