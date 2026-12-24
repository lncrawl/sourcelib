"""Where a document lives, and what its location means. Repository contract section 2.

These were spread across the command line, the registry and the resolver. They describe one
layout, so a folder added to one and not the others validates documents nobody serves.
"""

from __future__ import annotations

from pathlib import Path

from sourcelib.core.urls import normalise_host

__all__ = [
    "CONCRETE",
    "EXTENDABLE",
    "FIXTURES",
    "FOLDERS",
    "HOOKS",
    "host_of",
    "is_concrete",
    "path_for",
    "root_of",
]

#: In the order a report should list them.
FOLDERS: tuple[str, ...] = ("specs", "disabled", "base")

#: Where concrete specs live, and whether one found there is served.
CONCRETE: dict[str, bool] = {"specs": True, "disabled": False}

#: Pointing an ``extends`` at `disabled/` would let disabling a spec orphan every mirror.
EXTENDABLE: tuple[str, ...] = ("specs", "base")

HOOKS = "hooks"
FIXTURES = "fixtures"


def is_concrete(folder: str) -> bool:
    return folder in CONCRETE


def host_of(path: Path) -> str:
    return Path(path).stem


def path_for(root: Path, host: str, folder: str = "specs") -> Path:
    return Path(root) / folder / f"{normalise_host(host)}.yaml"


def root_of(path: Path) -> Path | None:
    """The repository root *path* sits in, or None when it sits in no known folder."""
    candidate = Path(path)
    candidate = candidate if candidate.is_dir() else candidate.parent
    return candidate.parent if candidate.name in FOLDERS else None
