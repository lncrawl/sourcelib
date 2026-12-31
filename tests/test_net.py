"""Requests and pagination, per format section 6."""

import time
from typing import Any

import pytest
from helpers import context_for, run_request, walk_pages

from sourcelib.core.document import Document
from sourcelib.net.client import DEFAULT_WORKERS, Client, encode_payload, harvest_form
from sourcelib.net.protocol import Fetched, FetchError
from sourcelib.net.wrappers import MappingFetcher, SessionFetcher
from sourcelib.spec.model import Paginate, Request

ORIGIN = "https://example.com"


def request(**fields):
    return Request.model_validate(fields)


def paginate(**fields):
    return Paginate.model_validate(fields)


def rows(count, page=1):
    items = "".join(f'<li><a href="/c/{page}-{i}">Ch {page}.{i}</a></li>' for i in range(count))
    return f"<html><body><ul>{items}</ul></body></html>"


def count_rows(document):
    return len(document.node.select("ul li")) if document.node else 0


def has_rows(document):
    return count_rows(document) > 0


class TestEncodePayload:
    def test_flat_strings_are_form_encoded(self):
        assert encode_payload({"searchkey": "x"}, {})[0] == "form"

    @pytest.mark.parametrize(
        "payload",
        [
            {"retry": False},
            {"page": 2},
            {"score": 1.5},
            {"filters": ["a"]},
            {"nested": {"a": 1}},
        ],
    )
    def test_anything_unform_encodable_becomes_json(self, payload):
        assert encode_payload(payload, {})[0] == "json"

    def test_an_explicit_content_type_wins(self):
        # The one case inference reads wrongly: an API whose body is flat strings.
        headers = {"content-type": "application/json"}
        assert encode_payload({"text": "q"}, headers)[0] == "json"

    def test_the_header_is_matched_case_insensitively(self):
        assert encode_payload({"text": "q"}, {"Content-Type": "application/json"})[0] == "json"

    def test_an_explicit_form_content_type_also_wins(self):
        headers = {"content-type": "application/x-www-form-urlencoded"}
        assert encode_payload({"page": 2}, headers)[0] == "form"


class TestHarvestForm:
    def test_it_reads_hidden_inputs_and_the_action(self):
        markup = """<form action="/do-search" method="post">
          <input name="_token" value="abc123"/>
          <input name="state" value="xyz"/>
          <input name="keyboard" value=""/>
        </form>"""
        document = Document.from_html(markup, url="https://example.com/search.html")
        values, action = harvest_form(document, "form")
        assert values == {"_token": "abc123", "state": "xyz", "keyboard": ""}
        assert action == "https://example.com/do-search"

    def test_a_form_with_no_action_posts_to_itself(self):
        document = Document.from_html('<form><input name="q"/></form>', url="https://a.example/s")
        assert harvest_form(document, "form")[1] == "https://a.example/s"

    def test_selects_and_textareas_are_harvested_too(self):
        markup = '<form><select name="lang"></select><textarea name="body"></textarea></form>'
        values, _ = harvest_form(Document.from_html(markup), "form")
        assert set(values) == {"lang", "body"}

    def test_a_selector_matching_nothing_is_reported(self):
        with pytest.raises(FetchError, match="matched nothing"):
            harvest_form(Document.from_html("<div/>"), "form.search")


class TestRunRequest:
    def test_a_get_renders_its_template(self):
        fetcher = MappingFetcher({"https://example.com/s?q=a+b": "<html/>"})
        run_request(
            request(get="{origin}/s?q={query|plus}"),
            fetcher,
            context_for(ORIGIN, query="a b"),
        )
        assert fetcher.calls == [("GET", "https://example.com/s?q=a+b")]

    def test_a_post_sends_a_form_body(self):
        fetcher = MappingFetcher({"https://example.com/api": "<html/>"})
        run_request(
            request(post="{origin}/api", payload={"searchkey": "{query}"}),
            fetcher,
            context_for(ORIGIN, query="thing"),
        )
        assert fetcher.bodies[0]["form"] == {"searchkey": "thing"}
        assert fetcher.bodies[0]["json"] is None

    def test_a_post_sends_json_when_the_shape_demands_it(self):
        fetcher = MappingFetcher({"https://example.com/api": "<html/>"})
        run_request(
            request(post="{origin}/api", payload={"translate": "web", "retry": False}),
            fetcher,
            context_for(ORIGIN),
        )
        assert fetcher.bodies[0]["json"] == {"translate": "web", "retry": False}

    def test_headers_merge_over_the_spec_and_interpolate(self):
        fetcher = MappingFetcher({"https://example.com/x": "<html/>"})
        run_request(
            request(get="{origin}/x", headers={"x-token": "{vars.tok}"}),
            fetcher,
            context_for(ORIGIN, {"tok": "abc"}),
            spec_headers={"accept": "text/html", "x-token": "overridden"},
        )
        sent = fetcher.bodies[0]["headers"]
        assert sent == {"accept": "text/html", "x-token": "abc"}

    def test_a_request_encoding_overrides_the_spec_one(self):
        fetcher = MappingFetcher({"https://example.com/x": "<html/>"})
        run_request(
            request(get="{origin}/x", encoding="gbk"),
            fetcher,
            context_for(ORIGIN),
            spec_encoding="utf-8",
        )
        assert fetcher.bodies[0]["encoding"] == "gbk"

    def test_render_goes_to_the_browser_with_its_selector(self):
        fetcher = MappingFetcher({"https://example.com/app": "<html/>"})
        run_request(
            request(get="{origin}/app", render=True, wait_for=".ready"),
            fetcher,
            context_for(ORIGIN),
        )
        assert fetcher.calls[0][0] == "RENDER"

    def test_a_request_with_no_address_uses_the_stage_default(self):
        # A chapter that declares only paginate inherits the URL the toc captured.
        fetcher = MappingFetcher({"https://example.com/c/1": "<html/>"})
        document = run_request(
            request(paginate={"next": {"css": "a.next"}}),
            fetcher,
            context_for(ORIGIN),
            default_url="https://example.com/c/1",
        )
        assert document.url == "https://example.com/c/1"

    def test_no_address_and_no_default_is_an_error(self):
        with pytest.raises(FetchError, match="needs a stage default"):
            run_request(request(headers={"a": "b"}), MappingFetcher({}), context_for(ORIGIN))


