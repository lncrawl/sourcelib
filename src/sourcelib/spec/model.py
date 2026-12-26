"""The source definition model, as defined by format section 3.

Two rules shape every validator here.

Field descriptions are load-bearing. They become the JSON Schema's ``description``, which
is what supplies editor hover text and autocompletion and what a model reads to write a
spec without being taught the format. Format section 3 requires them here rather than in
comments for that reason.

And validation splits by whether inheritance could satisfy the rule. A constraint that is
*always* an error, such as two mutually exclusive keys both being set, belongs on the model
and runs against the raw document. A constraint that a parent could satisfy, such as a
stage needing an address, cannot run against a raw child that legitimately declares two
lines and inherits the rest; those live in the resolved-spec checks instead.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

__all__ = [
    "FORMAT_VERSION",
    "ChapterStage",
    "Extractor",
    "ItemList",
    "NovelStage",
    "Paginate",
    "Request",
    "SearchStage",
    "SourceSpec",
    "TocStage",
    "Var",
    "SESSION_HOOK_POINTS",
    "STAGE_FIELDS",
    "hook_points",
    "templates_of",
    "too_new",
]

#: The newest `spec` this package implements.
FORMAT_VERSION = 1

Step = str | dict[str, Any]
PipeRef = str | list[Step]
RepoPath = str
UrlTemplate = str
HookPoint = str

#: Every stage and the field names it defines. Hook points are derived from this rather
#: than listed separately, so the two can never disagree (format section 9.1).
STAGE_FIELDS: dict[str, tuple[str, ...]] = {
    "search": ("items",),
    "novel": (
        "title",
        "cover",
        "authors",
        "tags",
        "synopsis",
        "language",
        "status",
        "alt_titles",
        "translators",
    ),
    "toc": ("items", "volumes"),
    "chapter": ("url", "body"),
}

#: Points that belong to the session rather than to a stage.
SESSION_HOOK_POINTS: tuple[str, ...] = ("check_response", "login")


def hook_points() -> frozenset[str]:
    """Every legal hook point name."""
    points = set(SESSION_HOOK_POINTS)
    for stage, fields in STAGE_FIELDS.items():
        points.add(f"{stage}.request")
        points.update(f"{stage}.{field}" for field in fields)
    return frozenset(points)


def too_new(version: Any) -> str | None:
    """Why a document of this `spec` cannot be read, or None where it can (format section 1.4)."""
    if not isinstance(version, int) or version <= FORMAT_VERSION:
        return None
    return f"version {version} needs a newer interpreter, this one reads up to {FORMAT_VERSION}"


class Node(BaseModel):
    """Shared configuration for every node in a spec.

    ``extra="forbid"`` is what rejects a key carrying a trailing underscore. Fields whose
    document key is a reserved word are declared under a private name with the key as an
    alias, and because ``populate_by_name`` stays off, the private name arrives as an
    unknown key and is refused. Format section 3.1 requires exactly that.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=False)


class Extractor(Node):
    """Reads one value from one document."""

    css: str | None = Field(
        default=None,
        description="A CSS selector, evaluated relative to the node in scope. Supports "
        "Selectors Level 3 plus :-soup-contains(), :has() and :scope.",
    )
    json_: str | None = Field(
        default=None,
        alias="json",
        description="A dotted path into a JSON body, or into the element css selected. "
        "'$' denotes the whole body; segments may be keys, numeric indices, or '*' for every "
        "entry, as in 'genres.*.name'.",
    )
    regex: str | None = Field(
        default=None,
        description="A regular expression applied to the document's raw text, or to the "
        "element css selected. With json, it marks where the JSON starts: the value decoded is "
        "the one following the match, as in 'window.__DATA__ = {...};'.",
    )
    header: str | None = Field(
        default=None,
        description="A response header, by name, from the response this stage's request "
        "produced. Cannot be combined with any other source.",
    )
    const: Any | None = Field(
        default=None,
        description="A literal. Interpolation still applies, so this produces a value "
        "from vars alone when the page does not carry it.",
    )

    attr: str | list[str] = Field(
        default="text",
        description="'text', 'html' (inner markup), 'outer_html', or attribute names. A "
        "list is tried in order and may mix them.",
    )
    all: bool = Field(
        default=False,
        description="Produce a list of every match instead of the first.",
    )
    pipe: PipeRef | None = Field(
        default=None,
        description="Transforms to apply: a name from 'pipes', an inline list of steps, "
        "or a mix. Absent means the field's default pipe.",
    )
    fallback: list[Extractor] = Field(
        default_factory=list,
        description="Whole alternative Extractors, tried in order while the result is "
        "empty. Add a new selector ahead of the old one rather than replacing it.",
    )
    default: Any | None = Field(
        default=None,
        description="Used when everything else produced nothing.",
    )

    @model_validator(mode="after")
    def _check_sources(self) -> Extractor:
        if self.const is not None and self._other_sources("const"):
            raise ValueError("const cannot be combined with another source")
        if self.header is not None and self._other_sources("header"):
            raise ValueError("header cannot be combined with another source")
        return self

    def _other_sources(self, besides: str) -> bool:
        present = {
            name
            for name in ("css", "json_", "regex", "header", "const")
            if getattr(self, name) is not None
        }
        return bool(present - {besides, f"{besides}_"})


