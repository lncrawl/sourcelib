"""`sourcelib new` — the first version of a spec, from a link."""

from __future__ import annotations

import json
from typing import Any

import click

from sourcelib.cli import Session, pass_session
from sourcelib.core.urls import normalise_host

__all__ = ["new"]


@click.command()
@click.argument("url")
@click.option("--dry-run", is_flag=True, help="Print the spec instead of saving it.")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON instead of text. Saves nothing.")
@pass_session
def new(session: Session, url: str, dry_run: bool, as_json: bool) -> None:
    """Write a spec for the site at URL, which should be one of its novels.

    Tries every base and saves a spec extending the one that reads the novel and its chapters.
    Saves nothing when none does.
    """
    from sourcelib.net.scraper import ScraperFetcher, describe_failure
    from sourcelib.tools.draft import draft
    from sourcelib.tools.render import format_draft, format_trial
    from sourcelib.tools.trial import run_trial

    repository = session.repository()
    if not repository.folder("base").is_dir():
        click.echo(f"{repository.root} has no base/ folder. Point -C at the definitions", err=True)
        raise click.exceptions.Exit(1)

    saving = not (dry_run or as_json)
    if saving:
        _refuse_known(repository, normalise_host(url))

    with ScraperFetcher(origin=url) as fetcher:
        try:
            result = draft(url, fetcher, repository.root)
        except Exception as error:
            click.echo(f"could not fetch {url}", err=True)
            for line in describe_failure(error, url):
                click.echo(f"  {line}", err=True)
            raise click.exceptions.Exit(1) from None

        if as_json:
            click.echo(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
            raise click.exceptions.Exit(0 if result.ok else 1)

        click.echo(format_draft(result))
        if not result.ok:
            click.echo(f"Not saved. Start with: sourcelib explain {result.url}", err=True)
            raise click.exceptions.Exit(1)
        if not saving:
            click.echo(result.text, nl=False)
            return

        # Asked again because the site may have moved to an address that is already known.
        _refuse_known(repository, result.host)
        path = repository.spec_path(result.host)
        path.write_text(result.text, encoding="utf-8")
        click.echo(f"Saved {path}\n")

        trial = run_trial(path, result.url, fetcher, root=repository.root)
    click.echo(format_trial(trial))
    raise click.exceptions.Exit(0 if trial.ok else 1)


def _refuse_known(repository: Any, host: str) -> None:
    for folder in ("specs", "disabled"):
        known = repository.folder(folder) / f"{host}.yaml"
        if known.exists():
            click.echo(f"{known} already exists, so nothing was saved", err=True)
            raise click.exceptions.Exit(1)