class TestPageReuse:
    def test_page_returns_a_cached_document_without_fetching(self):
        fetcher = MappingFetcher({})
        novel = Document.from_html("<html/>", url="https://example.com/novel/x")
        document = run_request(
            request(page="novel"), fetcher, context_for(ORIGIN), cache={"novel": novel}
        )
        assert document is novel
        assert fetcher.calls == []

    def test_page_naming_something_not_yet_fetched_is_refused(self):
        # Refusing rather than fetching is what stops a stage doubling a site's traffic.
        with pytest.raises(FetchError, match="has not been fetched yet"):
            run_request(request(page="novel"), MappingFetcher({}), context_for(ORIGIN), cache={})

    def test_a_named_request_is_cached_for_later_reuse(self):
        fetcher = MappingFetcher({"https://example.com/a": "<html/>"})
        cache = {}
        run_request(
            request(name="listing", get="{origin}/a"), fetcher, context_for(ORIGIN), cache=cache
        )
        assert "listing" in cache


class TestFromAlternatives:
    def test_the_first_alternative_that_yields_items_wins(self):
        fetcher = MappingFetcher(
            {
                "https://example.com/ajax": rows(0),
                "https://example.com/admin": rows(3),
            }
        )
        document = run_request(
            request(**{"from": [{"get": "{origin}/ajax"}, {"get": "{origin}/admin"}]}),
            fetcher,
            context_for(ORIGIN),
            yields=has_rows,
        )
        assert has_rows(document)
        assert [url for _, url in fetcher.calls] == [
            "https://example.com/ajax",
            "https://example.com/admin",
        ]

    def test_it_stops_at_the_first_success(self):
        fetcher = MappingFetcher(
            {"https://example.com/ajax": rows(2), "https://example.com/admin": rows(9)}
        )
        run_request(
            request(**{"from": [{"get": "{origin}/ajax"}, {"get": "{origin}/admin"}]}),
            fetcher,
            context_for(ORIGIN),
            yields=has_rows,
        )
        assert len(fetcher.calls) == 1

    def test_a_failing_alternative_is_skipped(self):
        fetcher = MappingFetcher({"https://example.com/b": rows(1)})
        document = run_request(
            request(**{"from": [{"get": "{origin}/a"}, {"get": "{origin}/b"}]}),
            fetcher,
            context_for(ORIGIN),
            yields=has_rows,
        )
        assert has_rows(document)

    def test_all_alternatives_failing_is_reported(self):
        with pytest.raises(FetchError, match="no alternative in `from`"):
            run_request(
                request(**{"from": [{"get": "{origin}/a"}, {"get": "{origin}/b"}]}),
                MappingFetcher({}),
                context_for(ORIGIN),
                yields=has_rows,
            )

    def test_the_error_keeps_what_each_alternative_failed_with(self):
        with pytest.raises(FetchError) as caught:
            run_request(
                request(**{"from": [{"get": "{origin}/a"}, {"get": "{origin}/b"}]}),
                MappingFetcher({}),
                context_for(ORIGIN),
            )
        cause = caught.value.__cause__
        assert isinstance(cause, ExceptionGroup)
        assert [str(each).split(". ")[0] for each in cause.exceptions] == [
            "nothing recorded for https://example.com/a",
            "nothing recorded for https://example.com/b",
        ]

    def test_without_a_yields_test_the_first_reachable_one_is_used(self):
        fetcher = MappingFetcher({"https://example.com/a": rows(0)})
        run_request(request(**{"from": [{"get": "{origin}/a"}]}), fetcher, context_for(ORIGIN))
        assert len(fetcher.calls) == 1


class Cancelled(Exception):
    """What a fetcher raises once somebody has given up on it."""


