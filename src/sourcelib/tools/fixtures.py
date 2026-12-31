"""Recording a site once so a spec can be tested without it.

Not a substitute for a live run: a recorded page eventually stops resembling the real one, so a
green fixture suite can mask a dead source. Fixtures test the spec; only a live run tests the
site.

The repository contract leaves this format to the implementation, so it is one gzipped JSON document per host.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from threading import Lock
from typing import Any

from sourcelib.net.protocol import Fetched, Fetcher
from sourcelib.net.wrappers import MappingFetcher
from sourcelib.repository import Repository
from sourcelib.tools.trial import COMPARED

__all__ = [
    "FIXTURE_NAME",
    "KeptFetcher",
    "Recording",
    "RecordingFetcher",
    "compare",
    "hosts",
    "load",
    "path_for",
    "replay",
    "save",
]

FIXTURE_NAME = "recording.json.gz"

#: Response headers that are never written to a file. A cookie is a session, sometimes a signed-in
#: one, and a recording is committed where anyone can read it.
UNKEPT_HEADERS = frozenset({"set-cookie", "set-cookie2"})


def _kept_headers(headers: Any) -> dict[str, str]:
    return {name: value for name, value in headers.items() if name.lower() not in UNKEPT_HEADERS}


class Recording:
    """Responses captured from one host, and the result the spec produced from them."""

    __slots__ = ("url", "pages", "expected")

    def __init__(
        self,
        url: str = "",
        pages: dict[str, dict[str, Any]] | None = None,
        expected: dict[str, Any] | None = None,
    ) -> None:
        self.url = url
        self.pages = pages or {}
        self.expected = expected or {}

    def to_dict(self) -> dict[str, Any]:
        return {"url": self.url, "pages": self.pages, "expected": self.expected}

    def fetcher(self) -> MappingFetcher:
        return MappingFetcher(self.pages)


class RecordingFetcher:
    """Wraps a Fetcher and keeps everything it retrieved."""

    def __init__(self, inner: Fetcher) -> None:
        self.inner = inner
        self.pages: dict[str, dict[str, Any]] = {}

    def fetch(self, method: str, url: str, **options: Any) -> Fetched:
        response = self.inner.fetch(method, url, **options)
        self._keep(method, url, response)
        return response

    def render(self, url: str, *, wait_for: str | None = None) -> Fetched:
        response = self.inner.render(url, wait_for=wait_for)
        self._keep("RENDER", url, response)
        return response

    def _keep(self, method: str, url: str, response: Fetched) -> None:
        # Keyed by the requested URL rather than the final one: replay looks up what the spec
        # asked for, not where a redirect landed.
        self.pages[url] = {
            "method": method,
            "final_url": response.url,
            "status": response.status,
            "headers": _kept_headers(response.headers),
            "text": response.text,
        }


class KeptFetcher:
    """Answers from a file of pages fetched before, and fetches and keeps what is not in it.

    For changing a spec without asking the site again: a selector reads the same page however often
    it is rewritten. A request is keyed by its method, address and body, since a POST to one address
    answers differently per body. The file is no fixture and carries no expected result.
    """

    def __init__(self, inner: Fetcher, path: Path) -> None:
        self.inner = inner
        self.path = path
        self.pages: dict[str, dict[str, Any]] = {}
        self.fetched = 0
        self._lock = Lock()
        if path.exists():
            with gzip.open(path, "rb") as handle:
                self.pages = json.loads(handle.read().decode("utf-8"))

    def fetch(self, method: str, url: str, **options: Any) -> Fetched:
        key = _key(method, url, options)
        return self._kept(key) or self._keep(key, self.inner.fetch(method, url, **options))

    def render(self, url: str, *, wait_for: str | None = None) -> Fetched:
        key = _key("RENDER", url, {})
        return self._kept(key) or self._keep(key, self.inner.render(url, wait_for=wait_for))

    def _kept(self, key: str) -> Fetched | None:
        with self._lock:
            page = self.pages.get(key)
        if page is None:
            return None
        return Fetched(page["final_url"], page["text"], page["headers"], page["status"])

    def _keep(self, key: str, response: Fetched) -> Fetched:
        with self._lock:
            self.fetched += 1
            self.pages[key] = {
                "final_url": response.url,
                "status": response.status,
                "headers": _kept_headers(response.headers),
                "text": response.text,
            }
        return response

    def save(self) -> None:
        if not self.fetched:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.pages, ensure_ascii=False, sort_keys=True).encode("utf-8")
        with gzip.GzipFile(filename=str(self.path), mode="wb", mtime=0) as handle:
            handle.write(payload)


def _key(method: str, url: str, options: dict[str, Any]) -> str:
    body = {name: options.get(name) for name in ("form", "json", "data") if options.get(name)}
    if method == "GET" and not body:
        return url
    if not body:
        return f"{method} {url}"
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=repr).encode("utf-8"))
    return f"{method} {url} {digest.hexdigest()[:16]}"


def path_for(root: Path, host: str) -> Path:
    return Repository(root).fixtures_root() / host / FIXTURE_NAME


def save(root: Path, host: str, recording: Recording) -> Path:
    target = path_for(root, host)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(recording.to_dict(), ensure_ascii=False, sort_keys=True).encode("utf-8")
    # mtime=0 so re-recording identical bytes produces an identical file rather than a diff.
    with gzip.GzipFile(filename=str(target), mode="wb", mtime=0) as handle:
        handle.write(payload)
    return target


def load(root: Path, host: str) -> Recording:
    with gzip.open(path_for(root, host), "rb") as handle:
        data = json.loads(handle.read().decode("utf-8"))
    return Recording(
        url=data.get("url", ""),
        pages=data.get("pages") or {},
        expected=data.get("expected") or {},
    )


def hosts(root: Path) -> list[str]:
    """Every host with a recording, in order."""
    folder = Repository(root).fixtures_root()
    if not folder.is_dir():
        return []
    return sorted(p.parent.name for p in folder.glob(f"*/{FIXTURE_NAME}"))


def compare(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    """Every difference between a recorded result and a fresh one."""
    differences: list[str] = []

    for name in (*COMPARED, "chapters", "volumes", "first_chapter", "last_chapter"):
        if name not in expected:
            continue
        was, now = expected[name], actual.get(name)
        if was != now:
            differences.append(f"{name}: expected {_short(was)}, got {_short(now)}")

    for was, now in zip(expected.get("bodies") or [], actual.get("bodies") or [], strict=False):
        if was.get("characters") != now.get("characters"):
            differences.append(
                f"chapter {was.get('id')}: body was {was.get('characters')} characters, "
                f"now {now.get('characters')}"
            )
        # A recording made before digests has none, and neither has a summary built elsewhere.
        elif was.get("digest") and now.get("digest") and was["digest"] != now["digest"]:
            differences.append(f"chapter {was.get('id')}: body has other text of the same length")
    return differences


def _short(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else repr(value)
    return text if len(text) <= 60 else text[:59] + "…"


def replay(root: Path, host: str, spec_path: Path, sample: int = 3) -> tuple[bool, list[str]]:
    """Run a spec against its recording and report what differs."""
    from sourcelib.tools.trial import run_trial

    recording = load(root, host)
    trial = run_trial(spec_path, recording.url, recording.fetcher(), root=root, sample=sample)
    if trial.error:
        return False, [trial.error]
    differences = compare(recording.expected, trial.summary)
    return not differences, differences
