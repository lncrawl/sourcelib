"""The transform registry, per format section 8.

Cleaning is an operation rather than a place, so any extracted value may carry a pipe and
there is no separate cleaner.

Three rules from the format shape everything here.

Steps are typed, and a pipe whose types do not connect is rejected at validation time rather
than mid-crawl (section 8.2). A scalar step applied to a list runs element-wise, which is why
the format needs no ``map`` construct (section 8.6). And a step with nothing to do never
raises: a *filter* yields nothing, a *cleanup* yields its input unchanged (section 8.5). That
last distinction is the one that loses data when it is wrong, because a cleanup that emptied
its value would delete rows while the crawl still reported success.
"""

from __future__ import annotations

import html
import inspect
import re
import unicodedata
import warnings
from collections.abc import Callable, Sequence
from typing import Any

from bs4 import BeautifulSoup, MarkupResemblesLocatorWarning, Tag
from bs4.element import NavigableString, PreformattedString

import sourcelib.core.patterns as patterns
from sourcelib.core.values import as_list as _as_list
from sourcelib.core.values import is_blank as _is_empty

__all__ = [
    "DEFAULT_PARSER",
    "REGISTRY",
    "Kind",
    "StepError",
    "StepSpec",
    "apply_pipe",
    "apply_step",
    "expand_pipe",
    "parse_step",
    "validate_pipe",
]

#: The parser a spec gets when it declares none. `lxml` is faster than the standard library's and
#: recovers from real-world markup better, which matters because a selector that silently matches
#: nothing is the most common defect in a source.
#:
#: A default, not a rule. Some pages are lxml-hostile, and `parser:` on a spec is how one of those
#: asks for `html.parser` instead.
DEFAULT_PARSER = "lxml"

Kind = str

#: What a step consumes or produces. `any` connects to anything, for an input nothing has asserted.
NODE, HTML, TEXT, LIST, ANY = "node", "html", "text", "list", "any"

#: Block elements that end a paragraph in `paragraphs`.
DEFAULT_BLOCK_TAGS: tuple[str, ...] = (
    "article",
    "aside",
    "div",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "main",
    "p",
    "section",
)

#: A `<` in plain text, told from one that starts an element a site puts inside a line.
_NOT_MARKUP = re.compile(
    r"<(?!/?(?:a|abbr|b|big|br|cite|code|del|em|font|hr|i|img|ins|mark|p|q|rb|rp|rt|ruby|s|small|"
    r"span|strike|strong|sub|sup|tt|u|wbr)\b[^<>]*>)",
    re.IGNORECASE,
)

#: A fragment with a word before anything but opening inline tags, as nearly every paragraph is. It
#: holds text, so `_carries_content` need not parse it. Two things are left to the parse because of
#: what it does with them: it drops the text after a stray closing tag, and refuses a lone surrogate.
_OPENS_WITH_A_WORD = re.compile(
    r"(?:<(?:a|b|em|i|s|small|span|strong|sub|sup|u)>|[^<&\w\ud800-\udfff])*\w[^\ud800-\udfff]*"
)

#: Elements `paragraphs` emits whole, with attributes, without descending into them.
DEFAULT_PRESERVE: tuple[str, ...] = ("img", "pre", "canvas")

#: What a table is made of. Each ends a paragraph where the table only lays the page out.
_TABLE_PARTS = frozenset({"caption", "thead", "tbody", "tfoot", "tr", "td", "th"})

#: Deferred image attributes, in the order `unlazy_images` tries them. Reversing this picks
#: the placeholder the site is deferring away from.
LAZY_ATTRS: tuple[str, ...] = ("data-lazy-src", "data-src", "src")

#: Elements a parser adds around a fragment, which `_blocks_of` descends through. Not any single
#: wrapper: descending through a lone `<div>` the site actually wrote would change what the spec
#: selected.
_PARSER_WRAPPERS: frozenset[str] = frozenset({"html", "body"})

#: Steps that yield nothing when they do not match. Everything else passes its value through.
FILTERS: frozenset[str] = frozenset({"regex", "reject"})


