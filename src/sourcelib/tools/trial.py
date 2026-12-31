"""Running a spec against a live URL and reporting what each field produced.

Structured first, formatted second: a reviewer reads the text but a model and the web editor
read the JSON. Rendering lives in `render.py`.

A failure names the spec field, its file and its line.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sourcelib.engine.interpreter import CrawlError, Interpreter, Report
from sourcelib.models import Chapter, Novel
from sourcelib.net.protocol import Fetcher
from sourcelib.net.scraper import failure_text
from sourcelib.repository import Repository
from sourcelib.spec.lines import line_map, locate

__all__ = [
    "COMPARED",
    "Finding",
    "Trial",
    "digest_of",
    "run_search_trial",
    "run_trial",
    "summarise",
]

#: How much of a value to show. Enough to tell right from wrong, short enough to scan.
PREVIEW = 160


@dataclass
class Finding:
    """One thing a run learned about one field.

    `required` is what separates a failure from a warning. Section 10.2 makes a missing cover,
    author, tag list or synopsis a warning, because real pages omit them often enough that
    failing would reject working sources.
    """

    field: str
    ok: bool
    required: bool = True
    detail: str = ""
    count: int | None = None
    preview: str = ""
    file: str | None = None
    line: int | None = None

    def where(self) -> str:
        if self.file and self.line:
            return f" ({self.file}:{self.line})"
        if self.file:
            return f" ({self.file})"
        return ""


@dataclass
class Trial:
    """Everything one run of a spec against one URL produced."""

    host: str = ""
    url: str = ""
    query: str | None = None
    ok: bool = False
    findings: list[Finding] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)
    truncated: list[str] = field(default_factory=list)
    chapters: int = 0
    volumes: int = 0
    sampled: list[dict[str, Any]] = field(default_factory=list)
    #: The values a fixture records and compares. Kept here so recording and replaying read
    #: the same structure rather than each reconstructing it.
    summary: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def add(self, **kwargs: Any) -> None:
        self.findings.append(Finding(**kwargs))


def _preview(value: Any) -> str:
    if value is None:
        return ""
    text = " | ".join(str(v) for v in value) if isinstance(value, list) else str(value)
    text = " ".join(text.split())
    return text if len(text) <= PREVIEW else text[: PREVIEW - 1] + "…"


def _count(value: Any) -> int | None:
    return len(value) if isinstance(value, list) else None


def _read_spec(trial: Trial, path: Path, root: Path, text: str | None):
    """The resolved spec, or None with the reason recorded on *trial*."""
    try:
        return Repository(root).read(path, text)
    except Exception as error:
        trial.error = str(error)
        return None


def _noter(trial: Trial, path: Path, text: str | None) -> Any:
    """A `note` bound to one trial, stamping every finding with its file and line."""
    lines = line_map(path.read_text(encoding="utf-8") if text is None else text)
    name = path.name

    def note(
        field_name: str,
        ok: bool,
        detail: str = "",
        value: Any = None,
        required: bool = True,
    ) -> None:
        trial.add(
            field=field_name,
            ok=ok,
            required=required,
            detail=detail,
            count=_count(value),
            preview=_preview(value),
            file=name,
            line=locate(lines, field_name),
        )

    return note


def _settle(trial: Trial, report: Report) -> Trial:
    _carry(trial, report)
    trial.ok = trial.error is None and all(f.ok for f in trial.findings if f.required)
    return trial


def run_search_trial(
    path: Path,
    query: str,
    fetcher: Fetcher,
    root: Path | None = None,
    text: str | None = None,
) -> Trial:
    """Search the host at *path* for *query* and report what came back.

    Its own entry point rather than a flag on `run_trial`, because a search needs a spec and a
    query and nothing else. Nothing else in this package reaches a search stage at all, so one
    that answers nothing is indistinguishable from a host with no results until this is run.
    """
    path = Path(path)
    root = Path(root) if root else path.parent.parent
    trial = Trial(host=path.stem, query=query)

    spec = _read_spec(trial, path, root, text)
    if spec is None:
        return trial

    report = Report()
    interpreter = Interpreter.load(spec, fetcher, root=root, report=report)
    _note_search(interpreter, spec, query, _noter(trial, path, text), report)
    return _settle(trial, report)


def run_trial(
    path: Path,
    url: str,
    fetcher: Fetcher,
    root: Path | None = None,
    sample: int = 3,
    toc_pages: int | None = None,
    text: str | None = None,
) -> Trial:
    """Read the spec at *path*, crawl *url* with it, and report field by field.

    The sampled chapters are read in a crawl of their own, as format section 7.1 allows.

    *text* is the document itself when it is not saved yet.
    """
    path = Path(path)
    root = Path(root) if root else path.parent.parent

    trial = Trial(host=path.stem, url=url)
    note = _noter(trial, path, text)

    spec = _read_spec(trial, path, root, text)
    if spec is None:
        return trial

    report = Report()
    interpreter = Interpreter.load(spec, fetcher, root=root, report=report, toc_pages=toc_pages)

    try:
        novel = interpreter.read_novel(url)
    except CrawlError as error:
        note(error.field, False, str(error).split(": ", 1)[-1])
        trial.error = str(error)
        _carry(trial, report)
        return trial
    except Exception as error:
        trial.error = failure_text(error)
        _carry(trial, report)
        return trial

    _note_novel(note, novel)
    trial.chapters = len(novel.chapters)
    trial.volumes = len(novel.volumes)
    note(
        "toc.items",
        bool(novel.chapters),
        f"{len(novel.chapters)} chapters",
        novel.chapters and [c.title for c in novel.chapters[:3]],
    )

    if wanted := _sample(novel, sample):
        # An app downloads a chapter in a crawl that never read the novel, and knows only its URL.
        alone = Interpreter.load(spec, fetcher, root=root, report=report)
        for chapter in wanted:
            trial.sampled.append(_try_chapter(alone, Novel(url=novel.url), chapter, note))

    trial.summary = summarise(novel, trial.sampled)
    return _settle(trial, report)


#: What a fixture stores and compares.
COMPARED = (
    "title",
    "cover_url",
    "authors",
    "tags",
    "synopsis",
    "language",
    "status",
    "alt_titles",
    "translators",
)


def digest_of(body: str) -> str:
    """What a fixture keeps of a body's text, to notice other text of the same length."""
    return hashlib.sha256(body.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def summarise(novel: Novel, sampled: list[dict[str, Any]]) -> dict[str, Any]:
    """The result in the form a fixture records.

    Chapter *count* rather than the chapters, and the length and digest of a body rather than the
    body: the pages it is read from are in the fixture already.
    """
    summary: dict[str, Any] = {name: getattr(novel, name) for name in COMPARED}
    summary["chapters"] = len(novel.chapters)
    summary["volumes"] = len(novel.volumes)
    summary["first_chapter"] = novel.chapters[0].title if novel.chapters else ""
    summary["last_chapter"] = novel.chapters[-1].title if novel.chapters else ""
    summary["bodies"] = [
        {"id": s.get("id"), "characters": s.get("characters", 0)}
        | ({"digest": s["digest"]} if s.get("digest") else {})
        for s in sampled
    ]
    return summary


def _note_search(
    interpreter: Interpreter, spec: Any, query: str, note: Any, report: Report
) -> None:
    """Search for *query* and report what came back.

    A source with no search stage is not a failure: most have none, and `can_search` already
    reports that. Zero results for a query the host does have is the finding worth catching, and
    it is why this is a required field once a search stage resolves.

    The warning goes on the report rather than straight onto the trial, because `_carry` replaces
    the trial's list wholesale on the way out.
    """
    if spec.search is None:
        report.warn("no search stage: --search had nothing to run")
        return

    try:
        results = interpreter.search(query)
    except CrawlError as error:
        note(error.field, False, str(error).split(": ", 1)[-1])
        return
    except Exception as error:
        note("search.items", False, failure_text(error))
        return

    note(
        "search.items",
        bool(results),
        f"{len(results)} results for {query!r}",
        [result.title for result in results[:3]],
    )


def _note_novel(note: Any, novel: Novel) -> None:
    note("novel.title", bool(novel.title), "", novel.title)
    for name, value in (
        ("cover", novel.cover_url),
        ("authors", novel.authors),
        ("tags", novel.tags),
        ("synopsis", novel.synopsis),
    ):
        note(f"novel.{name}", bool(value), "", value, required=False)
    for name in ("status", "alt_titles", "translators"):
        if value := getattr(novel, name):
            note(f"novel.{name}", True, "", value, required=False)


def _sample(novel: Novel, count: int) -> list[Chapter]:
    """*count* chapters spread evenly across the list, always including the first and the last.

    Evenly spread rather than first-middle-last, because asking for twenty used to get three: every
    count above two returned the same three chapters, so the flag promising more quietly did nothing.

    Spread rather than random, for two reasons. `record` bakes the sampled chapters into a fixture,
    so a random choice would make recordings irreproducible and turn "did the site change?" into a
    question nobody can answer. And a theme's oddities cluster: the chapters it wraps differently
    come in runs, so an even spread crosses more of those boundaries than the same number of random
    picks tends to.
    """
    chapters = novel.chapters
    if not chapters or count < 1:
        return []
    if len(chapters) <= count:
        return list(chapters)
    if count == 1:
        return [chapters[0]]

    # Rounded half *up*, not with `round`, whose banker's rounding turns an exact `.5` towards the
    # even number. That is not a style choice: at three samples and an even chapter count it moves
    # the middle pick down by one, so every recorded fixture would suddenly ask for a page it never
    # recorded and report a body of zero characters. Half-up reproduces the previous default exactly.
    step = (len(chapters) - 1) / (count - 1)
    wanted = sorted({int(index * step + 0.5) for index in range(count)})
    return [chapters[index] for index in wanted]


def _try_chapter(interpreter: Interpreter, novel: Novel, chapter: Chapter, note: Any) -> dict:
    label = f"chapter {chapter.id}"
    try:
        filled = interpreter.download_chapter(novel, chapter)
    except CrawlError as error:
        note(error.field, False, f"{label}: {str(error).split(': ', 1)[-1]}")
        return {"id": chapter.id, "ok": False, "error": str(error)}
    except Exception as error:
        reason = failure_text(error)
        note("chapter.body", False, f"{label}: {reason}")
        return {"id": chapter.id, "ok": False, "error": reason}

    body = filled.body or ""
    note("chapter.body", bool(body), f"{label}: {len(body)} characters", body)
    return {
        "id": chapter.id,
        "ok": bool(body),
        "title": filled.title,
        "url": filled.url,
        "characters": len(body),
        "digest": digest_of(body),
        "preview": _preview(body),
    }


def _carry(trial: Trial, report: Report) -> None:
    trial.warnings = list(report.warnings)
    trial.skipped = dict(report.skipped)
    trial.truncated = list(report.truncated)
