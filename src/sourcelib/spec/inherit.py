"""Resolving ``extends`` into one document, per format section 3.6.

Merging happens on raw documents *before* validation, which is what lets a two-line alias
spec exist: on its own it declares no stages and would fail the requirements in section
3.3, and only the merged document is expected to satisfy them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sourcelib.spec.layout import EXTENDABLE
from sourcelib.spec.model import SourceSpec, too_new
from sourcelib.spec.parse import parse_yaml

__all__ = ["MAX_DEPTH", "ResolveError", "merge", "resolve_document", "resolve_file"]

#: Format section 3.6 requires a limit and asks for at least this.
MAX_DEPTH = 8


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


def _repo_path(root: Path, reference: str) -> Path:
    target = (root / reference).resolve()
    # A spec must not be able to read outside the repository (format section 11).
    if not target.is_relative_to(root.resolve()):
        raise ResolveError(f"extends {reference!r} escapes the repository")
    if not target.exists():
        raise ResolveError(f"extends {reference!r} does not exist")
    parts = target.relative_to(root.resolve()).parts
    if not parts or parts[0] not in EXTENDABLE:
        allowed = " or ".join(f"{name}/" for name in EXTENDABLE)
        raise ResolveError(f"extends {reference!r} must name a document in {allowed}")
    return target


def resolve_document(
    document: dict[str, Any],
    root: Path | None = None,
    origin: Path | None = None,
) -> dict[str, Any]:
    """Merge *document* with its ancestors and return the raw merged mapping.

    *root* is the repository root, required only when the document extends another.
    """
    chain: list[str] = [str(origin) if origin else "<document>"]
    lineage = [document]
    seen = {origin.resolve()} if origin else set()

    while lineage[-1].get("extends"):
        reference = lineage[-1]["extends"]
        if root is None:
            raise ResolveError(f"cannot resolve extends {reference!r} without a repository root")

        parent_path = _repo_path(Path(root), reference)
        if parent_path in seen:
            raise ResolveError(f"extends forms a cycle: {' -> '.join(chain)} -> {reference}")
        seen.add(parent_path)
        chain.append(reference)

        if len(chain) - 1 > MAX_DEPTH:
            raise ResolveError(f"extends chain deeper than {MAX_DEPTH}: {' -> '.join(chain)}")

        parent = parse_yaml(parent_path.read_text(encoding="utf-8"))
        # Here, because the child's own `spec` replaces it below and nothing would see it again.
        reason = too_new(parent.get("spec"))
        if reason:
            raise ResolveError(f"{reference}: {reason}")
        lineage.append(parent)

    # From the root down. Merging upward from the child spends a null on the nearest ancestor that
    # sets the key, and the value of the one above it comes back.
    merged = lineage.pop()
    while lineage:
        child = {k: v for k, v in lineage.pop().items() if k != "extends"}
        merged = merge(merged, child)
    return merged


def resolve_file(path: Path, root: Path | None = None) -> SourceSpec:
    """Read, resolve and validate one spec document."""
    path = Path(path)
    if root is None:
        root = path.parent.parent
    document = parse_yaml(path.read_text(encoding="utf-8"))
    return SourceSpec.model_validate(resolve_document(document, root=Path(root), origin=path))
