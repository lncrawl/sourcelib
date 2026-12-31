"""Interpreter for declarative light-novel source definitions.

One YAML document per host, validated against a published schema and interpreted at runtime.
docs/format.md in the repository is the normative definition of the format; where this package
disagrees with it, the document wins.

This package never imports the crawler.
"""

from sourcelib.core.version import __version__
from sourcelib.engine.interpreter import CrawlError, Interpreter, Report, WrongAddress
from sourcelib.models import Chapter, Novel, SearchResult, Volume
from sourcelib.repository import Entry, Registry, Repository, normalise_host
from sourcelib.spec import (
    ChapterStage,
    Extractor,
    ItemList,
    NovelStage,
    Paginate,
    Request,
    SearchStage,
    SourceSpec,
    TocStage,
    Var,
    hook_points,
)

__all__ = [
    "Chapter",
    "ChapterStage",
    "CrawlError",
    "Entry",
    "Extractor",
    "Interpreter",
    "ItemList",
    "Novel",
    "NovelStage",
    "Paginate",
    "Registry",
    "Report",
    "Repository",
    "Request",
    "SearchResult",
    "SearchStage",
    "SourceSpec",
    "TocStage",
    "Var",
    "Volume",
    "WrongAddress",
    "__version__",
    "hook_points",
    "normalise_host",
]
