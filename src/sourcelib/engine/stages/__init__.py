"""One module per stage. They run in the order search, novel, toc, chapter."""

from sourcelib.engine.stages.chapter import download_chapter
from sourcelib.engine.stages.novel import read_novel
from sourcelib.engine.stages.search import search
from sourcelib.engine.stages.toc import read_toc

__all__ = ["download_chapter", "read_novel", "read_toc", "search"]