class StepError(Exception):
    """A pipe is malformed: an unknown step, a bad argument, or types that do not connect."""


class StepSpec:
    """One registry entry: what it consumes, what it produces, and how."""

    __slots__ = ("name", "takes", "gives", "fn", "does")

    def __init__(
        self, name: str, takes: Kind, gives: Kind, fn: Callable[..., Any], does: str = ""
    ) -> None:
        self.name = name
        self.takes = takes
        self.gives = gives
        self.fn = fn
        #: One line for whoever is writing a pipe. An editor shows it.
        self.does = does

    def parameters(self) -> dict[str, bool]:
        """The arguments it takes, by name, and whether each can be left out."""
        found: dict[str, bool] = {}
        for parameter in list(inspect.signature(self.fn).parameters.values())[1:]:
            if parameter.kind is inspect.Parameter.VAR_KEYWORD:
                # `with` is a reserved word, so `replace` takes it through its catch-all.
                found["with"] = True
            else:
                found[parameter.name] = parameter.default is not inspect.Parameter.empty
        return found

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"StepSpec({self.name!r}, {self.takes} -> {self.gives})"


# --------------------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------------------- #


def _as_tag(value: Any) -> Tag:
    if isinstance(value, Tag):
        return value
    raise StepError(f"expected a node, got {type(value).__name__}")


def _carries_content(fragment: str) -> bool:
    """Whether a serialised fragment holds readable text or an image.

    A paragraph made only of markup is dropped, but one holding just an `<img>` is kept, which is
    how a manga page survives a text-shaped pipe.

    BeautifulSoup warns when the string it is handed looks like a URL rather than markup, and here
    it often is one: a blogger post whose whole paragraph is a bare link. The library documents
    that warning as spurious for exactly this case, so it is silenced around this parse and
    nowhere else.
    """
    if _OPENS_WITH_A_WORD.fullmatch(fragment):
        return True
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", MarkupResemblesLocatorWarning)
        parsed = BeautifulSoup(fragment, DEFAULT_PARSER)
    return bool(parsed.get_text().strip()) or parsed.find("img") is not None


def _text_of(value: Any) -> str:
    if isinstance(value, Tag):
        return value.get_text()
    return "" if value is None else str(value)


def _names(argument: Any) -> list[str]:
    if isinstance(argument, str):
        return [argument]
    if isinstance(argument, (list, tuple)):
        return [str(a) for a in argument]
    raise StepError(f"expected a name or a list of names, got {type(argument).__name__}")


# --------------------------------------------------------------------------------------- #
# node -> node
# --------------------------------------------------------------------------------------- #


def _strip_tags(node: Any, names: Any) -> Tag:
    tag = _as_tag(node)
    for name in _names(names):
        for found in tag.find_all(name):
            found.decompose()
    return tag


def _strip_css(node: Any, selectors: Any) -> Tag:
    tag = _as_tag(node)
    for selector in _names(selectors):
        for found in tag.select(selector):
            found.decompose()
    return tag


def _strip_matching(
    node: Any,
    pattern: str = "",
    tags: Any = None,
) -> Tag:
    """Remove elements whose own text matches *pattern*.

    This is what a translator's note, a watermark and a "read this at ..." line have in common:
    the markup around them is ordinary, so only the words identify them.

    Restricted to elements with no element children unless *tags* names some. Every ancestor of a
    match also contains the matching text, so an unrestricted search would find the chapter body
    itself and delete the chapter while reporting success. Naming tags is the way to reach a
    container deliberately.
    """
    tag = _as_tag(node)
    if not pattern:
        return tag
    names = _names(tags) if tags else None

    for found in tag.find_all(list(names) if names else True):
        if names is None and found.find(True) is not None:
            continue
        if patterns.search(str(pattern), found.get_text()):
            found.decompose()
    return tag


def _unwrap(node: Any, names: Any) -> Tag:
    tag = _as_tag(node)
    for name in _names(names):
        for found in tag.find_all(name):
            found.unwrap()
    return tag


