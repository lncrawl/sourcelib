"""The two URL questions every layer asks."""

from __future__ import annotations

from urllib.parse import urlsplit

import idna

__all__ = ["normalise_host", "origin_of"]


def origin_of(url: str) -> str:
    """The scheme and authority of *url*, or an empty string when it has neither."""
    parts = urlsplit(url or "")
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else ""


def normalise_host(url: str) -> str:
    """The host of *url* in the one form every implementation must agree on.

    Repository contract section 1.

    Lowercase, no scheme, userinfo, port, trailing slash or leading ``www.``, IDNA2008 A-label.
    The layout rests on this deriving the same filename everywhere, so it is never inlined.
    """
    text = url.strip()
    if "//" not in text:
        text = f"//{text}"
    host = urlsplit(text).netloc

    if "@" in host:
        host = host.rsplit("@", 1)[1]
    if host.startswith("["):  # a bracketed IPv6 literal keeps its colons
        host = host.partition("]")[0] + "]"
    elif ":" in host:
        host = host.rsplit(":", 1)[0]

    host = host.rstrip("/").lower()
    if host.startswith("www."):
        host = host[4:]

    return _to_ascii(host)


def _to_ascii(host: str) -> str:
    if host.isascii():
        return host
    try:
        # IDNA2008, never the standard library's codec: that one maps faß.example to
        # fass.example, a different host rather than a different spelling.
        return idna.encode(host, uts46=True).decode("ascii")
    except idna.IDNAError:
        # An unencodable host cannot name a file, so the caller gets no match.
        return host
