"""Writing the first version of a spec from nothing but a link.

Most new sites run a platform some base already reads, and the author's job is to find out which.
This does that by trying all of them and keeping the one that reads the novel. Nothing here
recognises a platform by its markup: a list of markers would have to be kept in step with the
bases, and a site can carry a theme's markers and still not be readable by its base.
"""

from __future__ import annotations

import re
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.parse import urljoin, urlsplit

from sourcelib.core.document import Document
from sourcelib.core.urls import normalise_host, origin_of
from sourcelib.net.protocol import Fetched, Fetcher, FetchError
from sourcelib.repository import Repository
from sourcelib.tools.trial import Trial, run_trial

__all__ = ["Attempt", "Draft", "SharingFetcher", "blank", "draft", "novel_links"]

#: Bases tried at once. They mostly wait on the same page, and the host's pace still applies.
WORKERS = 6

#: Bases whose chapters are read, out of those that found any. Reading them all would ask the
#: site for dozens of pages to settle what the first few usually do.
FINALISTS = 5

#: Links to try when the address given is not a novel's.
LINKS = 3

#: Shorter than this is a teaser, a password form or a login notice, not a chapter.
READABLE = 400

_NOVEL_PATH = re.compile(
    r"/(?:novels?|series|story|stories|books?|manga|webnovels?|light-novels?|category|tag"
    r"|search/label|projects?)/[^/]+/?$",
    re.IGNORECASE,
)


class SharingFetcher:
    """Asks for each thing once, however many bases want it.

    Every base starts from the novel's page, and several share the request after it. A failure is
    remembered as well: a site without an endpoint is asked for it once, not once per base.
    """

    def __init__(self, inner: Fetcher) -> None:
        self._inner = inner
        self._answers: dict[str, Future[Fetched]] = {}
        self._lock = Lock()
        #: Whether a page may be opened in a browser, and whether a base wanted one while it was not.
        #: One render can wait a minute for something the page of another platform never shows.
        self.may_render = False
        self.wanted_render = False

    def fetch(self, method: str, url: str, **options: Any) -> Fetched:
        key = repr((method, url, sorted((k, repr(v)) for k, v in options.items() if v)))
        return self._once(key, lambda: self._inner.fetch(method, url, **options))

    def render(self, url: str, *, wait_for: str | None = None) -> Fetched:
        if not self.may_render:
            self.wanted_render = True
            raise FetchError(f"{url} was not opened in a browser")
        key = repr(("RENDER", url, wait_for))
        return self._once(key, lambda: self._inner.render(url, wait_for=wait_for))

    def _once(self, key: str, ask: Any) -> Fetched:
        with self._lock:
            answer = self._answers.get(key)
            mine = answer is None
            if answer is None:
                answer = self._answers[key] = Future()
        if mine:
            try:
                answer.set_result(ask())
            except Exception as error:
                answer.set_exception(error)
        return answer.result()


class _Watching:
    """Notes whether a base asked anyone but the site itself."""

    def __init__(self, inner: Fetcher, host: str) -> None:
        self._inner = inner
        self._host = host
        self.outside = False

    def fetch(self, method: str, url: str, **options: Any) -> Fetched:
        self.outside = self.outside or normalise_host(url) != self._host
        return self._inner.fetch(method, url, **options)

    def render(self, url: str, *, wait_for: str | None = None) -> Fetched:
        return self._inner.render(url, wait_for=wait_for)


@dataclass
class Attempt:
    """How one base did against the site."""

    base: str
    chapters: int = 0
    readable: int = 0
    sampled: int = 0
    #: Fields of the novel it found, and whether it had to ask another host for the list. Both
    #: only settle a tie. A WordPress site joined to WordPress.com answers in both places, and its
    #: own address is the one that keeps working.
    fields: int = 0
    outside: bool = False
    error: str | None = None

    @property
    def share(self) -> float:
        return self.readable / self.sampled if self.sampled else 0.0

    @property
    def ok(self) -> bool:
        """Most of the chapters looked at were chapters.

        Not all, because a real list may hold a notice or a locked chapter.
        """
        return self.share > 0.5


@dataclass
class Draft:
    """A spec that could be saved, and what every base made of the site.

    `text` is always a document to start from. When `ok` is false nothing read the site and it
    names no base.
    """

    host: str
    url: str
    text: str
    base: str | None = None
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.base is not None

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "ok": self.ok}


