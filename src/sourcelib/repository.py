"""A checkout of the definitions, as one object.

The layout was known in five places that never referenced each other, and one fact, the pace a
host declares, was derived only inside a single command.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import yaml

from sourcelib.core.urls import normalise_host, origin_of
from sourcelib.spec import SourceSpec
from sourcelib.spec.inherit import ResolveError, resolve_document
from sourcelib.spec.layout import CONCRETE, FIXTURES, FOLDERS, root_of
from sourcelib.spec.parse import parse_yaml
from sourcelib.spec.validate import Problem, check_resolved

__all__ = ["Entry", "Pace", "Registry", "Repository", "normalise_host"]


class Pace:
    """A host's address and the rate a spec asks to be read at.

    Both must come from the *resolved* document: a three-line spec declares neither and its base
    declares both.
    """

    __slots__ = ("origin", "rate_limit")

    def __init__(self, origin: str = "", rate_limit: float = 0.0) -> None:
        self.origin = origin
        self.rate_limit = rate_limit

    def __repr__(self) -> str:  # pragma: no cover
        return f"Pace({self.origin!r}, {self.rate_limit})"


class Entry:
    """One concrete spec the registry knows, and whether it is served."""

    __slots__ = ("host", "path", "served", "spec")

    def __init__(self, host: str, path: Path, served: bool, spec: SourceSpec) -> None:
        self.host = host
        self.path = path
        self.served = served
        self.spec = spec

    @property
    def disabled_reason(self) -> str | None:
        return self.spec.disabled

    def __repr__(self) -> str:  # pragma: no cover
        state = "served" if self.served else f"disabled: {self.disabled_reason}"
        return f"Entry({self.host!r}, {state})"


class Repository:
    """The root of a definitions checkout, and everything the layout implies about it."""

    __slots__ = ("root",)

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    @classmethod
    def containing(cls, *paths: Path) -> Repository:
        """The repository the given paths belong to, falling back to the working directory."""
        for path in paths:
            found = root_of(path)
            if found is not None:
                return cls(found)
        return cls(Path.cwd())

    @property
    def hooks_root(self) -> Path:
        """A spec writes `hooks/sites/x.py` in full, so paths resolve against the root itself."""
        return self.root

    def fixtures_root(self) -> Path:
        return self.root / FIXTURES

    def folder(self, name: str) -> Path:
        return self.root / name

    def documents(self, *paths: Path) -> list[Path]:
        """Every document under *paths*, or under the standard folders when none are given."""
        wanted = list(paths) or [self.folder(name) for name in FOLDERS]
        found: list[Path] = []
        for path in wanted:
            if path.is_dir():
                found.extend(sorted(path.rglob("*.yaml")))
            elif path.exists():
                found.append(path)
        return found

    def spec_path(self, host: str) -> Path:
        return self.folder("specs") / f"{normalise_host(host)}.yaml"

    def raw(self, path: Path) -> dict:
        """One document, merged with its ancestors but not yet validated."""
        document = parse_yaml(Path(path).read_text(encoding="utf-8"))
        return resolve_document(document, root=self.root, origin=Path(path))

    def read(self, path: Path) -> SourceSpec:
        return SourceSpec.model_validate(self.raw(path))

    def pace(self, path: Path) -> Pace:
        """How to reach the host at *path*.

        A document that will not load yields an empty pace: whatever the caller is about to run
        reports that failure better than a raise here would.
        """
        try:
            spec = self.read(path)
        except (ResolveError, yaml.YAMLError, ValueError):
            return Pace()
        return Pace(origin_of(str(spec.base_url or "")), float(spec.rate_limit or 0.0))

    def registry(self, strict: bool = False) -> Registry:
        return Registry.load(self, strict=strict)

    def __repr__(self) -> str:  # pragma: no cover
        return f"Repository({str(self.root)!r})"


class Registry:
    """Every concrete spec in one repository, indexed by host.

    Here rather than in an application because a CLI and a server both have to answer "which
    source reads this host", and two implementations drift into disagreeing about disabled.
    """

    def __init__(self, repository: Repository) -> None:
        self.repository = repository
        self._entries: dict[str, Entry] = {}
        self._problems: list[tuple[Path, str]] = []

    @property
    def root(self) -> Path:
        return self.repository.root

    @classmethod
    def load(cls, where: Repository | Path, strict: bool = False) -> Registry:
        """Read every concrete spec in *where*.

        A document that cannot be read is recorded rather than raised, so one broken file does
        not deny every other host.
        """
        repository = where if isinstance(where, Repository) else Repository(where)
        registry = cls(repository)
        for folder, served in CONCRETE.items():
            for path in sorted(repository.folder(folder).glob("*.yaml")):
                try:
                    registry._add(path, served)
                except (ResolveError, ValueError) as error:
                    if strict:
                        raise
                    registry._problems.append((path, str(error)))
        return registry

    def _add(self, path: Path, served: bool) -> None:
        spec = self.repository.read(path)
        if spec.base_url is None:
            raise ValueError(f"{path.name} is in {path.parent.name}/ but declares no base_url")

        host = normalise_host(spec.base_url)
        if host != path.stem:
            raise ValueError(f"{path.name} declares base_url for {host!r}")
        if host in self._entries:
            raise ValueError(f"{host!r} is claimed by two documents")

        self._entries[host] = Entry(host, path, served, spec)

    def find(self, url: str) -> Entry | None:
        """The entry for *url*'s host, served or not.

        Disabled is an answer; treating it as a miss would let a turned-off host fall through.
        """
        return self._entries.get(normalise_host(url))

    def serves(self, url: str) -> bool:
        entry = self.find(url)
        return entry is not None and entry.served

    @property
    def hosts(self) -> list[str]:
        return sorted(self._entries)

    @property
    def served(self) -> list[Entry]:
        return [e for e in self._entries.values() if e.served]

    @property
    def problems(self) -> list[tuple[Path, str]]:
        return list(self._problems)

    def unservable(self) -> Iterator[tuple[Entry, list[Problem]]]:
        for entry in self.served:
            problems = check_resolved(entry.spec)
            if problems:
                yield entry, problems

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, url: object) -> bool:
        return isinstance(url, str) and normalise_host(url) in self._entries
