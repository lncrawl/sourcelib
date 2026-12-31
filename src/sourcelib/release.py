"""A published release of the definitions, and the copy of one that a client keeps.

Repository contract section 5. A release is one archive with all of its files, and its manifest
names each of them with a digest, so only what changed is written. Downloading it is the client's
own business.

The definitions are also kept together in one file, which is what to load them from. After every
call to the system, Python waits for its turn again. While crawls are running, that makes reading
hundreds of small files take minutes.

Hooks are Python and run in this process, so the publisher is trusted. The digests catch a damaged
copy, not a compromised one.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO
from zipfile import BadZipFile, ZipFile

from sourcelib.core.urls import normalise_host
from sourcelib.spec.layout import HOOKS
from sourcelib.spec.parse import parse_yaml

__all__ = ["ARCHIVE", "MANIFEST", "VERSION", "Installed", "Release"]

logger = logging.getLogger(__name__)

#: The tag of a release, such as `v0.2.0`. Published on its own and in the archive.
VERSION = "VERSION"
ARCHIVE = "sources.zip"
MANIFEST = "manifest.json"

#: The date and the text of every definition, and the digest of the manifest they belong to. Made
#: here and never published.
BUNDLE = "bundle.json"

#: What is kept, and the only file type each folder may hold. Ordered so that a spec is written
#: after the base and hooks it needs.
KEPT = {HOOKS: ".py", "base": ".yaml", "specs": ".yaml"}

#: Folder -> digest of the manifest that its files were compared with. Once per process is enough to
#: find a damaged copy, and it reads every file.
_checked: dict[Path, str] = {}

#: What reading a file that something else has damaged can raise.
_DAMAGED = (ValueError, KeyError, TypeError, AttributeError)


@dataclass(frozen=True)
class Installed:
    """What installing a release did to the copy."""

    tag: str
    updated: int
    removed: int
    #: Whether anything is different, which can also be the manifest alone.
    changed: bool


class Release:
    """The copy of a release in the folder *root*. A checkout can be read too, but has no tag.

    Nothing here is locked, so a client installs from one thread at a time.
    """

    __slots__ = ("root",)

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def __repr__(self) -> str:  # pragma: no cover
        return f"Release({str(self.root)!r})"

    # -- what is there ---------------------------------------------------------------- #

    @property
    def tag(self) -> str | None:
        """The tag of this release. None in a checkout, and where an installation was cut short."""
        try:
            return _text((self.root / VERSION).read_bytes()) or None
        except OSError:
            return None

    @property
    def installed_at(self) -> int | None:
        """When this release came to this machine, in UNIX seconds."""
        try:
            return int((self.root / VERSION).stat().st_mtime)
        except OSError:
            return None

    def texts(self) -> dict[str, tuple[int, str]] | None:
        """Path from the root -> date and text, for every definition and base.

        None where the files have to be read: in a checkout, or when they are of another release.
        """
        if (self.root / ".git").exists():
            return None
        try:
            bundle = json.loads((self.root / BUNDLE).read_bytes())
            if bundle["manifest"] != _digest(self.root / MANIFEST):
                return None
            return {name: (int(date), text) for name, (date, text) in bundle["files"].items()}
        except (OSError, *_DAMAGED):
            return None

    def disabled(self) -> dict[str, str]:
        """Host -> why, for every site that is turned off."""
        try:
            manifest = json.loads((self.root / MANIFEST).read_bytes())
            return {host: entry["reason"] for host, entry in manifest["disabled"].items()}
        except FileNotFoundError:
            pass
        except _DAMAGED as error:
            logger.warning(f"Could not read why sites are turned off: {error!r}")
            return {}

        # A checkout has no manifest, only the files it is built from.
        found: dict[str, str] = {}
        for path in sorted((self.root / "disabled").glob("*.yaml")):
            try:
                document = parse_yaml(path.read_text(encoding="utf-8"))
                found[normalise_host(document["base_url"])] = str(document["disabled"])
            except Exception as error:
                logger.warning(f"{path} could not be read: {error!r}")
        return found

    def dates(self) -> dict[str, int]:
        """Host -> when its definition last changed, in UNIX seconds, where the manifest says so."""
        try:
            manifest = json.loads((self.root / MANIFEST).read_bytes())
            return {
                host: int(entry["updated"])
                for group in ("specs", "disabled")
                for host, entry in manifest[group].items()
                if "updated" in entry
            }
        except FileNotFoundError:
            return {}  # a checkout, whose files are dated by whoever works on them
        except _DAMAGED as error:
            logger.warning(f"Could not read when the sources changed: {error!r}")
            return {}

    def is_whole(self) -> bool:
        """Whether exactly the files of the manifest are there, all of them undamaged."""
        try:
            manifest = (self.root / MANIFEST).read_bytes()
            wanted = _listed(json.loads(manifest))
        except (OSError, *_DAMAGED):
            return False
        if _checked.get(self.root) == _sha(manifest):
            return True
        if self._held() != wanted:
            return False
        # Made anew, because nothing says that the one there is undamaged.
        self._write_bundle(manifest, wanted, {}, {})
        _checked[self.root] = _sha(manifest)
        return True

    # -- installing ------------------------------------------------------------------- #

    def install(self, archive: Path | BinaryIO) -> Installed:
        """Make this the release in *archive*.

        All or nothing: a spec read against an older version of its base fails in ways that look
        like a broken site, so nothing is written until the whole release is known to be intact.
        Raises a ValueError when it is not.
        """
        try:
            with ZipFile(archive) as bundle:
                version = bundle.read(VERSION)
                manifest = bundle.read(MANIFEST)
                wanted = _listed(json.loads(manifest))
                held = self._held()
                # A file that is the same keeps its date, which is the version of its source.
                changed = [name for name, sha in wanted.items() if held.get(name) != sha]
                contents = {name: bundle.read(name) for name in changed}
        except (BadZipFile, zlib.error, KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"the published archive is damaged: {error}") from error
        for name, content in contents.items():
            if _sha(content) != wanted[name]:
                raise ValueError(f"{name} does not match its published digest")

        removed = [name for name in held if name not in wanted]
        is_new = bool(changed or removed) or _digest(self.root / MANIFEST) != _sha(manifest)
        is_checked = _checked.pop(self.root, None) is not None  # and not again until all is written
        known = (self.texts() if is_checked else None) or {}
        for name in sorted(contents, key=_write_order):
            _write(self.root / name, contents[name])
        for name in removed:
            (self.root / name).unlink(missing_ok=True)
        _write(self.root / MANIFEST, manifest)
        kept = {name: entry for name, entry in known.items() if name not in contents}
        self._write_bundle(manifest, wanted, kept, contents)
        _checked[self.root] = _sha(manifest)
        # Last, and from the archive: a cache can still hold the archive of the release before, and
        # then the next check has to try again. The date of the file is when this release came.
        if _text(version) != self.tag:
            _write(self.root / VERSION, version)
        if changed or removed:
            _forget_hooks(self.root)
        return Installed(_text(version), len(changed), len(removed), is_new)

    def _held(self) -> dict[str, str]:
        """Path from the root -> digest, for every file that is there."""
        try:
            manifest = (self.root / MANIFEST).read_bytes()
            if _checked.get(self.root) == _sha(manifest):
                return _listed(json.loads(manifest))
        except (OSError, *_DAMAGED):
            pass
        return {
            path.relative_to(self.root).as_posix(): _digest(path) or ""
            for folder, suffix in KEPT.items()
            for path in (self.root / folder).rglob(f"*{suffix}")
        }

    def _write_bundle(
        self,
        manifest: bytes,
        wanted: dict[str, str],
        kept: dict[str, tuple[int, str]],
        written: dict[str, bytes],
    ) -> None:
        """Put the definitions in one file. What is in *kept* or *written* is not read again."""
        files: dict[str, tuple[int, str]] = {}
        for name in sorted(wanted):
            if not name.endswith(".yaml"):
                continue
            if name in kept:
                files[name] = kept[name]
                continue
            path = self.root / name
            text = written[name] if name in written else path.read_bytes()
            files[name] = int(path.stat().st_mtime), text.decode("utf-8")
        content = json.dumps({"manifest": _sha(manifest), "files": files})
        _write(self.root / BUNDLE, content.encode())


def _listed(manifest: dict[str, Any]) -> dict[str, str]:
    """Path from the root -> digest, for every file that the manifest says to keep."""
    listed = {
        entry["file"]: entry["sha"]
        for group in ("specs", "bases")
        for entry in manifest[group].values()
    }
    listed.update({name: entry["sha"] for name, entry in manifest["hooks"].items()})
    for name in listed:
        _check_name(name)
    if not manifest["specs"]:
        raise ValueError("the published manifest lists no sources")
    return listed


def _check_name(name: str) -> None:
    """Refuse a path that would be written anywhere but in its own folder."""
    path = PurePosixPath(name)
    if (
        "\\" in name
        or ":" in name
        or ".." in path.parts
        or len(path.parts) < 2
        or KEPT.get(path.parts[0]) != path.suffix
    ):
        raise ValueError(f"unexpected file in the published manifest: {name!r}")


def _write_order(name: str) -> tuple[int, str]:
    return list(KEPT).index(name.split("/", 1)[0]), name


def _text(version: bytes) -> str:
    return version.decode("utf-8", "replace").strip()


def _digest(path: Path) -> str | None:
    try:
        return _sha(path.read_bytes())
    except OSError:
        return None


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(content)
    os.replace(part, path)


def _forget_hooks(root: Path) -> None:
    """Let the next crawl import the new hooks. One hook imports another through `hooks.*`."""
    root = root.resolve()
    stale: list[str] = []
    for name, module in list(sys.modules.items()):
        if name != HOOKS and not name.startswith(f"{HOOKS}."):
            continue
        try:
            # a namespace package's path looks its parent up in sys.modules when read
            places = [getattr(module, "__file__", None), *getattr(module, "__path__", [])]
        except KeyError:
            stale.append(name)
            continue
        if any(place and Path(place).resolve().is_relative_to(root) for place in places):
            stale.append(name)
    for name in stale:
        sys.modules.pop(name, None)