class TestACancelledCrawl:
    """It was one more failure: the next alternative was asked, and then the error said that the
    site gave no document."""

    class Fetcher:
        cancelled = (Cancelled,)

        def __init__(self):
            self.asked = []

        def fetch(self, method, url, **options):
            self.asked.append(url)
            raise Cancelled("stop")

        def render(self, url, wait_for=None):
            return self.fetch("GET", url)

    ALTERNATIVES = {"from": [{"get": "{origin}/a"}, {"get": "{origin}/b", "render": True}]}

    @pytest.mark.parametrize("wrap", [lambda inner: inner, SessionFetcher])
    def test_no_other_alternative_is_asked(self, wrap):
        fetcher = self.Fetcher()
        with pytest.raises(Cancelled):
            run_request(request(**self.ALTERNATIVES), wrap(fetcher), context_for(ORIGIN))
        assert fetcher.asked == [f"{ORIGIN}/a"]

    def test_no_var_is_read_again(self):
        class Vars(dict):
            def renew_stale(self, used):
                raise AssertionError("nothing is wrong with the vars")

        context = {"origin": ORIGIN, "vars": Vars(token="t")}
        with pytest.raises(Cancelled):
            run_request(request(get="{origin}/{vars.token}"), self.Fetcher(), context)


class TestFormTwoStep:
    def test_get_plus_form_posts_to_the_forms_own_action(self):
        page = """<html><body><div class="search-container">
          <form method="post" action="/do"><input name="_token" value="t0k"/></form>
        </div></body></html>"""
        fetcher = MappingFetcher(
            {"https://example.com/search.html": page, "https://example.com/do": rows(2)}
        )
        run_request(
            request(
                get="{origin}/search.html",
                form=".search-container form",
                payload={"keyboard": "{query}"},
            ),
            fetcher,
            context_for(ORIGIN, query="sword"),
        )
        assert fetcher.calls == [
            ("GET", "https://example.com/search.html"),
            ("POST", "https://example.com/do"),
        ]
        # The harvested token travels with the spec's own value applied over it.
        assert fetcher.bodies[-1]["form"] == {"_token": "t0k", "keyboard": "sword"}

    def test_post_plus_form_reads_the_document_in_scope(self):
        novel = Document.from_html(
            '<form id="f"><input name="nonce" value="n1"/></form>',
            url="https://example.com/novel/x",
        )
        fetcher = MappingFetcher({"https://example.com/ajax": rows(1)})
        run_request(
            request(post="{origin}/ajax", form="#f", payload={"id": "9"}),
            fetcher,
            context_for(ORIGIN),
            cache={"novel": novel},
        )
        assert fetcher.calls == [("POST", "https://example.com/ajax")]
        assert fetcher.bodies[-1]["form"] == {"nonce": "n1", "id": "9"}

    def test_post_plus_form_without_a_document_in_scope_is_refused(self):
        with pytest.raises(FetchError, match="needs a document already in scope"):
            run_request(
                request(post="{origin}/ajax", form="#f"),
                MappingFetcher({}),
                context_for(ORIGIN),
                cache={},
            )


class TestPaginateCount:
    def test_it_reads_the_count_and_fetches_the_rest(self):
        first = Document.from_html(
            '<div id="pager"><a>1</a><a>2</a><a>3</a></div>' + rows(2),
            url="https://example.com/list",
        )
        fetcher = MappingFetcher(
            {
                "https://example.com/list?page=2": rows(2, 2),
                "https://example.com/list?page=3": rows(2, 3),
            }
        )
        pages, truncated = walk_pages(
            first,
            paginate(
                last={"css": "#pager a", "all": True, "pipe": ["max"]},
                url="{origin}/list?page={page}",
            ),
            fetcher,
            context_for(ORIGIN),
        )
        assert len(pages) == 3
        assert truncated is False

    def test_the_first_page_is_never_refetched(self):
        first = Document.from_html('<div id="p"><a>2</a></div>', url="https://example.com/list")
        fetcher = MappingFetcher({"https://example.com/list?page=2": rows(1, 2)})
        walk_pages(
            first,
            paginate(last={"css": "#p a"}, url="{origin}/list?page={page}"),
            fetcher,
            context_for(ORIGIN),
        )
        # Sites address the first page differently, so generating page=1 would 404 or dupe.
        assert [url for _, url in fetcher.calls] == ["https://example.com/list?page=2"]

    def test_a_single_page_needs_no_extra_request(self):
        first = Document.from_html('<div id="p"><a>1</a></div>', url="https://example.com/list")
        fetcher = MappingFetcher({})
        pages, _ = walk_pages(
            first,
            paginate(last={"css": "#p a"}, url="{origin}/list?page={page}"),
            fetcher,
            context_for(ORIGIN),
        )
        assert len(pages) == 1 and fetcher.calls == []

    def test_concurrent_pages_are_assembled_by_index_not_completion(self):
        # Format section 10.1: assembling by completion would number chapters differently on
        # every run, and the numbering is what the rest of the system stores.
        first = Document.from_html('<div id="p"><a>6</a></div>' + rows(1, 1), url="https://e/list")
        fetcher = MappingFetcher({f"https://e/list?page={n}": rows(1, n) for n in range(2, 7)})
        pages, _ = walk_pages(
            first,
            paginate(last={"css": "#p a"}, url="https://e/list?page={page}", concurrent=True),
            fetcher,
            context_for(ORIGIN),
            workers=5,
        )
        assert [p.url for p in pages] == ["https://e/list"] + [
            f"https://e/list?page={n}" for n in range(2, 7)
        ]

    def test_a_caller_cap_truncates_and_says_so(self):
        # The cap belongs to the caller, not the spec: `last` already bounds the range, so a second
        # bound in the grammar would say the same thing twice. `try --toc-pages` is what passes it.
        first = Document.from_html('<div id="p"><a>9</a></div>', url="https://e/list")
        fetcher = MappingFetcher({f"https://e/list?page={n}": rows(1, n) for n in range(2, 10)})
        pages, truncated = walk_pages(
            first,
            paginate(last={"css": "#p a"}, url="https://e/list?page={page}"),
            fetcher,
            context_for(ORIGIN),
            limit=3,
        )
        # A silent cap is indistinguishable from a site with fewer pages.
        assert len(pages) == 3 and truncated is True

    def test_an_unreadable_count_falls_back_to_one_page(self):
        first = Document.from_html("<div/>", url="https://e/list")
        pages, _ = walk_pages(
            first,
            paginate(last={"css": "#absent"}, url="https://e/list?page={page}"),
            MappingFetcher({}),
            context_for(ORIGIN),
        )
        assert len(pages) == 1

    def test_request_url_is_available_to_the_page_template(self):
        first = Document.from_html('<div id="p"><a>2</a></div>', url="https://e/novel/x/chapters")
        fetcher = MappingFetcher({"https://e/novel/x/chapters?p=2": rows(1, 2)})
        walk_pages(
            first,
            paginate(last={"css": "#p a"}, url="{request_url}?p={page}"),
            fetcher,
            context_for(ORIGIN),
        )
        assert fetcher.calls[0][1] == "https://e/novel/x/chapters?p=2"


