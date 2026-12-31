"""A checkout of the definitions, as one object.

The layout was known in five places that never referenced each other, and one fact, the pace a
host declares, was derived only inside a single command.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from sourcelib.core.urls import normalise_host, origin_of
from sourcelib.spec import SourceSpec
from sourcelib.spec.inherit import (
    ResolveError,
    document_name,
    merge_ancestors,
    resolve_document,
)
from sourcelib.spec.layout import CONCRETE, FIXTURES, FOLDERS, root_of
from sourcelib.spec.lines import line_map, locate
from sourcelib.spec.parse import parse_yaml
from sourcelib.spec.validate import Problem, check_resolved

__all__ = [
    "Entry",
    "LayeredRepository",
    "Pace",
    "Registry",
    "Repository",
    "normalise_host",
]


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


def _as_problem(detail: Any, lines: dict[str, int]) -> Problem:
    # A location can name the alternative of a union that was tried, which no author wrote.
    where = ".".join(str(part) for part in detail["loc"] if "[" not in str(part))
    message = str(detail["msg"]).removeprefix("Value error, ")
    return Problem(where, message, locate(lines, where))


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

    def raw(self, path: Path, text: str | None = None) -> dict:
        """One document, merged with its ancestors but not yet validated.

        *text* stands in for the file's contents, for a document that is not saved yet. *path* is
        then where it would go.
        """
        if text is None:
            text = Path(path).read_text(encoding="utf-8")
        return resolve_document(parse_yaml(text), root=self.root, origin=Path(path))

    def read(self, path: Path, text: str | None = None) -> SourceSpec:
        return SourceSpec.model_validate(self.raw(path, text))

    def problems(self, path: Path, text: str | None = None) -> list[Problem]:
        """Everything wrong with one document, each with its line where the document has one.

        Empty means it can be served. For an editor, so nothing here raises for a bad document.
        """
        if text is None:
            text = Path(path).read_text(encoding="utf-8")
        lines = line_map(text)
        try:
            spec = self.read(path, text)
        except yaml.MarkedYAMLError as error:
            mark = error.problem_mark or error.context_mark
            return [Problem("", error.problem or str(error), mark.line + 1 if mark else None)]
        except ValidationError as error:
            return [_as_problem(detail, lines) for detail in error.errors()]
        except ResolveError as error:
            return [Problem("extends", str(error), lines.get("extends"))]
        except (yaml.YAMLError, ValueError) as error:
            return [Problem("", str(error))]

        found = check_resolved(spec)
        host = normalise_host(str(spec.base_url or ""))
        if Path(path).parent.name in CONCRETE and host and host != Path(path).stem:
            found.append(Problem("base_url", f"is for {host}, and this is {Path(path).stem}"))
        for problem in found:
            problem.line = locate(lines, problem.field)
        return found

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
        return f"{type(self).__name__}({str(self.root)!r})"


class LayeredRepository(Repository):
    """A repository in which an application reads some documents from elsewhere.

    A document that others extend is read once, because hundreds of specs share a few bases. So this
    is made anew for each use and never kept.
    """

    __slots__ = ("_parents", "drafts", "local", "texts", "used")

    def __init__(
        self,
        root: Path,
        local: Path | None = None,
        drafts: Mapping[str, str] | None = None,
        texts: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(root)
        #: A folder with a `base/` of its own. What is in there is read before the published base.
        self.local = Path(local) if local else None
        #: Texts that are not saved yet, by the name each would have, such as `base/x.yaml`. These
        #: come before everything else.
        self.drafts = drafts or {}
        #: Texts of the files under the root, by name, which are then not opened.
        self.texts = texts or {}
        #: The name of every document that something read through this was found to extend.
        self.used: set[str] = set()
        self._parents: dict[str, tuple[str, dict[str, Any]]] = {}

    def raw(self, path: Path, text: str | None = None) -> dict:
        path = Path(path)
        if text is None:
            text = path.read_text(encoding="utf-8")
        # By its folder and file, because a copy that the application keeps is not under the root.
        name = f"{path.parent.name}/{path.name}"
        return merge_ancestors(parse_yaml(text), name, self._find)

    def _find(self, reference: str) -> tuple[str, dict[str, Any]]:
        if reference not in self._parents:
            name, text = self._read(reference)
            self._parents[reference] = name, parse_yaml(text)
            self.used.add(name)
        return self._parents[reference]

    def _read(self, reference: str) -> tuple[str, str]:
        # A name that is known needs no look at the disk, which counts when reading hundreds.
        known = reference in self.drafts or reference in self.texts
        name = reference if known else document_name(self.root, reference)
        if name in self.drafts:
            return name, self.drafts[name]
        own = self.local / name if self.local and name.startswith("base/") else None
        if own is not None and own.is_file():
            return name, own.read_text(encoding="utf-8")
        if name in self.texts:
            return name, self.texts[name]
        file = self.root / name
        if not file.is_file():
            raise ResolveError(f"extends {reference!r} does not exist")
        return name, file.read_text(encoding="utf-8")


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
