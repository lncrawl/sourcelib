"""docs/format.md and the implementation, held to the same names.

The document is normative, so a key, step, point or placeholder in one and not the other is a bug
whichever side it is on. These compare the names; what each one means is for the other tests.
"""

import re
from pathlib import Path

import pytest

from sourcelib.core.template import FILTERS as TEMPLATE_FILTERS
from sourcelib.core.template import PLACEHOLDER_ROOTS
from sourcelib.core.transform import REGISTRY
from sourcelib.spec import model
from sourcelib.spec.parse import load_document, parse_yaml
from sourcelib.spec.validate import check_resolved

ROOT = Path(__file__).parents[1]
FORMAT = (ROOT / "docs" / "format.md").read_text(encoding="utf-8")
REPOSITORY = (ROOT / "docs" / "repository.md").read_text(encoding="utf-8")


def headings(text: str) -> dict[str, str]:
    found = re.findall(r"^#{2,3} (\d+(?:\.\d+)?)\.? (.+)$", text, re.MULTILINE)
    return dict(found)


def section(number: str) -> str:
    """The text under one numbered heading of the format, up to the next."""
    start = re.search(rf"^#{{2,3}} {re.escape(number)}\.? .+$", FORMAT, re.MULTILINE)
    assert start is not None, f"no section {number}"
    rest = FORMAT[start.end() :]
    end = re.search(r"^#{2,3} ", rest, re.MULTILINE)
    return rest[: end.start()] if end else rest


def rows(text: str) -> list[list[str]]:
    """The cells of every table row, less the header rules."""
    lines = [line for line in text.splitlines() if line.startswith("|")]
    cells = [[c.strip() for c in re.split(r"(?<!\\)\|", line)[1:-1]] for line in lines]
    return [row for row in cells if not set("".join(row)) <= set("-")]


def names(text: str, column: int = 0) -> set[str]:
    """Every name in backticks in one column, without its parameters or braces."""
    return {
        re.split(r"[(|}.]", name.lstrip("{"))[0]
        for row in rows(text)
        for name in re.findall(r"`([^`]+)`", row[column])
    }


def keys_of(node: type) -> set[str]:
    return {info.alias or name for name, info in node.model_fields.items()}


@pytest.mark.parametrize(
    ("number", "node", "inherited"),
    [
        ("3.2", model.SourceSpec, None),
        ("4.1", model.Extractor, None),
        ("6.1", model.Request, None),
        ("6.9", model.Paginate, None),
        ("7.2", model.ItemList, None),
        ("7.4", model.NovelStage, None),
        ("7.5", model.TocStage, None),
        ("7.7", model.ChapterStage, None),
        ("5.5", model.Var, model.Extractor),
    ],
)
def test_every_key_is_documented(number, node, inherited):
    # The first table of each section is its keys.
    table = section(number).split("\n\n")
    first = next(block for block in table if block.startswith("|"))
    expected = keys_of(node) - (keys_of(inherited) if inherited else set())
    assert names(first) == expected


def test_every_step_has_a_type():
    typed = {}
    for row in rows(section("8.2"))[1:]:
        takes, gives = re.findall(r"`(\w+)`", row[0])
        typed.update({name: (takes, gives) for name in re.findall(r"`(\w+)`", row[1])})
    assert typed == {name: (step.takes, step.gives) for name, step in REGISTRY.items()}


def test_every_step_is_described():
    assert names(section("8.3")) == set(REGISTRY)


def test_every_hook_point_is_documented():
    points = {p for row in rows(section("9.1"))[1:] for p in re.findall(r"`([^`]+)`", row[0])}
    assert points == model.hook_points()


def test_every_placeholder_and_filter_is_documented():
    assert names(section("5.2")) == set(PLACEHOLDER_ROOTS)
    assert names(section("5.3")) == set(TEMPLATE_FILTERS)


def test_the_complete_example_is_valid():
    example = FORMAT.split("## Appendix A")[1].split("```yaml\n")[1].split("```")[0]
    assert check_resolved(load_document(parse_yaml(example))) == []


def test_every_section_it_refers_to_exists():
    known = headings(FORMAT)
    assert {n for n in re.findall(r"§(\d+(?:\.\d+)?)", FORMAT.replace("contract §", ""))} <= set(
        known
    )


def test_every_citation_in_the_code_exists():
    known = {"format": headings(FORMAT), "contract": headings(REPOSITORY)}
    cited = re.compile(
        r"(repository contract )?(?:sections?|§) ?((?:\d+(?:\.\d+)*)(?:(?:, | and )\d+(?:\.\d+)*)*)",
        re.IGNORECASE,
    )
    missing = []
    for path in [*(ROOT / "src").rglob("*.py"), *(ROOT / "tests").glob("*.py")]:
        if path == Path(__file__):
            continue
        for which, numbers in cited.findall(path.read_text(encoding="utf-8")):
            document = known["contract" if which else "format"]
            for number in re.findall(r"\d+(?:\.\d+)*", numbers):
                if number not in document:
                    missing.append(f"{path.name}: {which}{number}")
    assert missing == []


@pytest.mark.parametrize("name", ["README.md", "format.md", "repository.md", "design.md"])
def test_every_link_between_the_documents_resolves(name):
    text = (ROOT / "docs" / name).read_text(encoding="utf-8")
    for target, anchor in re.findall(r"\]\((?!http)([^)#]*)#?([^)]*)\)", text):
        path = ROOT / "docs" / (target or name)
        assert path.exists(), target
        if anchor:
            slugs = {
                re.sub(r"[^\w\- ]", "", line.lstrip("# ").lower()).replace(" ", "-")
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.startswith("#")
            }
            assert anchor in slugs, anchor
