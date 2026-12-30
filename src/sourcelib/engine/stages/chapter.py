"""One chapter's body."""

from __future__ import annotations

from sourcelib.core.template import render_url
from sourcelib.engine.crawl import Crawl
from sourcelib.engine.report import CrawlError
from sourcelib.engine.stages.values import text
from sourcelib.models import Chapter, Novel
from sourcelib.spec.model import ChapterStage

__all__ = ["download_chapter"]


def download_chapter(crawl: Crawl, novel: Novel, chapter: Chapter) -> Chapter:
    """Fill in *chapter*'s body."""
    stage = crawl.spec.chapter or ChapterStage()
    if stage.body is None and crawl.hook("chapter.body")[0] is None:
        raise CrawlError("chapter.body", "a chapter needs a body")

    crawl = crawl.for_chapter(novel.url)
    placeholders = {"novel_url": novel.url, "chapter": chapter.context()}
    crawl.contexts["chapter"] = {"origin": crawl.origin, "vars": crawl.vars, **placeholders}

    # The hook runs even where the spec declares no `url`: a point for computing an address the
    # format cannot express is useless if it only fires where an expressible one was written down.
    toc = crawl.documents.get("toc")
    url = text(crawl.hooked("chapter.url", _url(crawl, stage, chapter), toc))

    crawl.run("chapter", stage.request, url, **placeholders)

    parts = []
    for page in crawl.pages("chapter", stage.request, url):
        raw = crawl.extract(stage.body, page, "chapter", "body") if stage.body else None
        # Per page, so a body split across pages is decrypted page by page.
        parts.append(text(crawl.hooked("chapter.body", raw, page)))

    chapter.body = stage.join.join(part for part in parts if part)
    chapter.success = bool(chapter.body)
    if not chapter.success:
        raise CrawlError("chapter.body", "produced nothing") from crawl.cause("chapter")
    return chapter


def _url(crawl: Crawl, stage: ChapterStage, chapter: Chapter) -> str:
    toc = crawl.documents.get("toc")
    if stage.url is None or (toc is None and not isinstance(stage.url, str)):
        return chapter.url
    if isinstance(stage.url, str):
        return render_url(stage.url, crawl.context("chapter"))
    assert toc is not None
    return text(crawl.extract(stage.url, toc, "chapter", "url"))