class TestPaginateWhile:
    def test_it_stops_at_the_first_empty_page(self):
        first = Document.from_html(rows(2), url="https://e/list")
        fetcher = MappingFetcher(
            {
                "https://e/list?page=2": rows(2, 2),
                "https://e/list?page=3": rows(0),
            }
        )
        pages, _ = walk_pages(
            first,
            paginate(**{"while": "has_items", "url": "https://e/list?page={page}"}),
            fetcher,
            context_for(ORIGIN),
            count_items=count_rows,
        )
        assert len(pages) == 2

    def test_it_stops_at_a_page_that_was_never_there(self):
        first = Document.from_html(rows(1), url="https://e/list")
        pages, _ = walk_pages(
            first,
            paginate(**{"while": "has_items", "url": "https://e/list?page={page}"}),
            MappingFetcher({}),
            context_for(ORIGIN),
            count_items=count_rows,
        )
        assert len(pages) == 1

    def test_a_limit_applies(self):
        first = Document.from_html(rows(1), url="https://e/list")
        fetcher = MappingFetcher({f"https://e/list?page={n}": rows(1, n) for n in range(2, 20)})
        pages, truncated = walk_pages(
            first,
            paginate(**{"while": "has_items", "url": "https://e/list?page={page}"}),
            fetcher,
            context_for(ORIGIN),
            count_items=count_rows,
            limit=4,
        )
        assert len(pages) == 4 and truncated is True

    def test_it_needs_a_way_to_tell_whether_a_page_had_rows(self):
        first = Document.from_html(rows(1), url="https://e/list")
        with pytest.raises(FetchError, match="needs a way to tell"):
            walk_pages(
                first,
                paginate(**{"while": "has_items", "url": "https://e/x?p={page}"}),
                MappingFetcher({}),
                context_for(ORIGIN),
            )


class Answered(Exception):
    """An error status, in the shape an HTTP library raises one: the reply is on `response`."""

    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.response = type("Reply", (), {"status_code": status})()


class Refused(Exception):
    """A request the site did not answer as a page: a rate limit, a challenge, a dropped line."""


class Site:
    """Pages of two rows, where a page may be an error instead."""

    def __init__(self, pages, **failing):
        self.answers: dict[int, Any] = {number: rows(2, number) for number in range(2, pages + 1)}
        self.answers.update({int(name[1:]): error for name, error in failing.items()})
        self.asked: list[int] = []

    def fetch(self, method, url, **options):
        number = int(url.rsplit("=", 1)[1])
        self.asked.append(number)
        answer = self.answers.get(number, rows(0))
        if isinstance(answer, Exception):
            raise answer
        return Fetched(url, answer)

    render = None


class Rendered(Exception):
    """An error of a browser, which has no response and keeps the status on itself."""

    def __init__(self, status):
        super().__init__("#list never appeared")
        self.status = status


