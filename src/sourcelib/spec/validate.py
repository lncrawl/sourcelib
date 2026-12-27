"""Requirements that apply to a resolved spec, per format section 3.7.

These are deliberately not model validators. A raw child document may declare two lines and
inherit everything else, so any rule inheritance can satisfy has to wait until the document
is merged. Running them earlier would reject the alias spec that ``extends`` exists for.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from collections.abc import Set as AbstractSet
from typing import Any

import soupsieve
from pydantic import BaseModel

import sourcelib.core.patterns as patterns
from sourcelib.core.template import (
    TemplateError,
    allowed_roots,
    placeholders_in,
    validate_template,
)
from sourcelib.core.transform import (
    ANY,
    LIST,
    REGISTRY,
    StepError,
    expand_pipe,
    validate_pipe,
)
from sourcelib.spec.model import (
    STAGE_FIELDS,
    Extractor,
    ItemList,
    Request,
    SourceSpec,
    templates_of,
)

__all__ = ["Problem", "capabilities", "check_resolved"]

#: `{item.<name>}` inside a field template.
_ITEM_REF = re.compile(r"\{item\.([A-Za-z_][A-Za-z0-9_]*)")


#: Where a template sits, its text, and the placeholder roots legal there.
Template = tuple[str, str, AbstractSet[str]]


class Problem:
    """One requirement a resolved spec fails, named where an author can act on it."""

    __slots__ = ("field", "message", "line")

    def __init__(self, field: str, message: str, line: int | None = None) -> None:
        self.field = field
        self.message = message
        #: Where in the document, or None when a base is what declares it.
        self.line = line

    def __str__(self) -> str:
        return f"{self.field}: {self.message}" if self.field else self.message

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Problem({self.field!r}, {self.message!r})"

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Problem)
            and self.field == other.field
            and self.message == other.message
        )


def _hook_points(spec: SourceSpec) -> dict[str, str] | None:
    """The declared point-to-file mapping, or None when the spec names a whole file.

    A bare path binds every point the file happens to define, and learning which requires
    importing it. That belongs to the hook loader, so here it means "cannot be disproved".
    """
    return spec.hooks if isinstance(spec.hooks, dict) else None


def _hooked(spec: SourceSpec, *points: str) -> bool:
    declared = _hook_points(spec)
    if declared is None:
        return True
    return any(point in declared for point in points)


def _hooked_prefix(spec: SourceSpec, prefix: str) -> bool:
    declared = _hook_points(spec)
    if declared is None:
        return True
    return any(point.startswith(prefix) for point in declared)


def check_resolved(spec: SourceSpec) -> list[Problem]:
    """Every requirement *spec* fails. An empty list means it is servable."""
    problems: list[Problem] = []

    # A disabled host is an answer rather than an implementation, so it is exempt. An
    # abstract spec exists to be extended and is never served on its own.
    concrete = spec.base_url is not None and spec.disabled is None

    if concrete:
        problems.extend(_check_capable(spec))
        problems.extend(_check_rows(spec))
    problems.extend(_check_addresses(spec))
    problems.extend(_check_headers(spec))
    problems.extend(_check_patterns(spec))
    problems.extend(_check_request_names(spec))
    problems.extend(_check_claims(spec))
    problems.extend(_check_page_order(spec))
    problems.extend(_check_paginate(spec))
    problems.extend(_check_pipes(spec))
    problems.extend(_check_templates(spec))
    problems.extend(_check_require(spec))
    problems.extend(_check_item_templates(spec))
    return problems


def _item_lists(spec: SourceSpec) -> Iterator[tuple[str, Any]]:
    for name in ("search", "toc"):
        stage = getattr(spec, name, None)
        if stage is None:
            continue
        if name == "search":
            yield name, stage
            continue
        for part in ("items", "volumes"):
            value = getattr(stage, part, None)
            if value is not None:
                yield f"{name}.{part}", value


def _check_rows(spec: SourceSpec) -> list[Problem]:
    """A served list needs somewhere to read rows from, and a `url` for each of them.

    Without either every row drops, which looks like a selector that stopped matching.
    """
    problems: list[Problem] = []
    for where, item_list in _item_lists(spec):
        if where != "toc.volumes" and _hooked(spec, "search.items" if where == "search" else where):
            continue
        if item_list.css is None and not item_list.reads_json:
            problems.append(Problem(where, "names no rows: set css, json, script or regex"))
        if where != "toc.volumes" and "url" not in item_list.fields:
            problems.append(Problem(f"{where}.fields", "needs a url, or every row is dropped"))
        if item_list.sort_by and item_list.sort_by not in item_list.fields:
            problems.append(
                Problem(f"{where}.sort_by", f"{item_list.sort_by!r} is not a declared field")
            )
    return problems


def _nodes_in(node: Any, path: str = "") -> Iterator[tuple[str, BaseModel]]:
    """Every node of the model under *node*, with the path to it."""
    if isinstance(node, BaseModel):
        if path:
            yield path, node
        for name, info in type(node).model_fields.items():
            shown = info.alias or name
            yield from _nodes_in(getattr(node, name), f"{path}.{shown}" if path else shown)
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _nodes_in(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _nodes_in(value, f"{path}[{index}]")


def _check_headers(spec: SourceSpec) -> list[Problem]:
    """The HTTP layer owns the client's identity, and one header contradicting it is a tell."""
    declared = [("headers", spec.headers)]
    declared += [
        (f"{where}.headers", node.headers)
        for where, node in _nodes_in(spec)
        if isinstance(node, Request)
    ]
    return [
        Problem(f"{where}.{name}", "a spec cannot set User-Agent; it belongs to the HTTP layer")
        for where, headers in declared
        for name in headers
        if name.lower() == "user-agent"
    ]


