"""Reading a repeated structure, per RFC-0001 section 3.8.

Three rules here each remove a hook, and each is easy to implement in a way that looks right
and loses data.

An item whose required field resolves empty is **skipped, not emitted**, which is what lets a
selector be written loosely and narrowed with a pipe instead of hunting a perfect one.

Volume assignment is positional in **document** order, so it happens before any sorting. A
heading row partitions the chapters that follow it, which is the shape real sites use.

And a field may be a URL template over its earlier siblings, so a listing exposing identifiers
rather than links still produces one.
"""

from __future__ import annotations

import json as jsonlib
from collections.abc import Mapping, Sequence
from typing import Any

from bs4 import Tag

from sourcelib.core.document import DEFAULT_PARSER, Document
from sourcelib.core.template import render
from sourcelib.core.urls import origin_of
from sourcelib.core.values import is_blank
from sourcelib.extract import extract, read_json_path, render_const
from sourcelib.spec.model import Extractor, ItemList

__all__ = ["Row", "assign_volumes", "group_by_size", "read_rows", "sort_rows"]


class Row:
    """One item, with the keys its stage names and anything extra the spec captured."""

    __slots__ = ("fields", "node", "order")

    def __init__(self, fields: dict[str, Any], node: Any = None, order: int = 0) -> None:
        self.fields = fields
        self.node = node
        self.order = order

    def get(self, name: str, default: Any = None) -> Any:
        return self.fields.get(name, default)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Row({self.fields!r})"


def _containers(item_list: ItemList, document: Document, parser: str = DEFAULT_PARSER) -> list[Any]:
    """The row containers, from a selector or a JSON path.

    `json` is read first, because `json` with `css` means parse then select (section 3.8): the
    path names a string of markup and the selector runs inside what it becomes. Selecting first
    would answer nothing at all, since a JSON body has no node to select in.
    """
    if item_list.script is not None:
        return _rows_in_script(item_list, document)
    if item_list.json_ is not None:
        data = read_json_path(document.parsed, item_list.json_)
        if item_list.css is not None:
            return _select_in_markup(data, item_list.css, parser)
        if isinstance(data, list):
            return list(data)
        return [data] if data is not None else []
    if item_list.css is not None:
        if document.node is None:
            return []
        return list(document.node.select(item_list.css))
    return []


def _rows_in_script(item_list: ItemList, document: Document) -> list[Any]:
    """Rows out of the JSON an element carries (section 3.8).

    A page that renders its list from a payload has no markup to select, and the pair `json` plus
    `css` already means the opposite: parse markup, then select inside it. So the element is named
    separately and `json` walks what it holds.

    Unparseable text yields no rows rather than raising, which is what lets a `from` alternative
    lose to the next one.
    """
    if document.node is None:
        return []
    element = document.node.select_one(item_list.script or "")
    if element is None:
        return []
    try:
        payload = jsonlib.loads(element.get_text())
    except ValueError:
        return []
    data = read_json_path(payload, item_list.json_ or "$")
    if isinstance(data, list):
        return list(data)
    return [data] if data is not None else []


def _select_in_markup(data: Any, selector: str, parser: str) -> list[Any]:
    """Parse each fragment *data* holds, then select across all of them.

    A list because an endpoint may answer with one fragment per result rather than one document,
    and selecting across the parsed set reads both shapes without the spec saying which it is.
    """
    found: list[Any] = []
    for fragment in data if isinstance(data, list) else [data]:
        if not isinstance(fragment, str) or not fragment.strip():
            continue
        node = Document.from_html(fragment, parser=parser).node
        if node is not None:
            found.extend(node.select(selector))
    return found


def read_rows(
    item_list: ItemList,
    document: Document,
    required: Sequence[str] = (),
    kinds: Mapping[str, str] | None = None,
    pipes: Mapping[str, Any] | None = None,
    start: int = 0,
    parser: str = DEFAULT_PARSER,
    context: Mapping[str, Any] | None = None,
) -> tuple[list[Row], int]:
    """Every row *item_list* yields, and how many were skipped.

    *required* names the fields an item cannot do without. A row missing one disappears, which
    is how navigation links and a "latest chapters" panel stay out of a chapter list.

    `require` on the list adds to that, which is how a row is rejected on a field its stage does
    not need: the field's own pipe decides, since a filter step yields nothing when it rejects.
    """
    kinds = dict(kinds or {})
    needed = (*required, *item_list.require)
    rows: list[Row] = []
    skipped = 0

    for index, container in enumerate(_containers(item_list, document, parser)):
        scope = container if isinstance(container, Tag) else None
        json_scope = None if isinstance(container, Tag) else container

        fields: dict[str, Any] = {}
        for name, spec in item_list.fields.items():
            fields[name] = _read_field(
                spec, document, scope, json_scope, name, kinds, pipes, fields, context
            )

        if any(is_blank(fields.get(name)) for name in needed):
            skipped += 1
            continue

        rows.append(Row(fields, node=scope, order=start + index))

    return rows, skipped