class TestAWalkEndsOnlyWhereTheListDoes:
    """A page that could not be fetched says nothing about whether the list went on.

    Every failure used to end a `while` walk. A site that asked for a wait in the middle of a
    chapter list then gave a novel with the chapters before it, and the crawl reported success.
    """

    def walk(self, site, concurrent=False, limit=None):
        return walk_pages(
            Document.from_html(rows(2), url="https://e/list"),
            paginate(
                **{"while": "has_items", "url": "https://e/list?page={page}"},
                concurrent=concurrent,
            ),
            site,
            context_for(ORIGIN),
            count_items=count_rows,
            limit=limit,
        )

    @pytest.mark.parametrize("status", [404, 410])
    def test_a_page_the_site_has_not_got_ends_it(self, status):
        for failure in (Answered(status), Rendered(status)):
            pages, truncated = self.walk(Site(3, p4=failure))
            assert len(pages) == 3 and truncated is False

    @pytest.mark.parametrize(
        "failure",
        [Refused("rate limited"), FetchError("was refused: log in"), TimeoutError("no answer")]
        + [Answered(status) for status in (400, 401, 403, 429, 500, 502, 503)]
        # The element never appeared, and the site did not say that there is no such page.
        + [Rendered(status) for status in (0, 200, 503)],
        ids=lambda failure: f"{failure} {getattr(failure, 'status', '')}".strip(),
    )
    def test_any_other_failure_is_an_error_and_not_the_end(self, failure):
        site = Site(5, p3=failure)
        with pytest.raises(type(failure)) as raised:
            self.walk(site)
        # The error itself, so whoever reports it can still say what kind it was.
        assert raised.value is failure

    def test_it_is_an_error_in_a_window_too(self):
        with pytest.raises(Refused):
            self.walk(Site(9, p3=Refused("rate limited")), concurrent=True)

    def test_a_failure_past_the_end_is_not_one(self):
        # The window reaches past the end, and a site may refuse a page number it never had.
        # Page 4 is empty, so what page 5 did is discarded like anything else out there.
        site = Site(3, p5=Refused("rate limited"))
        pages, _ = self.walk(site, concurrent=True)
        assert len(pages) == 3
        assert 5 in site.asked

    def test_a_failure_before_the_end_is_one_whatever_follows(self):
        with pytest.raises(Refused):
            self.walk(Site(2, p3=Refused("rate limited"), p4=Answered(404)), concurrent=True)

    def test_a_failure_past_a_limit_is_never_met(self):
        site = Site(9, p4=Refused("rate limited"))
        pages, truncated = self.walk(site, limit=3)
        assert len(pages) == 3 and truncated is True
        assert 4 not in site.asked


class TestPaginateNext:
    def test_it_follows_the_link_until_there_is_none(self):
        fetcher = MappingFetcher(
            {
                "https://e/c/1_2.html": '<a class="next" href="/c/1_3.html">next</a>',
                "https://e/c/1_3.html": "<div>last page</div>",
            }
        )
        first = Document.from_html(
            '<a class="next" href="/c/1_2.html">next</a>', url="https://e/c/1_1.html"
        )
        pages, _ = walk_pages(
            first,
            paginate(next={"css": "a.next", "attr": "href"}),
            fetcher,
            context_for(ORIGIN),
        )
        assert [p.url for p in pages] == [
            "https://e/c/1_1.html",
            "https://e/c/1_2.html",
            "https://e/c/1_3.html",
        ]

    def test_a_regex_on_the_next_link_stops_it_leaving_the_chapter(self):
        # The novel543 case: one link serves "next page" and "next chapter", told apart only
        # by URL shape. A non-matching step yields nothing, so pagination simply stops.
        first = Document.from_html(
            '<a class="next" href="/c/2.html">next chapter</a>', url="https://e/c/1_1.html"
        )
        pages, _ = walk_pages(
            first,
            paginate(
                next={
                    "css": "a.next",
                    "attr": "href",
                    "pipe": [{"regex": {"pattern": r".*_\d+\.html$"}}],
                }
            ),
            MappingFetcher({}),
            context_for(ORIGIN),
        )
        assert len(pages) == 1

    def test_a_link_looping_back_stops_the_walk(self):
        fetcher = MappingFetcher(
            {"https://e/b": '<a class="next" href="/a">back</a>'},
        )
        first = Document.from_html('<a class="next" href="/b">next</a>', url="https://e/a")
        pages, _ = walk_pages(
            first, paginate(next={"css": "a.next", "attr": "href"}), fetcher, context_for(ORIGIN)
        )
        assert len(pages) == 2

    def test_a_limit_applies(self):
        fetcher = MappingFetcher(
            {f"https://e/p{n}": f'<a class="next" href="/p{n + 1}">n</a>' for n in range(2, 20)}
        )
        first = Document.from_html('<a class="next" href="/p2">n</a>', url="https://e/p1")
        pages, truncated = walk_pages(
            first,
            paginate(next={"css": "a.next", "attr": "href"}),
            fetcher,
            context_for(ORIGIN),
            limit=3,
        )
        assert len(pages) == 3 and truncated is True


class Endless:
    """A site that has another page however far it is walked."""

    def __init__(self):
        self.calls = []

    def fetch(self, method, url, **options):
        self.calls.append(url)
        number = int(url.rsplit("=", 1)[1])
        link = f'<a class="next" href="/list?page={number + 1}">next</a>'
        return Fetched(url, rows(1, number).replace("</body>", link + "</body>"))

    def render(self, url, *, wait_for=None):  # pragma: no cover - not exercised
        return self.fetch("GET", url)


