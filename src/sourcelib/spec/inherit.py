"""Resolving ``extends`` into one document, per format section 3.6.

Merging happens on raw documents *before* validation, which is what lets a two-line alias
spec exist: on its own it declares no stages and would fail the requirements in section
3.3, and only the merged document is expected to satisfy them.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from sourcelib.spec.layout import EXTENDABLE
from sourcelib.spec.model import SourceSpec, too_new
from sourcelib.spec.parse import parse_yaml

__all__ = [
    "MAX_DEPTH",
    "Finder",
    "ResolveError",
    "document_name",
    "merge",
    "merge_ancestors",
    "resolve_document",
    "resolve_file",
]

#: Format section 3.6 requires a limit and asks for at least this.
MAX_DEPTH = 8

#: Gives the name and the content of the document that an `extends` names. A cycle is recognised by
#: the names.
Finder = Callable[[str], tuple[str, dict[str, Any]]]


class ResolveError(Exception):
    """A spec could not be resolved: a bad path, a cycle, or too deep a chain."""


def merge(parent: dict[str, Any], child: dict[str, Any]) -> dict[str, Any]:
    """Merge *child* over *parent* by the rules in format section 3.6."""
    out = dict(parent)
    for key, value in child.items():
        # An explicit null deletes rather than overwrites, which is the only way a child
        # can remove something a parent declared.
        if value is None and key in out:
            del out[key]
            continue

        current = out.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            out[key] = merge(current, value)
        elif key == "fallback" and isinstance(current, list) and isinstance(value, list):
            # Prepending is what makes fallback inheritable: the child's selector is tried
            # first and everything the parent knew still follows.
            out[key] = list(value) + list(current)
        else:
            out[key] = value
    return out


def document_name(root: Path, reference: str) -> str:
    """The path from *root*, such as `base/x.yaml`, of the document that *reference* names."""
    root = root.resolve()
    target = (root / reference).resolve()
    # A spec must not be able to read outside the repository (format section 11).
    if not target.is_relative_to(root):
        raise ResolveError(f"extends {reference!r} escapes the repository")
    parts = target.relative_to(root).parts
    if len(parts) < 2 or parts[0] not in EXTENDABLE:
        allowed = " or ".join(f"{name}/" for name in EXTENDABLE)
        raise ResolveError(f"extends {reference!r} must name a document in {allowed}")
    return "/".join(parts)


def merge_ancestors(document: dict[str, Any], name: str, find: Finder) -> dict[str, Any]:
    """Merge *document*, which is called *name*, with everything it extends."""
    chain = [name]
    lineage = [document]
    while lineage[-1].get("extends"):
        reference = lineage[-1]["extends"]
        if not isinstance(reference, str):
            raise ResolveError("extends must name one document")

        found, parent = find(reference)
        if found in chain:
            raise ResolveError(f"extends forms a cycle: {' -> '.join(chain)} -> {found}")
        chain.append(found)
        if len(chain) - 1 > MAX_DEPTH:
            raise ResolveError(f"extends chain deeper than {MAX_DEPTH}: {' -> '.join(chain)}")

        # Here, because the child's own `spec` replaces it below and nothing would see it again.
        reason = too_new(parent.get("spec"))
        if reason:
            raise ResolveError(f"{found}: {reason}")
        lineage.append(parent)

    # From the root down. Merging upward from the child spends a null on the nearest ancestor that
    # sets the key, and the value of the one above it comes back.
    merged = lineage.pop()
    while lineage:
        child = {k: v for k, v in lineage.pop().items() if k != "extends"}
        merged = merge(merged, child)
    return merged


def resolve_document(
    document: dict[str, Any],
    root: Path | None = None,
    origin: Path | None = None,
) -> dict[str, Any]:
    """Merge *document* with its ancestors and return the raw merged mapping.

    *root* is the repository root, required only when the document extends another.
    """

    def find(reference: str) -> tuple[str, dict[str, Any]]:
        if root is None:
            raise ResolveError(f"cannot resolve extends {reference!r} without a repository root")
        name = document_name(Path(root), reference)
        file = Path(root) / name
        if not file.is_file():
            raise ResolveError(f"extends {reference!r} does not exist")
        return name, parse_yaml(file.read_text(encoding="utf-8"))

    name = str(origin) if origin else "<document>"
    if origin and root and document.get("extends"):
        place, top = origin.resolve(), Path(root).resolve()
        if place.is_relative_to(top):
            name = place.relative_to(top).as_posix()
    return merge_ancestors(document, name, find)


def resolve_file(path: Path, root: Path | None = None) -> SourceSpec:
    """Read, resolve and validate one spec document."""
    path = Path(path)
    if root is None:
        root = path.parent.parent
    document = parse_yaml(path.read_text(encoding="utf-8"))
    return SourceSpec.model_validate(resolve_document(document, root=Path(root), origin=path))
