"""Performing a stage's requests, per RFC-0001 sections 3.6 and 3.7.

One object owns what every request of a crawl shares: the fetcher, the parser, the spec's headers
and its encoding. The stages used to pass those along one by one, and each forgot a different one,
so a site needing a header or a legacy encoding was read correctly for one page and wrongly for
the rest.

``page:`` reuses an already-fetched document rather than fetching a second time, and naming one
that has not run yet is an error rather than a refetch.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, MutableMapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from typing import Any
from urllib.parse import urljoin

from sourcelib.core.document import DEFAULT_PARSER, Document
from sourcelib.core.template import render_any, render_url
from sourcelib.extract import extract
from sourcelib.net.protocol import Fetched, Fetcher, FetchError
from sourcelib.spec.model import Request

__all__ = ["Client", "encode_payload", "harvest_form"]

#: A site answering in five seconds under a three-per-second budget needs roughly fifteen
#: requests waiting to keep that budget saturated.
DEFAULT_WORKERS = 16

#: A `while` walk is speculative, so its window is also what it can waste past the end.
SPECULATIVE_WORKERS = 4

Context = Mapping[str, Any]


class Client:
    """Turns a `Request` into documents."""

    def __init__(
        self,
        fetcher: Fetcher,
        *,
        parser: str = DEFAULT_PARSER,
        headers: Mapping[str, str] | None = None,
        encoding: str | None = None,
        pipes: Mapping[str, Any] | None = None,
        workers: int = DEFAULT_WORKERS,
    ) -> None:
        self.fetcher = fetcher
        self.parser = parser
        self.headers = dict(headers or {})
        self.encoding = encoding
        self.pipes = pipes
        self.workers = max(1, workers)

    # -- one document ----------------------------------------------------------------- #

    def fetch(
        self,
        request: Request,
        context: Context,
        documents: MutableMapping[str, Document] | None = None,
        default_url: str | None = None,
        yields: Callable[[Document], bool] | None = None,
    ) -> Document:
        """Perform *request* and return the document it produced.

        *documents* holds what earlier stages fetched. *default_url* is the stage's own address.
        *yields* decides whether an alternative in `from` produced anything, since only the
        caller knows what "items" means for its stage.
        """
        documents = documents if documents is not None else {}

        if request.page is not None:
            if request.page not in documents:
                raise FetchError(
                    f"page: {request.page!r} has not been fetched yet. Stages run search, novel, "
                    "toc, chapter, so a later one may reuse an earlier document but not the reverse"
                )
            return documents[request.page]

        if request.from_:
            return self._first_that_yields(request, context, documents, default_url, yields)

        if request.paginate is not None and isinstance(request.paginate.first, int):
            context = {**context, "page": request.paginate.first}

        document = self._with_renewal(request, context, documents, default_url)
        if request.name:
            documents[request.name] = document
        return document

    def _first_that_yields(
        self,
        request: Request,
        context: Context,
        documents: MutableMapping[str, Document],
        default_url: str | None,
        yields: Callable[[Document], bool] | None,
    ) -> Document:
        last: Document | None = None
        problems: list[str] = []
        for alternative in request.from_:
            try:
                document = self.fetch(alternative, context, documents, default_url)
                if yields is None or yields(document):
                    return document
                last = document
            except Exception as error:
                problems.append(repr(error))
        if last is not None:
            return last
        raise FetchError("no alternative in `from` produced a document: " + "; ".join(problems))

    def _with_renewal(
        self,
        request: Request,
        context: Context,
        documents: Mapping[str, Document],
        default_url: str | None,
    ) -> Document:
        """Perform once, and once more if a var the request used declares `renew` (section 3.5)."""
        used: dict[str, Any] = {}
        variables = context.get("vars") or {}
        tracked = {**context, "vars": _Recorder(variables, used)}
        try:
            return self._perform(request, tracked, documents, default_url)
        except Exception:
            renew = getattr(variables, "renew_stale", None)
            if renew is None or not renew(used):
                raise
            return self._perform(request, context, documents, default_url)

    def _perform(
        self,
        request: Request,
        context: Context,
        documents: Mapping[str, Document],
        default_url: str | None,
    ) -> Document:
        target = request.get or request.post
        url = render_url(target, context) if target else default_url
        if not url:
            raise FetchError("a request with no address needs a stage default")

        if request.render:
            return self._document(self.fetcher.render(url, wait_for=request.wait_for))

        headers = render_any({**self.headers, **request.headers}, context)
        encoding = request.encoding or self.encoding
        payload = render_any(request.payload, context)

        if request.form is not None:
            # With `get` the form is on the page that GET fetches and names its own action. With
            # `post` it is on the document already in scope.
            if request.get is not None:
                holder = self._document(
                    self.fetcher.fetch("GET", url, headers=headers, encoding=encoding)
                )
            else:
                found = documents.get("novel") or documents.get("search")
                if found is None:
                    raise FetchError("form with post needs a document already in scope")
                holder = found
            harvested, action = harvest_form(holder, request.form)
            url = url if request.post else action
            if not url:
                raise FetchError("the harvested form declares no action and no post url was given")
            kind, body = "form", {**harvested, **payload}
        elif request.post is not None:
            kind, body = encode_payload(payload, headers)
        else:
            return self._document(
                self.fetcher.fetch("GET", url, headers=headers, encoding=encoding)
            )

        return self._document(
            self.fetcher.fetch(
                "POST",
                url,
                headers=headers,
                form=body if kind == "form" else None,
                json=body if kind == "json" else None,
                encoding=encoding,
            )
        )

    def _document(self, response: Fetched) -> Document:
        return Document.from_html(
            response.text, url=response.url, parser=self.parser, headers=response.headers
        )

    # -- the pages after it ------------------------------------------------------------ #

    def pages(
        self,
        first: Document,
        request: Request,
        context: Context,
        count_items: Callable[[Document], int] | None = None,
        limit: int | None = None,
        default_url: str | None = None,
        documents: Mapping[str, Document] | None = None,
    ) -> tuple[list[Document], bool]:
        """Every page of a paginated stage in order, and whether *limit* truncated the result.

        Pages are assembled by index, never by completion order: chapter numbering is what
        consumers store and compare, so ordering by completion renumbers a library on every run.
        """
        paginate = request.paginate
        if paginate is None:
            return [first], False
        if paginate.next is not None:
            return self._follow_links(first, request, context, limit)

        later = _later_request(request)

        def one(number: int) -> Document:
            return self._with_renewal(
                later,
                {**context, "page": number, "request_url": first.url},
                documents or {},
                default_url,
            )

        # A rendered page is a browser page load, so those are walked one at a time.
        workers = self.workers if paginate.runs_concurrently and not request.render else 1
        begin = self._number(paginate.first, first, 1) + paginate.step

        if paginate.last is None:
            if count_items is None:
                raise FetchError("while: has_items needs a way to tell whether a page yielded rows")
            numbers = count(begin, paginate.step)
            return _until_empty(first, one, numbers, count_items, workers, limit)

        # Without `first`, the sequence was fixed at 2, 3, 4 and a site numbering from zero
        # silently lost a page while reporting success.
        end = self._number(paginate.last, first, begin - paginate.step)
        wanted = list(range(begin, end + 1, paginate.step))
        truncated = bool(limit and len(wanted) + 1 > limit)
        if limit:
            wanted = wanted[: max(0, limit - 1)]
        return [first, *_in_order(one, wanted, workers)], truncated

    def _number(self, value: Any, first: Document, fallback: int) -> int:
        """A page number given literally or read off the first page.

        The largest match wins: a pager lists every page it can reach and the last bounds the walk.
        """
        if value is None:
            return fallback
        if isinstance(value, int):
            return value
        raw = extract(value, first, pipes=self.pipes)
        numbers = []
        for item in raw if isinstance(raw, list) else [raw]:
            try:
                numbers.append(int(str(item).strip()))
            except ValueError:
                continue
        return max(numbers, default=fallback)

    def _follow_links(
        self, first: Document, request: Request, context: Context, limit: int | None
    ) -> tuple[list[Document], bool]:
        assert request.paginate is not None and request.paginate.next is not None
        later = _later_request(request)
        pages = [first]
        seen = {first.url}
        while not (limit and len(pages) >= limit):
            link = extract(request.paginate.next, pages[-1], kind="url", pipes=self.pipes)
            target = link[0] if isinstance(link, list) and link else link
            # A spec's own regex handles a site reusing one link for "next page" and "next
            # chapter"; a loop back to a page already seen is handled here.
            if not target or not isinstance(target, str) or target in seen:
                return pages, False
            seen.add(target)
            pages.append(self._with_renewal(later, context, {}, target))
        return pages, True


def _later_request(request: Request) -> Request:
    """The request producing the pages after the first.

    `paginate.url` replaces the address and is a GET; without one the request repeats itself with
    `{page}` advanced, which is how a POST or a form is paged. Headers, encoding and `render`
    apply either way.
    """
    assert request.paginate is not None
    if request.paginate.url is None and request.paginate.next is None:
        return request
    return Request.model_construct(
        get=request.paginate.url,
        headers=request.headers,
        encoding=request.encoding,
        render=request.render,
        wait_for=request.wait_for,
    )


def _in_order(one: Callable[[int], Any], wanted: Sequence[int], workers: int) -> list[Any]:
    if workers <= 1 or len(wanted) <= 1:
        return [one(number) for number in wanted]
    with ThreadPoolExecutor(max_workers=min(workers, len(wanted))) as pool:
        return list(pool.map(one, wanted))


def _until_empty(
    first: Document,
    one: Callable[[int], Document],
    numbers: count[int],
    count_items: Callable[[Document], int],
    workers: int,
    limit: int | None,
) -> tuple[list[Document], bool]:
    """Walk until a page yields nothing.

    Speculative: nothing says how many pages there are, so a window is asked for together and
    kept only up to the first that came back empty.
    """

    def attempt(number: int) -> Document | None:
        # The page after the last is expected to fail, and that is how the walk finds the end.
        try:
            return one(number)
        except Exception:
            return None

    pages = [first]
    window = min(workers, SPECULATIVE_WORKERS)
    while not (limit and len(pages) >= limit):
        size = min(window, limit - len(pages)) if limit else window
        for document in _in_order(attempt, [next(numbers) for _ in range(size)], workers):
            if document is None or count_items(document) <= 0:
                return pages, False
            pages.append(document)
    return pages, True


class _Recorder(Mapping[str, Any]):
    """The vars a request reads, remembered so a refusal can renew exactly those."""

    def __init__(self, inner: Mapping[str, Any], used: dict[str, Any]) -> None:
        self._inner = inner
        self._used = used

    def __getitem__(self, key: str) -> Any:
        self._used[key] = value = self._inner[key]
        return value

    def __iter__(self):
        return iter(self._inner)

    def __len__(self) -> int:
        return len(self._inner)

    def __contains__(self, key: object) -> bool:
        return key in self._inner


def encode_payload(
    payload: Mapping[str, Any], headers: Mapping[str, str]
) -> tuple[str, Mapping[str, Any]]:
    """Decide how a body goes on the wire, as ("json" | "form", body).

    A payload holding a nested object, a list, a boolean or a number cannot be form-encoded. An
    explicit content-type header overrides that, which is how an API whose body happens to be
    flat strings says so.
    """
    declared = next((v for k, v in headers.items() if k.lower() == "content-type"), None)
    if declared:
        return ("json" if "json" in declared.lower() else "form", payload)
    flat = all(isinstance(value, str) for value in payload.values())
    return ("form" if flat else "json", payload)


def harvest_form(document: Document, selector: str) -> tuple[dict[str, str], str | None]:
    """Read a form's inputs and its action.

    A body carrying hidden inputs, a verification token or a per-visit state blob cannot have
    those values hardcoded, so they are read off the form.
    """
    if document.node is None:
        raise FetchError("harvesting a form needs a parsed document")
    form = document.node.select_one(selector)
    if form is None:
        raise FetchError(f"form selector {selector!r} matched nothing")

    values = {
        str(field["name"]): str(field.get("value") or "")
        for field in form.select("input[name], select[name], textarea[name]")
        if field["name"]
    }
    action = form.get("action")
    return values, urljoin(document.url, str(action)) if action else (document.url or None)
