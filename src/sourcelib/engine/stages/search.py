"""The search stage."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sourcelib.core.document import Document
from sourcelib.engine.crawl import Crawl
from sourcelib.engine.stages.values import extras, text
from sourcelib.models import SearchResult
from sourcelib.net.paginate import walk_pages

__all__ = ["search"]


def search(crawl: Crawl, query: str) -> list[SearchResult]:
    """Search results for *query*, or an empty list when the source cannot search."""
    stage = crawl.spec.search
    if stage is None or stage.request is None:
        return []

    def count_items(document: Document) -> int:
        return len(crawl.rows(stage, document, ("url",), "search")[0])

    document = crawl.run("search", stage.request, yields=lambda d: count_items(d) > 0, query=query)
    pager, _ = crawl.pager(stage.request)
    pages, truncated = walk_pages(
        document,
        stage.request.paginate,
        pager,
        crawl.context(query=query),
        count_items=count_items,
        parser=crawl.parser,
    )
    if truncated:
        crawl.report.truncated.append("search")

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
