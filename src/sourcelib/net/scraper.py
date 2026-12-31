"""The scraper-backed Fetcher, and the only place this package touches the extra.

Deliberately thin: rate limiting, retries, address rotation and challenge solving belong to the
layer underneath, and reimplementing any of them here would compete with state it has learned.
"""

from __future__ import annotations

import codecs
import inspect
import os
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode

from sourcelib.net.protocol import Fetched, FetchError

__all__ = [
    "BROWSER_MODES",
    "DEFAULT_APP_NAME",
    "ScraperFetcher",
    "UndescribedFetcher",
    "config",
    "describe_failure",
    "requires_scraper",
    "solver",
]

_MISSING = "fetching needs the scraper. Install it with: pip install 'lncrawl-sourcelib[fetch]'"

#: How the browser presents itself, from `SOURCELIB_BROWSER`.
BROWSER_MODES = ("auto", "headed", "headless")

#: What the app calls itself, and so what a definition is tried and recorded under.
DEFAULT_APP_NAME = "lncrawl"

#: The encoding a page names in its markup, and how far down one is looked for. The standard asks for
#: it in the first 1024 bytes, and real pages put a comment above it.
_META_CHARSET = re.compile(rb"<meta[^>]+charset\s*=\s*[\"']?\s*([\w\-:.+]+)", re.IGNORECASE)
_META_WITHIN = 4096


def requires_scraper() -> Any:
    """Import scraper, or explain how to get it."""
    try:
        import scraper  # type: ignore[import-not-found]
    except ImportError as error:  # pragma: no cover
        raise FetchError(_MISSING) from error
    return scraper


def describe_failure(error: BaseException, url: str = "") -> list[str]:
    """Why a retrieval failed, in the scraper's words.

    Its `failure` module exists because every consumer wrote this mapping itself and two would
    disagree. Falls back to the exception's own text where the extra is absent.
    """
    try:
        from scraper.failure import summarise  # type: ignore[import-not-found]
    except ImportError:  # pragma: no cover
        return [str(error).strip() or type(error).__name__]
    try:
        lines = [line for line in summarise(error, url=url) if line]
    except Exception:  # pragma: no cover - a diagnosis must never replace the failure
        lines = []
    return lines or [str(error).strip() or type(error).__name__]


def failure_text(error: BaseException) -> str:
    """Why a trial ended, in a line: in the scraper's words where the site or a browser did it.

    Anything else is a fault of the spec, of a hook or of this package, and is named by its type.
    """
    named = f"{type(error).__name__}: {error}"
    try:
        from scraper.failure import FAILED, failure_kind  # type: ignore[import-not-found]
    except ImportError:  # pragma: no cover
        return named
    return named if failure_kind(error) == FAILED else " ".join(describe_failure(error))


def _requested_mode() -> str:
    """An unrecognised value falls back: a typo must not stop a crawl that never needed one."""
    mode = os.environ.get("SOURCELIB_BROWSER", "").strip().lower()
    return mode if mode in BROWSER_MODES else "auto"


def _requested_name() -> str:
    """The name given at a site that challenges every browser, from `SOURCELIB_APP_NAME`.

    The app's own by default, so that a site is read here as the app will read it. Set it to
    nothing to never ask under a name.
    """
    return os.environ.get("SOURCELIB_APP_NAME", DEFAULT_APP_NAME).strip()


def _wants_tick() -> bool:
    """Whether the hidden browser may press the box of a check. `SOURCELIB_TICK=0` says no."""
    return os.environ.get("SOURCELIB_TICK", "1").strip().lower() not in ("0", "false", "no", "off")


def _accepted(target: Any, options: dict[str, Any]) -> dict[str, Any]:
    """Those of *options* that this version of the scraper knows.

    The extra allows releases from before either existed, and an option they do not know is a
    `TypeError` where a crawl without it would have worked.
    """
    try:
        known = inspect.signature(target).parameters
    except (TypeError, ValueError):  # pragma: no cover
        return {}
    if any(each.kind is inspect.Parameter.VAR_KEYWORD for each in known.values()):
        return dict(options)
    return {name: value for name, value in options.items() if name in known}