class TestPageCeiling:
    """How many pages there are is the site's to say, so it cannot be the only limit."""

    #: A first page whose pager says the list is a trillion pages long.
    ABSURD = rows(2).replace("</body>", '<a class="last">1000000000000</a></body>')

    def walk(self, fetcher, first, max_pages: Any = 6, limit: Any = None, **paging: Any):
        client = Client(fetcher, max_pages=max_pages)
        owner = Request().model_copy(update={"paginate": paginate(**paging)})
        return client.pages(first, owner, context_for(ORIGIN), count_rows, limit)

    def test_a_pager_naming_a_trillion_pages_fetches_none_of_them(self):
        # The numbers used to be listed before the first was fetched, and that list did not fit.
        first = Document.from_html(self.ABSURD, url="https://e/list?page=1")
        fetcher = Endless()
        with pytest.raises(FetchError, match="reads at most 10000"):
            self.walk(
                fetcher,
                first,
                max_pages=10_000,
                last={"css": "a.last"},
                url="https://e/list?page={page}",
            )
        assert fetcher.calls == []

    def test_a_trial_limit_still_reads_the_start_of_such_a_list(self):
        first = Document.from_html(self.ABSURD, url="https://e/list?page=1")
        pages, truncated = self.walk(
            Endless(), first, limit=3, last={"css": "a.last"}, url="https://e/list?page={page}"
        )
        assert len(pages) == 3 and truncated is True

    def test_a_while_walk_that_never_runs_dry_is_an_error(self):
        first = Document.from_html(rows(1), url="https://e/list?page=1")
        with pytest.raises(FetchError, match="without reaching the last"):
            self.walk(Endless(), first, url="https://e/list?page={page}", **{"while": "has_items"})

    def test_a_next_link_that_never_ends_is_an_error(self):
        first = Document.from_html(
            '<a class="next" href="/list?page=2">next</a>', url="https://e/list?page=1"
        )
        fetcher = Endless()
        with pytest.raises(FetchError, match="without reaching the last"):
            self.walk(fetcher, first, next={"css": "a.next", "attr": "href"})
        assert len(fetcher.calls) == 5

    def test_a_list_within_the_ceiling_is_read_whole(self):
        first = Document.from_html(rows(1), url="https://e/list?page=1")
        pages, truncated = self.walk(Endless(), first, last=6, url="https://e/list?page={page}")
        assert len(pages) == 6 and truncated is False


class TestWebAddressesOnly:
    """Format section 11: an address is the spec's or the site's, and neither may leave the web."""

    @pytest.mark.parametrize(
        "address", ["file:///etc/passwd", "ftp://e/x", "javascript:alert(1)", "/only/a/path"]
    )
    def test_anything_but_http_is_refused_before_it_is_asked_for(self, address):
        fetcher = MappingFetcher({address: "x"})
        with pytest.raises(FetchError, match="not an http or https address"):
            run_request(request(), fetcher, context_for(ORIGIN), default_url=address)
        assert fetcher.calls == []

    def test_a_link_on_a_page_is_held_to_the_same_rule(self):
        first = Document.from_html(
            '<a class="next" href="file:///etc/passwd">next</a>', url="https://e/c/1"
        )
        fetcher = MappingFetcher({"file:///etc/passwd": "x"})
        with pytest.raises(FetchError, match="not an http or https address"):
            walk_pages(
                first,
                paginate(next={"css": "a.next", "attr": "href"}),
                fetcher,
                context_for(ORIGIN),
            )
        assert fetcher.calls == []

    def test_so_is_the_action_of_a_harvested_form(self):
        page = '<form action="file:///etc/passwd"><input name="t" value="1"/></form>'
        fetcher = MappingFetcher({"https://example.com/s": page, "file:///etc/passwd": "x"})
        with pytest.raises(FetchError, match="not an http or https address"):
            run_request(
                request(get="{origin}/s", form="form"), fetcher, context_for(ORIGIN, query="q")
            )
        assert fetcher.calls == [("GET", "https://example.com/s")]


class TestNoPagination:
    def test_a_stage_without_paginate_has_one_page(self):
        first = Document.from_html(rows(3), url="https://e/x")
        pages, truncated = walk_pages(first, None, MappingFetcher({}), context_for(ORIGIN))
        assert pages == [first] and truncated is False


class TestAnAlternativeFailingInAnotherWay:
    """`from` exists for an endpoint that may not be present, and a 404 is how a site says so.

    The HTTP layer raises its own exception rather than a FetchError, so catching only the
    latter made the first missing alternative abort the stage. Found by a live Madara host.
    """

    class Rejecting:
        def __init__(self, pages):
            self.pages = dict(pages)
            self.calls = []

        def fetch(self, method, url, **kwargs):
            self.calls.append((method, url))
            if url not in self.pages:
                raise RuntimeError(f"404 Client Error:  for url: {url}")
            return Fetched(url, self.pages[url])

        def render(self, url, *, wait_for=None):  # pragma: no cover - not exercised
            raise NotImplementedError

    def test_the_next_alternative_is_still_tried(self):
        fetcher = self.Rejecting({"https://example.com/admin": rows(3)})
        document = run_request(
            request(**{"from": [{"get": "{origin}/ajax"}, {"get": "{origin}/admin"}]}),
            fetcher,
            context_for(ORIGIN),
            yields=has_rows,
        )
        assert has_rows(document)
        assert len(fetcher.calls) == 2

    def test_the_reason_names_the_exception(self):
        with pytest.raises(FetchError, match="RuntimeError"):
            run_request(
                request(**{"from": [{"get": "{origin}/ajax"}]}),
                self.Rejecting({}),
                context_for(ORIGIN),
                yields=has_rows,
            )