class Paginate(Node):
    """How a stage walks more than one page.

    `first`, `step` and `last` describe the sequence `{page}` takes, in the numbers the *site* uses
    rather than as a count. The stage's own request already produced `first`, so the pages fetched
    through `url` are the ones after it, up to and including `last`.
    """

    while_: Literal["has_items"] | None = Field(
        default=None,
        alias="while",
        description="Stop at the first page yielding nothing. Use when the last page is unknown.",
    )
    first: int | Extractor = Field(
        default=1,
        description="The number this site gives its first page, which the stage's own request "
        "already fetched. Defaults to 1. Set 0 for a site numbering from zero.",
    )
    step: int = Field(
        default=1,
        ge=1,
        description="How much '{page}' advances between pages. 1 for a site numbering pages. A "
        "site addressing a page by the index of its first row sets this to the page size, so "
        "'{page}' counts rows rather than pages.",
    )
    last: int | Extractor | None = Field(
        default=None,
        description="The number of the last page, written literally or read from the first page. "
        "Where several numbers match, the largest wins.",
    )
    next: Extractor | None = Field(
        default=None,
        description="Reads a link to the next page from the current document.",
    )
    url: UrlTemplate | None = Field(
        default=None,
        description="Produces the pages after the first, with a GET. Left out, the stage's own "
        "request repeats with '{page}' advanced, which is how a POST is paged. Invalid with "
        "'next', which takes its address from the link.",
    )
    concurrent: bool | None = Field(
        default=None,
        description="Fetch pages in parallel. Left unset it is on wherever the termination "
        "condition allows it, which is 'last' and 'while'. Never with 'next', whose pages are "
        "only known one at a time. Set false to force one request at a time.",
    )

    @model_validator(mode="after")
    def _check_termination(self) -> Paginate:
        chosen = [
            name
            for name, value in (
                ("while", self.while_),
                ("last", self.last),
                ("next", self.next),
            )
            if value is not None
        ]
        if len(chosen) > 1:
            raise ValueError(f"only one of while, last, next may be set, got {chosen}")
        if self.next is not None and self.url is not None:
            raise ValueError("url is invalid with next, which takes its URL from the link")
        if self.concurrent and self.next is not None:
            # Only an *explicit* true is an error, and it is worth reporting because the author has
            # misunderstood the mechanism: a next link is known only once the page holding it has
            # been read. Left unset it simply does not apply, which is why the default is not a
            # plain false.
            raise ValueError("concurrent is invalid with next, whose pages are only known in turn")
        return self

    @property
    def runs_concurrently(self) -> bool:
        """Whether pages may be fetched in parallel, with the default resolved.

        Parallel by default because reading the chapter list is what a crawl spends its time on, and
        a list addressed by page number has no reason to be walked one round trip at a time. The
        host's pace is unaffected: it applies per origin, so this decides how many requests may wait
        on that budget rather than how large it is.
        """
        if self.next is not None:
            return False
        return True if self.concurrent is None else self.concurrent