def _read_field(
    spec: Any,
    document: Document,
    scope: Any,
    json_scope: Any,
    name: str,
    kinds: Mapping[str, str],
    pipes: Mapping[str, Any] | None,
    so_far: Mapping[str, Any],
    context: Mapping[str, Any] | None = None,
) -> Any:
    """One field of one row. A string field is a template over its earlier siblings."""
    row_context = {
        **dict(context or {}),
        "origin": (context or {}).get("origin") or origin_of(document.url),
        "item": dict(so_far),
    }
    row_context.setdefault("vars", {})

    if isinstance(spec, str):
        # Fields are evaluated in declaration order, so a template may name any field
        # declared before it.
        return render(spec, row_context)

    if json_scope is not None:
        return _read_json_field(spec, json_scope, document, name, kinds, pipes, row_context)

    return extract(
        spec, document, scope=scope, kind=kinds.get(name), pipes=pipes, context=row_context
    )


def _read_json_field(
    spec: Extractor,
    row: Any,
    document: Document,
    name: str,
    kinds: Mapping[str, str],
    pipes: Mapping[str, Any] | None,
    context: Mapping[str, Any] | None = None,
) -> Any:
    """A row that is a JSON object rather than an element."""
    if spec.json_ is not None:
        value: Any = read_json_path(row, spec.json_)
    elif spec.const is not None:
        value = render_const(spec.const, context) if context is not None else spec.const
    else:
        value = row
    inner = Document.from_json(value, url=document.url, headers=document.headers)
    return extract(
        Extractor.model_validate(
            {
                "json": "$",
                "pipe": spec.pipe,
                "default": spec.default,
                "all": spec.all,
            }
        ),
        inner,
        kind=kinds.get(name),
        pipes=pipes,
    )


def _document_order(document: Document, *groups: Sequence[Any]) -> list[tuple[int, Any]]:
    """Tag positions across several selections, in the order they appear in the document."""
    wanted: dict[int, int] = {}
    for group_index, group in enumerate(groups):
        for element in group:
            if isinstance(element, Tag):
                wanted[id(element)] = group_index

    if document.node is None:
        return []

    ordered: list[tuple[int, Any]] = []
    for element in document.node.find_all(True):
        group_index = wanted.get(id(element))
        if group_index is not None:
            ordered.append((group_index, element))
    return ordered


def assign_volumes(
    document: Document,
    chapters: ItemList,
    volumes: ItemList,
    chapter_rows: Sequence[Row],
    volume_titles: Sequence[Row],
) -> dict[int, str]:
    """Give every chapter row a volume, by the nearest preceding heading.

    Both selectors run over the same container, so the two selections are interleaved in
    document order. Chapters before the first heading belong to an implicit first volume.
    """
    heading_rows = {id(row.node): row for row in volume_titles if row.node is not None}
    chapter_nodes = {id(row.node): row for row in chapter_rows if row.node is not None}
    if not heading_rows:
        return {}

    titles: dict[int, str] = {}
    current = 0
    for group_index, element in _document_order(
        document,
        [row.node for row in volume_titles if row.node is not None],
        [row.node for row in chapter_rows if row.node is not None],
    ):
        if group_index == 0:
            current += 1
            heading = heading_rows.get(id(element))
            titles[current] = str(heading.get("title") or "") if heading else ""
            continue
        row = chapter_nodes.get(id(element))
        # A `volume` field on the row itself wins over position (section 3.8).
        if row is not None and row.get("volume") is None:
            row.fields["volume"] = max(current, 1)

    # Chapters before the first heading belong to an implicit first volume.
    for row in chapter_rows:
        if row.get("volume") is None:
            row.fields["volume"] = 1
    return titles


def group_by_size(rows: Sequence[Row], per_volume: int) -> None:
    """Number volumes every *per_volume* chapters, which is what most sources rely on."""
    for index, row in enumerate(rows):
        if row.get("volume") is None:
            row.fields["volume"] = 1 + index // max(1, per_volume)


def sort_rows(rows: list[Row], item_list: ItemList) -> list[Row]:
    """Order rows by `sort_by`, numerically, then apply `reverse`.

    A row whose value does not parse as a number sorts after every row that does, keeping its
    relative position among the others. Numeric only because the field exists for chapter and
    volume numbers, and inferring the comparison would let one malformed row change how every
    other row compares.
    """
    ordered = list(rows)
    if item_list.sort_by:
        name = item_list.sort_by

        def key(row: Row) -> tuple[int, float, int]:
            number = _as_number(row.get(name))
            if number is None:
                return (1, 0.0, row.order)
            return (0, number, row.order)

        ordered.sort(key=key)
    if item_list.reverse:
        ordered.reverse()
    return ordered


def _as_number(value: Any) -> float | None:
    import re

    if value is None:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", str(value))
    return float(match.group(0)) if match else None