def _unwrap_all(node: Any) -> Tag:
    tag = _as_tag(node)
    for found in tag.find_all(True):
        found.unwrap()
    return tag


def _keep_attrs(node: Any, names: Any) -> Tag:
    keep = set(_names(names))
    tag = _as_tag(node)
    for element in [tag, *tag.find_all(True)]:
        for attribute in list(element.attrs):
            if attribute not in keep:
                del element.attrs[attribute]
    return tag


def _unlazy_images(node: Any) -> Tag:
    tag = _as_tag(node)
    for image in tag.find_all("img"):
        chosen = next(
            (str(image[a]).strip() for a in LAZY_ATTRS if image.get(a) and str(image[a]).strip()),
            None,
        )
        for attribute in LAZY_ATTRS:
            if attribute in image.attrs:
                del image.attrs[attribute]
        if chosen:
            image["src"] = chosen
    return tag


def _drop_empty_nodes(node: Any) -> Tag:
    tag = _as_tag(node)
    for element in tag.find_all(True):
        if element.name == "img" or element.find("img"):
            continue
        if not element.get_text().strip():
            element.decompose()
    return tag


def _content_root(tag: Tag) -> Tag:
    """The element whose children are the real content, past anything the parser added.

    `lxml` wraps every fragment in `<html><body>` while `html.parser` adds nothing, so how deep the
    content sits is the parser's choice and not the markup's. Any step that reads children has to
    skip that scaffolding or it treats it as content: `paragraphs` emitted
    `<p><html><body>text</body></html></p>` for a synopsis that arrived as a JSON string, which is
    the common case rather than an unusual one.
    """
    current = tag
    while True:
        children = [c for c in current.children if isinstance(c, Tag)]
        if len(children) == 1 and children[0].name in _PARSER_WRAPPERS:
            current = children[0]
            continue
        return current


def _blocks_of(tag: Tag) -> list[Tag]:
    """The element children a step should treat as the node's top-level blocks.

    A selected element's blocks are simply its element children. A *parsed* fragment sits deeper,
    and by two amounts that unwind in order: the parser's scaffolding, skipped by name because those
    are the only tags a parser invents, and then one lone wrapper the markup itself had, so
    `<div><p>a</p><p>b</p></div>` yields the two paragraphs and not the div. The second is skipped by
    shape rather than by name, since the site chose that tag.

    Getting either wrong is quiet: the blocks come back as one element whose text is the whole body,
    so `drop_leading` either matches nothing or deletes everything.
    """
    if not isinstance(tag, BeautifulSoup):
        return [c for c in tag.children if isinstance(c, Tag)]

    children = [c for c in _content_root(tag).children if isinstance(c, Tag)]
    if len(children) == 1:
        return [c for c in children[0].children if isinstance(c, Tag)]
    return children


#: The share of a node's text one block may hold and still be taken for a heading. Deliberately
#: high: it is a backstop for the shape the structural test cannot see, a whole body wrapped in one
#: element with no blocks of its own, and a small fragment where a real heading is legitimately a
#: large fraction of very little text must stay removable.
_HEADING_SHARE = 0.9


def _looks_like_a_heading(element: Tag, total: int) -> bool:
    """Whether a matching block is plausibly a heading rather than the body itself.

    Some themes wrap the whole chapter in one element that opens by repeating the title. That block
    matches any heading pattern and holds everything, and removing it deleted a whole chapter while
    the crawl still reported success. `drop_leading` is a cleanup (section 8.5), so when there is
    nothing safe to do it must change nothing.

    A heading is a leaf: it holds a line of text and no blocks of its own. That is the reliable
    signal, because it does not depend on how long the chapter happens to be.
    """
    if element.find(list(DEFAULT_BLOCK_TAGS)) is not None:
        return False
    return not total or len(element.get_text()) < total * _HEADING_SHARE


def _drop_leading(node: Any, matches: Any = None, within: Any = 1) -> Tag:
    tag = _as_tag(node)
    if not matches:
        raise StepError("drop_leading needs a `matches` pattern")
    total = len(tag.get_text())

    for element in _blocks_of(tag)[: int(within)]:
        found = patterns.search(str(matches), element.get_text())
        if found and _looks_like_a_heading(element, total):
            element.decompose()
            break  # at most one
    return tag


