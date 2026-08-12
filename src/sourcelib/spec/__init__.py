"""The format itself: what a source definition is, and what makes one valid.

Reads documents, produces models. Nothing here fetches or interprets.
"""

from sourcelib.spec.model import (
    SESSION_HOOK_POINTS,
    STAGE_FIELDS,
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
    "SESSION_HOOK_POINTS",
    "STAGE_FIELDS",
    "ChapterStage",
    "Extractor",
    "ItemList",
    "NovelStage",
    "Paginate",
    "Request",
    "SearchStage",
    "SourceSpec",
    "TocStage",
    "Var",
    "hook_points",
]
