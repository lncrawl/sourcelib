"""Template interpolation, per format section 5.

Both sets are closed: there are no expressions, no arithmetic and no conditionals, and an
unknown placeholder or filter is a load-time error rather than an empty string at crawl time.
That closedness is what keeps the format from drifting into a bad programming language, so
validation is a separate pass from rendering and CI runs it without fetching anything.

Availability is scoped. `{query}` means nothing outside a search and `{chapter.*}` means
nothing before a chapter exists, so each is legal only where it can be resolved.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import Any
from urllib.parse import quote, quote_plus

__all__ = [
    "FILTERS",
    "PLACEHOLDER_ROOTS",
    "STAGES",
    "NoValue",
    "TemplateError",
    "allowed_roots",
    "apply_filter",
    "placeholders_in",
    "render",
    "render_any",
    "render_url",
    "validate_template",
]

#: `{name}` or `{name|filter|filter}`. Deliberately not a general expression grammar.
_TOKEN = re.compile(r"\{([^{}]*)\}")

#: Every placeholder root, and where it can be resolved.
PLACEHOLDER_ROOTS: dict[str, str] = {
    "origin": "everywhere",
    "vars": "everywhere",
    "query": "the search stage",
    "novel_url": "the novel, toc and chapter stages",
    "request_url": "a paginate url",
    "page": "a paginated request",
    "chapter": "the chapter stage",
    "item": "a field inside an ItemList",
}

#: Roots legal in every scope.
_ALWAYS: frozenset[str] = frozenset({"origin", "vars"})

#: Roots each stage adds on top of `_ALWAYS`.
_BY_STAGE: dict[str, frozenset[str]] = {
    "search": frozenset({"query"}),
    "novel": frozenset({"novel_url"}),
    "toc": frozenset({"novel_url"}),
    "chapter": frozenset({"novel_url", "chapter"}),
    # A var's own request is session-scoped, so it outlives every other placeholder.
    "var": frozenset(),
}

#: Every scope a template can sit in.
STAGES: tuple[str, ...] = tuple(_BY_STAGE)


class TemplateError(Exception):
    """A template names a placeholder or filter that does not exist, or one out of scope."""


class NoValue(TemplateError):
    """A placeholder that is legal where it stands, and has nothing to put there this time."""

    def __init__(self, path: str) -> None:
        super().__init__(f"{{{path}}} has no value in this context")
        self.path = path


def allowed_roots(
    stage: str,
    in_paginate: bool = False,
    in_item: bool = False,
    paged: bool = False,
) -> frozenset[str]:
    """Which placeholder roots may appear in a template at this position.

    *paged* is a request that declares `paginate`, whose own templates may name `{page}`.
    """
    if stage not in _BY_STAGE:
        raise TemplateError(f"unknown stage {stage!r}; expected one of {sorted(_BY_STAGE)}")
    roots = set(_ALWAYS) | set(_BY_STAGE[stage])
    if in_paginate:
        # Later pages are built from the address already fetched, which may have come from a
        # var or a redirect rather than from the spec.
        roots |= {"request_url", "page"}
    if paged:
        roots |= {"page"}
    if in_item:
        roots |= {"item"}
    return frozenset(roots)


def _slug(text: str) -> str:
    lowered = re.sub(r"[^a-z0-9]+", "-", text.lower())
    return lowered.strip("-")


#: The closed filter set. Three URL encodings rather than one because sites genuinely differ
#: and collapsing them sends the wrong query.
FILTERS: dict[str, Any] = {
    "plus": lambda text: text.replace(" ", "+"),
    "urlencode": lambda text: quote(text, safe=""),
    "urlencode_plus": quote_plus,
    "lower": lambda text: text.lower(),
    "slug": _slug,
}


def apply_filter(name: str, text: str) -> str:
    """Apply one named filter."""
    handler = FILTERS.get(name)
    if handler is None:
        raise TemplateError(f"unknown filter {name!r}; expected one of {sorted(FILTERS)}")
    return handler(text)


def placeholders_in(template: str) -> list[tuple[str, list[str]]]:
    """Every placeholder in *template*, as (path, filters)."""
    found: list[tuple[str, list[str]]] = []
    for token in _TOKEN.findall(template):
        parts = [p.strip() for p in token.split("|")]
        found.append((parts[0], [p for p in parts[1:] if p]))
    return found


def validate_template(template: str, roots: Collection[str]) -> None:
    """Reject a template naming an unknown placeholder, an unknown filter, or one out of scope.

    *roots* is what `allowed_roots` returned for this position.
    """
    permitted = set(roots)
    for path, filters in placeholders_in(template):
        if not path:
            raise TemplateError("an empty placeholder {} is not valid")
        root = path.split(".", 1)[0]
        if root not in PLACEHOLDER_ROOTS:
            raise TemplateError(
                f"unknown placeholder {{{path}}}; expected one of {sorted(PLACEHOLDER_ROOTS)}"
            )
        if root not in permitted:
            raise TemplateError(
                f"{{{path}}} is not available here; it belongs to {PLACEHOLDER_ROOTS[root]}"
            )
        if root in ("vars", "chapter", "item") and "." not in path:
            raise TemplateError(f"{{{path}}} needs a name, as in {{{root}.something}}")
        for name in filters:
            if name not in FILTERS:
                raise TemplateError(f"unknown filter {name!r}; expected one of {sorted(FILTERS)}")


def _lookup(path: str, context: Mapping[str, Any]) -> Any:
    current: Any = context
    for part in path.split("."):
        # By key and never by attribute (format section 11). A spec writes the path, and an
        # attribute of one of this process's own objects leads to its modules and environment.
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
        if current is None:
            return None
    return current


def render(template: str, context: Mapping[str, Any], strict: bool = True) -> str:
    """Substitute every placeholder in *template* from *context*.

    With *strict*, a placeholder the context cannot resolve is an error. That is the default
    because a URL silently missing an identifier produces a request to the wrong page, which
    reads as the site having changed.
    """

    def substitute(match: re.Match[str]) -> str:
        parts = [p.strip() for p in match.group(1).split("|")]
        path, filters = parts[0], [p for p in parts[1:] if p]
        value = _lookup(path, context)
        if value is None:
            if strict:
                raise NoValue(path)
            return ""
        text = str(value)
        for name in filters:
            text = apply_filter(name, text)
        return text

    return _TOKEN.sub(substitute, template)


def render_any(value: Any, context: Mapping[str, Any]) -> Any:
    """Render every string inside *value*, at any depth, leaving other scalars alone."""
    if isinstance(value, str):
        return render(value, context)
    if isinstance(value, Mapping):
        return {key: render_any(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [render_any(item, context) for item in value]
    return value


#: A run of slashes in the path, after the scheme's own `//`.
_DOUBLED = re.compile(r"(?<!:)//+")


def render_url(template: str, context: Mapping[str, Any], strict: bool = True) -> str:
    """Render a URL template, then collapse a doubled slash in its path.

    A template cannot know whether the placeholder before its literal `/` already ends in one:
    `{novel_url}/ajax/chapters/` is the natural way to write that request and produces
    `.../a-title//ajax/chapters/` for a novel URL with a trailing slash. Sites disagree about
    whether the two are the same address, and enough answer the doubled form with a 404 that
    leaving it to the spec author means every such template carries the same latent bug.

    Only the path is touched. A query string keeps its slashes, since a `//` there can be data.
    """
    rendered = render(template, context, strict=strict)
    head, separator, tail = rendered.partition("?")
    return _DOUBLED.sub("/", head) + separator + tail
