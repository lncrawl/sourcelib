"""The scraper-backed Fetcher.

Imported only when fetching is actually wanted, so `pip install lncrawl-sourcelib` stays light
enough for a spec author and for the definitions repository's CI. Everything else in this
package works without it.

The HTTP layer below learns per origin what works, so nothing here configures addresses,
impersonation profiles or pacing. A spec declares facts about a site's *content*, and the
layer discovers how to reach it.
"""

from __future__ import annotations

import os
from typing import Any, Mapping, Optional
from urllib.parse import urlencode

from sourcelib.fetch import Fetched, FetchError

__all__ = ["ScraperFetcher", "requires_scraper", "solver"]

_MISSING = "fetching needs the scraper. Install it with: pip install 'lncrawl-sourcelib[fetch]'"


def requires_scraper() -> Any:
    """Import scraper, or explain how to get it."""
    try:
        # An optional extra, so a type checker cannot resolve it in a base install. Ignored
        # here rather than by adding it as a hard dependency, which would make every spec
        # author install an HTTP stack to validate YAML.
        import scraper  # type: ignore[import-not-found]
    except ImportError as error:  # pragma: no cover - depends on the installed extras
        raise FetchError(_MISSING) from error
    return scraper


#: How the browser presents itself, from the environment.
BROWSER_MODES = ("auto", "headed", "headless")


def _requested_mode() -> str:
    """The solver mode `SOURCELIB_BROWSER` asks for, defaulting to `auto`.

    An unrecognised value falls back rather than raising: a typo in an environment variable must
    not stop a crawl that never needed a browser at all.
    """
    mode = os.environ.get("SOURCELIB_BROWSER", "").strip().lower()
    return mode if mode in BROWSER_MODES else "auto"


def solver() -> Any:
    """A browser solver when this machine can run one, else None.

    Challenge solving belongs to the layer underneath, but it cannot solve with a browser
    nobody gave it: without this the config carried no solver, so `request.render` was a field
    the interpreter could never honour and a challenged host had no way past its own front page.

    Absent is not an error. A browser is heavy and most runs never need one, so a machine with
    neither the `cdp` extra nor a Chromium-family build behaves exactly as before rather than
    refusing to fetch.
    """
    try:
        import websockets  # type: ignore[import-not-found]  # noqa: F401
        from scraper.browsers import pick_chromium  # type: ignore[import-not-found]
        from scraper.cdp import CdpSolver  # type: ignore[import-not-found]
    except ImportError:  # pragma: no cover - depends on the installed extras
        return None
    if pick_chromium() is None:  # pragma: no cover - depends on the machine
        return None
    # `auto` runs hidden first and shows a window only when that fails, and only where there is a
    # display to show it on. A headless-only solver can never clear a challenge that wants a person,
    # and a headed-only one spends their attention on the solves that never needed one.
    #
    # `SOURCELIB_BROWSER=headed` forces the window up front. Unattended, `auto` spends most of its
    # budget hidden and then waits out the rest for somebody who is not there, so a host that only
    # a person can clear reads as permanently blocked. That is a measurement about the run, not
    # about the host, and this is how someone sitting at the machine says so.
    return CdpSolver(mode=_requested_mode())


def _form_body(form: Mapping[str, Any], encoding: Optional[str]) -> Any:
    """The form as the site expects to read it.

    A source that declares an `encoding` is one whose pages are not UTF-8, and its search form
    reads what it is sent in that same encoding. Handing the client a mapping encodes it as UTF-8
    whatever the source said, and the site then searches for mojibake: measured on a GBK host, the
    endpoint answered 1,336 bytes and no rows for a UTF-8 body and 3,954 bytes with the novel for
    the same query encoded as GBK. No error either way, which is the part that makes it worth
    handling rather than documenting.

    Left as a mapping when there is no encoding to apply, so the client keeps its own defaults.
    """
    if not encoding or encoding.lower().replace("_", "-") in ("utf-8", "utf8"):
        return dict(form)
    try:
        return urlencode(
            {k: "" if v is None else str(v) for k, v in form.items()}, encoding=encoding
        )
    except (LookupError, UnicodeEncodeError):
        # An unknown codec, or a query the site's encoding cannot spell. Sending UTF-8 is what
        # this did before and finds nothing; refusing would fail a stage the caller can still use.
        return dict(form)


class ScraperFetcher:
    """Adapts `scraper.Scraper` to the protocol the fetch engine expects.

    Deliberately thin. Rate limiting, retries, address rotation and challenge solving all
    belong to the layer underneath, and reimplementing any of them here would compete with
    state it has already learned. The one thing it must supply is the browser that layer solves
    with, since only the caller knows whether this machine has one.
    """

    def __init__(self, session: Any = None, origin: str = "", rate_limit: float = 0.0) -> None:
        if session is None:
            scraper = requires_scraper()
            session = scraper.Scraper(origin=origin, config=scraper.ScraperConfig(browser=solver()))
            if origin and rate_limit > 0:
                # Pace by origin rather than per call, so concurrent pages share one budget.
                session.state.pacer.learn(session.state.memory.key(origin), 1.0 / rate_limit)
        self.session = session

    def fetch(
        self,
        method: str,
        url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        form: Optional[Mapping[str, Any]] = None,
        json: Any = None,
        encoding: Optional[str] = None,
    ) -> Fetched:
        options: dict = {}
        if headers:
            options["headers"] = dict(headers)
        if form is not None:
            options["data"] = _form_body(form, encoding)
            if isinstance(options["data"], str):
                options.setdefault("headers", {}).setdefault(
                    "Content-Type", f"application/x-www-form-urlencoded; charset={encoding}"
                )
        if json is not None:
            options["json"] = json

        response = self.session.fetch(method.upper(), url, **options)
        if encoding:
            # A site serving a legacy encoding usually declares none, or declares it wrongly.
            response.encoding = encoding
        return Fetched(
            url=str(response.url),
            text=response.text,
            headers=dict(response.headers),
            status=int(response.status_code),
        )

    def render(self, url: str, *, wait_for: Optional[str] = None) -> Fetched:
        """Run the page's scripts and read what they produced.

        Far slower and heavier than an HTTP fetch, so a spec should set `render` only on a
        stage that does not work without it.
        """
        markup = self.session.render(url, wait_for=wait_for)
        return Fetched(url=url, text=markup, headers={}, status=200)

    def close(self) -> None:
        closer = getattr(self.session, "close", None)
        if callable(closer):
            closer()

    def __enter__(self) -> "ScraperFetcher":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
