"""Where a spec becomes a novel.

A facade over `Crawl` and the four stage modules, so a consumer has one object with three
methods and the stages stay independently testable.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from sourcelib.engine.crawl import Crawl
from sourcelib.engine.report import CrawlError, Report, WrongAddress
from sourcelib.engine.stages import download_chapter, read_novel, search
from sourcelib.models import Chapter, Novel, SearchResult
from sourcelib.net.protocol import Fetcher
from sourcelib.spec.model import SourceSpec

__all__ = ["CrawlError", "Interpreter", "Report", "WrongAddress"]


class Interpreter:
    """Crawls one host with one resolved spec. One instance per crawl."""

    def __init__(
        self,
        spec: SourceSpec,
        fetcher: Fetcher,
        report: Report | None = None,
        hooks: Mapping[str, tuple[Callable[..., Any], str]] | None = None,
        toc_pages: int | None = None,
    ) -> None:
        self.crawl = Crawl(spec, fetcher, report, hooks, toc_pages)

    @classmethod
    def load(
        cls,
        spec: SourceSpec,
        fetcher: Fetcher,
        root: Path | None = None,
        report: Report | None = None,
        toc_pages: int | None = None,
    ) -> Interpreter:
        """Build an interpreter, binding the spec's hooks from *root*."""
        interpreter = cls.__new__(cls)
        interpreter.crawl = Crawl.load(spec, fetcher, root, report, toc_pages)
        return interpreter

    @property
    def spec(self) -> SourceSpec:
        return self.crawl.spec

    @property
    def report(self) -> Report:
        return self.crawl.report

    def search(self, query: str) -> list[SearchResult]:
        return search(self.crawl, query)

    def read_novel(self, url: str) -> Novel:
        return read_novel(self.crawl, url)

    def download_chapter(self, novel: Novel, chapter: Chapter) -> Chapter:
        return download_chapter(self.crawl, novel, chapter)
