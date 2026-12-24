"""The search stage."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sourcelib.core.document import Document
from sourcelib.engine.crawl import Crawl
from sourcelib.engine.stages.values import extras, text
from sourcelib.models import SearchResult
from sourcelib.spec.model import SearchStage

__all__ = ["search"]


def search(crawl: Crawl, query: str) -> list[SearchResult]:
    """Search results for *query*, or an empty list when the source cannot search."""
    stage = crawl.spec.search or SearchStage()
    if stage.request is None and crawl.hook("search.request")[0] is None:
        return []

    def count_items(document: Document) -> int:
        return len(crawl.rows(stage, document, ("url",), "search")[0])

    crawl.run("search", stage.request, yields=lambda d: count_items(d) > 0, query=query)
    pages = crawl.pages("search", stage.request, count_items=count_items)

    collected: list[Mapping[str, Any]] = []
    for page in pages:
        rows, skipped = crawl.rows(stage, page, ("url",), "search")
        crawl.report.skip("search", skipped)
        collected.extend(row.fields for row in rows)

    hooked, ctx = crawl.hook("search.items")
    if hooked is not None:
        collected = list(hooked(collected, crawl.documents.get("search"), ctx) or [])

    return [
        SearchResult(
            title=text(row.get("title")),
            url=text(row.get("url")),
            info=text(row.get("info")),
            extras=extras(row, ("title", "url", "info")),
        )
        for row in collected
    ]
