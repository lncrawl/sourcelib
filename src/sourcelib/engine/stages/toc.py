"""The table of contents.

Headings are matched to chapters before sorting, as a sorted list has no positions to read. The
volumes are numbered after it, so that the first one holds the first chapters.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sourcelib.core.document import Document
from sourcelib.engine.crawl import Crawl
from sourcelib.engine.report import CrawlError
from sourcelib.engine.stages.values import as_int, extras, text
from sourcelib.items import Row, assign_volumes, group_by_size, sort_rows
from sourcelib.models import Chapter, Novel, Volume

__all__ = ["read_toc"]


def read_toc(crawl: Crawl, novel: Novel, url: str) -> None:
    """Fill *novel*'s chapters and volumes."""
    stage = crawl.spec.toc
    if crawl.hook("toc.items")[0] is not None:
        return _hooked_toc(crawl, novel, url, stage)
    if stage is None or stage.items is None:
        raise CrawlError("toc.items", "a novel needs a chapter list")

    chapters = stage.items

    def count_items(document: Document) -> int:
        return len(crawl.rows(chapters, document, ("url",))[0])

    # `from` means "until one yields items", so an alternative answering 200 with an empty body
    # has to lose to the next one.
    document = crawl.run(
        "toc", stage.request, url, yields=lambda d: count_items(d) > 0, novel_url=url
    )
    pages = crawl.pages("toc", stage.request, url, count_items, crawl.toc_pages)

    rows: list[Row] = []
    titles: dict[int, str] = {}
    for page in pages:
        page_rows, skipped = crawl.rows(chapters, page, ("url",), start=len(rows))
        crawl.report.skip("toc", skipped)
        if stage.volumes is not None:
            titles.update(_headings(crawl, page, stage, page_rows, titles))
        rows.extend(page_rows)

    if not rows:
        raise CrawlError("toc.items", "matched no chapters") from crawl.cause("toc")

    hooked = _hooked_volumes(crawl, document)
    if hooked:
        titles.update(hooked)

    rows = sort_rows(rows, chapters)
    if not hooked and stage.volumes is None:
        group_by_size(rows, crawl.spec.chapters_per_volume)
    elif not hooked and "volume" not in chapters.fields:
        titles = _renumber(rows, titles)

    assemble(novel, rows, titles)


def _renumber(rows: Sequence[Row], titles: dict[int, str]) -> dict[int, str]:
    """Number the volumes as their chapters come, on a page that lists the newest volume first."""
    numbers: dict[int, int] = {}
    for row in rows:
        old = as_int(row.get("volume")) or 1
        row.fields["volume"] = numbers.setdefault(old, len(numbers) + 1)
    return {new: titles.get(old, "") for old, new in numbers.items()}


def _headings(
    crawl: Crawl, page: Document, stage: Any, page_rows: list[Row], seen: dict[int, str]
) -> dict[int, str]:
    """Volume headings on one page, renumbered past the volumes earlier pages produced."""
    # An over-broad selector here has no `url` to fail on, so it would add untitled volumes.
    needed = ("title",) if "title" in stage.volumes.fields else ()
    heading_rows, skipped = crawl.rows(stage.volumes, page, needed)
    crawl.report.skip("toc.volumes", skipped)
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
    document = crawl.run("toc", stage.request if stage else None, url, novel_url=url)
    function, ctx = crawl.hook("toc.items")
    produced = function([], document, ctx) if function else []

    rows = [Row(dict(entry)) for entry in produced or []]
    if not rows:
        raise CrawlError("toc.items", "the hook produced no chapters") from crawl.cause("toc")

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