#: Keys holding a CSS selector, wherever they appear in the model.
_SELECTOR_KEYS = ("css", "script", "form", "wait_for")


def _check_patterns(spec: SourceSpec) -> list[Problem]:
    """A selector or pattern that does not parse is wrong on every page, so it is refused here."""
    problems: list[Problem] = []
    for where, node in _nodes_in(spec):
        for key in _SELECTOR_KEYS:
            selector = getattr(node, key, None)
            if isinstance(selector, str):
                try:
                    soupsieve.compile(selector)
                except soupsieve.SelectorSyntaxError as error:
                    reason = str(error).splitlines()[0]
                    problems.append(Problem(f"{where}.{key}", f"not a selector: {reason}"))
        pattern = getattr(node, "regex", None)
        if isinstance(pattern, str):
            try:
                patterns.compiled(pattern)
            except re.error as error:
                problems.append(Problem(f"{where}.regex", f"not a pattern: {error}"))
    return problems


def _check_request_names(spec: SourceSpec) -> list[Problem]:
    """A request name must be one `page` can only read one way."""
    problems: list[Problem] = []
    seen: set[str] = set()
    for where, node in _nodes_in(spec):
        if not isinstance(node, Request) or node.name is None:
            continue
        if node.name in _STAGE_ORDER:
            problems.append(Problem(f"{where}.name", f"{node.name!r} is a stage's own name"))
        elif node.name in seen:
            problems.append(Problem(f"{where}.name", f"{node.name!r} is already another request's"))
        seen.add(node.name)
    return problems


def _check_require(spec: SourceSpec) -> list[Problem]:
    """A name in `require` must be a field the list declares.

    A misspelling would otherwise read as a field that resolves empty on every row, which drops
    the whole list. Reporting zero chapters is the same thing a dead selector does, so nothing
    would point at the typo.
    """
    problems: list[Problem] = []
    for where, item_list in _item_lists(spec):
        declared = set(getattr(item_list, "fields", None) or ())
        for name in getattr(item_list, "require", None) or ():
            if name not in declared:
                problems.append(
                    Problem(
                        f"{where}.require",
                        f"{name!r} is not a declared field, so every row would be dropped",
                    )
                )
    return problems


def _check_item_templates(spec: SourceSpec) -> list[Problem]:
    """A field template may only name a sibling declared above it (section 7.2).

    Fields evaluate in declaration order, so a forward reference renders empty. Where the field is
    one the stage requires, every row then drops and the source reports zero items, which is
    indistinguishable from a selector that matches nothing.
    """
    problems: list[Problem] = []
    for where, item_list in _item_lists(spec):
        seen: set = set()
        for name, declared in (getattr(item_list, "fields", None) or {}).items():
            if isinstance(declared, str):
                for referenced in _ITEM_REF.findall(declared):
                    if referenced not in seen:
                        problems.append(
                            Problem(
                                f"{where}.fields.{name}",
                                f"names {{item.{referenced}}}, which is not declared above it",
                            )
                        )
            seen.add(name)
    return problems