# --------------------------------------------------------------------------------------- #
# node -> html
# --------------------------------------------------------------------------------------- #


def _paragraphs(node: Any, block_tags: Any = None, preserve: Any = None) -> str:
    tag = _as_tag(node)
    blocks = frozenset(_names(block_tags) if block_tags else DEFAULT_BLOCK_TAGS)
    kept = frozenset(_names(preserve) if preserve else DEFAULT_PRESERVE)
    return "".join(_rebuild(_content_root(tag), blocks, kept))


def _rebuild(root: Tag, blocks: frozenset[str], kept: frozenset[str]) -> list[str]:
    """The content under `root` as a list of paragraphs and tables."""
    paragraphs: list[str] = []
    current: list[str] = []

    def flush() -> None:
        joined = "".join(current).strip()
        current.clear()
        if not joined:
            return
        if _carries_content(joined):
            paragraphs.append(f"<p>{joined}</p>")

    def walk(parent: Tag) -> None:
        for child in list(parent.children):
            if isinstance(child, PreformattedString):
                continue
            if isinstance(child, NavigableString):
                # The tree holds `<` and `&` bare. Left that way, `<Fire Ball>` in a story would be
                # read back as a tag and disappear.
                current.append(html.escape(str(child), quote=False))
                continue
            if not isinstance(child, Tag):
                continue
            if child.name in ("script", "style"):
                continue
            if child.name in kept:
                current.append(str(child))
                continue
            if child.name in blocks or child.name in ("br", "hr"):
                flush()
                if child.name not in ("br", "hr"):
                    walk(child)
                    flush()
                continue
            if child.name == "table":
                flush()
                paragraphs.extend(_table(child, blocks, kept))
                continue
            before = len(current)
            walk(child)
            inner = "".join(current[before:])
            del current[before:]
            if inner.strip():
                current.append(f"<{child.name}>{inner}</{child.name}>")

    walk(root)
    flush()
    return paragraphs


def _table(table: Tag, blocks: frozenset[str], kept: frozenset[str]) -> list[str]:
    """A table whose cells hold data, or the paragraphs of one that only lays the page out."""
    rows = [
        row.find_all(["td", "th"], recursive=False)
        for row in table.find_all("tr")
        if row.find_parent("table") is table
    ]
    captions = table.find_all("caption", recursive=False)
    filled = [cell for row in rows for cell in row if _carries_content(str(cell))]
    # Markup with text outside its cells cannot be written back as rows without losing some.
    held = sum(len(_squeezed(part)) for part in [*captions, *filled])
    if len(filled) < 2 or held != len(_squeezed(table)):
        return _rebuild(table, blocks | _TABLE_PARTS, kept)
    lines = [
        f"<tr>{''.join(_cell(cell, blocks, kept) for cell in row)}</tr>"
        for row in rows
        if any(_carries_content(str(cell)) for cell in row)
    ]
    before = [part for caption in captions for part in _rebuild(caption, blocks, kept)]
    return [*before, f"<table>{''.join(lines)}</table>"]


def _squeezed(tag: Tag) -> str:
    return "".join(tag.get_text().split())


def _cell(cell: Tag, blocks: frozenset[str], kept: frozenset[str]) -> str:
    parts = _rebuild(cell, blocks, kept)
    spans = "".join(
        f' {name}="{html.escape(str(cell[name]))}"'
        for name in ("colspan", "rowspan")
        if cell.get(name)
    )
    inner = "".join(parts)
    if len(parts) == 1 and inner.startswith("<p>"):
        inner = inner[len("<p>") : -len("</p>")]
    return f"<{cell.name}{spans}>{inner}</{cell.name}>"


def _inner_html(node: Any) -> str:
    # The content root, not the node: on a parsed fragment the node's own contents are the
    # parser's `<html><body>` wrapper rather than the markup that went in.
    return _content_root(_as_tag(node)).decode_contents()


