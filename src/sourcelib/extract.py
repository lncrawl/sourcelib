"""Reading a value out of a document, per format sections 4.1, 4.6, 4.7 and 8.8.

The evaluation order is normative rather than incidental: ``all`` resolves before ``pipe`` so
a pipe maps element-wise over a list, and reversing those two silently changes what a
list-valued field with a text pipe means.

The `Document` this reads lives in `core` rather than here, because the fetch engine builds one
and pagination compares two without either evaluating an extractor.
"""

from __future__ import annotations

import copy
import json as jsonlib
from collections.abc import Iterable, Mapping, Sequence
from typing import Any
from urllib.parse import urljoin

from bs4 import Tag

import sourcelib.core.patterns as patterns
from sourcelib.core.document import Document
from sourcelib.core.template import render
from sourcelib.core.transform import REGISTRY, apply_pipe
from sourcelib.core.values import is_blank as _is_empty
from sourcelib.spec.model import Extractor

__all__ = [
    "ExtractError",
    "absolutise",
    "default_pipe",
    "extract",
    "json_in",
    "read_json_path",
    "render_const",
]

#: Inline wrappers the body and synopsis defaults flatten. They carry no meaning in prose, and
#: keeping them would leave layout spans and donation links in the text.
INLINE_WRAPPERS: tuple[str, ...] = ("a", "abbr", "acronym", "label", "span", "time")

#: Format section 8.8. The most specific entry wins, so an ItemList field named `url` takes
#: the URL default rather than the general one.
_DEFAULT_PIPES: dict[str, list[Any]] = {
    "tags": ["trim", "collapse_spaces", "drop_empty", "unique"],
    "alt_titles": ["trim", "collapse_spaces", "drop_empty", "unique"],
    "translators": ["trim", "collapse_spaces", "drop_empty", "unique"],
    "synopsis": [{"unwrap": list(INLINE_WRAPPERS)}, "paragraphs"],
    "body": [{"unwrap": list(INLINE_WRAPPERS)}, "paragraphs"],
    "url": ["trim"],
    "cover": ["trim"],
}

_GENERAL_DEFAULT: list[Any] = ["trim", "collapse_spaces"]

#: Field kinds whose value is a URL and therefore resolved against the document (section 4.7).
URL_FIELDS: tuple[str, ...] = ("url", "cover")

#: Steps that consume a node, read from the registry rather than listed here. Every step
#: already declares what it takes, so a second list can only drift from it: hand-written, this
#: held five of the eleven, and a pipe beginning with one of the six it missed had its element
#: flattened to a string before the step ran.
#:
#: A pipe starting with one of these keeps the selected element instead of `attr`'s default
#: (§4.5), and a default built from them gets `parse_html` in front of a string, which is what
#: lets a body arrive inside a JSON field with no boilerplate.
_NODE_STEPS = frozenset(name for name, step in REGISTRY.items() if step.takes == "node")


class ExtractError(Exception):
    """An extractor could not be evaluated: a bad path, or a source combination refused."""


def read_json_path(data: Any, path: str) -> Any:
    """Read a dotted path out of already-parsed JSON.

    ``$`` denotes the whole body, which is how an API returning a bare array at the top level
    is selected from. A segment that is all digits indexes a list. ``*`` reads the rest of the
    path out of every entry and answers one flat list, which is how names come out of a list of
    objects.
    """
    current = data
    segments = [segment for segment in path.split(".") if segment not in ("", "$")]
    for index, segment in enumerate(segments):
        if segment == "*":
            entries = current.values() if isinstance(current, Mapping) else current
            if not isinstance(entries, Iterable) or isinstance(entries, str):
                return None
            rest = ".".join(segments[index + 1 :])
            found: list[Any] = []
            for value in (read_json_path(entry, rest) for entry in entries):
                if isinstance(value, list):
                    found.extend(value)
                elif value is not None:
                    found.append(value)
            return found
        if isinstance(current, Mapping):
            current = current.get(segment)
        elif isinstance(current, list) and segment.lstrip("-").isdigit():
            position = int(segment)
            current = current[position] if -len(current) <= position < len(current) else None
        else:
            return None
    return current


