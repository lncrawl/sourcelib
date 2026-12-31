"""Reading a novel from a site that no spec describes, by the shape of its pages.

The body of a chapter needs no knowledge of the site: it is nearly always the densest run of prose
on its page. The chapter list is the hard part, because navigation, sidebars, tag clouds and theme
pickers are sets of uniform links too. So the containers of links are scored and not the links.

Twenty chapters of fifty-seven is how this goes wrong, and it looks exactly like success. So no
list is given without what could not be accounted for.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import islice, pairwise
from urllib.parse import urljoin, urlsplit

from bs4 import Tag

from sourcelib.core.document import Document
from sourcelib.core.transform import apply_pipe
from sourcelib.models import Chapter, Novel
from sourcelib.net.protocol import Fetcher, cancelled_by

__all__ = ["VERDICT", "Guesser", "Verdict"]

#: The key in a novel's `extras` that says how far its chapter list can be trusted.
VERDICT = "generic_verdict"

#: Fewer links than this are no list.
MIN_CHAPTERS = 2

#: Below this the winner is only the best of a bad field. The margin cannot show that: the better
#: one of two hopeless groups still beats the other by a lot.
WEAK_SCORE = 1.5

#: Shorter than this is a notice, not a chapter.
READABLE = 400

#: The largest share of a body that may be links.
MAX_LINKS = 0.35

#: How a body becomes paragraphs. There is no spec to say what does not belong to the story.
BODY_PIPE = [
    {
        "strip_css": [
            "address, amp-auto-ads, audio, button, fieldset, figcaption, footer, form, header",
            "iframe, input, ins, map, nav, noscript, object, output, pirate, script, select, source",
            "style, template, textarea, tfoot, video",
            ".adblock-service, .adbox, .ads, .ads-middle, .adsbygoogle, .adsense-code, .code-block",
            ".ezoic-ad, .ezoic-ad-adaptive, .ezoic-adpicker-ad, .googlepublisherads",
            ".inline-ad-slot, .cb_p6_patreon_button, .jp-relatedposts, .saboxplugin-wrap",
            ".sharedaddy, .wp-post-navigation, a[href*='patreon.com'], a[href*='paypal.me']",
        ]
    },
    "unlazy_images",
    {"unwrap": ["a", "abbr", "acronym", "label", "span", "time"]},
    "paragraphs",
]

_DIGITS = re.compile(r"\d+")
_NAV_WORDS = re.compile(
    r"^(home|search|login|log ?in|sign ?up|register|privacy|terms|contact|about|dmca|"
    r"skip to content|menu|next|previous|prev|back|top|read|read now|start reading|"
    r"view|view all|more|share|report|bookmark|download|comments?|report error|"
    r"advertisement|continue reading|first chapter|last chapter|latest chapter)$",
    re.I,
)
_NAV_CONTAINER = re.compile(r"nav|menu|sidebar|footer|header|breadcrumb|widget|banner|promo", re.I)
_MORE = re.compile(r"show\s+\d+\s+more|show\s+more|load\s+more|see\s+all|view\s+all", re.I)
_LIST_HINT = re.compile(r"chapter|episode|volume|toc|content", re.I)
#: Genres and tags are the most convincing impostor: dozens of uniform links with tidy titles.
_TAXONOMY = re.compile(
    r"/(genres?|tags?|categor(y|ies)|authors?|artists?|search|browse|library|"
    r"users?|u|profile|status|rank(ing)?s?|latest|popular|new)(/|$|\?)",
    re.I,
)


@dataclass
class Verdict:
    """The chapters that were found, and what could not be accounted for."""

    chapters: list[tuple[str, str]]
    complete: bool
    notes: list[str]
    confidence: str
    ordering: str

    def summary(self) -> str:
        head = f"{len(self.chapters)} chapters, {self.confidence} confidence, by {self.ordering}"
        return head + ("" if self.complete else "; " + "; ".join(self.notes))


@dataclass
class _Group:
    """Links with the same markup around them."""

    anchors: list[Tag] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)
    score: float = 0.0
    #: Something about it says that it is not a chapter list.
    doubtful: bool = False


class Guesser:
    """Reads one site without a spec. It has the methods of an `Interpreter`, except for search.

    What it does not find it leaves empty, where a spec that finds nothing is an error.
    """

    def __init__(self, fetcher: Fetcher) -> None:
        self.fetcher = fetcher
        self._cancelled = cancelled_by(fetcher)

    def read_novel(self, url: str) -> Novel:
        page = self._fetch(url)
        verdict = find_chapters(page, url)
        if len(verdict.chapters) < MIN_CHAPTERS:
            # The navigation of an empty shell has links from the start, so waiting for any link
            # gives the same shell again.
            for wait_for in ("a[href*='chapter']", "main a[href]"):
                rendered = self._render(url, wait_for)
                if rendered is None:
                    continue
                found = find_chapters(rendered, url)
                if len(found.chapters) >= len(verdict.chapters):
                    page, verdict = rendered, found
                break

        novel = Novel(url=url)
        _read_metadata(page, novel)
        novel.chapters = [
            Chapter(id=number, title=title, url=address)
            for number, (title, address) in enumerate(verdict.chapters, 1)
        ]
        novel.extras[VERDICT] = verdict.summary()
        return novel

    def download_chapter(self, novel: Novel, chapter: Chapter) -> Chapter:
        """Fill in the body of *chapter*, if there is one on its page."""
        body = find_body(self._fetch(chapter.url))
        if body is None:
            for wait_for in ("article p", "main p"):
                rendered = self._render(chapter.url, wait_for)
                body = find_body(rendered) if rendered else None
                if body is not None:
                    break
        chapter.body = _visible(apply_pipe(body, BODY_PIPE)) if body is not None else None
        chapter.success = bool(chapter.body)
        return chapter

    def _fetch(self, url: str) -> Document:
        page = self.fetcher.fetch("GET", url)
        return Document.from_html(page.text, url=page.url)

    def _render(self, url: str, wait_for: str) -> Document | None:
        """The page in a browser, or None. That it could help is a guess, so no failure counts."""
        try:
            page = self.fetcher.render(url, wait_for=wait_for)
        except self._cancelled:
            raise
        except Exception:
            return None
        return Document.from_html(page.text, url=page.url)


# --------------------------------------------------------------------------------------- #
# The novel
# --------------------------------------------------------------------------------------- #


def _read_metadata(page: Document, novel: Novel) -> None:
    node = page.node
    if node is None:
        return

    def meta(*names: str) -> str:
        for name in names:
            tag = node.select_one(f'meta[property="{name}"], meta[name="{name}"]')
            value = _attribute(tag, "content").strip()
            if value:
                return value
        return ""

    novel.title = meta("og:title", "title") or _text(node.select_one("h1"))
    cover = meta("og:image", "image")
    novel.cover_url = urljoin(page.url, cover) if cover else ""
    synopsis = meta("og:description", "description")
    novel.synopsis = f"<p>{synopsis}</p>" if synopsis else ""

    author = _text(
        node.select_one("a[href*='/author/'], a[href*='/authors/'], a[rel=author]"),
    )
    if not author or len(author) >= 80:
        author = meta("og:author", "author")
    novel.authors = [author] if author else []


# --------------------------------------------------------------------------------------- #
# The chapter list
# --------------------------------------------------------------------------------------- #


def find_chapters(page: Document, novel_url: str) -> Verdict:
    """The list of links on *page* that is most likely the chapters of the novel at *novel_url*."""
    base = _bare(novel_url)
    groups = _group_links(page, base)
    if not groups:
        return Verdict([], False, ["no chapter-shaped links here"], "low", "document")

    best = max(groups, key=lambda group: group.score)
    chapters, ordering = _in_order(best)
    notes = _doubts(page, chapters, ordering)
    confidence = _confidence(best, groups, complete=not notes)
    return Verdict(chapters, not notes, notes, confidence, ordering)


def _group_links(page: Document, base: str) -> list[_Group]:
    host = urlsplit(base).netloc
    found: dict[tuple[str, bool], _Group] = {}
    for anchor in page.node.select("a[href]") if page.node else ():
        raw = _attribute(anchor, "href")
        # A bare fragment leads to the page itself, so "Skip to content" and the buttons for
        # sharing would look like chapter one.
        if not raw or raw.startswith(("#", "javascript:")):
            continue
        try:
            url = urljoin(base + "/", raw)
            parts = urlsplit(url)
        except ValueError:
            continue
        if parts.scheme not in ("http", "https") or parts.netloc != host or _bare(url) == base:
            continue
        title = _text(anchor)
        if not title or _NAV_WORDS.match(re.sub(r"[^a-z ]", "", title.lower()).strip()):
            continue
        # By markup and not by address: `chapter-1-wow` and `chapter-2-if` have nothing in common
        # without their digits, so every chapter would be a group of its own. By whether it is
        # under the novel as well, because some themes print the pages of the whole site in one
        # list, where the chapters of every novel look the same.
        key = (_markup_around(anchor), _is_under(url, base))
        group = found.setdefault(key, _Group())
        group.anchors.append(anchor)
        group.urls.append(url)
        group.titles.append(title)

    # Groups share their containers, and counting the links in one reads all of it.
    counts: dict[int, int] = {}
    largest = sorted(found.values(), key=lambda group: -len(group.urls))[:60]
    groups = [group for group in largest if len(group.urls) >= MIN_CHAPTERS]
    for group in groups:
        _score(group, base, counts)
    return groups


def _markup_around(anchor: Tag) -> str:
    parts = []
    for node in islice(_upward(anchor), 4):
        classes = _attribute(node, "class").split()
        parts.append(f"{node.name}.{classes[0] if classes else ''}")
    return "|".join(parts)


def _score(group: _Group, base: str, counts: dict[int, int]) -> None:
    size = len(group.urls)
    # The root, so that a longer list wins, but a sidebar with 65 other novels does not beat a
    # list of three chapters that is right in every other way.
    score = size**0.5

    container = _container(group.anchors)
    if container is not None:
        if id(container) not in counts:
            counts[id(container)] = len(container.select("a[href]"))
        score *= 0.25 + 0.75 * size / (counts[id(container)] or size)
        if _is_navigation(container):
            score *= 0.15
            group.doubtful = True
        if _LIST_HINT.search(_names_around(container)):
            score *= 1.4

    paths = [urlsplit(url).path for url in group.urls]
    numbered = sum(bool(_DIGITS.search(path)) for path in paths)
    shapes = {_DIGITS.sub("#", path) for path in paths}
    if numbered and len(shapes) <= max(2, size // 10):
        score *= 1.5

    if sum(bool(_TAXONOMY.search(path)) for path in paths) > size * 0.5:
        score *= 0.08
        group.doubtful = True

    # Many sites keep chapters outside the address of the novel, and then they have a number. A
    # group with neither is a list of something else: other novels, pages, tags.
    if sum(_is_under(url, base) for url in group.urls) > size * 0.8:
        score *= 1.3
    elif numbered < size * 0.5:
        depth = base.count("/")
        beside = sum(_bare(url).count("/") == depth for url in group.urls)
        score *= 0.03 if beside > size * 0.8 else 0.12
        group.doubtful = True

    if sum(bool(_LIST_HINT.search(path)) for path in paths) > size * 0.6:
        score *= 1.3

    score *= 0.4 + 0.6 * len(set(group.titles)) / size
    group.score = score


def _container(anchors: Sequence[Tag]) -> Tag | None:
    """The innermost element that holds all of *anchors*, going by the first of them."""
    chains = [list(_upward(anchor))[::-1] for anchor in anchors[:40]]
    found = None
    for level in zip(*chains, strict=False):
        if any(node is not level[0] for node in level):
            break
        found = level[0]
    return found


def _names_around(tag: Tag) -> str:
    return " ".join(
        f"{_attribute(node, 'class')} {_attribute(node, 'id')} {node.name}"
        for node in islice(_upward(tag), 3)
    )


def _is_navigation(tag: Tag) -> bool:
    return any(
        node.name in ("nav", "aside", "footer", "header")
        or _NAV_CONTAINER.search(f"{_attribute(node, 'class')} {_attribute(node, 'id')}")
        for node in islice(_upward(tag), 4)
    )


def _in_order(group: _Group) -> tuple[list[tuple[str, str]], str]:
    """The chapters in reading order, and what that order was taken from."""
    chapters = list(zip(group.titles, group.urls, strict=True))
    for ordering in ("href-number", "title-number"):
        numbers = _numbers(chapters, ordering)
        if None not in numbers and len(set(numbers)) == len(numbers):
            by_number = dict(zip(numbers, chapters, strict=True))
            return [by_number[number] for number in sorted(n for n in numbers if n is not None)], (
                ordering
            )

    known = [n for n in _numbers(chapters, "title-number") if n is not None]
    if len(known) >= 3 and known == sorted(known, reverse=True):
        return chapters[::-1], "document (reversed)"
    return chapters, "document"


def _numbers(chapters: Iterable[tuple[str, str]], ordering: str) -> list[int | None]:
    """The number of each chapter: the last one in its address, or the first one in its title."""
    found = []
    for title, url in chapters:
        by_address = ordering == "href-number"
        digits = _DIGITS.findall(urlsplit(url).path if by_address else title)
        found.append(int(digits[-1 if by_address else 0]) if digits else None)
    return found


def _doubts(page: Document, chapters: list[tuple[str, str]], ordering: str) -> list[str]:
    """What says that *chapters* are not all of them."""
    notes: list[str] = []
    if ordering in ("href-number", "title-number"):
        numbers = sorted(n for n in _numbers(chapters, ordering) if n is not None)
        if numbers[-1] > len(numbers):
            notes.append(f"numbers reach {numbers[-1]} but only {len(numbers)} links were found")
        if any(after - before > 1 for before, after in pairwise(numbers)):
            notes.append("the numbering has gaps")

    control = _MORE.search(_text(page.node))
    if control:
        notes.append(f"the page offers {control.group(0)!r}, so the list is likely cut off")
    pager = "a[href*='page='], a[href*='/page/'], .pagination a, .pager a"
    if page.node is not None and page.node.select_one(pager):
        notes.append("the list has more pages, which were not read")
    return notes


def _confidence(best: _Group, groups: Iterable[_Group], complete: bool) -> str:
    scores = sorted((group.score for group in groups), reverse=True)
    margin = scores[0] / scores[1] if len(scores) > 1 and scores[1] else 99.0
    if best.doubtful or best.score < WEAK_SCORE:
        return "low"
    if complete and margin > 2 and len(best.urls) >= 5:
        return "high"
    return "medium" if margin > 1.3 else "low"


# --------------------------------------------------------------------------------------- #
# The body
# --------------------------------------------------------------------------------------- #


def find_body(page: Document) -> Tag | None:
    """The densest run of prose on *page*.

    Only elements that have paragraphs of their own are looked at. Reading the text of every
    container on a long page takes minutes.
    """
    if page.node is None:
        return None
    candidates: list[tuple[Tag, int]] = []
    for tag in page.node.find_all(["div", "article", "section", "main", "td"]):
        paragraphs = len(tag.find_all("p", recursive=False))
        if paragraphs >= 3:
            candidates.append((tag, paragraphs))
    if not candidates:
        candidates = [
            (tag, 0)
            for tag in page.node.find_all(["div", "article", "section", "td"])
            if len(tag.find_all("br", recursive=False)) >= 5
        ]

    best, best_score = None, 0.0
    for tag, paragraphs in candidates:
        if _is_navigation(tag):
            continue
        length = len(_text(tag))
        if length < READABLE:
            continue
        links = sum(len(_text(anchor)) for anchor in tag.select("a[href]")) / length
        if links > MAX_LINKS:
            continue
        score = length * (1 - links) * (1 + 0.15 * min(paragraphs, 20))
        if score > best_score:
            best, best_score = tag, score
    return best


# --------------------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------------------- #


def _upward(tag: Tag) -> Iterable[Tag]:
    yield tag
    yield from tag.parents


def _attribute(tag: Tag | None, name: str) -> str:
    value = tag.get(name) if tag is not None else None
    return " ".join(value) if isinstance(value, list) else str(value or "")


def _text(tag: Tag | None) -> str:
    return tag.get_text(" ", strip=True) if tag is not None else ""


def _visible(text: str) -> str:
    """*text* without characters that show nothing. Some sites hide a mark in them."""
    return "".join(c for c in text if c.isspace() or unicodedata.category(c) not in ("Cc", "Cf"))


def _bare(url: str) -> str:
    """*url* without its query and its fragment."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/")


def _is_under(url: str, base: str) -> bool:
    return _bare(url).startswith(base + "/")
