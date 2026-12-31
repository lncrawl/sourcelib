"""What every later version has to keep: all that a spec may say, and what installed apps call.

`spec-1.txt` holds what `spec: 1` allows, one permission to a line. A line may be added. Removing or
changing one breaks specs that rely on it, and needs `spec: 2` (format section 1.4).
"""

import inspect
import json
from pathlib import Path
from typing import Any

import pytest

from sourcelib.core.template import FILTERS, STAGES, allowed_roots
from sourcelib.core.transform import REGISTRY, needs_argument
from sourcelib.engine.guess import Guesser
from sourcelib.engine.hooks import Context, HookRegistry
from sourcelib.engine.interpreter import Interpreter
from sourcelib.models import Chapter, Novel, SearchResult, Volume
from sourcelib.net.scraper import ScraperFetcher, UndescribedFetcher, describe_failure
from sourcelib.release import Installed, Release
from sourcelib.repository import Entry, LayeredRepository, Registry, Repository, normalise_host
from sourcelib.spec.model import SourceSpec, hook_points
from sourcelib.spec.schema import build
from sourcelib.spec.validate import Problem, capabilities
from sourcelib.tools.draft import Draft, blank, draft

RECORD = Path(__file__).with_name("spec-1.txt")


def accepted(entry: dict[str, Any]) -> set[str]:
    """Every kind of value that one part of the schema lets through."""
    if "$ref" in entry:
        return {entry["$ref"].rsplit("/", 1)[-1]}
    if "anyOf" in entry:
        return set().union(*(accepted(option) for option in entry["anyOf"]))
    if "enum" in entry:
        return {json.dumps(value) for value in entry["enum"]}
    if "const" in entry:
        return {json.dumps(entry["const"])}
    kind = entry.get("type", "anything")
    held = {"array": "items", "object": "additionalProperties"}.get(kind)
    inner = entry.get(held) if held else None
    return {f"{kind} of {name}" for name in accepted(inner)} if isinstance(inner, dict) else {kind}


def permissions() -> set[str]:
    """What a spec may say to this version."""
    schema = SourceSpec.model_json_schema(by_alias=True)
    found: set[str] = set()

    for node, definition in {"SourceSpec": schema, **schema["$defs"]}.items():
        for key, entry in definition.get("properties", {}).items():
            found |= {f"key {node}.{key} takes {kind}" for kind in accepted(entry)}
            if "default" in entry:
                found.add(f"key {node}.{key} defaults to {json.dumps(entry['default'])}")

    for name, step in REGISTRY.items():
        parameters = step.parameters()
        needed = ", ".join(p for p, optional in parameters.items() if not optional)
        found.add(f"step {name}: {step.takes} to {step.gives}" + (needed and f", needs {needed}"))
        found |= {f"step {name} takes {parameter}" for parameter in parameters}
        if parameters:
            # An argument that is not a mapping goes to this one.
            found.add(f"step {name} takes {next(iter(parameters))} without its name")
        if not needs_argument(name):
            found.add(f"step {name} takes no argument")

    for stage in STAGES:
        found |= {f"placeholder {{{root}}} in {stage}" for root in allowed_roots(stage)}
    for place, where in {
        "paginate": "in_paginate",
        "a row": "in_item",
        "a paged request": "paged",
    }.items():
        found |= {f"placeholder {{{r}}} in {place}" for r in allowed_roots("var", **{where: True})}

    found |= {f"filter {name}" for name in FILTERS}
    found |= {f"hook {point}" for point in hook_points()}
    return found