def json_in(text: str, pattern: str | None = None) -> Any:
    """The JSON value in *text*, or None.

    With *pattern*, decoding starts where the match ends and stops where the value does, which is
    how a payload is read out of a statement such as ``window.__DATA__ = {...};``. The end is the
    decoder's to find: a pattern looking for the closing brace stops early at one in the prose.
    """
    try:
        if pattern is None:
            return jsonlib.loads(text)
        match = patterns.search(pattern, text)
        if match is None:
            return None
        start = match.end()
        while start < len(text) and text[start].isspace():
            start += 1
        return jsonlib.JSONDecoder().raw_decode(text, start)[0]
    except ValueError:
        return None


def default_pipe(kind: str | None, value_is_text: bool) -> list[Any]:
    """The pipe a field of this kind gets when the spec declares none.

    *value_is_text* prepends ``parse_html`` to a node-consuming default, so a synopsis or body
    extracted from a JSON string is parsed before a node step runs on it.
    """
    if kind is None:
        return list(_GENERAL_DEFAULT)
    steps = list(_DEFAULT_PIPES.get(kind, _GENERAL_DEFAULT))
    if value_is_text and _consumes_node(steps):
        return ["parse_html", *steps]
    return steps


def _consumes_node(steps: Sequence[Any]) -> bool:
    if not steps:
        return False
    first = steps[0]
    name = first if isinstance(first, str) else next(iter(first), "")
    return name in _NODE_STEPS


def _pipe_wants_node(
    declared: Sequence[Any] | None,
    kind: str | None,
    pipes: Mapping[str, Any] | None,
) -> bool:
    """Whether the effective pipe's first step consumes a node."""
    steps = declared if declared is not None else _DEFAULT_PIPES.get(kind or "")
    if steps is None:
        return False
    # A pipe named in `pipes` expands, so its own first step is what decides.
    if steps and isinstance(steps[0], str) and pipes and steps[0] in pipes:
        return _consumes_node(list(pipes[steps[0]]))
    return _consumes_node(list(steps))


def _attribute(node: Any, names: str | Sequence[str]) -> Any:
    """Read `text`, `html`, `outer_html` or the first present attribute."""
    wanted = [names] if isinstance(names, str) else list(names)
    if not isinstance(node, Tag):
        return node

    for name in wanted:
        if name == "text":
            return node.get_text()
        if name == "html":
            return node.decode_contents()
        if name == "outer_html":
            return str(node)
        value = node.get(name)
        if value is not None:
            return " ".join(value) if isinstance(value, list) else value
    return None


def _resolve_source(spec: Extractor, document: Document, scope: Any) -> Any:
    """Step 1 of section 4.6: produce the raw value or node, before `attr`."""
    if spec.const is not None:
        return spec.const
    if spec.header is not None:
        return document.headers.get(spec.header.lower())

    if scope is not None and not isinstance(scope, Tag):
        return _from_json_row(spec, scope)

    if spec.css is None:
        if spec.json_ is not None:
            data = document.parsed if spec.regex is None else json_in(document.text, spec.regex)
            return read_json_path(data, spec.json_)
        if spec.regex is not None:
            # The document's *raw* text, not its extracted text: a pattern often reads an
            # attribute or a JavaScript literal, neither of which survives get_text().
            return _match(spec, document.text if scope is None else str(scope))
        return document.node if scope is None else scope

    node = document.node if scope is None else scope
    if node is None:
        raise ExtractError("a css selector needs a parsed document")
    if spec.all:
        return [_inside(spec, found) for found in node.select(spec.css)]
    found = node.select_one(spec.css)
    return None if found is None else _inside(spec, found)


def _inside(spec: Extractor, element: Tag) -> Any:
    """What `json` or `regex` reads in the element `css` selected."""
    if spec.json_ is not None:
        return read_json_path(json_in(element.get_text(), spec.regex), spec.json_)
    if spec.regex is not None:
        return _match(spec, element.get_text(), want_all=False)
    return element


def _from_json_row(spec: Extractor, row: Any) -> Any:
    """A source read from a row that is a JSON value (section 7.2).

    `json` reads the row first and `css` selects in what it named, the reading an `ItemList`
    already gives the pair, since a JSON value has no element to select in.
    """
    value = row if spec.json_ is None else read_json_path(row, spec.json_)
    if spec.css is None and spec.regex is None:
        return value
    text = value if isinstance(value, str) else jsonlib.dumps(value, ensure_ascii=False)
    if spec.css is None:
        return None if value is None else _match(spec, text)
    node = Document.from_html(text if value is not None else "").node
    inner = spec.model_copy(update={"json_": None})
    return _resolve_source(inner, Document(node=node, text=text), None)


