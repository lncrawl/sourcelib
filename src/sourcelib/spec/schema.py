"""JSON Schema generation.

The schema is generated from the model rather than maintained beside it, so the two cannot
disagree. Format section 3.8 requires CI to regenerate it and fail on a difference.

That check runs in the repository holding the *specs*, not here, so the generated file
records which version of this package produced it. Without that, the definitions repository
would have to regenerate with whatever version happened to be latest, and a source pull
request could fail on a schema difference nobody in it caused. ``x-generator`` is an unknown
keyword to a validator and is ignored by one.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sourcelib.core.template import FILTERS, STAGES, allowed_roots
from sourcelib.core.transform import REGISTRY, StepSpec, needs_argument
from sourcelib.core.version import __version__
from sourcelib.spec.model import SourceSpec, hook_points

__all__ = [
    "GENERATOR_KEY",
    "SCHEMA_ID",
    "TEMPLATES_KEY",
    "build",
    "generator",
    "is_current",
    "render",
    "write",
]

SCHEMA_ID = "https://raw.githubusercontent.com/lncrawl/sources/main/schema/source.v1.json"

#: The keyword carrying the pip requirement that reproduces this file.
GENERATOR_KEY = "x-generator"

#: The keyword naming the placeholders each stage can use in a template, those that `paginate` and
#: the fields of a row add, and the filters.
TEMPLATES_KEY = "x-templates"


def generator() -> str:
    """A pip requirement that installs the version which generated this schema."""
    return f"lncrawl-sourcelib=={__version__}"


def _allow_deletion(schema: dict[str, Any]) -> None:
    """Let every property also be null, throughout the document.

    The schema validates a *raw* document, and in one of those a null is not a value: it deletes
    what an ancestor set. A child replacing an inherited `from` with a `page` has no other way to
    say "not this", and the model never sees the null, because `extends` consumes deletions while
    merging and only the resolved document is model-validated.

    Without this, the one mechanism the format has for removing an inherited key was
    unrepresentable in the schema for any field whose type was not already optional, so a correct
    spec failed CI. `spec` is exempt: deleting the version a document declares is never meaningful.
    """
    for definition in [schema, *schema.get("$defs", {}).values()]:
        properties = definition.get("properties")
        if not isinstance(properties, dict):
            continue
        for name, entry in properties.items():
            if not isinstance(entry, dict) or name == "spec":
                continue
            if entry.get("type") == "null" or {"type": "null"} in entry.get("anyOf", []):
                continue
            kept = {k: entry.pop(k) for k in ("title", "description", "default") if k in entry}
            properties[name] = {"anyOf": [entry, {"type": "null"}], **kept}


#: What `attr` takes besides the name of any attribute, and the attributes specs mostly read.
_ATTRS = ["text", "html", "outer_html", "href", "src", "data-src", "content", "title", "value"]

#: The fields each kind of row is read for, by the model holding them.
_ROW_FIELDS = {
    "ItemList": {
        "title": "The chapter or volume title.",
        "url": "The chapter URL.",
        "volume": "The number of the volume the chapter is in.",
    },
    "SearchStage": {
        "title": "The novel title.",
        "url": "The novel URL.",
        "info": "A line shown next to the result, such as its latest chapter.",
    },
}


def _step(spec: StepSpec) -> dict[str, Any]:
    """The argument of one step: its first parameter, or a mapping of all of them."""
    named = {name: {} for name in spec.parameters()}
    shapes: list[dict[str, Any]] = [{}]
    if len(named) > 1:
        shapes.append({"type": "object", "properties": named})
    return {"anyOf": shapes, "description": spec.does}


def _steps() -> dict[str, Any]:
    """One entry of a pipe: a step on its own, a step with its argument, or the name of a pipe."""
    bare = [name for name in REGISTRY if not needs_argument(name)]
    return {
        "anyOf": [
            *({"const": name, "description": REGISTRY[name].does} for name in bare),
            {
                "type": "object",
                "properties": {k: _step(spec) for k, spec in REGISTRY.items() if spec.parameters()},
                "maxProperties": 1,
            },
            {"type": "string"},
        ]
    }


def _set_items(node: Any, entry: dict[str, Any]) -> None:
    """Describe the entries of every list that *node* allows."""
    if isinstance(node, dict):
        if node.get("type") == "array":
            node["items"] = entry
            return
        for value in node.values():
            _set_items(value, entry)
    elif isinstance(node, list):
        for value in node:
            _set_items(value, entry)


def _add_vocabulary(schema: dict[str, Any]) -> None:
    """Name what a document can say where the model only knows it takes text.

    The steps, the hook points and the fields of a row are closed or nearly so, and an editor can
    only suggest what the schema spells out. None of it refuses a document the model accepts.
    """
    schema["$defs"]["Step"] = _steps()
    step = {"$ref": "#/$defs/Step"}
    _set_items(schema["properties"]["pipes"], step)
    schema["properties"]["parser"]["examples"] = ["lxml", "html.parser"]
    for shape in schema["properties"]["hooks"]["anyOf"][0]["anyOf"]:
        if shape["type"] == "object":
            shape["properties"] = {point: {"type": "string"} for point in sorted(hook_points())}

    for name, definition in schema["$defs"].items():
        properties = definition.get("properties", {})
        if "pipe" in properties:
            _set_items(properties["pipe"], step)
        if "attr" in properties:
            properties["attr"]["examples"] = _ATTRS
            _set_items(properties["attr"], {"type": "string", "examples": _ATTRS})
        if "page" in properties and "paginate" in properties:
            properties["page"]["examples"] = [stage for stage in STAGES if stage != "var"]
        if name in _ROW_FIELDS:
            rows = properties["fields"]["anyOf"][0]
            rows["properties"] = {
                field: {**rows["additionalProperties"], "description": text}
                for field, text in _ROW_FIELDS[name].items()
            }

    everywhere = allowed_roots("var")
    schema[TEMPLATES_KEY] = {
        "stages": {stage: sorted(allowed_roots(stage)) for stage in STAGES},
        "paginate": sorted(allowed_roots("var", in_paginate=True) - everywhere),
        "fields": sorted(allowed_roots("var", in_item=True) - everywhere),
        "filters": list(FILTERS),
    }


def build() -> dict[str, Any]:
    """The JSON Schema for one source definition."""
    schema = SourceSpec.model_json_schema(by_alias=True, mode="validation")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = SCHEMA_ID
    schema["title"] = "Source definition"
    schema["description"] = (
        "A declarative description of how to read one website, as defined by "
        "the Source Definition Format."
    )
    _allow_deletion(schema)
    _add_vocabulary(schema)
    schema[GENERATOR_KEY] = generator()
    return schema


def render() -> str:
    """The schema as it is written to disk: stable key order, trailing newline."""
    return json.dumps(build(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def is_current(path: Path) -> bool:
    """Whether the file at *path* is exactly what the model generates now.

    The comparison the `--check` flag needs, next to the writer rather than in the command, so
    "up to date" cannot come to mean two different things.
    """
    return path.exists() and path.read_text(encoding="utf-8") == render()


def write(path: Path) -> bool:
    """Write the schema to *path*. Returns whether the file changed."""
    if is_current(path):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(), encoding="utf-8")
    return True