def solver() -> Any:
    """A browser solver when this machine can run one, else None.

    Absent is not an error: a browser is heavy and most runs never need one. `auto` runs hidden
    first and shows a window only where there is a display; `headed` forces one up front, since
    unattended `auto` waits out its budget for somebody who is not there.
    """
    try:
        from scraper.browsers import pick_chromium  # type: ignore[import-not-found]
        from scraper.cdp import CdpSolver  # type: ignore[import-not-found]
    except ImportError:  # pragma: no cover
        return None
    if pick_chromium() is None:  # pragma: no cover
        return None
    return CdpSolver(mode=_requested_mode(), **_accepted(CdpSolver, {"tick": _wants_tick()}))


def config() -> Any:
    """How this package asks a site when nobody handed it a session: as the app does."""
    scraper = requires_scraper()
    options: dict[str, Any] = {}
    name = _requested_name()
    if name:
        options["app_name"] = name
    return scraper.ScraperConfig(browser=solver(), **_accepted(scraper.ScraperConfig, options))


def _form_body(form: Mapping[str, Any], encoding: str | None) -> Any:
    """A source declaring an `encoding` reads its search form in that encoding too.

    Handing the client a mapping encodes UTF-8 whatever the source said, and the site then
    searches for mojibake and answers 200 with no rows.
    """
    if not encoding or encoding.lower().replace("_", "-") in ("utf-8", "utf8"):
        return dict(form)
    try:
        return urlencode(
            {k: "" if v is None else str(v) for k, v in form.items()}, encoding=encoding
        )
    except (LookupError, UnicodeEncodeError):
        return dict(form)


class ScraperFetcher:
    """Adapts `scraper.Scraper` to the protocol the fetch engine expects."""

    _render_options: Mapping[str, Any] = {}

    def __init__(self, session: Any = None, origin: str = "", rate_limit: float = 0.0) -> None:
        if session is None:
            scraper = requires_scraper()
            session = scraper.Scraper(origin=origin, config=config())
            if origin and rate_limit > 0:
                # By origin rather than per call, so concurrent pages share one budget.
                session.state.pacer.learn(session.state.memory.key(origin), 1.0 / rate_limit)
        self.session = session

    @property
    def cancelled(self) -> tuple[type[BaseException], ...]:
        """What a request of the session raises once somebody has called `abort()`."""
        try:
            from scraper import Aborted  # type: ignore[import-not-found]
        except ImportError:  # pragma: no cover - a session of the caller's own
            return ()
        return (Aborted,)

    def fetch(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        form: Mapping[str, Any] | None = None,
        json: Any = None,
        data: bytes | None = None,
        encoding: str | None = None,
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
        if data is not None:
            options["data"] = data

        response = self.session.fetch(method.upper(), url, **options)
        encoding = encoding or self._declared_encoding(response)
        if encoding:
            # A site serving a legacy encoding usually declares none, or declares it wrongly.
            response.encoding = encoding
        return Fetched(
            url=str(response.url),
            text=response.text,
            headers=dict(response.headers),
            status=int(response.status_code),
        )

    def render(self, url: str, *, wait_for: str | None = None) -> Fetched:
        """Far slower than an HTTP fetch, so a spec should set `render` only where it must."""
        page = self.session.render(url, wait_for=wait_for, **self._render_options)
        # Where the browser ended, since a link on the page is relative to that. Without the
        # fragment, which a script adds and an address built from this one would carry along.
        landed = str(getattr(page, "url", "") or url)
        if "#" not in url:
            landed = landed.partition("#")[0]
        status = int(getattr(page, "status", 0) or 200)
        return Fetched(url=landed, text=str(page), headers={}, status=status)

    def _declared_encoding(self, response: Any) -> str | None:
        """An encoding to use where the caller names none. A spec names it if it has to."""
        return None

    def close(self) -> None:
        closer = getattr(self.session, "close", None)
        if callable(closer):
            closer()

    def __enter__(self) -> ScraperFetcher:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


class UndescribedFetcher(ScraperFetcher):
    """For a site without a spec, so nothing says its encoding or what a rendered page is good for."""

    #: Opening the page in a browser is a guess here, so it gets less time than a spec does.
    _render_options = {"timeout": 45.0}

    def _declared_encoding(self, response: Any) -> str | None:
        """What the page itself declares, where the header of the response does not say."""
        header = next((v for k, v in response.headers.items() if k.lower() == "content-type"), "")
        found = _META_CHARSET.search(response.content[:_META_WITHIN])
        if "charset=" in str(header).lower() or not found:
            return None
        name = found[1].decode("ascii")
        try:
            codecs.lookup(name)
        except LookupError:
            return None
        return name
