"""`sourcelib spec` — operations on documents. All offline."""

from __future__ import annotations

import json
from pathlib import Path

import click
import yaml

from sourcelib.cli import Session, pass_session
from sourcelib.spec.inherit import ResolveError
from sourcelib.spec.schema import is_current, render, write
from sourcelib.spec.validate import check_resolved

__all__ = ["spec"]

_READ_ERRORS = (ResolveError, yaml.YAMLError, ValueError)


@click.group()
def spec() -> None:
    """Read, validate and describe source definitions."""


@spec.command()
@click.argument("paths", nargs=-1, type=click.Path(path_type=Path))
@click.option("--strict", is_flag=True, help="Fail when nothing was found.")
@pass_session
def check(session: Session, paths: tuple[Path, ...], strict: bool) -> None:
    """Resolve and validate documents. Defaults to specs, disabled and base."""
    repository = session.repository(*paths)
    targets = [p for p in paths if p.exists()]
    if paths and not targets:
        raise click.exceptions.Exit(_report_empty("nothing to check", strict))

    files = repository.documents(*targets)
    if not files:
        raise click.exceptions.Exit(_report_empty("no documents found", strict))

    failed = 0
    for file in files:
        try:
            resolved = repository.read(file)
        except _READ_ERRORS as error:
            failed += 1
            click.echo(f"{file}: {error}", err=True)
            continue

        problems = check_resolved(resolved)
        if problems:
            failed += 1
            for problem in problems:
                click.echo(f"{file}: {problem}", err=True)

    click.echo(f"{len(files) - failed} of {len(files)} documents valid")
    raise click.exceptions.Exit(1 if failed else 0)


def _report_empty(message: str, strict: bool) -> int:
    click.echo(message, err=True)
    return 1 if strict else 0


@spec.command()
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--json", "as_json", is_flag=True, help="Emit JSON instead of YAML.")
@pass_session
def resolve(session: Session, path: Path, as_json: bool) -> None:
    """Print one document with its ancestors merged."""
    try:
        merged = session.repository(path).raw(path)
    except _READ_ERRORS as error:
        click.echo(f"{path}: {error}", err=True)
        raise click.exceptions.Exit(1) from None

    if as_json:
        click.echo(json.dumps(merged, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        click.echo(yaml.safe_dump(merged, sort_keys=False, allow_unicode=True), nl=False)


@spec.command()
@click.option(
    "-o",
    "--output",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write here instead of stdout.",
)
@click.option("--check", "check_only", is_flag=True, help="Fail if --output is out of date.")
def schema(output: Path | None, check_only: bool) -> None:
    """Print or write the JSON Schema editors read."""
    if output is None:
        click.echo(render(), nl=False)
        return
    if check_only:
        if not is_current(output):
            click.echo(
                f"{output} is out of date; run `sourcelib spec schema -o {output}`", err=True
            )
            raise click.exceptions.Exit(1)
        return
    write(output)
