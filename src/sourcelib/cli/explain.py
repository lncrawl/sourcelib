"""`sourcelib explain` — a structural digest of a page.

Top-level rather than under `run`, because it takes a URL and no spec: it is what you use
before a spec exists.
"""

from __future__ import annotations

import json

import click

__all__ = ["explain"]


@click.command()
@click.argument("url")
@click.option("--json", "as_json", is_flag=True, help="Emit JSON instead of text.")
@click.option("--render", is_flag=True, help="Run the page's scripts first, for a JS shell.")
def explain(url: str, as_json: bool, render: bool) -> None:
    """Describe a page's structure, for writing a spec against it."""
    from sourcelib.core.document import Document
    from sourcelib.net.scraper import ScraperFetcher, describe_failure
    from sourcelib.tools.explain import explain as digest_of
    from sourcelib.tools.render import format_digest

    try:
        with ScraperFetcher(origin=url) as fetcher:
            response = fetcher.render(url) if render else fetcher.fetch("GET", url)
    except Exception as error:
        # The first command anyone runs, so a mistyped URL must not answer with a traceback.
        click.echo(f"could not fetch {url}", err=True)
        for line in describe_failure(error, url):
            click.echo(f"  {line}", err=True)
        raise click.exceptions.Exit(1) from None

    document = Document.from_html(response.text, url=response.url, headers=response.headers)
    digest = digest_of(document)
    click.echo(
        json.dumps(digest.to_dict(), indent=2, ensure_ascii=False)
        if as_json
        else format_digest(digest)
    )