def _match(spec: Extractor, text: str, want_all: bool | None = None) -> Any:
    pattern = spec.regex or ""
    group = 1 if patterns.compiled(pattern).groups else 0
    if spec.all if want_all is None else want_all:
        return [match.group(group) for match in patterns.finditer(pattern, text)]
    match = patterns.search(pattern, text)
    return match.group(group) if match else None


def extract(
    spec: Extractor,
    document: Document,
    scope: Any = None,
    kind: str | None = None,
    pipes: Mapping[str, Any] | None = None,
    context: Mapping[str, Any] | None = None,
) -> Any:
    """Evaluate *spec* against *document*, in the order section 4.6 fixes.

    ``source``, then ``all``, then ``attr``, then ``pipe``, then each ``fallback`` in turn, then
    ``default``. *kind* selects the default pipe and whether the value is a URL.

    *scope* is the row being read, an element or a JSON value, and None reads the document.

    *context* is what a ``const`` renders against (section 4.1). Without it a ``const`` is
    returned verbatim, which is right for a caller that has no crawl to read from, such as
    reading a page number off the first page.
    """
    value = _resolve_source(spec, document, scope)
    if spec.const is not None and context is not None:
        value = render_const(value, context)

    declared = spec.pipe
    if isinstance(declared, str):
        declared = [declared]

    # An undeclared `attr` yields whatever the pipe consumes, so a node reaches a node step
    # rather than being flattened to a string first (section 4.5). Without this a chapter body
    # loses every paragraph boundary before `paragraphs` runs.
    wants_node = _pipe_wants_node(declared, kind, pipes)
    attr_declared = "attr" in spec.model_fields_set

    if spec.const is None and spec.header is None and (attr_declared or not wants_node):
        if isinstance(value, list):
            value = [_attribute(v, spec.attr) for v in value]
        else:
            value = _attribute(value, spec.attr)

    steps = declared if declared is not None else default_pipe(kind, _looks_like_text(value))

    if not _is_empty(value) or spec.const is not None:
        value = apply_pipe(_detached(value), list(steps), dict(pipes or {}))

    if _is_empty(value):
        for alternative in spec.fallback:
            value = extract(alternative, document, scope, kind, pipes, context)
            if not _is_empty(value):
                break

    # Last, or a default would make every fallback unreachable.
    if _is_empty(value) and spec.default is not None:
        value = spec.default

    if kind in URL_FIELDS and document.url:
        value = absolutise(value, document.url)

    return value


def _detached(value: Any) -> Any:
    """A copy of a selected element, so a mutating step cannot edit the document itself.

    Several node steps rewrite in place: `unwrap`, `strip_tags`, `strip_css`, `drop_empty_nodes`.
    Run over the document's own tree they change what every later stage reads, and `page` exists to
    make stages share one document. Measured on one host: the synopsis pipe rewrote the container
    its chapter list sits in, so `toc.items` matched 77 rows before that extraction and 0 after,
    and reported the toc selector as the fault.
    """
    if isinstance(value, Tag):
        return copy.copy(value)
    if isinstance(value, list):
        return [copy.copy(item) if isinstance(item, Tag) else item for item in value]
    return value


def render_const(value: Any, context: Mapping[str, Any]) -> Any:
    """A `const` is a template, so `{vars.x}` in one produces a value the page never carried.

    Element-wise over a list, because a constant list of URLs is the same case one item at a time.
    Anything that is not a string is returned as it is: a number, a boolean and an empty list are
    all legitimate constants with nothing to interpolate.
    """
    if isinstance(value, str):
        return render(value, context)
    if isinstance(value, list):
        return [render(item, context) if isinstance(item, str) else item for item in value]
    return value


def _looks_like_text(value: Any) -> bool:
    if isinstance(value, str):
        return True
    if isinstance(value, list):
        return bool(value) and all(isinstance(v, str) for v in value)
    return False


def absolutise(value: Any, base: str) -> Any:
    """Resolve against the document's own URL, never against base_url (section 4.7)."""
    if isinstance(value, str) and value:
        return urljoin(base, value)
    if isinstance(value, list):
        return [urljoin(base, v) if isinstance(v, str) and v else v for v in value]
    return value
