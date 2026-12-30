"""What every request and every chapter of one crawl has to agree on.

Each of these was broken while the suite passed, because it tested one request at a time.
"""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from sourcelib import Interpreter, SourceSpec
from sourcelib.models import Chapter, Novel
from sourcelib.net.protocol import Fetched, FetchError
from sourcelib.spec.validate import check_resolved

ORIGIN = "https://e.test"
NOVEL = f"{ORIGIN}/n"
TITLE = "<h1>Title</h1>"
ROWS = {"css": "li a", "fields": {"title": {}, "url": {"attr": "href"}}}


def row(n):
    return f'{TITLE}<li><a href="/c{n}">Chapter {n}</a></li>'


class Site:
    """Answers through a function, and remembers every request in full."""

    def __init__(self, answer):
        self.answer = answer
        self.requests = []
        self._lock = threading.Lock()

    def fetch(self, method, url, *, headers=None, form=None, json=None, encoding=None):
        seen = {
            "method": method,
            "url": url,
            "headers": dict(headers or {}),
            "body": form if form is not None else json,
            "encoding": encoding,
        }
        with self._lock:
            self.requests.append(seen)
        return Fetched(url, self.answer(seen))

    def render(self, url, *, wait_for=None):
        raise AssertionError("nothing here renders")


def spec(**fields):
    built = SourceSpec.model_validate(
        {"spec": 1, "base_url": ORIGIN, "novel": {"title": {"css": "h1"}}, **fields}
    )
    return built


def crawl(site, **fields):
    return Interpreter(spec(**fields), site)


class TestLaterPages:
    def pages(self, chapters=2, **paginate):
        site = Site(lambda r: row(2 if "p=2" in r["url"] else 1))
        toc = {"request": {"get": "{novel_url}", "paginate": paginate}, "items": ROWS}
        novel = crawl(site, headers={"x-key": "1"}, encoding="gbk", toc=toc).read_novel(NOVEL)
        assert len(novel.chapters) == chapters
        return site.requests

    def test_they_carry_the_specs_headers_and_encoding(self):
        requests = self.pages(last=2, url="{novel_url}?p={page}")
        assert requests[-1]["url"].endswith("?p=2")
        assert {r["headers"].get("x-key") for r in requests} == {"1"}
        assert {r["encoding"] for r in requests} == {"gbk"}

    def test_a_post_is_paged_by_naming_page_in_its_payload(self):
        def answer(r):
            if r["method"] == "GET":
                return TITLE
            number = int(r["body"]["page"])
            return row(number) if number <= 3 else "<p>nothing</p>"

        site = Site(answer)
        novel = crawl(
            site,
            toc={
                "request": {
                    "post": "{origin}/ajax",
                    "payload": {"id": "7", "page": "{page}"},
                    "paginate": {"while": "has_items"},
                },
                "items": ROWS,
            },
        ).read_novel(NOVEL)
        assert [c.title for c in novel.chapters] == ["Chapter 1", "Chapter 2", "Chapter 3"]
        assert all(r["body"]["id"] == "7" for r in site.requests if r["method"] == "POST")

    def test_a_get_naming_page_needs_no_second_address(self):
        site = Site(lambda r: row(int(r["url"].rpartition("=")[2])) if "p=" in r["url"] else TITLE)
        novel = crawl(
            site,
            toc={
                "request": {"get": "{novel_url}?p={page}", "paginate": {"first": 0, "last": 2}},
                "items": ROWS,
            },
        ).read_novel(NOVEL)
        assert [c.title for c in novel.chapters] == ["Chapter 0", "Chapter 1", "Chapter 2"]

    @pytest.mark.parametrize(
        ("paginate", "reason"),
        [({"last": 3}, "every page would be the same"), ({"first": 0}, "must set one of")],
    )
    def test_a_walk_that_cannot_advance_or_end_is_refused_at_load(self, paginate, reason):
        toc = {"request": {"get": "{novel_url}", "paginate": paginate}, "items": ROWS}
        problems = check_resolved(spec(toc=toc, chapter={"body": {"css": "p"}}))
        assert [reason in str(p) for p in problems] == [True]


class TestParallelChapters:
    def test_each_reads_its_own_vars_and_placeholders(self):
        together = threading.Barrier(8, timeout=5)

        def answer(r):
            together.wait()
            return f'<b id="k">key of {r["url"]}</b>'

        interpreter = crawl(
            Site(answer),
            vars={"key": {"on": "chapter", "css": "#k"}},
            chapter={"body": {"const": "{vars.key} for {chapter.url}", "pipe": ["trim"]}},
        )

        def read(n):
            chapter = Chapter(id=n, url=f"{ORIGIN}/c{n}", title="")
            return interpreter.download_chapter(Novel(url=NOVEL, title="T"), chapter)

        with ThreadPoolExecutor(8) as pool:
            for chapter in pool.map(read, range(8)):
                assert chapter.body == f"key of {chapter.url} for {chapter.url}"

    def test_a_url_var_needs_no_novel_to_have_been_read(self):
        # An app downloads a stored chapter without reading its novel again.
        interpreter = crawl(
            Site(lambda r: f"<p>{r['url']}</p>"),
            vars={"book": {"on": "url", "regex": r"/story/(\d+)"}},
            chapter={
                "request": {"get": "{origin}/api?book={vars.book}&cid={chapter.id}"},
                "body": {"css": "p", "pipe": ["text"]},
            },
        )
        novel = Novel(url=f"{ORIGIN}/story/42", title="T")

        def read(n):
            chapter = Chapter(id=n, url=f"{ORIGIN}/c{n}", title="")
            return interpreter.download_chapter(novel, chapter).body

        with ThreadPoolExecutor(8) as pool:
            bodies = list(pool.map(read, range(8)))
        assert bodies == [f"{ORIGIN}/api?book=42&cid={n}" for n in range(8)]


