"""The layout is a dependency order, and this is what keeps it one.

Every module has a rank. An import may go down or sideways, never up. Without this the layers
are a convention, and the previous layout drifted into `spec/` holding the extraction engine
while `fetch` and `runtime` sat outside it, so nothing said which way anything pointed.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src" / "sourcelib"

#: Longest prefix wins, so `core.transform` is 0 whatever `core` is.
RANKS: dict[str, int] = {
    "models": 0,
    "core": 0,
    "spec": 1,
    "extract": 2,
    "items": 2,
    "release": 2,
    "repository": 2,
    "net": 3,
    "engine": 4,
    "tools": 5,
    "cli": 6,
}


def rank_of(module: str) -> int:
    parts = module.split(".")
    for depth in range(len(parts), 0, -1):
        prefix = ".".join(parts[:depth])
        if prefix in RANKS:
            return RANKS[prefix]
    raise AssertionError(f"{module} belongs to no layer; add it to RANKS")


def modules() -> list[tuple[str, Path]]:
    found = []
    for path in sorted(SRC.rglob("*.py")):
        relative = path.relative_to(SRC).with_suffix("")
        parts = [p for p in relative.parts if p != "__init__"]
        if parts:
            found.append((".".join(parts), path))
    return found


def imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("sourcelib"):
            found.add((node.module or "")[len("sourcelib.") :])
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("sourcelib."):
                    found.add(alias.name[len("sourcelib.") :])
    return {name for name in found if name}


@pytest.mark.parametrize("module,path", modules(), ids=lambda value: str(value))
def test_no_import_points_upward(module, path):
    if module in ("", "__main__"):
        return
    here = rank_of(module)
    for imported in imports_of(path):
        there = rank_of(imported)
        assert there <= here, (
            f"{module} (layer {here}) imports {imported} (layer {there}). "
            "An import may go down or sideways, never up."
        )


def test_core_imports_nothing_of_ours_but_core():
    for module, path in modules():
        if not module.startswith("core"):
            continue
        for imported in imports_of(path):
            assert imported.startswith("core"), f"{module} reaches out to {imported}"


def test_transform_imports_only_core_values_and_patterns():
    """The step registry is the one module a spec author's mental model rests on directly.

    `core.patterns` is how a step runs a pattern with a time limit, and imports nothing of ours.
    """
    reached = imports_of(SRC / "core" / "transform.py")
    assert reached <= {"core.values", "core.patterns"}
    assert imports_of(SRC / "core" / "patterns.py") == set()


def test_every_module_has_a_layer():
    for module, _ in modules():
        if module != "__main__":
            rank_of(module)