# --------------------------------------------------------------------------------------- #
# text -> node, node -> text
# --------------------------------------------------------------------------------------- #


def uniform_newlines(markup: str) -> str:
    """*markup* with every line ending as `\n`, which is how a browser reads it.

    The Windows builds of lxml carry an older libxml2 that keeps a `\r`, so one page gave different
    text on different systems.
    """
    return markup.replace("\r\n", "\n").replace("\r", "\n")


def _parse_html(value: Any, parser: Any = DEFAULT_PARSER) -> Tag:
    return BeautifulSoup(uniform_newlines(_text_of(value)), str(parser))


def _text(node: Any) -> str:
    return _text_of(node)


# --------------------------------------------------------------------------------------- #
# text -> text
# --------------------------------------------------------------------------------------- #

_WHITESPACE = re.compile(r"[\s ​]+")


def _trim(value: Any) -> str:
    return _text_of(value).strip()


def _collapse_spaces(value: Any) -> str:
    return _WHITESPACE.sub(" ", _text_of(value)).strip()


def _lower(value: Any) -> str:
    return _text_of(value).lower()


def _title_case(value: Any) -> str:
    # The first character of each word only. Python's str.title() lowercases the rest, which
    # destroys an acronym and turns "don't" into "Don'T".
    return " ".join(w[:1].upper() + w[1:] if w else w for w in _text_of(value).split(" "))


def _normalize_unicode(value: Any, form: Any = "NFKC") -> str:
    name = str(form).upper()
    if name not in ("NFC", "NFD", "NFKC", "NFKD"):
        raise StepError(f"normalize_unicode form must be NFC, NFD, NFKC or NFKD, got {form!r}")
    return unicodedata.normalize(name, _text_of(value))  # type: ignore[arg-type]


def _strip_prefix(value: Any, prefix: Any) -> str:
    text = _text_of(value)
    marker = str(prefix)
    # A cleanup, not a filter: absence means there was nothing to remove.
    return text[len(marker) :] if marker and text.startswith(marker) else text


def _strip_suffix(value: Any, suffix: Any) -> str:
    text = _text_of(value)
    marker = str(suffix)
    return text[: -len(marker)] if marker and text.endswith(marker) else text


def _replace(value: Any, pattern: Any = None, **kwargs: Any) -> str:
    if pattern is None:
        raise StepError("replace needs a `pattern`")
    return patterns.sub(str(pattern), str(kwargs.get("with", "")), _text_of(value))


def _regex(value: Any, pattern: Any = None, group: Any = 1) -> str:
    if pattern is None:
        raise StepError("regex needs a `pattern`")
    match = patterns.search(str(pattern), _text_of(value))
    if match is None:
        return ""  # a filter: no match yields nothing
    groups = patterns.compiled(str(pattern)).groups
    if groups == 0:
        return match.group(0)
    index = int(group)
    if index > groups:
        raise StepError(f"regex has {groups} group(s), asked for {index}")
    return match.group(index) or ""


def _reject(value: Any, pattern: Any = None) -> str:
    if pattern is None:
        raise StepError("reject needs a `pattern`")
    text = _text_of(value)
    return "" if patterns.search(str(pattern), text) else text


# --------------------------------------------------------------------------------------- #
# list steps
# --------------------------------------------------------------------------------------- #


def _split(value: Any, separator: Any) -> list[str]:
    # Neither a filter nor a cleanup: with no separator present this yields one entry, so a
    # single author with no comma survives.
    return _text_of(value).split(str(separator))


def _drop_empty(values: Any) -> list[Any]:
    return [v for v in _as_list(values) if not _is_empty(v)]


def _unique(values: Any) -> list[Any]:
    seen = set()
    out = []
    for value in _as_list(values):
        key = value if isinstance(value, str) else repr(value)
        if key not in seen:
            seen.add(key)
            out.append(value)
    return out


def _join(values: Any, separator: Any) -> str:
    return str(separator).join(_text_of(v) for v in _as_list(values))