class TestVars:
    def test_they_read_named_pipes_and_origin(self):
        site = Site(lambda r: row(1) if r["method"] == "POST" else TITLE)
        crawl(
            site,
            pipes={"shout": ["lower", {"strip_suffix": "e"}]},
            vars={"api": {"const": "{origin}/api"}, "name": {"css": "h1", "pipe": "shout"}},
            toc={
                "request": {
                    "post": "{vars.api}",
                    "payload": {"variables": {"names": ["{vars.name}"]}, "first": 10},
                },
                "items": ROWS,
            },
        ).read_novel(NOVEL)
        assert site.requests[-1]["url"] == f"{ORIGIN}/api"
        # Nested values are templates too, and a number stays one.
        assert site.requests[-1]["body"] == {"variables": {"names": ["titl"]}, "first": 10}

    @pytest.mark.parametrize("renew", [True, False])
    def test_an_expired_token_is_renewed_once_when_the_spec_says_so(self, renew):
        issued = []

        def answer(r):
            if r["url"].endswith("/token"):
                issued.append(f"t{len(issued)}")
                return json.dumps({"token": issued[-1]})
            if r["headers"]["authorization"] == "t0":
                raise FetchError("401")
            return "<p>text</p>"

        interpreter = crawl(
            Site(answer),
            vars={"tok": {"on": {"get": "{origin}/token"}, "json": "token", "renew": renew}},
            chapter={
                "request": {"headers": {"authorization": "{vars.tok}"}},
                "body": {"css": "p", "pipe": ["text"]},
            },
        )

        def read(n):
            chapter = Chapter(id=n, url=f"{ORIGIN}/c{n}", title="")
            return interpreter.download_chapter(Novel(url=NOVEL, title="T"), chapter).body

        if not renew:
            with pytest.raises(FetchError, match="401"):
                read(1)
            return
        with ThreadPoolExecutor(4) as pool:
            assert list(pool.map(read, range(4))) == ["text"] * 4
        assert issued == ["t0", "t1"]


class TestJsonRows:
    def titles(self, body, fields, **items):
        site = Site(lambda r: body if r["url"].endswith("/api") else TITLE)
        toc = {"request": {"get": "{origin}/api"}, "items": {**items, "fields": fields}}
        return crawl(site, toc=toc).read_novel(NOVEL).chapters

    def test_a_field_may_use_every_source_an_element_row_can(self):
        body = json.dumps(
            [{"id": 5, "name": None, "alt": "Alt", "link": '<a href="/c5">read</a>', "s": "x-12"}]
        )
        (chapter,) = self.titles(
            body,
            {
                "title": {"json": "name", "fallback": [{"json": "alt"}]},
                "url": {"json": "link", "css": "a", "attr": "href"},
                "number": {"regex": r'"s": "x-(\d+)"'},
            },
            json="$",
        )
        assert (chapter.title, chapter.url) == ("Alt", f"{ORIGIN}/c5")
        assert chapter.extras["number"] == "12"

    def test_a_star_flattens_nested_lists(self):
        volumes = [{"chapters": [{"u": "/1"}, {"u": "/2"}]}, {"chapters": [{"u": "/3"}]}]
        body = json.dumps({"volumes": volumes})
        chapters = self.titles(body, {"url": {"json": "u"}}, json="volumes.*.chapters")
        assert [c.url for c in chapters] == [f"{ORIGIN}/{n}" for n in (1, 2, 3)]

    @pytest.mark.parametrize("script", [None, "script"])
    def test_rows_in_a_javascript_assignment(self, script):
        body = '<script>window.__DATA__ = {"c": [{"u": "/1", "t": "a };"}]}; go({});</script>'
        where = {"regex": r"__DATA__\s*=", "json": "c", **({"script": script} if script else {})}
        (chapter,) = self.titles(body, {"url": {"json": "u"}, "title": {"json": "t"}}, **where)
        assert (chapter.url, chapter.title) == (f"{ORIGIN}/1", "a };")


class TestVolumes:
    def test_chapters_nested_in_a_volume_element_take_its_title(self):
        page = TITLE + "".join(
            f'<div class="vol"><h2>Book {v}</h2><li><a href="/{v}">c</a></li></div>' for v in "AB"
        )
        toc = {
            "request": {"page": "novel"},
            "items": ROWS,
            "volumes": {"css": ".vol", "fields": {"title": {"css": "h2"}}},
        }
        novel = crawl(Site(lambda r: page), toc=toc).read_novel(NOVEL)
        assert [v.title for v in novel.volumes] == ["Book A", "Book B"]
        assert [c.volume for c in novel.chapters] == [1, 2]