def _pipes_in(node: Any, path: str) -> Iterator[tuple[str, Any, str]]:
    """Every declared pipe in *node*, with the path to it and what it is handed.

    The input kind matters: `all: true` hands the pipe a list, and a scalar step then maps over it
    and yields a list again. Assuming a scalar start instead rejects `[trim, drop_empty, join]`,
    which is what half the live bases do with a multi-valued field.
    """
    if isinstance(node, BaseModel):
        fields = type(node).model_fields
        for name in fields:
            value = getattr(node, name, None)
            if value is None:
                continue
            shown = fields[name].alias or name
            where = f"{path}.{shown}" if path else shown
            if name == "pipe":
                yield where, value, LIST if getattr(node, "all", False) else ANY
            else:
                yield from _pipes_in(value, where)
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _pipes_in(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, (list, tuple)):
        for index, value in enumerate(node):
            yield from _pipes_in(value, f"{path}[{index}]")


def _check_pipes(spec: SourceSpec) -> list[Problem]:
    """Section 8.2: every step a pipe names must exist, and consecutive steps must connect.

    The registry already knows what each step consumes and produces, and `validate_pipe` has
    always been able to say so. Nothing called it on a spec, so a misspelled step passed
    validation and failed once per chapter mid-crawl, naming the step but not the file.

    The input kind comes from `all`, which is the one thing about it a spec states plainly. What
    an extractor hands a scalar pipe depends on `attr` and on section 4.5's node-preserving rule,
    so that case stays unasserted and the checking effectively begins at the second step.
    """
    problems: list[Problem] = []
    declared = spec.pipes or {}

    for name, steps in declared.items():
        if name in REGISTRY:
            problems.append(Problem(f"pipes.{name}", "is a step's name, so choose another"))
            continue
        # A named pipe is checked from an unknown input, since any field may reference it.
        problems.extend(_check_one_pipe(f"pipes.{name}", steps, declared, ANY))
    for where, steps, takes in _pipes_in(spec, ""):
        problems.extend(_check_one_pipe(where, steps, declared, takes))
    return problems


def _check_one_pipe(
    where: str, steps: Any, declared: dict[str, Any], takes: str = ANY
) -> list[Problem]:
    if isinstance(steps, str):
        if steps not in declared:
            return [Problem(where, f"names no pipe in 'pipes': {steps!r}")]
        steps = [steps]
    try:
        validate_pipe(expand_pipe(steps, declared), takes)
    except StepError as error:
        return [Problem(where, str(error))]
    return []


def _templates_of_request(request: Request, path: str, stage: str) -> Iterator[Template]:
    """Every template a request carries, with the roots legal at its position."""
    paginate = request.paginate
    # The stage's own request is the first page, so it knows `page` only where the spec states
    # the number it starts from rather than reading it off the response.
    paged = paginate is not None and isinstance(paginate.first, int)
    roots = allowed_roots(stage, paged=paged)
    for name in ("get", "post", "payload", "headers"):
        yield from _strings_of(getattr(request, name), f"{path}.{name}", roots)

    if paginate is not None:
        later = allowed_roots(stage, in_paginate=True)
        yield from _strings_of(paginate.url, f"{path}.paginate.url", later)
        for name in ("first", "last", "next"):
            value = getattr(paginate, name)
            if isinstance(value, Extractor):
                yield from _templates_of_extractor(value, f"{path}.paginate.{name}", roots)

    for index, alternative in enumerate(request.from_):
        yield from _templates_of_request(alternative, f"{path}.from[{index}]", stage)


def _templates_of_extractor(
    extractor: Extractor, path: str, roots: AbstractSet[str]
) -> Iterator[Template]:
    """A `const` is a template (section 4.1), and `fallback` holds whole extractors."""
    yield from _strings_of(extractor.const, f"{path}.const", roots)
    for index, alternative in enumerate(extractor.fallback):
        yield from _templates_of_extractor(alternative, f"{path}.fallback[{index}]", roots)