def draft(url: str, fetcher: Fetcher, root: Path, bases: list[str] | None = None) -> Draft:
    """Find the base that reads *url* and write the spec extending it.

    *url* is a novel's address. The site's front page works when it links to its novels in one of
    the usual shapes. Raises what the fetcher raises when the page itself cannot be had.
    """
    repository = Repository(root)
    shared = SharingFetcher(fetcher)
    page = shared.fetch("GET", url)
    # Where the site answers rather than where it was asked: a spec has to name the address its
    # own links use, and `www.` or a new domain is only found by following the redirect.
    origin = origin_of(page.url) or origin_of(url)
    url = page.url if urlsplit(url).netloc != urlsplit(page.url).netloc else url
    host = normalise_host(origin)
    names = bases or _by_use(repository)

    targets = [url]
    if urlsplit(url).path.strip("/") == "":
        targets = novel_links(Document.from_html(page.text, url=page.url))[:LINKS]

    result = Draft(host=host, url=url, text=blank(origin))
    for target in targets:
        if _settle(result, target, names, origin, repository, shared):
            return result
    if targets and shared.wanted_render:
        shared.may_render = True
        _settle(result, targets[0], names, origin, repository, shared)
    return result


def _settle(
    result: Draft,
    url: str,
    names: list[str],
    origin: str,
    repository: Repository,
    fetcher: Fetcher,
) -> bool:
    """Try every base on *url* and record the outcome. True if one reads it."""
    result.url = url
    result.attempts = _try_all(names, url, origin, result.host, repository, fetcher)
    best = next((a for a in result.attempts if a.ok), None)
    if best is None:
        return False
    result.base = best.base
    result.text = _extending(best.base, origin)
    return True


def novel_links(document: Document) -> list[str]:
    """Links on a page that look like a novel's, in the order they appear."""
    found: list[str] = []
    home = normalise_host(document.url)
    for anchor in document.node.select("a[href]") if document.node else ():
        link = urljoin(document.url, str(anchor["href"])).split("#")[0].split("?")[0]
        if (
            link not in found
            and normalise_host(link) == home
            and _NOVEL_PATH.search(urlsplit(link).path)
        ):
            found.append(link)
    return found


def _by_use(repository: Repository) -> list[str]:
    """Every base, the most extended first, which is also how a tie is settled."""
    used: Counter[str] = Counter()
    for path in repository.documents():
        match = re.search(
            r"^extends:\s*[\"']?base/([\w.-]+)\.yaml", path.read_text(encoding="utf-8"), re.M
        )
        if match:
            used[match[1]] += 1
    names = [path.stem for path in repository.documents(repository.folder("base"))]
    return sorted(names, key=lambda name: (-used[name], name))


def _try_all(
    names: list[str],
    url: str,
    origin: str,
    host: str,
    repository: Repository,
    fetcher: Fetcher,
) -> list[Attempt]:
    """Every base's attempt at *url*, best first."""

    def trial(name: str, sample: int, through: Fetcher) -> Trial:
        # One page of the list is enough to compare by, and a wrong base can walk a long way.
        return run_trial(
            repository.spec_path(host),
            url,
            through,
            root=repository.root,
            sample=sample,
            toc_pages=1,
            text=_extending(name, origin),
        )

    def listed(name: str) -> Attempt:
        watching = _Watching(fetcher, host)
        done = trial(name, 0, watching)
        return Attempt(
            name,
            chapters=done.chapters,
            fields=sum(f.ok for f in done.findings if f.field.startswith("novel.")),
            outside=watching.outside,
            error=done.error,
        )

    def read(attempt: Attempt) -> None:
        done = trial(attempt.base, 3, fetcher)
        attempt.sampled = len(done.sampled)
        # The same text for different chapters is a notice, not two chapters. The opening alone does
        # not show that: some sites begin every chapter with the same credits.
        texts = [(s.get("preview"), s.get("characters", 0)) for s in done.sampled]
        attempt.readable = sum(text[1] >= READABLE and texts.count(text) == 1 for text in texts)

    with ThreadPoolExecutor(WORKERS) as pool:
        attempts = list(pool.map(listed, names))
        # Stable, so bases that did equally well stay in order of use.
        attempts.sort(key=lambda a: (-a.chapters, a.outside, -a.fields))
        list(pool.map(read, [a for a in attempts if a.chapters][:FINALISTS]))
    attempts.sort(key=lambda a: -a.share)
    return attempts


def _extending(base: str, origin: str) -> str:
    return f"spec: 1\nextends: base/{base}.yaml\nbase_url: {origin}/\n"


def blank(url: str) -> str:
    """A document to fill in by hand for the site at *url*, for one no base reads."""
    origin = origin_of(url)
    return f"""spec: 1
base_url: {origin}/

novel:
  title: {{ css: h1 }}

toc:
  request: {{ page: novel }}
  items:
    css: ""
    fields:
      title: {{ css: a }}
      url: {{ css: a, attr: href }}

chapter:
  body: {{ css: "" }}
"""
