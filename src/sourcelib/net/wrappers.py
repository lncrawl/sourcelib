"""Fetchers that wrap another one.

Each of these is a decorator rather than a change to the protocol, because each concern belongs
to something other than a stage: rendering belongs to a request, authentication and refusal
detection belong to the session, and answering from a mapping belongs to a test or a recording.
Folding any of them into `Fetcher` would make every implementation grow a parameter it does not
use.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from threading import Lock
from typing import Any

from sourcelib.net.protocol import Fetched, Fetcher, FetchError

__all__ = ["MappingFetcher", "RenderingFetcher", "SessionFetcher"]


class RenderingFetcher:
    """A Fetcher whose GETs go through the browser.

    `render` is declared on a request, and the pages after the first come from `walk_pages`,
    which only ever calls `fetch`. Without this a challenged host renders its first page and
    plain-fetches the rest, which fails on exactly the sites that needed rendering: one measured
    host served page one and answered every later page with a managed challenge.

    Only a GET is redirected. Nothing paginates over a POST, and turning one into a rendered GET
    would silently drop its body.
    """

    __slots__ = ("_inner", "_wait_for")

    def __init__(self, inner: Fetcher, wait_for: str | None = None) -> None:
        self._inner = inner
        self._wait_for = wait_for

    def fetch(self, method: str, url: str, **kwargs: Any) -> Fetched:
        if method.upper() != "GET":
            return self._inner.fetch(method, url, **kwargs)
        return self._inner.render(url, wait_for=self._wait_for)

    def render(self, url: str, *, wait_for: str | None = None) -> Fetched:
        return self._inner.render(url, wait_for=wait_for or self._wait_for)


class SessionFetcher:
    """Authenticates once and diagnoses every response, per RFC-0001 section 7.2.

    Both points belong to the session and not to a stage, so there is no field for either to
    replace.

    `login` runs once, behind a lock, before the first request: chapter bodies are fetched
    concurrently, so without one an unauthenticated crawl would send as many logins as it has
    threads. `check_response` raises `FetchError` rather than a crawl error, because a refusal is
    exactly what a `from` alternative should be allowed to lose to.
    """

    def __init__(
        self,
        inner: Fetcher,
        check: Callable[[Any, Any], Any] | None = None,
        login: Callable[[Any], Any] | None = None,
        ctx: Any = None,
    ) -> None:
        self._inner = inner
        self._check = check
        self._login = login
        self._ctx = ctx
        self._logged_in = login is None
        self._lock = Lock()

    def fetch(self, method: str, url: str, **kwargs: Any) -> Any:
        self._authenticate()
        return self._diagnose(self._inner.fetch(method, url, **kwargs), url)

    def render(self, url: str, *, wait_for: str | None = None) -> Any:
        self._authenticate()
        return self._diagnose(self._inner.render(url, wait_for=wait_for), url)

    def _authenticate(self) -> None:
        if self._logged_in:
            return
        with self._lock:
            if self._logged_in or self._login is None:
                return
            self._login(self._ctx)
            self._logged_in = True

    def _diagnose(self, response: Any, url: str) -> Any:
        if self._check is None:
            return response
        # Anything truthy is a diagnosis. Returning nothing is how a hook says "this is a page",
        # which keeps the common case a bare `return` rather than a sentinel.
        verdict = self._check(response, self._ctx)
        if verdict:
            raise FetchError(f"{url} was refused: {verdict}")
        return response


class MappingFetcher:
    """Answers from a mapping of URL to response.

    One class for the two callers that need it: a test stubbing a site, and a fixture replaying
    a recorded one. Those were two near-identical classes in two modules, which meant a fix to
    how a replayed response is built reached only one of them.

    A recorded entry is a mapping with `text`, `final_url`, `status` and `headers`; a test may
    give a bare string, a `(body, headers)` pair or a `Fetched`. Everything requested is
    remembered, so a caller can assert on the calls and a replay can report what was missing.
    """

    def __init__(self, pages: Mapping[str, Any]) -> None:
        self.pages = dict(pages)
        self.calls: list[tuple[str, str]] = []
        self.bodies: list[dict[str, Any]] = []
        self.missing: list[str] = []

    def fetch(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        form: Mapping[str, Any] | None = None,
        json: Any = None,
        encoding: str | None = None,
    ) -> Fetched:
        self.calls.append((method, url))
        self.bodies.append(
            {"form": form, "json": json, "encoding": encoding, "headers": dict(headers or {})}
        )
        if url not in self.pages:
            self.missing.append(url)
            # A spec reaching a URL the mapping does not hold usually means the spec changed its
            # request, which is worth reporting rather than silently passing.
            raise FetchError(
                f"nothing recorded for {url}. Re-record if the spec changed on purpose"
            )
        return _as_fetched(url, self.pages[url])

    def render(self, url: str, *, wait_for: str | None = None) -> Fetched:
        self.calls.append(("RENDER", url))
        return self.fetch("GET", url)


def _as_fetched(url: str, recorded: Any) -> Fetched:
    if isinstance(recorded, Fetched):
        return recorded
    if isinstance(recorded, tuple):
        body, response_headers = recorded
        return Fetched(url, body, response_headers)
    if isinstance(recorded, Mapping):
        return Fetched(
            url=recorded.get("final_url") or url,
            text=recorded.get("text", ""),
            headers=recorded.get("headers") or {},
            status=int(recorded.get("status", 200)),
        )
    return Fetched(url, str(recorded))
