"""The command line.

`-C/--root` is the only group-level option. `--json` stays on the leaf commands, because moving
it before the subcommand would break every documented invocation and the scripts that parse the
output.

Commands that reach a site import the HTTP layer lazily: a base install has no scraper, and
validating a spec should not require one.
"""

from __future__ import annotations

from pathlib import Path

import click

from sourcelib.core.version import __version__
from sourcelib.repository import Repository

__all__ = ["main", "sourcelib"]


class Session:
    """What every command needs: the repository, once."""

    __slots__ = ("_root",)

    def __init__(self, root: Path | None) -> None:
        self._root = root

    def repository(self, *paths: Path) -> Repository:
        if self._root is not None:
            return Repository(self._root)
        return Repository.containing(*paths)


pass_session = click.make_pass_decorator(Session)


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.option(
    "-C",
    "--root",
    type=click.Path(file_okay=False, path_type=Path),
    help="The repository root. Inferred from the paths given when omitted.",
)
@click.version_option(__version__, "-V", "--version", package_name="lncrawl-sourcelib")
@click.pass_context
def sourcelib(ctx: click.Context, root: Path | None) -> None:
    """Interpreter for declarative light-novel source definitions."""
    ctx.obj = Session(root)


from sourcelib.cli.explain import explain  # noqa: E402
from sourcelib.cli.new import new  # noqa: E402
from sourcelib.cli.run import run  # noqa: E402
from sourcelib.cli.spec import spec  # noqa: E402

sourcelib.add_command(spec)
sourcelib.add_command(run)
sourcelib.add_command(explain)
sourcelib.add_command(new)


def main() -> None:
    sourcelib()