def _strings_of(value: Any, path: str, roots: AbstractSet[str]) -> Iterator[Template]:
    """Every string in *value*, at any depth, with the path to it."""
    if isinstance(value, str):
        yield path, value, roots
    elif isinstance(value, dict):
        for name, item in value.items():
            yield from _strings_of(item, f"{path}.{name}", roots)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings_of(item, f"{path}[{index}]", roots)


def _templates_of_item_list(item_list: ItemList, path: str, stage: str) -> Iterator[Template]:
    roots = allowed_roots(stage, in_item=True)
    for name, field in item_list.fields.items():
        where = f"{path}.fields.{name}"
        if isinstance(field, str):
            yield where, field, roots
        else:
            yield from _templates_of_extractor(field, where, roots)


def _templates_in(spec: SourceSpec) -> Iterator[Template]:
    """Every template in a resolved spec, each with the placeholder roots legal where it sits."""
    # Spec-level headers are sent by every request, in every stage, so only what resolves
    # everywhere may appear in one.
    session = allowed_roots("var")
    for name, value in (spec.headers or {}).items():
        yield f"headers.{name}", value, session

    for name, var in (spec.vars or {}).items():
        yield from _templates_of_extractor(var, f"vars.{name}", session)
        if isinstance(var.on, Request):
            yield from _templates_of_request(var.on, f"vars.{name}.on", "var")

    for stage_name in _STAGE_ORDER:
        stage = getattr(spec, stage_name, None)
        if stage is None:
            continue

        request = getattr(stage, "request", None)
        if request is not None:
            yield from _templates_of_request(request, f"{stage_name}.request", stage_name)

        if stage_name == "search":
            yield from _templates_of_item_list(stage, stage_name, stage_name)
            continue

        for field_name in STAGE_FIELDS[stage_name]:
            value = getattr(stage, field_name, None)
            if value is None:
                continue
            where = f"{stage_name}.{field_name}"
            if isinstance(value, ItemList):
                yield from _templates_of_item_list(value, where, stage_name)
            elif isinstance(value, str):
                # `chapter.url` may be a template rather than an extractor.
                yield where, value, allowed_roots(stage_name)
            else:
                yield from _templates_of_extractor(value, where, allowed_roots(stage_name))


def _check_templates(spec: SourceSpec) -> list[Problem]:
    """Section 5.2: a template may only name a placeholder that resolves where it sits.

    Both sets are closed, and the format makes an unknown or out-of-scope name a load-time error
    rather than an empty string at crawl time. Nothing called the validator, so `{query}` in a toc
    URL, a misspelled `{novel_titel}` and a filter that does not exist all passed `check` and
    fetched a wrong page, or raised, once a crawl reached them.
    """
    problems: list[Problem] = []
    for where, template, roots in _templates_in(spec):
        try:
            validate_template(template, roots)
        except TemplateError as error:
            problems.append(Problem(where, str(error)))
            continue
        for path, _ in placeholders_in(template):
            root, _, name = path.partition(".")
            if root != "vars":
                continue
            if where.startswith("vars."):
                problems.append(Problem(where, f"a var cannot read another var, {{{path}}}"))
            elif name.split(".")[0] not in spec.vars:
                problems.append(Problem(where, f"{{{path}}} names no var in 'vars'"))
    return problems


#: The order stages run in (section 6.7), which is what makes a `page` reference resolvable.
_STAGE_ORDER = ("search", "novel", "toc", "chapter")


def _requests_of(stage: object):
    """Every request a stage carries: its own, and each `from` alternative."""
    request = getattr(stage, "request", None)
    if request is None:
        return
    yield request
    yield from getattr(request, "from_", None) or ()


def _check_page_order(spec: SourceSpec) -> list[Problem]:
    """Section 6.7: a `page` MUST name a request that has already run.

    Enforced here rather than left to the fetcher. A stage reusing its own document is the
    natural typo (`novel: request: {page: novel}` reads as "the novel page") and it used to
    surface as a mid-crawl error naming the cache, which says nothing about the spec.
    """
    problems: list[Problem] = []
    names: set = set()

    for position, stage_name in enumerate(_STAGE_ORDER):
        stage = getattr(spec, stage_name, None)
        if stage is None:
            continue
        earlier = set(_STAGE_ORDER[:position]) | names
        for request in _requests_of(stage):
            page = getattr(request, "page", None)
            if page is not None and page not in earlier:
                reason = (
                    "a stage cannot reuse its own document"
                    if page == stage_name
                    else f"{page} has not run by then; stages run {', '.join(_STAGE_ORDER)}"
                )
                problems.append(Problem(f"{stage_name}.request.page", reason))
        # A name becomes referenceable only once its own stage has run.
        names.update(
            request.name for request in _requests_of(stage) if getattr(request, "name", None)
        )

    return problems


