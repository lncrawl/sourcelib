"""Shorthand for calling one layer directly."""

from __future__ import annotations

from typing import Any

from sourcelib.net.client import Client
from sourcelib.spec.model import Request


def context_for(origin: str, variables: Any = None, **extra: Any) -> dict[str, Any]:
    """A render context holding only the placeholders given."""
    extra = {k: v for k, v in extra.items() if v is not None}
    return {"origin": origin, "vars": dict(variables or {}), **extra}


def run_request(
    request,
    fetcher,
    context,
    cache=None,
    default_url=None,
    yields=None,
    spec_headers=None,
    spec_encoding=None,
):
    client = Client(fetcher, headers=spec_headers, encoding=spec_encoding)
    return client.fetch(request, context, cache, default_url, yields)


def walk_pages(
    first, paginate, fetcher, context, count_items=None, workers=16, limit=None, **request
):
    client = Client(fetcher, workers=workers)
    owner = Request.model_validate({**request}).model_copy(update={"paginate": paginate})
    return client.pages(first, owner, context, count_items, limit)
