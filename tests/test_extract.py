"""The extractor engine, per format sections 4.1, 4.6, 4.7 and 8.8."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

import sourcelib.core.document as document_module
from sourcelib.core.document import Document
from sourcelib.extract import ExtractError, default_pipe, extract, read_json_path
from sourcelib.spec.model import Extractor

PAGE = """
<html><head>
  <script id="__NEXT_DATA__">{"props":{"novel":{"title":"From JSON","id":77}}}</script>
</head><body>
  <h1 class="title">The Real Title</h1>
  <figure><img data-src="/covers/real.jpg" src="/ph.gif"/></figure>
  <div class="author"><span>Author: Ada</span></div>
  <ul class="tags"><li>#Action</li><li>Drama</li><li>#Action</li><li> </li></ul>
  <div class="summary"><p>First line.</p><p>Second <span>line</span>.</p></div>
  <ul class="chapters">
    <li><a href="/c/1">Chapter 1</a></li>
    <li><a href="/c/2">Chapter 2</a></li>
  </ul>
  <div id="pager"><a>1</a><a>2</a><a>17</a><a>Next</a></div>
</body></html>
"""


@pytest.fixture
def page():
    return Document.from_html(PAGE, url="https://example.com/novel/thing")


def read(page, kind=None, context=None, **fields):
    return extract(Extractor.model_validate(fields), page, kind=kind, context=context)


class TestLineEndings:
    """A parser may keep them as the site sent them, and which one does depends on the system."""

    @pytest.mark.parametrize("parser", ["lxml", "html.parser"])
    def test_a_page_has_one_kind(self, parser):
        page = Document.from_html("<p>one\r\ntwo\rthree\nfour</p>", parser=parser)
        assert page.node is not None
        assert page.node.get_text() == "one\ntwo\nthree\nfour"

    @pytest.mark.parametrize("parser", ["lxml", "html.parser"])
    def test_so_does_markup_inside_a_value(self, parser):
        page = Document.from_json({"text": "<p>one\r\ntwo</p>"})
        assert (
            read(page, json="text", pipe=[{"parse_html": {"parser": parser}}, "text"]) == "one\ntwo"
        )


class TestAPageIsParsedWhenItIsRead:
    @pytest.fixture
    def parses(self, monkeypatch):
        """How often a page was parsed. Slowly, so that threads that race do meet."""
        done = []
        inner = document_module.BeautifulSoup

        def parse(*args):
            done.append(args)
            time.sleep(0.05)
            return inner(*args)

        monkeypatch.setattr(document_module, "BeautifulSoup", parse)
        return done

    def test_a_json_body_is_not_parsed_as_markup(self, parses):
        page = Document.from_html('{"a": {"title": "T"}}', headers={"X-Total": "3"})
        assert read(page, json="a.title") == "T"
        assert read(page, regex='"title": "(.)"') == "T"
        assert read(page, header="X-Total") == "3"
        assert parses == []

    def test_every_read_gives_the_same_tree(self, parses):
        page = Document.from_html("<p>a</p>")
        assert page.node is not None and page.node is page.node
        assert len(parses) == 1

    def test_threads_that_read_it_together_share_one_tree(self, parses):
        page = Document.from_html("<p>a</p>")
        start = Barrier(8)

        def node(_):
            start.wait()
            return page.node

        with ThreadPoolExecutor(8) as pool:
            nodes = list(pool.map(node, range(8)))
        assert len(parses) == 1
        assert nodes[0] is not None and all(found is nodes[0] for found in nodes)

    def test_a_tree_that_is_set_replaces_the_page(self, parses):
        page = Document.from_html("<p>a</p>")
        page.node = None
        assert page.node is None and parses == []


class TestReadJsonPath:
    def test_dollar_is_the_whole_body(self):
        assert read_json_path([1, 2], "$") == [1, 2]

    def test_a_dotted_path(self):
        assert read_json_path({"a": {"b": "c"}}, "a.b") == "c"

    def test_a_numeric_segment_indexes_a_list(self):
        assert read_json_path({"rows": [{"id": 7}]}, "rows.0.id") == 7

    def test_a_bare_array_at_the_top_level(self):
        assert read_json_path([{"id": 1}], "0.id") == 1

    def test_a_missing_key_is_none(self):
        assert read_json_path({"a": 1}, "b.c") is None

    def test_an_out_of_range_index_is_none(self):
        assert read_json_path({"rows": []}, "rows.5") is None

    def test_indexing_something_that_is_not_a_list_is_none(self):
        assert read_json_path({"a": "text"}, "a.0") is None

    def test_a_negative_index_reads_from_the_end(self):
        assert read_json_path({"rows": [1, 2, 3]}, "rows.-1") == 3


class TestSources:
    def test_css_with_the_text_default(self, page):
        assert read(page, css="h1.title") == "The Real Title"

    def test_an_attribute(self, page):
        assert read(page, css="figure img", attr="data-src") == "/covers/real.jpg"

    def test_an_attribute_list_is_tried_in_order(self, page):
        # The lazy-image case: try the deferred attribute, then the real one.
        assert read(page, css="figure img", attr=["data-lazy-src", "data-src", "src"]) == (
            "/covers/real.jpg"
        )

    def test_an_attribute_list_falls_through_to_a_present_one(self, page):
        assert read(page, css="figure img", attr=["nope", "src"]) == "/ph.gif"

    def test_html_is_inner_markup(self, page):
        assert read(page, css="div.summary", attr="html").startswith("<p>")

    def test_outer_html_includes_the_element(self, page):
        assert read(page, css="h1.title", attr="outer_html").startswith("<h1")

    def test_css_plus_json_reads_a_data_script(self, page):
        assert read(page, css="script#__NEXT_DATA__", json="props.novel.title") == "From JSON"

    def test_css_plus_regex_reads_inside_the_element(self, page):
        assert read(page, css="div.author", regex=r"Author:\s*(\w+)") == "Ada"

    def test_regex_alone_runs_over_the_raw_document(self, page):
        assert read(page, regex=r'id="__NEXT_DATA__"') == 'id="__NEXT_DATA__"'

    def test_a_const_needs_no_document(self, page):
        assert read(page, const="fixed") == "fixed"

    def test_a_const_is_interpolated(self, page):
        # Section 4.1: this is how a field is produced from vars alone when the page omits it.
        context = {"origin": "https://example.com", "vars": {"slug": "thing"}}
        assert read(page, const="{origin}/novel/{vars.slug}", context=context) == (
            "https://example.com/novel/thing"
        )

    def test_a_const_list_is_interpolated_element_wise(self, page):
        context = {"origin": "https://example.com", "vars": {}}
        assert read(page, const=["{origin}/a", "{origin}/b"], context=context) == [
            "https://example.com/a",
            "https://example.com/b",
        ]

    def test_a_const_that_is_not_a_string_is_left_alone(self, page):
        context = {"origin": "https://example.com", "vars": {}}
        assert read(page, const=[], context=context) == []
        assert read(page, const=7, context=context) == "7"

    def test_a_const_is_verbatim_without_a_context(self, page):
        # A caller with no crawl to read from, such as a page number off the first page.
        assert read(page, const="{origin}/x") == "{origin}/x"

    def test_a_header_is_read_case_insensitively(self):
        document = Document.from_html("<html/>", headers={"X-WP-TotalPages": "12"})
        assert read(document, header="x-wp-totalpages") == "12"

    def test_a_missing_header_is_empty(self):
        document = Document.from_html("<html/>", headers={})
        assert read(document, header="x-absent") in (None, "")

    def test_no_source_reads_the_node_in_scope(self, page):
        row = page.node.select_one("ul.chapters li")
        assert extract(Extractor.model_validate({"css": "a"}), page, scope=row) == "Chapter 1"

    def test_a_selector_matching_nothing_is_empty(self, page):
        assert read(page, css=".absent") in (None, "")

    def test_json_over_a_json_body(self):
        document = Document.from_json({"data": {"title": "API Title"}})
        assert read(document, json="data.title") == "API Title"


class TestAll:
    def test_all_produces_a_list(self, page):
        assert read(page, css="ul.chapters a", all=True) == ["Chapter 1", "Chapter 2"]

    def test_all_maps_the_attribute(self, page):
        assert read(page, css="ul.chapters a", all=True, attr="href") == ["/c/1", "/c/2"]

    def test_all_with_no_matches_is_an_empty_list(self, page):
        assert read(page, css=".absent", all=True) == []

    def test_a_pipe_maps_element_wise_over_all(self, page):
        # Section 4.6: `all` before `pipe` is what makes this work without a `map` construct.
        value = read(page, css="ul.tags li", all=True, pipe=[{"strip_prefix": "#"}, "trim"])
        assert value == ["Action", "Drama", "Action", ""]


class TestEvaluationOrder:
    def test_default_applies_when_everything_else_was_empty(self, page):
        assert read(page, css=".absent", default="fallback value") == "fallback value"

    def test_default_does_not_override_a_real_value(self, page):
        assert read(page, css="h1.title", default="unused") == "The Real Title"

    def test_fallback_is_tried_when_the_result_is_empty(self, page):
        value = read(page, css="h1.new-title", fallback=[{"css": "h1.title"}])
        assert value == "The Real Title"

    def test_fallback_order_is_first_match_wins(self, page):
        value = read(
            page,
            css=".absent",
            fallback=[{"css": ".also-absent"}, {"css": "h1.title"}, {"const": "never"}],
        )
        assert value == "The Real Title"

    def test_a_pipe_emptying_a_value_triggers_fallback(self, page):
        # A filter that rejects everything leaves nothing, so the alternative runs.
        value = read(
            page,
            css="h1.title",
            pipe=[{"regex": {"pattern": "no such text"}}],
            fallback=[{"const": "rescued"}],
        )
        assert value == "rescued"

    def test_fallback_is_tried_before_default(self, page):
        value = read(page, css=".absent", default="from default", fallback=[{"const": "from fb"}])
        assert value == "from fb"

    def test_default_answers_when_every_fallback_is_empty(self, page):
        value = read(page, css=".absent", default="from default", fallback=[{"css": ".gone"}])
        assert value == "from default"


class TestDefaultPipes:
    def test_the_general_default_trims_and_collapses(self):
        assert default_pipe(None, value_is_text=True) == ["trim", "collapse_spaces"]

    def test_tags_deduplicate(self):
        assert default_pipe("tags", value_is_text=True) == [
            "trim",
            "collapse_spaces",
            "drop_empty",
            "unique",
        ]

    def test_a_url_field_only_trims(self):
        assert default_pipe("url", value_is_text=True) == ["trim"]
        assert default_pipe("cover", value_is_text=True) == ["trim"]

    def test_a_body_flattens_inline_wrappers_then_paragraphs(self):
        steps = default_pipe("body", value_is_text=False)
        assert steps[0]["unwrap"][0] == "a"
        assert steps[-1] == "paragraphs"

    def test_a_node_default_over_text_gets_parse_html_first(self):
        # A body arriving inside a JSON field needs no boilerplate in the spec.
        assert default_pipe("body", value_is_text=True)[0] == "parse_html"

    def test_a_node_default_over_a_node_does_not(self):
        assert default_pipe("body", value_is_text=False)[0] != "parse_html"

    def test_tags_get_the_tag_default_applied(self, page):
        # Duplicates removed, blanks dropped, order of first appearance kept.
        assert read(page, kind="tags", css="ul.tags li", all=True) == ["#Action", "Drama"]

    def test_a_declared_pipe_replaces_the_default(self, page):
        value = read(page, kind="tags", css="ul.tags li", all=True, pipe=["trim"])
        assert value == ["#Action", "Drama", "#Action", ""]

    def test_a_synopsis_becomes_paragraphs(self, page):
        value = read(page, kind="synopsis", css="div.summary")
        assert value == "<p>First line.</p><p>Second line.</p>"

    def test_a_body_from_a_json_string_is_parsed_first(self):
        document = Document.from_json({"body": "<p>One</p><p>Two</p>"})
        assert read(document, kind="body", json="body") == "<p>One</p><p>Two</p>"

    def test_every_node_consuming_step_keeps_the_node(self):
        # Found by the first live run: this was a hand-written list holding 5 of the 11 steps
        # that take a node, so a pipe beginning with one of the other 6 had its element
        # flattened to a string first and the step raised. Derived from the registry now.
        from sourcelib.core.transform import REGISTRY
        from sourcelib.extract import _NODE_STEPS

        assert {n for n, s in REGISTRY.items() if s.takes == "node"} == _NODE_STEPS
        # The six the hand-written list had left out, named rather than counted: a count needs
        # editing whenever a node step is added, and says nothing about this rule either way.
        assert {
            "drop_leading",
            "keep_attrs",
            "drop_empty_nodes",
            "unwrap_all",
            "inner_html",
            "text",
        } <= _NODE_STEPS

    @pytest.mark.parametrize(
        "first",
        [
            {"drop_leading": {"matches": r"(?i)^\s*first", "within": 5}},
            {"keep_attrs": "class"},
            {"unwrap": ["span"]},
            {"strip_tags": ["script"]},
            {"strip_css": [".ads"]},
            "unlazy_images",
            "drop_empty_nodes",
            "unwrap_all",
            "text",
            "inner_html",
            "paragraphs",
        ],
    )
    def test_a_pipe_starting_with_a_node_step_receives_a_node(self, page, first):
        # Each of these raised "expected a node, got str" for six of the eleven.
        assert read(page, css="div.summary", pipe=[first]) is not None

    def test_the_live_novelfire_body_pipe_works(self, page):
        value = read(
            page,
            kind="body",
            css="div.summary",
            pipe=[
                {"drop_leading": {"matches": r"(?i)^\s*first", "within": 5}},
                {"paragraphs": {"block_tags": ["p"]}},
            ],
        )
        assert "First line." not in value and "Second" in value

    def test_an_undeclared_attr_lets_a_node_reach_a_node_pipe(self, page):
        # Section 4.5. With attr defaulting to text the element would be flattened first and
        # every paragraph boundary lost, which makes a chapter body inexpressible.
        value = read(page, css="div.summary", pipe=[{"paragraphs": {"block_tags": ["p"]}}])
        # The span survives because this pipe declares no unwrap; what matters is that the
        # paragraph boundary did too.
        assert value == "<p>First line.</p><p>Second <span>line</span>.</p>"

    def test_an_explicit_attr_text_still_wins(self, page):
        # Asking for text and then running a node step is a type error, reported under 6.1.
        from sourcelib.core.transform import StepError

        with pytest.raises(StepError, match="expected a node"):
            read(page, css="div.summary", attr="text", pipe=["paragraphs"])

    def test_a_text_pipe_still_gets_text(self, page):
        assert read(page, css="h1.title", pipe=["trim", "lower"]) == "the real title"

    def test_a_named_node_pipe_also_keeps_the_node(self, page):
        value = extract(
            Extractor.model_validate({"css": "div.summary", "pipe": "clean"}),
            page,
            pipes={"clean": [{"paragraphs": {"block_tags": ["p"]}}]},
        )
        assert value == "<p>First line.</p><p>Second <span>line</span>.</p>"


class TestRelativeUrls:
    def test_a_url_field_resolves_against_the_document(self, page):
        assert read(page, kind="url", css="ul.chapters a", attr="href") == "https://example.com/c/1"

    def test_a_cover_resolves_too(self, page):
        assert read(page, kind="cover", css="figure img", attr="data-src") == (
            "https://example.com/covers/real.jpg"
        )

    def test_a_list_of_urls_all_resolve(self, page):
        value = read(page, kind="url", css="ul.chapters a", all=True, attr="href")
        assert value == ["https://example.com/c/1", "https://example.com/c/2"]

    def test_it_resolves_against_the_document_not_the_origin(self):
        # A paginated stage may have walked into a subdirectory; resolving against base_url
        # would produce the wrong link.
        document = Document.from_html(
            '<a href="ch-1">x</a>', url="https://example.com/novel/thing/chapters/page-2"
        )
        assert read(document, kind="url", css="a", attr="href") == (
            "https://example.com/novel/thing/chapters/ch-1"
        )

    def test_an_absolute_url_is_left_alone(self):
        document = Document.from_html(
            '<a href="https://cdn.other/x">y</a>', url="https://a.example/"
        )
        assert read(document, kind="url", css="a", attr="href") == "https://cdn.other/x"

    def test_a_non_url_field_is_not_resolved(self, page):
        assert read(page, css="ul.chapters a", attr="href") == "/c/1"


class TestPipesByName:
    def test_a_named_pipe_is_expanded(self, page):
        value = extract(
            Extractor.model_validate({"css": "h1.title", "pipe": "shout"}),
            page,
            pipes={"shout": ["trim", "lower"]},
        )
        assert value == "the real title"


class TestPagerCount:
    def test_the_page_count_comes_from_max_over_the_pager(self, page):
        # The recurring job `max` exists for: a pager whose last link is a label.
        value = read(page, css="#pager a", all=True, pipe=["max"])
        assert value == "17"


class TestErrors:
    def test_a_css_selector_without_a_document_is_an_error(self):
        with pytest.raises(ExtractError, match="needs a parsed document"):
            read(Document(url="https://example.com/"), css="h1")


class TestFeedMarkup:
    """An Atom feed is a source document, not a mistake.

    Blogger's chapter list is one, and lxml reads it correctly. Only the advisory warning had to
    go: unsuppressed it prints a paragraph to stderr for every page such a source fetches.
    """

    ATOM = (
        "<?xml version='1.0' encoding='UTF-8'?>"
        "<feed xmlns='http://www.w3.org/2005/Atom'><entry>"
        "<title type='text'>Ch 1</title>"
        "<link rel='replies' href='https://e/wrong'/>"
        "<link rel='alternate' type='text/html' href='https://e/c/1'/>"
        "</entry></feed>"
    )

    def test_it_parses_without_warning(self, recwarn):
        document = Document.from_html(self.ATOM, url="https://e/feed")
        assert [str(w.category.__name__) for w in recwarn] == []
        assert document.node is not None

    def test_an_entry_link_is_selectable_by_rel(self):
        document = Document.from_html(self.ATOM, url="https://e/feed")
        assert document.node is not None
        entry = document.node.select_one("entry")
        assert entry is not None
        link = entry.select_one('link[rel="alternate"]')
        assert link is not None
        assert link.get("href") == "https://e/c/1"


class TestExtractionDoesNotEditTheDocument:
    """`page` makes stages share one document, so an extraction must not rewrite it.

    Found on a live host: the synopsis pipe unwrapped and re-paragraphed the container its chapter
    list sat inside, so `toc.items` matched 77 rows before that extraction and none after, and the
    failure named the toc selector rather than the synopsis.
    """

    MARKUP = (
        '<div class="summary"><p>Blurb <span>here</span>.</p>'
        '<ul class="chapters"><li><a href="/c/1">One</a></li>'
        '<li><a href="/c/2">Two</a></li></ul></div>'
    )

    def rows(self, document):
        node = document.node
        assert node is not None
        return node.select("ul.chapters li a")

    def test_a_node_pipe_leaves_the_tree_alone(self):
        document = Document.from_html(self.MARKUP, url="https://e.test/n")
        assert len(self.rows(document)) == 2
        value = read(document, kind="synopsis", css=".summary")
        assert "Blurb" in str(value)
        assert len(self.rows(document)) == 2

    def test_it_holds_for_a_list_of_nodes(self):
        document = Document.from_html(self.MARKUP, url="https://e.test/n")
        read(document, all=True, css=".summary", pipe=[{"unwrap": ["span"]}, "text"])
        node = document.node
        assert node is not None and node.select_one(".summary span") is not None


class TestEmbeddedJson:
    PAGE = '<p>x</p><script id="s">var a = 1; window.S = {"n": {"t": "a } b"}, "g": [{"x": 1}, {"x": 2}]};</script>'

    def read(self, **fields):
        return extract(Extractor.model_validate(fields), Document.from_html(self.PAGE))

    def test_regex_marks_where_the_json_starts(self):
        assert self.read(regex=r"window\.S\s*=", json="n.t") == "a } b"

    def test_it_reads_inside_a_selected_element(self):
        assert self.read(css="#s", regex=r"window\.S\s*=", json="g.*.x") == ["1", "2"]

    def test_a_missing_marker_or_broken_json_yields_nothing(self):
        assert self.read(regex="nowhere", json="n") is None
        assert self.read(regex=r"var a", json="$") is None