def _numbers_in(values: Any) -> list[str]:
    """Every entry that carries a number, as it was written.

    The original spelling is kept rather than the parsed value, because these read a page number off
    a pager and it goes straight back into a URL. Reformatting `007` as `7` would address a page the
    site does not have.
    """
    found = []
    for value in _as_list(values):
        match = re.search(r"-?\d+(?:\.\d+)?", _text_of(value))
        if match:
            found.append(match.group(0))
    return found


def _max(values: Any) -> str:
    numbers = _numbers_in(values)
    return max(numbers, key=float) if numbers else ""


def _min(values: Any) -> str:
    numbers = _numbers_in(values)
    return min(numbers, key=float) if numbers else ""


def _count(values: Any) -> str:
    """How many entries arrived, as text.

    For the pager that reports its length by how many options it has rather than by what any of
    them says. Several themes render one `<option>` per page and give every one the same `value`,
    so the number of pages is in the count and nowhere else, and a stage that cannot read it has
    to fall back to `while`, walking speculatively where `last` would fetch at full width.

    Text rather than a number because every step in this registry hands on text, and `last`
    parses what it is given.
    """
    return str(len(_as_list(values)))


def _lines_to_html(values: Any, tag: Any = "p", attr: Any = None) -> str:
    name = str(tag)
    out = []
    for value in _as_list(values):
        text = _text_of(value)
        if not text.strip():
            continue
        if attr:
            # The quote alone, which is all that can end the attribute. Escaping `&` as well would
            # change every address with a query string, and with it every recorded body.
            quoted = text.replace('"', "&quot;")
            out.append(f'<{name} {attr}="{quoted}"/>')
        elif isinstance(value, Tag):
            out.append(f"<{name}>{html.escape(text, quote=False)}</{name}>")
        else:
            out.append(f"<{name}>{_NOT_MARKUP.sub('&lt;', text)}</{name}>")
    return "".join(out)


# --------------------------------------------------------------------------------------- #
# The registry
# --------------------------------------------------------------------------------------- #


def _entry(
    name: str, takes: Kind, gives: Kind, fn: Callable[..., Any], does: str
) -> tuple[str, StepSpec]:
    return name, StepSpec(name, takes, gives, fn, does)


