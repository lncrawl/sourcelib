"""Walking more than one page, per RFC-0001 section 3.7.

Pages are assembled by index, never by completion order: chapter numbering is what consumers
store and compare, so ordering by completion renumbers a library on every run.

Parallelism is the default and the host's rate limit is the real constraint, applied per origin
underneath. A pool smaller than the declared pace paces slower than the spec asked for.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sourcelib.core.document import DEFAULT_PARSER, Document
from sourcelib.core.template import render_url
from sourcelib.extract import extract
from sourcelib.net.protocol import Fetcher, FetchError, as_document
from sourcelib.spec.model import Paginate

__all__ = ["DEFAULT_WORKERS", "SPECULATIVE_WORKERS", "Walk", "walk_pages"]

#: A site answering in five seconds under a three-per-second budget needs roughly fifteen
#: requests waiting to keep that budget saturated.
DEFAULT_WORKERS = 16

#: A `while` walk is speculative, so its window is also what it can waste past the end.
SPECULATIVE_WORKERS = 4


class Walk:
    """One walk's settings, so the private walkers do not each take nine positional arguments."""

    __slots__ = (
        "paginate",
        "fetcher",
        "context",
        "parser",
        "headers",
        "encoding",
        "workers",
        "cap",
    )

    def __init__(
        self,
        paginate: Paginate,
        fetcher: Fetcher,
        context: Mapping[str, Any],
        parser: str = DEFAULT_PARSER,
        headers: Mapping[str, str] | None = None,
        encoding: str | None = None,
        workers: int = DEFAULT_WORKERS,
        cap: int | None = None,
    ) -> None:
        self.paginate = paginate
        self.fetcher = fetcher
        self.context = context
        self.parser = parser
        self.headers = headers
        self.encoding = encoding
        self.workers = workers
        self.cap = cap

    def page_at(self, number: int, first_url: str) -> Document:
        url = render_url(
            self.paginate.url or "",
            {**dict(self.context), "page": number, "request_url": first_url},
        )
        response = self.fetcher.fetch("GET", url, headers=self.headers, encoding=self.encoding)
        return as_document(response, self.parser)


def walk_pages(
    first: Document,
    paginate: Paginate | None,
    fetcher: Fetcher,
    context: Mapping[str, Any],
    count_items: Callable[[Document], int] | None = None,
    parser: str = DEFAULT_PARSER,
    headers: Mapping[str, str] | None = None,
    encoding: str | None = None,
    workers: int = DEFAULT_WORKERS,
    limit: int | None = None,
) -> tuple[list[Document], bool]:
    """Every page of a paginated stage in order, and whether a limit truncated the result.

    The first page is the stage's own request; `paginate.url` produces the second onward, since
    sites routinely address the first page differently.

    *count_items* answers how many rows a page produced. A count rather than a boolean because
    `by: items` needs the number to address the page after it.
    """
    if paginate is None:
        return [first], False

    walk = Walk(paginate, fetcher, context, parser, headers, encoding, workers, limit)
    if paginate.next is not None:
        return _follow_links(first, walk)
    if paginate.last is not None:
        return _fetch_numbered(first, walk)
    return _until_empty(first, walk, count_items)


def _number(value: Any, first: Document, fallback: int) -> int:
    """A page number given literally or read off the first page.

    The largest match wins: a pager lists every page it can reach and the last bounds the walk.
    """
    if value is None:
        return fallback
    if isinstance(value, int):
        return value

    raw = extract(value, first)
    numbers = []
    for item in raw if isinstance(raw, list) else [raw]:
        try:
            numbers.append(int(str(item).strip()))
        except (TypeError, ValueError):
            continue
    return max(numbers) if numbers else fallback


def _fetch_numbered(first: Document, walk: Walk) -> tuple[list[Document], bool]:
    paginate = walk.paginate
    # Without `first`, the sequence was fixed at 2, 3, 4 and a site numbering from zero silently
    # lost a page while reporting success.
    origin = _number(paginate.first, first, 1)
    begin = origin + paginate.step
    end = _number(paginate.last, first, begin - paginate.step)
    wanted = list(range(begin, end + 1, paginate.step))

    truncated = bool(walk.cap and len(wanted) + 1 > walk.cap)
    if walk.cap:
        wanted = wanted[: max(0, walk.cap - 1)]
    if not wanted:
        return [first], truncated

    def one(page: int) -> Document:
        return walk.page_at(page, first.url)

    if paginate.runs_concurrently:
        with ThreadPoolExecutor(max_workers=max(1, walk.workers)) as pool:
            rest = list(pool.map(one, wanted))
    else:
        rest = [one(page) for page in wanted]

    return [first, *rest], truncated


def _until_empty(
    first: Document,
    walk: Walk,
    count_items: Callable[[Document], int] | None,
) -> tuple[list[Document], bool]:
    if count_items is None:
        raise FetchError("while: has_items needs a way to tell whether a page yielded rows")

    paginate = walk.paginate
    pages = [first]
    step = paginate.step
    page = _number(paginate.first, first, 1) + step
    window = min(max(1, walk.workers), SPECULATIVE_WORKERS) if paginate.runs_concurrently else 1

    while True:
        if walk.cap and len(pages) >= walk.cap:
            return pages, True

        wanted = list(range(page, page + window * step, step))
        if walk.cap:
            wanted = wanted[: walk.cap - len(pages)]

        # Speculative: nothing says how many pages there are, so a window is asked for together
        # and kept only up to the first that came back empty.
        batch = _fetch_window(wanted, walk, first.url, window)

        for document in batch:
            if document is None or count_items(document) <= 0:
                return pages, False
            pages.append(document)

        if len(batch) < len(wanted):
            return pages, bool(walk.cap and len(pages) >= walk.cap)
        page += len(wanted) * step


def _fetch_window(
    wanted: Sequence[int], walk: Walk, first_url: str, workers: int
) -> list[Document | None]:
    """The pages in *wanted*, in order.

    A failure is `None` rather than an exception: with `while`, the page after the last one is
    expected to fail, and that is how the walk learns where the end is.
    """

    def one(page: int) -> Document | None:
        try:
            return walk.page_at(page, first_url)
        except Exception:
            return None

    if len(wanted) == 1 or workers <= 1:
        return [one(wanted[0])] if wanted else []

    with ThreadPoolExecutor(max_workers=min(workers, len(wanted))) as pool:
        return list(pool.map(one, wanted))


def _follow_links(first: Document, walk: Walk) -> tuple[list[Document], bool]:
    pages = [first]
    seen = {first.url}
    current = first
    while True:
        if walk.cap and len(pages) >= walk.cap:
            return pages, True
        link = extract(walk.paginate.next, current, kind="url") if walk.paginate.next else None
        target = link[0] if isinstance(link, list) and link else link
        if not target or not isinstance(target, str):
            return pages, False
        # A spec's own regex handles a site reusing one link for "next page" and "next chapter";
        # a loop back to a page already seen is handled here.
        if target in seen:
            return pages, False
        seen.add(target)
        response = walk.fetcher.fetch("GET", target, headers=walk.headers, encoding=walk.encoding)
        current = as_document(response, walk.parser)
        pages.append(current)