class Request(Node):
    """Everything about making a request. Reading the response belongs to the stage."""

    name: str | None = Field(
        default=None,
        description="Names this request so 'page' can reference it. Every stage's own "
        "request is already named after its stage.",
    )
    get: UrlTemplate | None = Field(default=None, description="A GET URL template.")
    post: UrlTemplate | None = Field(default=None, description="A POST URL template.")
    payload: dict[str, Any] = Field(
        default_factory=dict,
        description="The request body, valid only with post. Sent as JSON when it holds "
        "a nested object, list, boolean or number, and form-encoded otherwise. An "
        "explicit content-type header overrides that.",
    )
    form: str | None = Field(
        default=None,
        description="A selector for a form. Its inputs are harvested into payload by "
        "name, then payload is applied over the result. With post, the form comes from "
        "the document in scope; with get, from the document get fetches, and the request "
        "goes to the form's own action.",
    )
    headers: dict[str, str] = Field(
        default_factory=dict,
        description="Headers for this request, merged over the spec's own.",
    )
    encoding: str | None = Field(
        default=None,
        description="Overrides the spec encoding for this request. Governs the request "
        "body as well as the response.",
    )
    render: bool = Field(
        default=False,
        description="Run the page's scripts before parsing, for a site whose content is "
        "not in the served markup. Far slower than an HTTP fetch.",
    )
    wait_for: str | None = Field(
        default=None,
        description="A selector to wait for before reading. Should be set whenever render is.",
    )
    page: str | None = Field(
        default=None,
        description="Reuse a document already fetched in this operation, by stage name "
        "or declared request name.",
    )
    from_: list[Request] = Field(
        default_factory=list,
        alias="from",
        description="Alternatives tried in order until one yields items.",
    )
    paginate: Paginate | None = Field(
        default=None,
        description="How this stage walks more than one page.",
    )

    @model_validator(mode="after")
    def _check_shape(self) -> Request:
        addresses = [
            name
            for name, value in (("get", self.get), ("post", self.post), ("page", self.page))
            if value is not None
        ]
        if self.from_:
            addresses.append("from")
        if len(addresses) > 1:
            raise ValueError(f"only one of get, post, page, from may be set, got {addresses}")
        # With get + form the request posts to the form's own action, so it carries a
        # payload without naming a post URL (format section 6.3).
        if self.payload and self.post is None and not (self.get and self.form):
            raise ValueError("payload is valid only with post, or with get and form together")
        if self.wait_for is not None and not self.render:
            raise ValueError("wait_for is meaningless without render")
        if self.render and (self.post or self.form):
            raise ValueError("render loads an address and cannot send a post or a form")
        return self

    @property
    def has_address(self) -> bool:
        """Whether this request names where to go, rather than inheriting a stage default."""
        return bool(self.get or self.post or self.page or self.from_)


class Var(Extractor):
    """A named Extractor whose result templates read as ``{vars.<name>}``."""

    on: Literal["url", "novel", "chapter"] | Request = Field(
        default="novel",
        description="What this var reads: the novel URL string, the novel page, the "
        "chapter page, or its own request (cached for the session).",
    )
    renew: bool = Field(
        default=False,
        description="Re-evaluate and retry once when a request using this var is "
        "refused. For credentials that expire mid-crawl.",
    )

    @model_validator(mode="after")
    def _check_const(self) -> Var:
        # A var's `const` is interpolated like any other, but naming a var from inside one makes
        # a var depend on a var, and the cache has no order to evaluate that in: the second could
        # be the first's own value one crawl and stale the next.
        for text in [self.const] if isinstance(self.const, str) else self.const or []:
            if isinstance(text, str) and "{vars." in text:
                raise ValueError("a var's const cannot name another var")
        return self

    @model_validator(mode="after")
    def _check_own_request(self) -> Var:
        # A session-scoped var outlives every per-novel and per-chapter placeholder, and
        # may be evaluated while the document that would satisfy `page` is still being
        # read (format section 5.5).
        if isinstance(self.on, Request):
            if self.on.page is not None:
                raise ValueError("a var's own request cannot use page")
            forbidden = ("{query}", "{novel_url}", "{chapter.", "{item.", "{page}")
            for text in templates_of(self.on):
                for placeholder in forbidden:
                    if placeholder in text:
                        raise ValueError(
                            f"a var's own request cannot use {placeholder.rstrip('.')}"
                        )
        return self


def templates_of(request: Request) -> list[str]:
    """Every string a request interpolates."""

    def strings(value: Any) -> list[str]:
        if isinstance(value, str):
            return [value]
        if isinstance(value, (dict, list)):
            items = value.values() if isinstance(value, dict) else value
            return [text for item in items for text in strings(item)]
        return []

    return strings([request.get, request.post, request.payload, request.headers])


