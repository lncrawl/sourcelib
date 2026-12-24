"""Reading a repeated structure, per format section 7.2.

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

import re
from collections.abc import Mapping, Sequence
from typing import Any

from bs4 import Tag

from sourcelib.core.document import DEFAULT_PARSER, Document
from sourcelib.core.template import placeholders_in, render, render_url
from sourcelib.core.urls import origin_of
from sourcelib.core.values import as_list, is_blank
from sourcelib.extract import URL_FIELDS, absolutise, extract, json_in, read_json_path
from sourcelib.spec.model import ItemList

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

    `json` is read first, because `json` with `css` means parse then select (section 7.2): the
    path names a string of markup and the selector runs inside what it becomes. Selecting first
    would answer nothing at all, since a JSON body has no node to select in.
    """
    if item_list.reads_json:
        data = read_json_path(_payload(item_list, document), item_list.json_ or "$")
        if item_list.css is not None:
            return _select_in_markup(data, item_list.css, parser)
        return [row for row in as_list(data) if row is not None]
    if item_list.css is not None and document.node is not None:
        return list(document.node.select(item_list.css))
    return []


def _payload(item_list: ItemList, document: Document) -> Any:
    """The JSON the rows are in: the body, the element `script` names, or what follows `regex`.

    Unparseable text yields no rows rather than raising, which is what lets a `from` alternative
    lose to the next one.
    """
    if item_list.script is not None:
        element = document.node.select_one(item_list.script) if document.node else None
        return json_in(element.get_text(), item_list.regex) if element else None
    if item_list.regex is not None:
        return json_in(document.text, item_list.regex)
    return document.parsed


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
    kinds = kinds or {}
    base = {"vars": {}, **(context or {})}
    base.setdefault("origin", origin_of(document.url))
    needed = (*required, *item_list.require)
    rows: list[Row] = []
    skipped = 0

    for index, container in enumerate(_containers(item_list, document, parser)):
        fields: dict[str, Any] = {}
        # Fields are evaluated in declaration order, so a template may name any declared before it.
        row_context = {**base, "item": fields}
        for name, spec in item_list.fields.items():
            if isinstance(spec, str):
                fields[name] = _from_template(spec, row_context, kinds.get(name), document.url)
            else:
                fields[name] = extract(
                    spec, document, container, kinds.get(name), pipes, row_context
                )

        if any(is_blank(fields.get(name)) for name in needed):
            skipped += 1
            continue

        node = container if isinstance(container, Tag) else None
        rows.append(Row(fields, node=node, order=start + index))

    return rows, skipped


def _from_template(template: str, context: Mapping[str, Any], kind: str | None, base: str) -> Any:
    """A field built from its earlier siblings, or None where one of them came out empty.

    None rather than an error, so a row missing the identifier its address is built from is skipped
    like any other row without a `url`, instead of ending the crawl.
    """
    siblings = context["item"]
    for path, _ in placeholders_in(template):
        root, _, name = path.partition(".")
        if root == "item" and is_blank(siblings.get(name)):
            return None
    if kind in URL_FIELDS:
        return absolutise(render_url(template, context), base)
    return render(template, context)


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
        # A `volume` field on the row itself wins over position (section 7.2).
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
    if value is None:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", str(value))
    return float(match.group(0)) if match else None