def _check_paginate(spec: SourceSpec) -> list[Problem]:
    """Section 6.9: a walk needs an end, and something that changes from page to page.

    Checked once resolved, since a child may override one key of its base's `paginate`. Without
    the second rule every later page is a copy of the first, so the chapters repeat.
    """
    problems: list[Problem] = []
    for stage_name in _STAGE_ORDER:
        request = getattr(getattr(spec, stage_name), "request", None)
        paginate = request.paginate if request else None
        if request is None or paginate is None:
            continue
        where = f"{stage_name}.request.paginate"
        if paginate.while_ is None and paginate.last is None and paginate.next is None:
            problems.append(Problem(where, "must set one of while, last or next"))
        elif paginate.next is None:
            templates = [paginate.url] if paginate.url else templates_of(request)
            if not any(re.search(r"\{\s*page\s*[|}]", text) for text in templates):
                problems.append(
                    Problem(
                        f"{where}.url",
                        "every page would be the same one: name {page} in url, or in the "
                        "stage's own request",
                    )
                )
    return problems


def _check_capable(spec: SourceSpec) -> list[Problem]:
    """Format section 3.4: a served spec must be able to produce all three things."""
    problems: list[Problem] = []

    if spec.novel is None and not _hooked_prefix(spec, "novel."):
        problems.append(
            Problem("novel", "a served spec must declare a novel stage or hook one of its points")
        )

    if (spec.toc is None or spec.toc.items is None) and not _hooked(spec, "toc.items"):
        problems.append(
            Problem("toc.items", "chapters must come from toc.items or a toc.items hook")
        )

    if (spec.chapter is None or spec.chapter.body is None) and not _hooked(spec, "chapter.body"):
        problems.append(
            Problem(
                "chapter.body",
                "a chapter body must come from chapter.body or a chapter.body hook",
            )
        )

    return problems


def _check_addresses(spec: SourceSpec) -> list[Problem]:
    """Format section 6.2: search and toc have no default address.

    novel and chapter do, so a request of theirs may carry only pagination.
    """
    problems: list[Problem] = []
    for name, request, hooked in (
        ("search", spec.search.request if spec.search else None, _hooked(spec, "search.request")),
        ("toc", spec.toc.request if spec.toc else None, _hooked(spec, "toc.request")),
    ):
        stage = getattr(spec, name)
        if stage is None or hooked:
            continue
        if request is None:
            problems.append(
                Problem(f"{name}.request", f"{name} has no default address, so it must declare one")
            )
        elif not request.has_address:
            problems.append(
                Problem(
                    f"{name}.request",
                    "must set one of get, post, page or from; only novel and chapter "
                    "inherit an address from their stage",
                )
            )
    return problems


def _check_claims(spec: SourceSpec) -> list[Problem]:
    """Format section 3.5: a capability may be forced off, never claimed falsely."""
    problems: list[Problem] = []

    if spec.can_search is True and spec.search is None and not _hooked_prefix(spec, "search."):
        problems.append(Problem("can_search", "is true but no search stage or hook resolves"))

    if spec.can_login is True and not _hooked(spec, "login"):
        problems.append(Problem("can_login", "is true but no login hook resolves"))

    return problems


def capabilities(spec: SourceSpec, bound: AbstractSet[str]) -> dict[str, bool]:
    """What a resolved spec can do, with an explicit false winning over derivation.

    *bound* is the set of hook points actually bound, which the hook loader knows and this
    module cannot: a spec naming a whole file binds whatever that file defines. Deriving
    from the declaration alone would report `can_login` for every source carrying any hook.
    """
    can_search = spec.search is not None or any(p.startswith("search.") for p in bound)
    can_login = "login" in bound
    return {
        "can_search": can_search if spec.can_search is None else spec.can_search,
        "can_login": can_login if spec.can_login is None else spec.can_login,
    }