class ItemList(Node):
    """A repeated structure: a container, and per-row Extractors evaluated inside it."""

    css: str | None = Field(default=None, description="Selects the row container.")
    json_: str | None = Field(
        default=None,
        alias="json",
        description="A dotted path to an array of rows. With 'script', a path inside that "
        "element's JSON rather than into the response body.",
    )
    script: str | None = Field(
        default=None,
        description="A selector for an element whose text is JSON, for a page that renders its "
        "rows from a payload rather than into markup. 'json' then walks inside it.",
    )
    regex: str | None = Field(
        default=None,
        description="Marks where the JSON starts, for a payload inside a statement such as "
        "'window.__DATA__ = {...};'. The value decoded is the one following the match, in the "
        "element 'script' names or else in the page's raw text. 'json' then walks inside it.",
    )
    sort_by: str | None = Field(
        default=None,
        description="Orders rows by a field, compared numerically. A row whose value is "
        "not a number sorts after every row that is.",
    )
    reverse: bool = Field(
        default=False,
        description="Reverse the order, applied after sort_by.",
    )
    fields: dict[str, Extractor | UrlTemplate] = Field(
        default_factory=dict,
        description="Per-row Extractors, each evaluated with that row in scope. Extra "
        "keys are preserved on the item and readable later as {chapter.<key>}. A field "
        "may instead be a URL template referencing earlier siblings as {item.<name>}.",
    )
    require: list[str] = Field(
        default_factory=list,
        description="Extra field names a row cannot do without, beyond the one its stage "
        "already requires. A row where any of them resolves empty is dropped, so a filter "
        "step such as regex or reject in that field's pipe becomes a row-level condition.",
    )

    @model_validator(mode="after")
    def _check_container(self) -> ItemList:
        # `css` means "parse this markup and select inside it" and `script` means "read the JSON
        # this element carries". They point in opposite directions, so a document naming both has
        # not said which it wants (format section 7.2).
        if self.script is not None and self.css is not None:
            raise ValueError("script cannot be combined with css")
        return self

    @property
    def reads_json(self) -> bool:
        """Whether rows come out of JSON rather than out of the page's markup."""
        return any(value is not None for value in (self.json_, self.script, self.regex))


class SearchStage(ItemList):
    """Search results. Rows carry title, url and info."""

    request: Request | None = Field(
        default=None,
        description="The request producing the results.",
    )


class NovelStage(Node):
    """The novel's own metadata."""

    request: Request | None = Field(
        default=None,
        description="Defaults to a GET of the novel URL.",
    )
    title: Extractor | None = Field(default=None, description="The novel title.")
    cover: Extractor | None = Field(default=None, description="The cover image URL.")
    authors: Extractor | None = Field(default=None, description="The author names.")
    tags: Extractor | None = Field(default=None, description="Genre or tag names.")
    synopsis: Extractor | None = Field(default=None, description="The description.")
    language: Extractor | None = Field(
        default=None,
        description="A per-novel language, for hosts serving more than one.",
    )
    status: Extractor | None = Field(
        default=None,
        description="Whether the novel is ongoing, completed, on hiatus or cancelled, in the words of the site.",
    )
    alt_titles: Extractor | None = Field(
        default=None, description="Other titles of the novel, such as the original one."
    )
    translators: Extractor | None = Field(default=None, description="The translators' names.")


class TocStage(Node):
    """The table of contents."""

    request: Request | None = Field(
        default=None,
        description="The request producing the chapter list.",
    )
    items: ItemList | None = Field(
        default=None,
        description="The chapter rows. The only source of chapters.",
    )
    volumes: ItemList | None = Field(
        default=None,
        description="Volume heading rows interleaved with the chapter rows, over the "
        "same container. Each chapter takes the nearest preceding heading.",
    )


class ChapterStage(Node):
    """One chapter's body."""

    request: Request | None = Field(
        default=None,
        description="Defaults to a GET of the URL the table of contents captured. Carries "
        "paginate when a body spans several pages.",
    )
    url: Extractor | UrlTemplate | None = Field(
        default=None,
        description="Defaults to the URL captured by the table of contents.",
    )
    body: Extractor | None = Field(default=None, description="The chapter text.")
    join: str = Field(
        default="",
        description="Joins the bodies of a multi-page chapter, in order.",
    )


