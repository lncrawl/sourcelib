"""Performing one request, per RFC-0001 section 3.6.

Walking more than one page is `paginate.py`. This module answers a single question: given a
`Request` and a context, what document comes back.

One rule here is easy to get wrong and hard to notice afterwards. ``page:`` reuses an
already-fetched document rather than fetching a second time, so a stage cannot quietly double a
site's traffic, and a stage naming one that has not run yet is an error rather than a refetch.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import urljoin

from sourcelib.core.document import DEFAULT_PARSER, Document
from sourcelib.core.template import render, render_url
from sourcelib.net.protocol import Fetcher, FetchError, as_document
from sourcelib.spec.model import Request

__all__ = ["encode_payload", "harvest_form", "run_request"]


def encode_payload(
    payload: Mapping[str, Any], headers: Mapping[str, str]
) -> tuple[str, Mapping[str, Any]]:
    """Decide how a body goes on the wire, as ("json" | "form", body).

    Inference rather than a declaration because there is nothing to forget: a payload holding a
    nested object, a list, a boolean or a number cannot be form-encoded. An explicit
    content-type header overrides it, which is how an API whose body happens to be flat strings
    says so.
    """
    declared = next((v for k, v in headers.items() if k.lower() == "content-type"), None)
    if declared:
        return ("json" if "json" in declared.lower() else "form", payload)
    if any(isinstance(v, (dict, list, tuple, bool, int, float)) for v in payload.values()):
        return "json", payload
    return "form", payload


def harvest_form(document: Document, selector: str) -> tuple[dict[str, str], str | None]:
    """Read a form's inputs and its action.

    A body carrying hidden inputs, a verification token or a per-visit state blob cannot have
    those values hardcoded, so they are read off the form.
    """
    if document.node is None:
        raise FetchError("harvesting a form needs a parsed document")
    form = document.node.select_one(selector)
    if form is None:
        raise FetchError(f"form selector {selector!r} matched nothing")

    values: dict[str, str] = {}
    for field in form.select("input[name], select[name], textarea[name]"):
        name = field.get("name")
        if name:
            values[str(name)] = str(field.get("value") or "")

    action = form.get("action")
    resolved = urljoin(document.url, str(action)) if action else (document.url or None)
    return values, resolved


def run_request(
    request: Request,
    fetcher: Fetcher,
    context: Mapping[str, Any],
    cache: dict[str, Document] | None = None,
    default_url: str | None = None,
    parser: str = DEFAULT_PARSER,
    spec_headers: Mapping[str, str] | None = None,
    spec_encoding: str | None = None,
    yields: Callable[[Document], bool] | None = None,
) -> Document:
    """Perform *request* and return the document it produced.

    *default_url* is the stage's own address, which `novel` and `chapter` inherit when their
    request declares only pagination. *yields* decides whether an alternative in `from`
    produced anything, since only the caller knows what "items" means for its stage.
    """
    cache = cache if cache is not None else {}

    if request.page is not None:
        if request.page not in cache:
            raise FetchError(
                f"page: {request.page!r} has not been fetched yet. Stages run search, novel, "
                "toc, chapter, so a later one may reuse an earlier document but not the reverse"
            )
        return cache[request.page]

    if request.from_:
        return _first_that_yields(
            request.from_,
            fetcher,
            context,
            cache,
            default_url,
            parser,
            spec_headers,
            spec_encoding,
            yields,
        )

    merged = {**dict(spec_headers or {}), **request.headers}
    headers = {k: render(v, context) for k, v in merged.items()}
    encoding = request.encoding or spec_encoding

    document = _perform(request, fetcher, context, headers, encoding, default_url, parser, cache)
    if request.name:
        cache[request.name] = document
    return document


def _perform(
    request: Request,
    fetcher: Fetcher,
    context: Mapping[str, Any],
    headers: Mapping[str, str],
    encoding: str | None,
    default_url: str | None,
    parser: str,
    cache: Mapping[str, Document],
) -> Document:
    target = request.get or request.post
    url = render_url(target, context) if target else default_url
    if not url:
        raise FetchError("a request with no address needs a stage default")

    if request.render:
        return as_document(fetcher.render(url, wait_for=request.wait_for), parser)

    if request.form is not None:
        return _post_a_form(request, fetcher, context, headers, encoding, url, parser, cache)

    if request.post is not None:
        kind, body = encode_payload(_render_payload(request.payload, context), headers)
        response = fetcher.fetch(
            "POST",
            url,
            headers=headers,
            form=body if kind == "form" else None,
            json=body if kind == "json" else None,
            encoding=encoding,
        )
        return as_document(response, parser)

    return as_document(fetcher.fetch("GET", url, headers=headers, encoding=encoding), parser)


def _post_a_form(
    request: Request,
    fetcher: Fetcher,
    context: Mapping[str, Any],
    headers: Mapping[str, str],
    encoding: str | None,
    url: str,
    parser: str,
    cache: Mapping[str, Document],
) -> Document:
    """The two readings of `form` in section 3.6.

    With `get`, the GET fetches the document holding the form and the POST goes to the form's
    own action. With `post`, the form comes from the document already in scope.
    """
    if request.get is not None:
        holder = as_document(fetcher.fetch("GET", url, headers=headers, encoding=encoding), parser)
        target: str | None = None
    else:
        holder = cache.get("novel") or cache.get("search")
        if holder is None:
            raise FetchError("form with post needs a document already in scope")
        target = url

    harvested, action = harvest_form(holder, request.form or "")
    harvested.update(_render_payload(request.payload, context))
    destination = target or action
    if not destination:
        raise FetchError("the harvested form declares no action and no post url was given")

    response = fetcher.fetch(
        "POST", destination, headers=headers, form=harvested, encoding=encoding
    )
    return as_document(response, parser)


def _render_payload(payload: Mapping[str, Any], context: Mapping[str, Any]) -> dict[str, Any]:
    return {k: render(v, context) if isinstance(v, str) else v for k, v in payload.items()}


def _first_that_yields(
    alternatives: Sequence[Request],
    fetcher: Fetcher,
    context: Mapping[str, Any],
    cache: dict[str, Document],
    default_url: str | None,
    parser: str,
    spec_headers: Mapping[str, str] | None,
    spec_encoding: str | None,
    yields: Callable[[Document], bool] | None,
) -> Document:
    last: Document | None = None
    problems: list[str] = []
    for alternative in alternatives:
        try:
            document = run_request(
                alternative,
                fetcher,
                context,
                cache,
                default_url,
                parser,
                spec_headers,
                spec_encoding,
            )
        except Exception as error:
            problems.append(repr(error))
            continue
        last = document
        if yields is None or yields(document):
            return document
    if last is not None:
        return last
    raise FetchError("no alternative in `from` produced a document: " + "; ".join(problems))