class TestConcurrentUntilEmpty:
    """`while: has_items` fetches a window at a time when asked, and still stops in the right place.

    Nothing tells the walk how many pages there are, so a window is speculative: it must keep pages
    only up to the first empty one and discard the rest, or a novel gains chapters it does not have.
    """

    def site(self, last: int):
        pages = {f"https://example.com/p{n}": rows(3) for n in range(1, last + 1)}
        pages[f"https://example.com/p{last + 1}"] = rows(0)
        return MappingFetcher(pages)

    def walk(self, fetcher, concurrent: bool, cap=None):
        first = Document.from_html(rows(3), url="https://example.com/p1")
        return walk_pages(
            first,
            paginate(**{"while": "has_items"}, url="{origin}/p{page}", concurrent=concurrent),
            fetcher,
            context_for(ORIGIN),
            count_items=count_rows,
            limit=cap,
        )

    @pytest.mark.parametrize("last", [1, 2, 5, 9, 12])
    def test_it_finds_the_same_pages_either_way(self, last):
        serial, _ = self.walk(self.site(last), concurrent=False)
        parallel, _ = self.walk(self.site(last), concurrent=True)
        assert len(serial) == last
        assert len(parallel) == len(serial)

    def test_pages_stay_in_order(self):
        pages, _ = self.walk(self.site(9), concurrent=True)
        assert [p.url for p in pages] == [f"https://example.com/p{n}" for n in range(1, 10)]

    def test_a_page_after_the_empty_one_is_discarded(self):
        # The window may reach past the end and find content again, which a badly behaved site can
        # produce. Keeping it would insert a gap in the chapter list.
        fetcher = MappingFetcher(
            {
                "https://example.com/p2": rows(3),
                "https://example.com/p3": rows(0),
                "https://example.com/p4": rows(3),
            }
        )
        pages, _ = self.walk(fetcher, concurrent=True)
        assert [p.url for p in pages] == ["https://example.com/p1", "https://example.com/p2"]

    def test_a_caller_cap_still_truncates(self):
        pages, truncated = self.walk(self.site(20), concurrent=True, cap=3)
        assert len(pages) == 3 and truncated is True

    def test_it_trades_a_few_wasted_requests_for_the_round_trips(self):
        serial, parallel = self.site(9), self.site(9)
        self.walk(serial, concurrent=False)
        self.walk(parallel, concurrent=True)
        # Serial stops the moment a page is empty, so it makes exactly one request per page plus
        # one. A window cannot know where the end is, so it overshoots by at most a window. That
        # is the whole trade: a bounded number of wasted requests for far fewer round trips.
        # Nine: pages two to nine, then the empty tenth that ends it. Page one is the stage's
        # own document and was never a walk request.
        assert len(serial.calls) == 9
        assert len(serial.calls) < len(parallel.calls) <= len(serial.calls) + DEFAULT_WORKERS


class TestPageSequence:
    """`first` and `last` are the numbers the site puts on its pages, not a count of them.

    `{page}` was fixed at 2, 3, 4, which is only right for a site numbering from one. A zero-based
    site therefore skipped its second page, and it failed while reporting success.
    """

    def walk(self, last: int, **extra):
        """Which pages were asked for, sorted.

        Sorted because these fetch concurrently, so the order calls arrive in is the thread pool's
        and not the walk's. Asserting that order passed on 3.9 and failed on 3.13. The order the
        *pages* come back in is the real guarantee and has a test of its own below.
        """
        pages = {f"https://example.com/p{n}": rows(2) for n in range(0, 20000)}
        fetcher = MappingFetcher(pages)
        first = Document.from_html(rows(2), url="https://example.com/p1")
        walk_pages(
            first,
            paginate(last={"const": str(last)}, url="{origin}/p{page}", **extra),
            fetcher,
            context_for(ORIGIN),
        )
        return sorted((url.rsplit("/p", 1)[1] for _, url in fetcher.calls), key=int)

    def test_the_default_is_the_one_based_site(self):
        assert self.walk(5) == ["2", "3", "4", "5"]

    def test_first_reaches_a_zero_based_second_page(self):
        # novelmtl: the novel page is page 0 and the pager's first link is page=1, so a walk
        # starting at 2 skipped a hundred chapters.
        assert self.walk(13, first=0) == [str(n) for n in range(1, 14)]

    def test_a_last_page_at_the_first_fetches_nothing_more(self):
        assert self.walk(1) == []

    def test_first_and_last_may_be_read_from_the_page(self):
        assert self.walk(4, first={"const": "0"}) == ["1", "2", "3", "4"]


class TestNumberedPagesKeepTheirOrder:
    """Concurrent pagination MUST preserve page order (format section 10.1).

    Chapter numbering is what a consumer stores and compares, so ordering by completion would
    renumber a library on every run. This was untested for numbered walks: a test that asserted the
    *request* order stood in for it, and that order is the thread pool's to choose.
    """

    class Slow:
        """Answers later pages first, so completion order is the reverse of submission order."""

        def __init__(self, last: int) -> None:
            self.last = last

        def fetch(self, method, url, **kwargs):
            page = int(url.rsplit("/p", 1)[1])
            time.sleep(0.002 * (self.last - page))
            return Fetched(url, rows(1))

        def render(self, url, *, wait_for=None):  # pragma: no cover - not exercised
            raise NotImplementedError

    def test_pages_come_back_by_index_not_by_completion(self):
        last = 12
        first = Document.from_html(rows(1), url="https://example.com/p1")
        pages, _ = walk_pages(
            first,
            paginate(last={"const": str(last)}, url="{origin}/p{page}"),
            self.Slow(last),
            context_for(ORIGIN),
        )
        assert [p.url for p in pages] == [f"https://example.com/p{n}" for n in range(1, last + 1)]


