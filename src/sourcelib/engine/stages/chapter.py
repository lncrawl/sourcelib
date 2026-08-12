"""One chapter's body."""

from __future__ import annotations

from typing import Any

from sourcelib.core.template import render_url
from sourcelib.engine.crawl import Crawl, no_request
from sourcelib.engine.report import CrawlError
from sourcelib.engine.stages.values import text
from sourcelib.extract import extract
from sourcelib.models import Chapter, Novel
from sourcelib.net.paginate import walk_pages
from sourcelib.net.request import run_request

__all__ = ["download_chapter"]


def download_chapter(crawl: Crawl, novel: Novel, chapter: Chapter) -> Chapter:
    """Fill in *chapter*'s body."""
    stage = crawl.spec.chapter
    body_hook, _ = crawl.hook("chapter.body")
    if stage is None or (stage.body is None and body_hook is None):
        raise CrawlError("chapter.body", "a chapter needs a body")

    url = _url(crawl, stage, chapter, novel)
    request = stage.request or no_request()
    context = crawl.context(novel_url=novel.url, chapter=chapter.context())

    fetch_hook, hook_ctx = crawl.hook("chapter.request")
    if fetch_hook is not None:
        document = fetch_hook(url, hook_ctx)
    else:
        document = run_request(
            request,
            crawl.fetcher,
            context,
            # A copy, so a chapter document never becomes a `page:` target for a later one.
            cache=dict(crawl.documents),
            default_url=url,
            parser=crawl.parser,
            spec_headers=crawl.spec.headers,
            spec_encoding=crawl.spec.encoding,
        )
    crawl.vars.begin_chapter(document)

    pager, _ = crawl.pager(request)
    pages, truncated = walk_pages(document, request.paginate, pager, context, parser=crawl.parser)
    if truncated:
        crawl.report.truncated.append(f"chapter {chapter.id}")

    parts = []
    for page in pages:
        raw = (
            extract(
                stage.body,
                page,
                kind="body",
                pipes=crawl.spec.pipes,
                context=crawl.context_of("chapter"),
            )
            if stage.body is not None
            else None
        )
        # Per page, so a body split across pages is decrypted page by page.
        parts.append(text(crawl.hooked("chapter.body", raw, page)))

    chapter.body = stage.join.join(part for part in parts if part)
    chapter.success = bool(chapter.body)
    if not chapter.success:
        raise CrawlError("chapter.body", "produced nothing")
    return chapter


def _url(crawl: Crawl, stage: Any, chapter: Chapter, novel: Novel) -> str:
    """The address to fetch.

    The hook runs even where the spec declares no `url`: a point for computing an address the
    format cannot express is useless if it only fires where an expressible one was written down.
    """
    return text(
        crawl.hooked(
            "chapter.url", _read_url(crawl, stage, chapter, novel), crawl.documents.get("toc")
        )
    )


def _read_url(crawl: Crawl, stage: Any, chapter: Chapter, novel: Novel) -> str:
    if stage.url is None:
        return chapter.url
    if isinstance(stage.url, str):
        return render_url(stage.url, crawl.context(novel_url=novel.url, chapter=chapter.context()))
    document = crawl.documents.get("toc")
    if document is None:
        return chapter.url
    return text(
        extract(
            stage.url,
            document,
            kind="url",
            pipes=crawl.spec.pipes,
            context=crawl.context_of("chapter"),
        )
    )