class TestSpecs:
    def test_nothing_a_spec_may_say_is_gone(self):
        gone = set(RECORD.read_text(encoding="utf-8").splitlines()) - permissions()
        assert not gone, (
            "Published specs may rely on these. Keep them working next to what replaces them. Only "
            "where the new version accepts all that the old one did may a line be changed:\n"
            + "\n".join(sorted(gone))
        )

    def test_everything_new_is_recorded(self):
        new = permissions() - set(RECORD.read_text(encoding="utf-8").splitlines())
        assert not new, (
            f"Once released, these can never be taken back. If that is right, add them to "
            f"{RECORD.name}:\n" + "\n".join(sorted(new))
        )

    def test_only_the_version_is_required(self):
        # A key that is required, even a new one, breaks every spec without it.
        schema = SourceSpec.model_json_schema(by_alias=True)
        nodes = {"SourceSpec": schema, **schema["$defs"]}
        assert {n: d["required"] for n, d in nodes.items() if "required" in d} == {
            "SourceSpec": ["spec"]
        }


#: How Lightnovel Crawler calls this package, since 4.15.0. It accepts every later release of the
#: same minor version, so an app that is already out gets this one.
CALLS = [
    (Interpreter.load, ["spec", "fetcher"], ["root"]),
    (Interpreter.search, ["self", "query"], []),
    (Interpreter.read_novel, ["self", "url"], []),
    (Interpreter.download_chapter, ["self", "novel", "chapter"], []),
    (Guesser, ["fetcher"], []),
    (Guesser.read_novel, ["self", "url"], []),
    (Guesser.download_chapter, ["self", "novel", "chapter"], []),
    (HookRegistry, ["root"], []),
    (HookRegistry.load, ["self", "reference"], []),
    (ScraperFetcher, [], ["session"]),
    (UndescribedFetcher, ["session"], []),
    (describe_failure, ["error", "url"], []),
    (Registry.load, ["root"], []),
    (Repository, ["root"], []),
    (Repository.spec_path, ["self", "host"], []),
    (Repository.raw, ["self", "path"], []),
    (Repository.read, ["self", "path", "text"], []),
    (Repository.problems, ["self", "path", "text"], []),
    (LayeredRepository, ["root", "local", "drafts", "texts"], []),
    (Release, ["root"], []),
    (Release.install, ["self", "archive"], []),
    (normalise_host, ["url"], []),
    (capabilities, ["spec", "bound"], []),
    (build, [], []),
    (draft, ["url", "fetcher", "root"], []),
    (blank, ["url"], []),
    (Novel, [], ["url"]),
    (Chapter, [], ["id", "url", "title", "volume", "extras"]),
]

#: What it reads from the results, and what a published hook reads from its context.
READS = [
    (
        Novel(url=""),
        "title cover_url authors synopsis tags language status alt_titles translators is_manga "
        "is_mtl volumes chapters",
    ),
    (Volume(id=1), "id title"),
    (Chapter(id=1), "id url title volume body images extras"),
    (SearchResult(title="", url=""), "title url info extras"),
    (Problem("", ""), "field message line"),
    (Registry(Repository(Path())), "served problems"),
    (LayeredRepository(Path()), "used"),
    (Release(Path()), "tag installed_at is_whole texts disabled dates"),
    (Installed("", 0, 0, False), "tag updated removed changed"),
    (Entry("", Path(), True, SourceSpec(spec=1)), "host path spec"),
    (Draft(host="", url="", text=""), "host url to_dict"),
    (Context(None, None, {}), "session spec vars state key"),
]


class TestApps:
    @pytest.mark.parametrize(
        ("call", "given", "named"), CALLS, ids=lambda v: getattr(v, "__qualname__", "")
    )
    def test_a_call_the_app_makes_is_accepted(self, call, given, named):
        inspect.signature(call).bind(*given, **dict.fromkeys(named))

    @pytest.mark.parametrize(("result", "names"), READS, ids=lambda v: type(v).__name__)
    def test_what_is_read_from_a_result_is_there(self, result, names):
        assert [name for name in names.split() if not hasattr(result, name)] == []

    def test_the_capabilities_keep_their_names(self):
        assert {"can_search", "can_login"} <= set(capabilities(SourceSpec(spec=1), set()))
