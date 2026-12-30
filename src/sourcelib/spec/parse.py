"""Reading a spec document off disk.

Two departures from PyYAML's defaults, both required rather than preferred.

Duplicate keys are refused. PyYAML keeps the last of a repeated key silently, which in a
spec means one of two selectors disappearing with nothing reported.

And booleans follow YAML 1.2, not 1.1. PyYAML implements 1.1, where ``on``, ``off``,
``yes`` and ``no`` are booleans, so ``on: url`` parses as ``True: "url"`` and the ``on``
field of a var vanishes. The format specifies YAML 1.2, where only ``true`` and ``false``
are booleans, so the loader implements that. Leaving it alone would mean a document that
reads correctly in a JavaScript or Go parser and wrongly here.

PyYAML has two scanners, one in Python and one in C that takes a tenth of the time. They disagree
about a few constructs, so the C one reads only documents without them, and the Python one decides
what is an error. An install without the C one behaves the same.
"""

from __future__ import annotations

import re
from contextlib import suppress
from typing import Any

import yaml
from yaml.constructor import SafeConstructor
from yaml.resolver import BaseResolver

from sourcelib.spec.model import SourceSpec

__all__ = ["load_document", "parse_yaml"]

#: YAML 1.2's boolean set, replacing YAML 1.1's eleven spellings.
_BOOL_1_2 = re.compile(r"^(?:true|false|True|False|TRUE|FALSE)$")


def _no_duplicates(loader: Any, node: yaml.MappingNode, deep: bool = False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.MarkedYAMLError(
                problem=f"duplicate key {key!r}", problem_mark=key_node.start_mark
            )
        seen.add(key)
    return SafeConstructor.construct_mapping(loader, node, deep)


def _strict(base: Any) -> Any:
    """*base* implementing YAML 1.2 booleans, and refusing duplicate mapping keys."""

    class StrictLoader(base):
        pass

    # The inherited table has bool resolvers registered under y, Y, n, N, o, O and more.
    # Adding a resolver would not displace them, so the table is rebuilt without any bool
    # entry and the 1.2 one is registered on its own.
    StrictLoader.yaml_implicit_resolvers = {
        first: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:bool"]
        for first, resolvers in base.yaml_implicit_resolvers.items()
    }
    StrictLoader.add_implicit_resolver("tag:yaml.org,2002:bool", _BOOL_1_2, list("tTfF"))
    StrictLoader.add_constructor(BaseResolver.DEFAULT_MAPPING_TAG, _no_duplicates)
    return StrictLoader


_StrictLoader = _strict(yaml.SafeLoader)

#: None where PyYAML was built without libyaml.
_FastLoader = _strict(yaml.CSafeLoader) if hasattr(yaml, "CSafeLoader") else None

#: Whole-line comments and quoted values, which both scanners read the same way. A quote after
#: anything but an indicator is part of a plain value.
_ALIKE = re.compile(
    r"""^[ ]*\#.*$ | (?: (?<=[:,\[{][ ]) | (?<=[\[{,]) ) (?: "(?:[^"\\\n]|\\.)*" | '(?:[^'\n]|'')*' )""",
    re.MULTILINE | re.VERBOSE,
)

#: What they may read differently in the rest. A quote left over means the pairs were not what they
#: seemed, and `|#` is a block scalar to one and an error to the other.
_UNALIKE = re.compile(r"""[?!"'] | [|>][-+0-9]*\#""", re.VERBOSE)

#: The same, wherever it is: a tab, and characters that only one of them takes for a line break or
#: skips.
_ODD = re.compile("[\t\r\x85\u2028\u2029\ufeff]")


#: How deep a document may be nested for the C one. The Python one gives up some hundred levels down,
#: and everything after it counts on that.
_MAX_FAST_DEPTH = 50


def _is_shallow(data: Any) -> bool:
    level = [data]
    for _ in range(_MAX_FAST_DEPTH):
        # By identity, because aliases can name one value a billion times.
        nested = {id(value): value for value in level if isinstance(value, (dict, list))}
        if not nested:
            return True
        level = [
            child
            for value in nested.values()
            for child in (value.values() if isinstance(value, dict) else value)
        ]
    return False


def _load(text: str) -> Any:
    if _FastLoader and not _ODD.search(text) and not _UNALIKE.search(_ALIKE.sub("", text)):
        # Whatever is wrong with it, the other one says so in the words it always had.
        with suppress(yaml.YAMLError, ValueError, TypeError, RecursionError):
            data = yaml.load(text, Loader=_FastLoader)
            if _is_shallow(data):
                return data
    return yaml.load(text, Loader=_StrictLoader)


#: How many values a document may hold once every alias is followed. A real spec holds a few
#: hundred, and ten short lines of nested aliases stand for a billion.
MAX_VALUES = 100_000


def _measure(value: Any, sizes: dict[int, int], inside: set[int]) -> int:
    """How many values *value* holds, counting an aliased one each time something names it.

    An alias is one object however often it is named, so the document loads small. Everything that
    reads it afterwards walks it at its full size, which is what this counts without walking it.
    """
    if not isinstance(value, (dict, list)):
        return 1
    key = id(value)
    if key in sizes:
        return sizes[key]
    if key in inside:
        raise ValueError("an alias names the value it is inside")
    inside.add(key)
    children = value.values() if isinstance(value, dict) else value
    total = 1 + sum(_measure(child, sizes, inside) for child in children)
    inside.discard(key)
    if total > MAX_VALUES:
        raise ValueError(f"the document's aliases stand for more than {MAX_VALUES} values")
    sizes[key] = total
    return total


def parse_yaml(text: str) -> dict[str, Any]:
    """Parse a YAML document, refusing duplicate keys and aliases that multiply (section 3.1)."""
    try:
        data = _load(text)
    except RecursionError:
        raise ValueError("a spec document is nested too deeply") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError("a spec document must be a mapping")
    _measure(data, {}, set())
    return data


def load_document(data: dict[str, Any]) -> SourceSpec:
    """Validate an already-parsed document, without resolving `extends`.

    For a document already known to be complete. Anything read off disk goes through
    `spec.inherit.resolve_file` instead, since a child that inherits its stages fails the
    section 3.4 requirements on its own.
    """
    return SourceSpec.model_validate(data)