_HOST_RE = re.compile(r"^https?://", re.IGNORECASE)


class SourceSpec(Node):
    """One source definition: how to read one website."""

    spec: int = Field(
        description="The version of the whole contract: this model, the step registry "
        "and the hook points. An interpreter refuses a version it does not implement.",
        ge=1,
    )
    extends: RepoPath | None = Field(
        default=None,
        description="A repository-relative path to one parent spec, in specs/ or base/.",
    )
    base_url: str | None = Field(
        default=None,
        description="The site's absolute root URL. Its host must match the filename. "
        "Absent makes the spec abstract.",
    )
    language: str | None = Field(
        default=None,
        description="An ISO 639-1 two-letter code, used only as a starting default. "
        "Detection from the fetched content wins.",
    )
    rate_limit: float = Field(
        default=3.0,
        gt=0,
        description="Requests per second for this host.",
    )
    chapters_per_volume: int = Field(
        default=100,
        gt=0,
        description="How many chapters make a volume when the site declares none.",
    )
    has_manga: bool = Field(default=False, description="Chapters are images, not text.")
    has_mtl: bool = Field(default=False, description="Content is machine-translated.")
    parser: str | None = Field(
        default=None,
        description=(
            "The markup parser. Defaults to lxml; set html.parser for a page lxml restructures."
        ),
    )
    encoding: str | None = Field(
        default=None,
        description="A character encoding, for a site that does not declare its own.",
    )
    headers: dict[str, str] = Field(
        default_factory=dict,
        description="Headers for every request. A spec cannot set User-Agent or control "
        "header order; those belong to the HTTP layer.",
    )
    can_search: bool | None = Field(
        default=None,
        description="Derived when absent. false forces an inherited search off; true is "
        "rejected unless a search stage resolves.",
    )
    can_login: bool | None = Field(
        default=None,
        description="Derived when absent. false forces an inherited login off; true is "
        "rejected unless a login hook resolves.",
    )
    disabled: str | None = Field(
        default=None,
        description="Why this host is not served. Present if and only if the document "
        "lives in disabled/.",
    )

    vars: dict[str, Var] = Field(
        default_factory=dict,
        description="Named Extractors, read by templates as {vars.<name>}.",
    )
    pipes: dict[str, list[Step]] = Field(
        default_factory=dict,
        description="Reusable transform pipes by name, inheritable through extends.",
    )
    hooks: RepoPath | dict[HookPoint, RepoPath] = Field(
        default_factory=dict,
        description="A hook file binding every point it defines, or a mapping of point "
        "to file. Points are '<stage>.<field>', '<stage>.request', 'check_response' or "
        "'login'.",
    )

    search: SearchStage | None = Field(
        default=None,
        description="How to search the site. Absent means the source cannot search.",
    )
    novel: NovelStage | None = Field(
        default=None,
        description="How to read a novel's metadata.",
    )
    toc: TocStage | None = Field(
        default=None,
        description="How to read the chapter list.",
    )
    chapter: ChapterStage | None = Field(
        default=None,
        description="How to read one chapter's text.",
    )

    @field_validator("spec")
    @classmethod
    def _implemented(cls, value: int) -> int:
        reason = too_new(value)
        if reason:
            raise ValueError(reason)
        return value

    @field_validator("base_url")
    @classmethod
    def _absolute_url(cls, value: str | None) -> str | None:
        if value is not None and not _HOST_RE.match(value):
            raise ValueError("base_url must be an absolute http or https URL")
        return value

    @field_validator("language")
    @classmethod
    def _iso639(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"[a-z]{2}", value):
            raise ValueError("language must be an ISO 639-1 two-letter code")
        return value

    @field_validator("hooks")
    @classmethod
    def _known_points(cls, value: str | dict[str, str]) -> str | dict[str, str]:
        if isinstance(value, dict):
            legal = hook_points()
            for point in value:
                if point not in legal:
                    raise ValueError(
                        f"unknown hook point {point!r}; expected one of {sorted(legal)}"
                    )
        return value


Extractor.model_rebuild()
Request.model_rebuild()

#: The document root, annotated so the generated schema carries a title.
Spec = Annotated[SourceSpec, Field(description="A light-novel source definition.")]
