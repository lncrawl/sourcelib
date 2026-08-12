"""The table of contents.

Sorting runs after volume assignment: assignment is positional in document order and a sorted
list has no positions to read.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sourcelib.core.document import Document
from sourcelib.engine.crawl import Crawl, no_request
from sourcelib.engine.report import CrawlError
from sourcelib.engine.stages.values import as_int, extras, text
from sourcelib.items import Row, assign_volumes, group_by_size, sort_rows
from sourcelib.models import Chapter, Novel, Volume
from sourcelib.net.paginate import walk_pages

__all__ = ["read_toc"]


def read_toc(crawl: Crawl, novel: Novel, url: str) -> None:
    """Fill *novel*'s chapters and volumes."""
    stage = crawl.spec.toc
    if crawl.hook("toc.items")[0] is not None:
        return _hooked_toc(crawl, novel, url, stage)
    if stage is None or stage.items is None:
        raise CrawlError("toc.items", "a novel needs a chapter list")

    chapters = stage.items
    request = stage.request or no_request()

    def count_items(document: Document) -> int:
        return len(crawl.rows(chapters, document, ("url",))[0])

    # `from` means "until one yields items", so an alternative answering 200 with an empty body
    # has to lose to the next one.
    document = crawl.run(
        "toc", request, default_url=url, yields=lambda d: count_items(d) > 0, novel_url=url
    )
    pager, _ = crawl.pager(request)
    pages, truncated = walk_pages(
        document,
        request.paginate,
        pager,
        crawl.context(novel_url=url),
        count_items=count_items,
        parser=crawl.parser,
        limit=crawl.toc_pages,
    )
    if truncated:
        crawl.report.truncated.append("toc")

    rows: list[Row] = []
    titles: dict[int, str] = {}
    for page in pages:
        page_rows, skipped = crawl.rows(chapters, page, ("url",), start=len(rows))
        crawl.report.skip("toc", skipped)
        if stage.volumes is not None:
            titles.update(_headings(crawl, page, stage, page_rows, titles))
        rows.extend(page_rows)

    if not rows:
        raise CrawlError("toc.items", "matched no chapters")

    hooked = _hooked_volumes(crawl, document)
    if hooked:
        titles.update(hooked)
    elif stage.volumes is None:
        group_by_size(rows, crawl.spec.chapters_per_volume)

    assemble(novel, sort_rows(rows, chapters), titles)


def _headings(
    crawl: Crawl, page: Document, stage: Any, page_rows: list[Row], seen: dict[int, str]
) -> dict[int, str]:
    """Volume headings on one page, renumbered past the volumes earlier pages produced."""
    heading_rows, _ = crawl.rows(stage.volumes, page)
    found = assign_volumes(page, stage.items, stage.volumes, page_rows, heading_rows)
    offset = max(seen) if seen else 0
    shifted: dict[int, str] = {}
    for number, title in found.items():
        shifted[number + offset] = title
        for row in page_rows:
            if row.get("volume") == number:
                row.fields["volume"] = number + offset
    return shifted


def _hooked_toc(crawl: Crawl, novel: Novel, url: str, stage: Any) -> None:
    """A chapter list a hook produces, for a site whose list is not a document."""
    request = (stage.request if stage else None) or no_request()
    document = crawl.run("toc", request, default_url=url, novel_url=url)
    function, ctx = crawl.hook("toc.items")
    produced = function([], document, ctx) if function else []

    rows = [Row(dict(entry)) for entry in produced or []]
    if not rows:
        raise CrawlError("toc.items", "the hook produced no chapters")

    titles = _hooked_volumes(crawl, document)
    if not titles:
        group_by_size(rows, crawl.spec.chapters_per_volume)

    assemble(novel, rows, titles)


def _hooked_volumes(crawl: Crawl, document: Document) -> dict[int, str]:
    """Volumes a hook supplies, reachable from a declared list as well as a hooked one."""
    function, ctx = crawl.hook("toc.volumes")
    if function is None:
        return {}
    produced = function([], document, ctx) or []
    return {n: str(entry.get("title", "")) for n, entry in enumerate(produced, start=1)}


def assemble(novel: Novel, rows: Sequence[Row], titles: dict[int, str]) -> None:
    """Turn ordered rows into chapters and the volumes they fall into."""
    seen: dict[int, Volume] = {}
    for index, row in enumerate(rows, start=1):
        number = as_int(row.get("volume")) or 1
        if number not in seen:
            seen[number] = Volume(id=number, title=titles.get(number, ""))
        novel.chapters.append(
            Chapter(
                id=index,
                url=text(row.get("url")),
                title=text(row.get("title")) or f"Chapter {index}",
                volume=number,
                extras=extras(row, ("title", "url", "volume")),
            )
        )
    novel.volumes = [seen[key] for key in sorted(seen)]
