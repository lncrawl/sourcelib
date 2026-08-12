"""The novel stage: metadata, with page metadata as a fallback."""

from __future__ import annotations

from typing import Any

from sourcelib.core.document import Document
from sourcelib.core.values import is_blank
from sourcelib.engine.crawl import KINDS, Crawl, no_request
from sourcelib.engine.report import CrawlError
from sourcelib.engine.stages.toc import read_toc
from sourcelib.engine.stages.values import as_strings, text
from sourcelib.extract import extract
from sourcelib.models import Novel
from sourcelib.spec.model import Extractor

__all__ = ["read_novel"]

#: OpenGraph, then JSON-LD, then the document title (section 3.8).
META_FALLBACKS: dict[str, list[dict[str, Any]]] = {
    "title": [
        {"css": 'meta[property="og:title"]', "attr": "content"},
        {"css": 'script[type="application/ld+json"]', "json": "name"},
        {"css": "title"},
    ],
    "cover": [
        {"css": 'meta[property="og:image"]', "attr": "content"},
        {"css": 'script[type="application/ld+json"]', "json": "image"},
    ],
    "synopsis": [
        {"css": 'meta[property="og:description"]', "attr": "content"},
        {"css": 'meta[name="description"]', "attr": "content"},
        {"css": 'script[type="application/ld+json"]', "json": "description"},
    ],
    "authors": [{"css": 'script[type="application/ld+json"]', "json": "author.name"}],
}

_OPTIONAL = ("cover", "authors", "tags", "synopsis")


def read_novel(crawl: Crawl, url: str) -> Novel:
    """The novel at *url*, with its table of contents."""
    crawl.vars.begin_novel(url)
    spec = crawl.spec
    novel = Novel(url=url, is_manga=spec.has_manga, is_mtl=spec.has_mtl)

    stage = spec.novel
    request = (stage.request if stage else None) or no_request()
    document = crawl.run("novel", request, default_url=url, novel_url=url)

    novel.title = text(_field(crawl, stage, "title", document))
    if not novel.title:
        raise CrawlError("novel.title", "produced nothing, and a novel needs a title")

    novel.cover_url = text(_field(crawl, stage, "cover", document))
    novel.authors = as_strings(_field(crawl, stage, "authors", document))
    novel.tags = as_strings(_field(crawl, stage, "tags", document))
    novel.synopsis = text(_field(crawl, stage, "synopsis", document))
    novel.language = _language(crawl, stage, document)

    for name in _OPTIONAL:
        if not getattr(novel, "cover_url" if name == "cover" else name):
            crawl.report.warn(f"novel.{name} produced nothing")

    read_toc(crawl, novel, url)
    return novel


def _field(crawl: Crawl, stage: Any, name: str, document: Document) -> Any:
    """One novel field. A hook runs last, over whatever the spec or the metadata produced."""
    return crawl.hooked(f"novel.{name}", _read_field(crawl, stage, name, document), document)


def _read_field(crawl: Crawl, stage: Any, name: str, document: Document) -> Any:
    declared = getattr(stage, name, None) if stage else None
    if declared is not None:
        value = extract(
            declared,
            document,
            kind=KINDS.get(name),
            pipes=crawl.spec.pipes,
            context=crawl.context_of("novel"),
        )
        if not is_blank(value):
            return value

    for alternative in META_FALLBACKS.get(name, []):
        value = extract(
            Extractor.model_validate(alternative),
            document,
            kind=KINDS.get(name),
            pipes=crawl.spec.pipes,
        )
        if not is_blank(value):
            return value
    return None


def _language(crawl: Crawl, stage: Any, document: Document) -> str | None:
    """Detection beats declaration, per section 3.2's precedence table."""
    return crawl.hooked("novel.language", _read_language(crawl, stage, document), document)


def _read_language(crawl: Crawl, stage: Any, document: Document) -> str | None:
    detected = extract(
        Extractor.model_validate(
            {
                "css": "html[lang]",
                "attr": "lang",
                "fallback": [{"css": 'meta[property="og:locale"]', "attr": "content"}],
            }
        ),
        document,
    )
    if isinstance(detected, str) and detected.strip():
        return detected.strip().replace("_", "-").split("-")[0].lower()

    declared = getattr(stage, "language", None) if stage else None
    if declared is not None:
        value = extract(
            declared, document, pipes=crawl.spec.pipes, context=crawl.context_of("novel")
        )
        if isinstance(value, str) and value.strip():
            return value.strip().lower()

    return crawl.spec.language