class TestPaginateStep:
    """A stride other than 1, for a site addressing a page by the index of its first row.

    Measured on Blogger: at a page size it honours, `max-results=100` returns exactly 100 rows at
    every offset, so the addresses are 1, 101, 201 and the stride is fixed. Only past its response
    size cap does it return fewer than asked, which is why the page size belongs in the spec.
    """

    def offsets(self, fetcher):
        """Which start values were requested, in numeric order.

        Sorted rather than as issued: a `while` walk requests a window of pages at once, so the
        order the calls arrive in belongs to the thread pool.
        """
        return sorted(int(url.rsplit("=", 1)[1]) for _, url in fetcher.calls)

    def test_it_strides_by_the_page_size(self):
        first = Document.from_html(rows(3), url="https://e/f?start=1")
        fetcher = MappingFetcher(
            {"https://e/f?start=101": rows(3, 2), "https://e/f?start=201": rows(0)}
        )
        pages, _ = walk_pages(
            first,
            paginate(**{"while": "has_items", "step": 100, "url": "https://e/f?start={page}"}),
            fetcher,
            context_for(ORIGIN),
            count_items=count_rows,
        )
        # 101 and 201, never 4 or 6: the stride is the page size and not one row.
        assert self.offsets(fetcher)[:2] == [101, 201]
        assert all(offset % 100 == 1 for offset in self.offsets(fetcher))
        assert len(pages) == 2

    def test_a_numbered_walk_strides_by_the_page_size_too(self):
        first = Document.from_html(rows(3), url="https://e/f?start=1")
        fetcher = MappingFetcher({f"https://e/f?start={n}": rows(3, n) for n in (101, 201, 301)})
        pages, _ = walk_pages(
            first,
            paginate(last=301, step=100, url="https://e/f?start={page}"),
            fetcher,
            context_for(ORIGIN),
            count_items=count_rows,
        )
        assert self.offsets(fetcher) == [101, 201, 301]
        assert len(pages) == 4

    def test_first_and_step_compose(self):
        # A zero-based feed of 50-row pages: 0, 50, 100.
        first = Document.from_html(rows(2), url="https://e/f?start=0")
        fetcher = MappingFetcher(
            {"https://e/f?start=50": rows(2, 2), "https://e/f?start=100": rows(0)}
        )
        walk_pages(
            first,
            paginate(
                **{"while": "has_items", "first": 0, "step": 50, "url": "https://e/f?start={page}"}
            ),
            fetcher,
            context_for(ORIGIN),
            count_items=count_rows,
        )
        assert self.offsets(fetcher)[0] == 50

    def test_a_last_read_from_the_page_bounds_a_strided_walk(self):
        # `last` is the final value of {page}, so a total row count bounds an offset walk directly.
        first = Document.from_html(
            '<html><body><ul><li><a href="/c/1">Ch</a></li></ul><b id="t">201</b></body></html>',
            url="https://e/f?start=1",
        )
        fetcher = MappingFetcher({f"https://e/f?start={n}": rows(1, n) for n in (101, 201)})
        pages, _ = walk_pages(
            first,
            paginate(
                last={"css": "#t"},
                step=100,
                url="https://e/f?start={page}",
            ),
            fetcher,
            context_for(ORIGIN),
            count_items=count_rows,
        )
        assert len(pages) == 3

    def test_the_default_stride_is_unchanged(self):
        first = Document.from_html(rows(1), url="https://e/list")
        fetcher = MappingFetcher(
            {"https://e/list?page=2": rows(1, 2), "https://e/list?page=3": rows(0)}
        )
        pages, _ = walk_pages(
            first,
            paginate(**{"while": "has_items", "url": "https://e/list?page={page}"}),
            fetcher,
            context_for(ORIGIN),
            count_items=count_rows,
        )
        assert len(pages) == 2


class TestRenderingPagination:
    """A request that renders keeps rendering through its pages.

    `walk_pages` only calls `fetch`, so a challenged host used to render page one and plain-fetch
    every page after it, which is the combination such a host refuses.
    """

    class Browser:
        def __init__(self):
            self.fetched, self.rendered = [], []

        def fetch(self, method, url, **kwargs):
            self.fetched.append((method, url))
            return Fetched(url, rows(2))

        def render(self, url, *, wait_for=None):
            self.rendered.append((url, wait_for))
            return Fetched(url, rows(2))

    def test_a_paginated_get_goes_through_the_browser(self):
        browser = self.Browser()
        pages, _ = walk_pages(
            Document.from_html(rows(2), url="https://e/list"),
            paginate(last=3, url="https://e/list?p={page}"),
            browser,
            context_for(ORIGIN),
            count_items=count_rows,
            render=True,
            wait_for=".ready",
        )
        assert len(pages) == 3
        assert browser.fetched == []
        assert [url for url, _ in browser.rendered] == [
            "https://e/list?p=2",
            "https://e/list?p=3",
        ]

    def test_the_wait_selector_reaches_every_page(self):
        browser = self.Browser()
        walk_pages(
            Document.from_html(rows(2), url="https://e/list"),
            paginate(last=2, url="https://e/list?p={page}"),
            browser,
            context_for(ORIGIN),
            count_items=count_rows,
            render=True,
            wait_for=".ready",
        )
        assert browser.rendered == [("https://e/list?p=2", ".ready")]

    def test_rendering_a_post_is_refused(self):
        # A browser loads an address and sends no body, so the payload would be dropped.
        with pytest.raises(ValueError, match="render"):
            request(post="https://e/api", render=True)