REGISTRY: dict[str, StepSpec] = dict(
    [
        _entry(
            "strip_tags",
            NODE,
            NODE,
            _strip_tags,
            "Removes these elements and their content.",
        ),
        _entry(
            "strip_css",
            NODE,
            NODE,
            _strip_css,
            "Removes what these selectors match, and its content.",
        ),
        _entry(
            "strip_matching",
            NODE,
            NODE,
            _strip_matching,
            "Removes elements whose text matches the pattern. Considers `tags`, or without it only elements that contain no others.",
        ),
        _entry(
            "unwrap",
            NODE,
            NODE,
            _unwrap,
            "Removes these elements and keeps their content.",
        ),
        _entry(
            "unwrap_all",
            NODE,
            NODE,
            _unwrap_all,
            "Removes every element inside the node and keeps the text.",
        ),
        _entry(
            "keep_attrs",
            NODE,
            NODE,
            _keep_attrs,
            "Removes every other attribute, from the node and everything in it.",
        ),
        _entry(
            "unlazy_images",
            NODE,
            NODE,
            _unlazy_images,
            "Sets each image's `src` to its lazy-loaded address.",
        ),
        _entry(
            "drop_leading",
            NODE,
            NODE,
            _drop_leading,
            "Removes a heading among the first `within` children whose text matches, such as a repeated chapter title.",
        ),
        _entry(
            "drop_empty_nodes",
            NODE,
            NODE,
            _drop_empty_nodes,
            "Removes elements with no text and no image.",
        ),
        _entry(
            "paragraphs",
            NODE,
            HTML,
            _paragraphs,
            "Rebuilds the content as paragraphs. What most chapters need.",
        ),
        _entry(
            "inner_html",
            NODE,
            HTML,
            _inner_html,
            "The markup inside the node.",
        ),
        _entry(
            "parse_html",
            TEXT,
            NODE,
            _parse_html,
            "Parses text as markup.",
        ),
        _entry(
            "text",
            NODE,
            TEXT,
            _text,
            "The text of the node and its descendants.",
        ),
        _entry(
            "trim",
            TEXT,
            TEXT,
            _trim,
            "Removes whitespace at both ends.",
        ),
        _entry(
            "collapse_spaces",
            TEXT,
            TEXT,
            _collapse_spaces,
            "Turns each run of whitespace into one space, and trims.",
        ),
        _entry(
            "lower",
            TEXT,
            TEXT,
            _lower,
            "Lower case.",
        ),
        _entry(
            "title_case",
            TEXT,
            TEXT,
            _title_case,
            "Upper-cases the first letter of each word and leaves the rest.",
        ),
        _entry(
            "normalize_unicode",
            TEXT,
            TEXT,
            _normalize_unicode,
            "Normalises to `NFC`, `NFD`, `NFKC` or `NFKD`. The default is `NFKC`.",
        ),
        _entry(
            "strip_prefix",
            TEXT,
            TEXT,
            _strip_prefix,
            "Removes this text from the start, if it is there.",
        ),
        _entry(
            "strip_suffix",
            TEXT,
            TEXT,
            _strip_suffix,
            "Removes this text from the end, if it is there.",
        ),
        _entry(
            "replace",
            TEXT,
            TEXT,
            _replace,
            "Replaces every match of the pattern. `with` may name groups as `\\1`.",
        ),
        _entry(
            "regex",
            TEXT,
            TEXT,
            _regex,
            "Keeps the first group of the match, or the whole match without one. Empty where nothing matches.",
        ),
        _entry(
            "reject",
            TEXT,
            TEXT,
            _reject,
            "Empty where the pattern matches, and otherwise unchanged.",
        ),
        _entry(
            "split",
            TEXT,
            LIST,
            _split,
            "Splits at every separator and keeps empty entries.",
        ),
        _entry(
            "drop_empty",
            LIST,
            LIST,
            _drop_empty,
            "Removes empty entries.",
        ),
        _entry(
            "unique",
            LIST,
            LIST,
            _unique,
            "Keeps the first of each entry, in order.",
        ),
        _entry(
            "join",
            LIST,
            TEXT,
            _join,
            "Joins the entries.",
        ),
        _entry(
            "max",
            LIST,
            TEXT,
            _max,
            "The largest of the first numbers found in each entry.",
        ),
        _entry(
            "min",
            LIST,
            TEXT,
            _min,
            "The smallest of the first numbers found in each entry.",
        ),
        _entry(
            "count",
            LIST,
            TEXT,
            _count,
            "How many entries there are.",
        ),
        _entry(
            "lines_to_html",
            LIST,
            HTML,
            _lines_to_html,
            "Wraps each entry that is not empty in `tag`, or in an empty `tag` with the entry as its `attr`.",
        ),
    ]
)


def parse_step(step: Any) -> tuple[str, Any]:
    """Split a declared step into its name and argument.

    A step is a bare name or a single-key mapping of name to argument.
    """
    if isinstance(step, str):
        return step, None
    if isinstance(step, dict):
        if len(step) != 1:
            raise StepError(f"a step must have exactly one key, got {sorted(step)}")
        name, argument = next(iter(step.items()))
        return str(name), argument
    raise StepError(f"a step must be a name or a single-key mapping, got {type(step).__name__}")


#: Steps whose argument is a regular expression, by parameter, and whether it may be left out.
_PATTERNS: dict[str, tuple[str, bool]] = {
    "regex": ("pattern", False),
    "reject": ("pattern", False),
    "replace": ("pattern", False),
    "drop_leading": ("matches", False),
    "strip_matching": ("pattern", True),
}


def needs_argument(name: str) -> bool:
    """Whether a step is of no use as a bare name."""
    return name in _PATTERNS or not all(REGISTRY[name].parameters().values())


