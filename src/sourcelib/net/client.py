"""Performing a stage's requests, per format section 6.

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
from urllib.parse import urljoin, urlsplit

from sourcelib.core.document import DEFAULT_PARSER, Document
from sourcelib.core.template import render_any, render_url
from sourcelib.extract import extract
from sourcelib.net.protocol import Fetched, Fetcher, FetchError, NoSuchPage, cancelled_by
from sourcelib.spec.model import Request

__all__ = ["Client", "encode_payload", "harvest_form"]

#: A site answering in five seconds under a three-per-second budget needs roughly fifteen
#: requests waiting to keep that budget saturated.
DEFAULT_WORKERS = 16

#: A `while` walk is speculative, so its window is also what it can waste past the end.
SPECULATIVE_WORKERS = 4

#: The most pages one stage reads. The count comes from the site, as a number on its pager or as
#: one more link, so without a ceiling the site decides how much is fetched and held. Far above
#: any real list: ten thousand chapters at ten to a page is a thousand pages.
MAX_PAGES = 10_000

#: What a site answers for a page it has not got: not found, and gone.
NO_SUCH_PAGE = frozenset({404, 410})

Context = Mapping[str, Any]


def _require_web(url: str) -> None:
    """Refuse an address that is not a website's (format section 11).

    Here as well as in the HTTP layer, because a link on a page is fetched like any other address
    and not every `Fetcher` is one that checks.
    """
    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError:
        scheme = ""
    if scheme not in ("http", "https"):
        raise FetchError(f"{url!r} is not an http or https address")


def _is_no_such_page(error: BaseException) -> bool:
    """Whether *error* is the site saying it has no such page (format section 6.9).

    The status is read off the error's `response`, where an HTTP library puts it, so this module
    knows the answer without knowing the library. A browser has no response, and what it met is on
    the error itself. A rate limit, a challenge and a connection that failed carry no such status,
    and neither does any other one a site answers with.
    """
    if isinstance(error, NoSuchPage):
        return True
    status = getattr(getattr(error, "response", None), "status_code", None)
    return (getattr(error, "status", None) if status is None else status) in NO_SUCH_PAGE


def _endless(pages: int, ceiling: int) -> FetchError:
    return FetchError(
        f"read {pages} pages without reaching the last, and a stage reads at most {ceiling}"
    )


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
        max_pages: int = MAX_PAGES,
    ) -> None:
        self.fetcher = fetcher
        self.parser = parser
        self.headers = dict(headers or {})
        self.encoding = encoding
        self.pipes = pipes
        self.workers = max(1, workers)
        self.max_pages = max(1, max_pages)
        self._cancelled = cancelled_by(fetcher)

    # -- one document ----------------------------------------------------------------- #

    def fetch(
        self,
        request: Request,
        context: Context,
        documents: MutableMapping[str, Document] | None = None,
        default_url: str | None = None,
        yields: Callable[[Document], bool] | None = None,
        failures: list[Exception] | None = None,
    ) -> Document:
        """Perform *request* and return the document it produced.

        *documents* holds what earlier stages fetched. *default_url* is the stage's own address.
        *yields* decides whether an alternative in `from` produced anything, since only the
        caller knows what "items" means for its stage. *failures* is given the errors of the
        alternatives that failed, also when another one was used.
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
            return self._first_that_yields(
                request, context, documents, default_url, yields, failures
            )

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
        failures: list[Exception] | None,
    ) -> Document:
        last: Document | None = None
        failures = failures if failures is not None else []
        for alternative in request.from_:
            try:
                document = self.fetch(alternative, context, documents, default_url)
                if yields is None or yields(document):
                    return document
                last = document
            except self._cancelled:
                # Taken for a failure it lost to the next alternative, which was asked all the
                # same, and whoever had cancelled was told that the site gave no document.
                raise
            except Exception as error:
                failures.append(error)
        if last is not None:
            return last
        problems = "; ".join(map(repr, failures))
        raise FetchError(
            f"no alternative in `from` produced a document: {problems}"
        ) from ExceptionGroup("every alternative in `from` failed", failures)

    def _with_renewal(
        self,
        request: Request,
        context: Context,
        documents: Mapping[str, Document],
        default_url: str | None,
    ) -> Document:
        """Perform once, and once more if a var the request used declares `renew` (section 5.5)."""
        used: dict[str, Any] = {}
        variables = context.get("vars") or {}
        tracked = {**context, "vars": _Recorder(variables, used)}
        try:
            return self._perform(request, tracked, documents, default_url)
        except self._cancelled:
            raise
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
        _require_web(url)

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
            _require_web(url)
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
            return _until_empty(first, one, numbers, count_items, workers, limit, self.max_pages)

        # Without `first`, the sequence was fixed at 2, 3, 4 and a site numbering from zero
        # silently lost a page while reporting success.
        end = self._number(paginate.last, first, begin - paginate.step)
        # Counted before anything is listed: the number is the site's, and a list of a billion
        # page numbers is held before the first of them is fetched.
        more = max(0, (end - begin) // paginate.step + 1)
        truncated = bool(limit and more + 1 > limit)
        if limit:
            more = min(more, max(0, limit - 1))
        if more + 1 > self.max_pages:
            raise FetchError(
                f"`last` reads as {more + 1} pages, and a stage reads at most {self.max_pages}"
            )
        wanted = [begin + index * paginate.step for index in range(more)]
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
            if len(pages) >= self.max_pages:
                raise _endless(len(pages), self.max_pages)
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
    ceiling: int = MAX_PAGES,
) -> tuple[list[Document], bool]:
    """Walk until a page yields nothing, or the site has no such page.

    Speculative: nothing says how many pages there are, so a window is asked for together and
    kept only up to the first that came back empty. A site that answers every number with rows
    never does, which is what *ceiling* is for.

    Any other failure is raised. Every failure used to end the walk, so a page the site refused
    in the middle of a list left a novel with the chapters before it and no error.
    """

    def attempt(number: int) -> Document | Exception:
        # Kept and not raised here: a window reaches past the end, and what failed out there
        # must not count once an earlier page of the window has ended the walk.
        try:
            return one(number)
        except Exception as error:
            return error

    pages = [first]
    window = min(workers, SPECULATIVE_WORKERS)
    while not (limit and len(pages) >= limit):
        if len(pages) >= ceiling:
            raise _endless(len(pages), ceiling)
        size = min(window, limit - len(pages)) if limit else window
        for outcome in _in_order(attempt, [next(numbers) for _ in range(size)], workers):
            if isinstance(outcome, Exception):
                if _is_no_such_page(outcome):
                    return pages, False
                raise outcome
            if count_items(outcome) <= 0:
                return pages, False
            pages.append(outcome)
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
