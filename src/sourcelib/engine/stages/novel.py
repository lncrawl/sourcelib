"""The novel stage: metadata, with page metadata as a fallback."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sourcelib.core.document import Document
from sourcelib.core.status import parse_status
from sourcelib.core.values import is_blank
from sourcelib.engine.crawl import Crawl
from sourcelib.engine.report import CrawlError
from sourcelib.engine.stages.toc import read_toc
from sourcelib.engine.stages.values import as_strings, text
from sourcelib.extract import extract
from sourcelib.models import Novel
from sourcelib.spec.model import Extractor

__all__ = ["read_novel"]


def _json_ld(path: str) -> dict[str, Any]:
    # No pipe, because a text step would turn an object into its Python spelling.
    return {"css": 'script[type="application/ld+json"]', "json": path, "pipe": []}


#: OpenGraph, then JSON-LD, then the document title (section 7.4).
_META: dict[str, list[dict[str, Any]]] = {
    "title": [
        {"css": 'meta[property="og:title"]', "attr": "content"},
        _json_ld("name"),
        {"css": "title"},
    ],
    "cover": [
        {"css": 'meta[property="og:image"]', "attr": "content"},
        _json_ld("image"),
    ],
    "synopsis": [
        {"css": 'meta[property="og:description"]', "attr": "content"},
        {"css": 'meta[name="description"]', "attr": "content"},
        _json_ld("description"),
    ],
    "authors": [_json_ld("author")],
}

#: The keys that hold the text where JSON-LD gives an object, the preferred one first.
_JSON_LD_KEYS: dict[str, tuple[str, ...]] = {
    "title": (),
    "cover": ("url", "contentUrl"),
    "synopsis": ("text",),
    "authors": ("name",),
}

META_FALLBACKS = {
    name: [Extractor.model_validate(alternative) for alternative in alternatives]
    for name, alternatives in _META.items()
}

_PAGE_LANGUAGE = Extractor.model_validate(
    {
        "css": "html[lang]",
        "attr": "lang",
        "fallback": [{"css": 'meta[property="og:locale"]', "attr": "content"}],
    }
)

_OPTIONAL = ("cover", "authors", "tags", "synopsis")


def read_novel(crawl: Crawl, url: str) -> Novel:
    """The novel at *url*, with its table of contents."""
    crawl.vars.begin_novel(url)
    spec = crawl.spec
    novel = Novel(url=url, is_manga=spec.has_manga, is_mtl=spec.has_mtl)

    stage = spec.novel
    document = crawl.run("novel", stage.request if stage else None, url, novel_url=url)

    novel.title = text(_field(crawl, stage, "title", document))
    if not novel.title:
        problem = CrawlError("novel.title", "produced nothing, and a novel needs a title")
        raise problem from crawl.cause("novel")

    novel.cover_url = text(_field(crawl, stage, "cover", document))
    novel.authors = as_strings(_field(crawl, stage, "authors", document))
    novel.tags = as_strings(_field(crawl, stage, "tags", document))
    novel.synopsis = text(_field(crawl, stage, "synopsis", document))
    novel.language = _language(crawl, stage, document)

    # Most sites leave these out, so their absence is not worth a warning.
    novel.status = parse_status(text(_field(crawl, stage, "status", document)))
    novel.alt_titles = [
        title
        for title in as_strings(_field(crawl, stage, "alt_titles", document))
        if title.casefold() != novel.title.casefold()
    ]
    novel.translators = as_strings(_field(crawl, stage, "translators", document))

    for name in _OPTIONAL:
        if not getattr(novel, "cover_url" if name == "cover" else name):
            crawl.report.warn(f"novel.{name} produced nothing")

    read_toc(crawl, novel, url)
    return novel


def _field(crawl: Crawl, stage: Any, name: str, document: Document) -> Any:
    """One novel field. A hook runs last, over whatever the spec or the metadata produced."""
    return crawl.hooked(f"novel.{name}", _read_field(crawl, stage, name, document), document)


def _read_field(crawl: Crawl, stage: Any, name: str, document: Document) -> Any:
    declared = getattr(stage, name, None)
    if declared is not None:
        value = crawl.extract(declared, document, "novel", name)
        if not is_blank(value):
            return value
    for extractor in META_FALLBACKS.get(name, []):
        if extractor.json_ is None:
            value = crawl.extract(extractor, document, "novel", name)
        else:
            value = _read_json_ld(extractor, name, document)
        if not is_blank(value):
            return value
    return None


def _read_json_ld(extractor: Extractor, name: str, document: Document) -> Any:
    found = _texts(extract(extractor, document), _JSON_LD_KEYS[name])
    if not found:
        return None
    # An extractor without a source reads the value itself, which gives it the field's default pipe.
    return extract(Extractor(), document, found if name == "authors" else found[0], name)


def _texts(value: Any, keys: Sequence[str]) -> list[str]:
    """Every text in a JSON-LD value: a string, an object with one under *keys*, or a list of either."""
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [found for entry in value for found in _texts(entry, keys)]
    if isinstance(value, dict):
        return next((found for key in keys if (found := _texts(value.get(key), keys))), [])
    return []


def _language(crawl: Crawl, stage: Any, document: Document) -> str | None:
    """Detection beats declaration, per section 7.4."""
    return crawl.hooked("novel.language", _read_language(crawl, stage, document), document)


def _primary_subtag(value: str) -> str:
    return value.strip().replace("_", "-").split("-")[0].lower()


def _read_language(crawl: Crawl, stage: Any, document: Document) -> str | None:
    detected = extract(_PAGE_LANGUAGE, document)
    if isinstance(detected, str) and detected.strip():
        return _primary_subtag(detected)

    declared = getattr(stage, "language", None) if stage else None
    if declared is not None:
        value = crawl.extract(declared, document, "novel")
        if isinstance(value, str) and value.strip():
            return _primary_subtag(value)

    return crawl.spec.language
