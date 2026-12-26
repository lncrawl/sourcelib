"""`sourcelib run` — execute a spec. Everything but `replay` reaches a site."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click

from sourcelib.cli import Session, pass_session
from sourcelib.repository import Repository

__all__ = ["run"]

_SPEC = click.Path(exists=True, dir_okay=False, path_type=Path)


@click.group()
def run() -> None:
    """Run a spec against a host, or against its recording."""


def _fetcher(repository: Repository, path: Path) -> Any:
    from sourcelib.net.scraper import ScraperFetcher

    pace = repository.pace(path)
    return ScraperFetcher(origin=pace.origin, rate_limit=pace.rate_limit)


def _report(trial: Any, as_json: bool) -> None:
    from sourcelib.tools.render import format_trial

    if as_json:
        click.echo(json.dumps(trial.to_dict(), indent=2, ensure_ascii=False))
    else:
        click.echo(format_trial(trial))
    raise click.exceptions.Exit(0 if trial.ok else 1)


@run.command("try")
@click.argument("path", type=_SPEC)
@click.argument("url")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON instead of text.")
@click.option(
    "--sample",
    type=int,
    default=3,
    metavar="N",
    help="How many chapters to download, spread evenly and always including the first and last. "
    "Two would let a broken join across a multi-page body through.",
)
@click.option(
    "--toc-pages",
    type=int,
    default=None,
    metavar="N",
    help="Walk at most N pages of the chapter list. For iterating on a spec, since a `while` or "
    "`next` walk is sequential. The reported chapter count is then short, and says so.",
)
@click.option(
    "--pages",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    metavar="FILE",
    help="Keep every page fetched in FILE, and answer from it on the next run. For changing a "
    "spec without asking the site again. Delete the file to fetch afresh.",
)
@pass_session
def try_(
    session: Session,
    path: Path,
    url: str,
    as_json: bool,
    sample: int,
    toc_pages: int | None,
    pages: Path | None,
) -> None:
    """Run a spec against a live novel URL and report field by field."""
    from sourcelib.tools.fixtures import KeptFetcher
    from sourcelib.tools.trial import run_trial

    repository = session.repository(path)
    with _fetcher(repository, path) as live:
        kept = KeptFetcher(live, pages) if pages else None
        try:
            trial = run_trial(
                path, url, kept or live, root=repository.root, sample=sample, toc_pages=toc_pages
            )
        finally:
            if kept:
                kept.save()
    if kept and not as_json:
        click.echo(f"{kept.fetched} page(s) fetched, {len(kept.pages)} kept in {pages}", err=True)
    _report(trial, as_json)


@run.command()
@click.argument("path", type=_SPEC)
@click.argument("query")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON instead of text.")
@pass_session
def search(session: Session, path: Path, query: str, as_json: bool) -> None:
    """Run a spec's search stage against a live query.

    The only thing that tests a search stage: `try` skips it and a fixture does not record it.
    """
    from sourcelib.tools.trial import run_search_trial

    repository = session.repository(path)
    with _fetcher(repository, path) as fetcher:
        trial = run_search_trial(path, query, fetcher, root=repository.root)
    _report(trial, as_json)


@run.command()
@click.argument("path", type=_SPEC)
@click.argument("url")
@pass_session
def record(session: Session, path: Path, url: str) -> None:
    """Save a site's responses so a spec can be tested offline."""
    from sourcelib.tools.fixtures import Recording, RecordingFetcher, save
    from sourcelib.tools.render import format_trial
    from sourcelib.tools.trial import run_trial

    repository = session.repository(path)
    with _fetcher(repository, path) as live:
        recorder = RecordingFetcher(live)
        trial = run_trial(path, url, recorder, root=repository.root)

    if not trial.ok:
        # Recording a spec that does not work would bake the failure into the suite.
        click.echo(format_trial(trial), err=True)
        click.echo("not recorded: make `run try` pass first", err=True)
        raise click.exceptions.Exit(1)

    target = save(repository.root, path.stem, Recording(url, recorder.pages, trial.summary))
    click.echo(f"recorded {len(recorder.pages)} page(s) to {target}")


@run.command()
@click.argument("names", nargs=-1, metavar="[HOST|SPEC]...")
@click.option("--strict", is_flag=True, help="Fail when no recordings were found.")
@pass_session
def replay(session: Session, names: tuple[str, ...], strict: bool) -> None:
    """Replay recorded pages offline. Fixtures test the spec; only a live run tests the site.

    With no argument every recording is replayed. A host or the path of its spec replays that one.
    """
    from sourcelib.tools.fixtures import hosts
    from sourcelib.tools.fixtures import replay as replay_host

    repository = session.repository(*(Path(n) for n in names if _is_spec(n)))
    known = hosts(repository.root)
    if not known:
        click.echo("no recordings found", err=True)
        raise click.exceptions.Exit(1 if strict else 0)

    failed = 0
    if names:
        asked = [Path(n).name[: -len(".yaml")] if _is_spec(n) else n for n in names]
        for host in asked:
            if host not in known:
                failed += 1
                click.echo(f"{host}: no recording", err=True)
        known = [host for host in dict.fromkeys(asked) if host in known]

    total = len(known) + failed
    for host in known:
        path = repository.spec_path(host)
        if not path.exists():
            failed += 1
            click.echo(f"{host}: recorded, but specs/{host}.yaml is gone", err=True)
            continue
        ok, differences = replay_host(repository.root, host, path)
        if not ok:
            failed += 1
            for line in differences:
                click.echo(f"{host}: {line}", err=True)

    click.echo(f"{total - failed} of {total} recordings replay unchanged")
    raise click.exceptions.Exit(1 if failed else 0)


def _is_spec(name: str) -> bool:
    return name.endswith(".yaml")