def _check_argument(spec: StepSpec, argument: Any) -> None:
    """Refuse an argument the step would refuse, before there is a value to run it on."""
    named = {str(k): v for k, v in argument.items()} if isinstance(argument, dict) else {}
    given = () if argument is None or isinstance(argument, dict) else (argument,)
    try:
        bound = inspect.signature(spec.fn).bind(None, *given, **named).arguments
    except TypeError as error:
        raise StepError(f"{spec.name}: {error}") from error

    # `with` is a reserved word, so `replace` takes it through its keyword catch-all.
    unknown = sorted(set(bound.get("kwargs", {})) - {"with"})
    if unknown:
        raise StepError(f"{spec.name}: got an unexpected argument {unknown[0]!r}")

    if spec.name in _PATTERNS:
        name, optional = _PATTERNS[spec.name]
        pattern = bound.get(name)
        if pattern is None:
            if optional:
                return
            raise StepError(f"{spec.name} needs a `{name}`")
        try:
            patterns.compiled(str(pattern))
        except re.error as error:
            raise StepError(f"{spec.name}: {pattern!r} is not a pattern: {error}") from error


def _connects(produced: Kind, expected: Kind) -> bool:
    if produced == ANY or expected == ANY:
        return True
    if produced == expected:
        return True
    # HTML is a string, so anything taking text accepts it.
    if produced == HTML and expected == TEXT:
        return True
    # A scalar step maps element-wise over a list, so a list connects to a scalar input.
    return produced == LIST and expected in (TEXT, NODE)


def validate_pipe(steps: Sequence[Any], takes: Kind = ANY) -> Kind:
    """Check that *steps* connect, and return what the pipe produces.

    Raises StepError on an unknown step or a type mismatch, so a broken pipe is a load-time
    error rather than something discovered per chapter mid-crawl.
    """
    produced = takes
    for index, declared in enumerate(steps):
        name, argument = parse_step(declared)
        spec = REGISTRY.get(name)
        if spec is None:
            raise StepError(f"step {index + 1} names an unknown step {name!r}")
        _check_argument(spec, argument)
        if not _connects(produced, spec.takes):
            raise StepError(
                f"step {index + 1} ({name}) consumes {spec.takes} but the pipe produced {produced}"
            )
        # A scalar step over a list yields a list of that step's output.
        produced = LIST if produced == LIST and spec.takes in (TEXT, NODE) else spec.gives
    return produced


def apply_step(value: Any, declared: Any) -> Any:
    """Apply one declared step to *value*, mapping element-wise over a list if needed."""
    name, argument = parse_step(declared)
    spec = REGISTRY.get(name)
    if spec is None:
        raise StepError(f"unknown step {name!r}")

    if isinstance(value, (list, tuple)) and spec.takes in (TEXT, NODE):
        return [apply_step(item, declared) for item in value]

    return _invoke(spec, value, argument)


def _invoke(spec: StepSpec, value: Any, argument: Any) -> Any:
    if argument is None:
        return spec.fn(value)
    if isinstance(argument, dict):
        return spec.fn(value, **{str(k): v for k, v in argument.items()})
    return spec.fn(value, argument)


def apply_pipe(value: Any, steps: Sequence[Any], pipes: dict[str, Any] | None = None) -> Any:
    """Apply *steps* in order. A step naming an entry in *pipes* expands into it."""
    current = value
    for declared in expand_pipe(steps, pipes or {}):
        current = apply_step(current, declared)
    return current


def expand_pipe(steps: Sequence[Any], pipes: dict[str, Any] | None = None) -> list[Any]:
    """Resolve every named-pipe reference in *steps* into the steps it stands for.

    Public because validation has to see the same expansion the run will, and it happens
    before any value exists. A name is only a reference when *pipes* holds it, so a step
    name is never shadowed by an absent entry.
    """
    return _expand(steps, pipes or {})


def _expand(
    steps: Sequence[Any], pipes: dict[str, Any], seen: frozenset[str] | None = None
) -> list[Any]:
    seen = seen or frozenset()
    out: list[Any] = []
    for declared in steps:
        if isinstance(declared, str) and declared in pipes:
            if declared in seen:
                raise StepError(f"named pipe {declared!r} refers to itself")
            out.extend(_expand(pipes[declared], pipes, seen | {declared}))
        else:
            out.append(declared)
    return out
