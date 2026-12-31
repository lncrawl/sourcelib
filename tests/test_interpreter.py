"""End to end: a resolved spec against a recorded site.

The assertions are what a reviewer actually checks per CONTRIBUTING — the chapter count, the
order, one body — plus the failure rules from section 10.2.
"""

import json

import pytest

from sourcelib.core.template import TemplateError
from sourcelib.engine.interpreter import CrawlError, Interpreter, Report, WrongAddress
from sourcelib.net.protocol import FetchError
from sourcelib.net.wrappers import MappingFetcher
from sourcelib.spec.model import SourceSpec

NOVEL_PAGE = """<html lang="en"><head>
  <meta property="og:title" content="Meta Title"/>
  <meta property="og:image" content="/og-cover.jpg"/>
  <meta property="og:description" content="A description from OpenGraph."/>
</head><body>
  <h1 class="title">Reborn as a Sword</h1>
  <figure><img data-src="/covers/real.jpg" src="/ph.gif"/></figure>
  <div class="author">Author: Ada, Grace</div>
  <div class="tags"><a>#Action</a><a>Drama</a><a>#Action</a></div>
  <div class="summary"><p>A blade awakens.</p><p>Then <em>everything</em> changed.</p></div>
  <ul class="list">
    <li class="vol">Volume One</li>
    <li class="ch"><a href="/c/1">Ch 1</a></li>
    <li class="ch"><a href="/c/2">Ch 2</a></li>
    <li class="vol">Volume Two</li>
    <li class="ch"><a href="/c/3">Ch 3</a></li>
  </ul>
</body></html>"""

CHAPTER = """<html><body>
  <div id="content">
    <div class="ads">BUY NOW</div>
    <p>Ch 1: The Gate</p>
    <p>He walked <span>slowly</span> onward.</p>
  </div>
</body></html>"""

SPEC = {
    "spec": 1,
    "base_url": "https://e.test/",
    "language": "fr",
    "novel": {
        "title": {"css": "h1.title"},
        "cover": {"css": "figure img", "attr": ["data-src", "src"]},
        "authors": {
            "css": "div.author",
            "pipe": [{"strip_prefix": "Author:"}, "trim", {"split": ","}, "trim"],
        },
        "tags": {"css": "div.tags a", "all": True, "pipe": [{"strip_prefix": "#"}, "trim"]},
        "synopsis": {"css": "div.summary"},
    },
    "toc": {
        "request": {"page": "novel"},
        "items": {
            "css": "li.ch",
            "fields": {"title": {"css": "a"}, "url": {"css": "a", "attr": "href"}},
        },
        "volumes": {"css": "li.vol", "fields": {"title": {}}},
    },
    "chapter": {
        "body": {
            "css": "#content",
            "pipe": [
                {"strip_css": [".ads"]},
                {"drop_leading": {"matches": r"^Ch \d+"}},
                {"unwrap": ["span"]},
                "paragraphs",
            ],
        }
    },
}


def spec(**overrides):
    return SourceSpec.model_validate({**SPEC, **overrides})


@pytest.fixture
def site():
    return MappingFetcher(
        {
            "https://e.test/novel/x": NOVEL_PAGE,
            "https://e.test/c/1": CHAPTER,
            "https://e.test/c/2": CHAPTER,
            "https://e.test/c/3": CHAPTER,
        }
    )


class TestReadNovel:
    def test_it_reads_every_declared_field(self, site):
        novel = Interpreter(spec(), site).read_novel("https://e.test/novel/x")
        assert novel.title == "Reborn as a Sword"
        assert novel.cover_url == "https://e.test/covers/real.jpg"
        assert novel.authors == ["Ada", "Grace"]
        assert novel.synopsis == "<p>A blade awakens.</p><p>Then <em>everything</em> changed.</p>"

    def test_a_declared_pipe_replaces_the_default_rather_than_extending_it(self, site):
        # SPEC declares a tags pipe, so the tags default's `unique` does not run and the
        # site's duplicate survives. Section 8.8: what runs is always visible in the file.
        novel = Interpreter(spec(), site).read_novel("https://e.test/novel/x")
        assert novel.tags == ["Action", "Drama", "Action"]

    def test_naming_the_default_steps_deduplicates(self, site):
        deduped = dict(SPEC["novel"])
        deduped["tags"] = {
            "css": "div.tags a",
            "all": True,
            "pipe": [{"strip_prefix": "#"}, "trim", "collapse_spaces", "drop_empty", "unique"],
        }
        novel = Interpreter(spec(novel=deduped), site).read_novel("https://e.test/novel/x")
        assert novel.tags == ["Action", "Drama"]

    def test_an_undeclared_tags_pipe_gets_the_dedupe_default(self, site):
        plain = dict(SPEC["novel"])
        plain["tags"] = {"css": "div.tags a", "all": True}
        novel = Interpreter(spec(novel=plain), site).read_novel("https://e.test/novel/x")
        assert novel.tags == ["#Action", "Drama"]

    def test_the_author_property_joins_for_the_crawler(self, site):
        novel = Interpreter(spec(), site).read_novel("https://e.test/novel/x")
        assert novel.author == "Ada, Grace"

    def test_manga_and_mtl_flags_carry_through(self, site):
        novel = Interpreter(spec(has_manga=True, has_mtl=True), site).read_novel(
            "https://e.test/novel/x"
        )
        assert novel.is_manga is True and novel.is_mtl is True

    def test_the_toc_reuses_the_novel_document(self, site):
        Interpreter(spec(), site).read_novel("https://e.test/novel/x")
        # page: novel means one fetch, not two.
        assert [url for _, url in site.calls] == ["https://e.test/novel/x"]


class TestMetadataFallback:
    def test_it_falls_back_to_opengraph(self, site):
        bare = spec(novel={"title": {"css": ".absent"}})
        novel = Interpreter(bare, site).read_novel("https://e.test/novel/x")
        assert novel.title == "Meta Title"

    def test_a_declared_field_wins_over_metadata(self, site):
        novel = Interpreter(spec(), site).read_novel("https://e.test/novel/x")
        assert novel.title == "Reborn as a Sword"

    def test_the_cover_and_synopsis_fall_back_too(self, site):
        bare = spec(novel={"title": {"css": "h1.title"}})
        novel = Interpreter(bare, site).read_novel("https://e.test/novel/x")
        assert novel.cover_url == "https://e.test/og-cover.jpg"
        assert "OpenGraph" in novel.synopsis


class TestJsonLdFallback:
    """Section 7.4: a value is text, an object that holds it, or a list of either."""

    def read(self, **data):
        page = (
            f'<script type="application/ld+json">{json.dumps(data)}</script><title>Tab Title</title>'
            '<ul><li class="ch"><a href="/c/1">Ch 1</a></li></ul>'
        )
        site = MappingFetcher({"https://e.test/label/x": page})
        return Interpreter(spec(novel=None), site).read_novel("https://e.test/label/x")

    @pytest.mark.parametrize(
        "image",
        [
            "/a.jpg",
            {"@type": "ImageObject", "url": "/a.jpg", "contentUrl": "/b.jpg"},
            {"@type": "ImageObject", "contentUrl": "https://e.test/a.jpg"},
            ["/a.jpg", "/b.jpg"],
            [{"@type": "ImageObject", "url": "/a.jpg"}, "/b.jpg"],
            [None, "", {"@id": "#logo"}, {"url": " "}, " /a.jpg "],
        ],
    )
    def test_a_cover_is_the_first_usable_address(self, image):
        assert self.read(image=image).cover_url == "https://e.test/a.jpg"

    @pytest.mark.parametrize(
        "image", [None, "", 7, True, {}, {"@id": "#logo"}, {"url": 7}, [], [7, {"@id": "#logo"}]]
    )
    def test_anything_else_is_no_cover(self, image):
        assert self.read(image=image).cover_url == ""

    @pytest.mark.parametrize(
        ("author", "names"),
        [
            ("Ada", ["Ada"]),
            ({"@type": "Person", "name": "Ada"}, ["Ada"]),
            ({"name": ["Ada", "Grace"]}, ["Ada", "Grace"]),
            ([{"name": "Ada"}, " Grace ", {"@id": "#x"}], ["Ada", "Grace"]),
            ({"name": {"@value": "Ada"}}, []),
            (7, []),
        ],
    )
    def test_authors_are_every_name(self, author, names):
        assert self.read(author=author).authors == names

    @pytest.mark.parametrize(
        ("name", "title"),
        [("A Tale", "A Tale"), (["A Tale", "Un conte"], "A Tale"), ({"@value": "X"}, "Tab Title")],
    )
    def test_a_title_that_is_not_text_falls_through_to_the_next(self, name, title):
        assert self.read(name=name).title == title

    @pytest.mark.parametrize(
        ("description", "synopsis"),
        [
            ("A blade.", "<p>A blade.</p>"),
            ({"@type": "TextObject", "text": "A blade."}, "<p>A blade.</p>"),
            (["A blade.", "Une lame."], "<p>A blade.</p>"),
            ({"@value": "A blade."}, ""),
        ],
    )
    def test_a_description_that_is_an_object_does_not_end_the_crawl(self, description, synopsis):
        assert self.read(description=description).synopsis == synopsis


class TestLanguage:
    def test_detection_beats_the_declared_default(self, site):
        # The spec says fr; the document says en. Section 7.4 puts detection strongest.
        novel = Interpreter(spec(), site).read_novel("https://e.test/novel/x")
        assert novel.language == "en"

    def test_the_spec_default_is_used_when_nothing_is_detected(self):
        fetcher = MappingFetcher(
            {
                "https://e.test/novel/x": NOVEL_PAGE.replace('<html lang="en">', "<html>"),
                "https://e.test/c/1": CHAPTER,
            }
        )
        novel = Interpreter(spec(), fetcher).read_novel("https://e.test/novel/x")
        assert novel.language == "fr"

    def test_only_the_primary_subtag_of_a_declared_language_is_kept(self):
        page = NOVEL_PAGE.replace('<html lang="en">', "<html>")
        novel = Interpreter(
            spec(novel={"title": {"css": "h1"}, "language": {"const": "pt-BR"}}),
            MappingFetcher({"https://e.test/novel/x": page}),
        ).read_novel("https://e.test/novel/x")
        assert novel.language == "pt"


class TestOptionalMetadata:
    def read(self, page, **stage):
        novel = {"title": {"css": "h1"}, **stage}
        page += '<ul><li class="ch"><a href="/c/1">Ch 1</a></li></ul>'
        site = MappingFetcher({"https://e.test/novel/x": page})
        interpreter = Interpreter(spec(novel=novel), site)
        return interpreter.read_novel("https://e.test/novel/x"), interpreter

    def test_they_are_read_and_tidied(self):
        novel, _ = self.read(
            "<h1>A Tale</h1><b>Status: Completed (1 200)</b>"
            "<i>a tale / 物語 / Une histoire / 物語</i><u>Ann</u><u>Ben</u>",
            status={"css": "b"},
            alt_titles={"css": "i", "pipe": [{"split": "/"}, "trim", "unique"]},
            translators={"css": "u", "all": True},
        )
        assert novel.status == "completed"
        assert novel.alt_titles == ["物語", "Une histoire"]
        assert novel.translators == ["Ann", "Ben"]

    def test_a_site_without_them_is_not_warned_about(self):
        novel, interpreter = self.read("<h1>A Tale</h1>", status={"css": "b"})
        assert (novel.status, novel.alt_titles, novel.translators) == (None, [], [])
        assert not any("status" in warning for warning in interpreter.report.warnings)


class TestTableOfContents:
    def test_chapters_are_numbered_from_one_in_order(self, site):
        novel = Interpreter(spec(), site).read_novel("https://e.test/novel/x")
        assert [c.id for c in novel.chapters] == [1, 2, 3]
        assert [c.title for c in novel.chapters] == ["Ch 1", "Ch 2", "Ch 3"]

    def test_urls_are_absolute(self, site):
        novel = Interpreter(spec(), site).read_novel("https://e.test/novel/x")
        assert novel.chapters[0].url == "https://e.test/c/1"

    def test_interleaved_headings_partition_the_chapters(self, site):
        novel = Interpreter(spec(), site).read_novel("https://e.test/novel/x")
        assert [c.volume for c in novel.chapters] == [1, 1, 2]
        assert [(v.id, v.title) for v in novel.volumes] == [(1, "Volume One"), (2, "Volume Two")]

    def test_a_volume_heading_without_a_title_is_skipped(self):
        page = NOVEL_PAGE.replace("Volume Two", " ")
        novel = Interpreter(spec(), MappingFetcher({"https://e.test/novel/x": page})).read_novel(
            "https://e.test/novel/x"
        )
        assert [(v.id, v.title) for v in novel.volumes] == [(1, "Volume One")]
        assert [c.volume for c in novel.chapters] == [1, 1, 1]

    def test_without_declared_volumes_chapters_group_by_size(self, site):
        no_volumes = dict(SPEC["toc"])
        no_volumes.pop("volumes")
        novel = Interpreter(spec(toc=no_volumes, chapters_per_volume=2), site).read_novel(
            "https://e.test/novel/x"
        )
        assert [c.volume for c in novel.chapters] == [1, 1, 2]

    def test_volumes_by_size_count_from_the_first_chapter_of_a_reversed_list(self, site):
        toc = {
            "request": SPEC["toc"]["request"],
            "items": {**SPEC["toc"]["items"], "reverse": True},
        }
        novel = Interpreter(spec(toc=toc, chapters_per_volume=2), site).read_novel(
            "https://e.test/novel/x"
        )
        assert [(c.title, c.volume) for c in novel.chapters] == [
            ("Ch 3", 1),
            ("Ch 2", 1),
            ("Ch 1", 2),
        ]

    def test_headings_of_a_reversed_list_are_numbered_from_the_first_chapter(self, site):
        toc = {**SPEC["toc"], "items": {**SPEC["toc"]["items"], "reverse": True}}
        novel = Interpreter(spec(toc=toc), site).read_novel("https://e.test/novel/x")
        assert [(c.title, c.volume) for c in novel.chapters] == [
            ("Ch 3", 1),
            ("Ch 2", 2),
            ("Ch 1", 2),
        ]
        assert [(v.id, v.title) for v in novel.volumes] == [(1, "Volume Two"), (2, "Volume One")]

    def test_most_sources_declare_nothing_and_get_one_volume(self, site):
        no_volumes = dict(SPEC["toc"])
        no_volumes.pop("volumes")
        novel = Interpreter(spec(toc=no_volumes), site).read_novel("https://e.test/novel/x")
        assert [v.id for v in novel.volumes] == [1]

    def test_extra_row_fields_reach_the_chapter(self, site):
        toc = {
            "request": {"page": "novel"},
            "items": {
                "css": "li.ch",
                "fields": {
                    "title": {"css": "a"},
                    "url": {"css": "a", "attr": "href"},
                    "cid": {
                        "css": "a",
                        "attr": "href",
                        "pipe": [{"regex": {"pattern": r"/c/(\d+)"}}],
                    },
                },
            },
        }
        novel = Interpreter(spec(toc=toc), site).read_novel("https://e.test/novel/x")
        assert novel.chapters[0].extras["cid"] == "1"
        # And it is readable as {chapter.cid} when building the chapter's own request.
        assert novel.chapters[0].context()["cid"] == "1"


class TestDownloadChapter:
    def test_the_body_is_cleaned_by_its_pipe(self, site):
        interpreter = Interpreter(spec(), site)
        novel = interpreter.read_novel("https://e.test/novel/x")
        chapter = interpreter.download_chapter(novel, novel.chapters[0])
        assert chapter.body == "<p>He walked slowly onward.</p>"
        assert chapter.success is True

    def test_the_duplicated_heading_is_dropped(self, site):
        interpreter = Interpreter(spec(), site)
        novel = interpreter.read_novel("https://e.test/novel/x")
        chapter = interpreter.download_chapter(novel, novel.chapters[0])
        assert chapter.body is not None and "Ch 1: The Gate" not in chapter.body

    def test_advertising_is_stripped(self, site):
        interpreter = Interpreter(spec(), site)
        novel = interpreter.read_novel("https://e.test/novel/x")
        chapter = interpreter.download_chapter(novel, novel.chapters[0])
        assert chapter.body is not None and "BUY NOW" not in chapter.body

    def test_a_url_template_builds_the_chapter_address(self):
        fetcher = MappingFetcher(
            {"https://e.test/novel/x": NOVEL_PAGE, "https://e.test/read/1": CHAPTER}
        )
        toc = {
            "request": {"page": "novel"},
            "items": {
                "css": "li.ch",
                "fields": {
                    "title": {"css": "a"},
                    "url": {"css": "a", "attr": "href"},
                    "cid": {
                        "css": "a",
                        "attr": "href",
                        "pipe": [{"regex": {"pattern": r"/c/(\d+)"}}],
                    },
                },
            },
        }
        chapter_stage = {**SPEC["chapter"], "url": "{origin}/read/{chapter.cid}"}
        interpreter = Interpreter(spec(toc=toc, chapter=chapter_stage), fetcher)
        novel = interpreter.read_novel("https://e.test/novel/x")
        interpreter.download_chapter(novel, novel.chapters[0])
        assert ("GET", "https://e.test/read/1") in fetcher.calls

    def test_an_address_read_off_a_page_is_not_a_template(self):
        """A site's own braces are content, not a placeholder.

        lnmtl renders its chapter table client-side and serves the unrendered
        `{{ chapter.site_url }}` as the href. Passing that through the URL renderer failed the
        crawl naming a placeholder nobody wrote.
        """
        listing = NOVEL_PAGE.replace('href="/c/1"', 'href="/c/{{ chapter.site_url }}"')
        fetcher = MappingFetcher(
            {
                "https://e.test/novel/x": listing,
                "https://e.test/c/{{ chapter.site_url }}": CHAPTER,
            }
        )
        interpreter = Interpreter(spec(), fetcher)
        novel = interpreter.read_novel("https://e.test/novel/x")
        chapter = interpreter.download_chapter(novel, novel.chapters[0])
        assert ("GET", "https://e.test/c/{{ chapter.site_url }}") in fetcher.calls
        assert "He walked" in (chapter.body or "")


class TestFailureRules:
    """Section 4.4: uneven on purpose."""

    def test_a_missing_title_is_an_error(self, site):
        bare = {
            "spec": 1,
            "base_url": "https://e.test/",
            "novel": {"title": {"css": ".absent"}},
            "toc": SPEC["toc"],
            "chapter": SPEC["chapter"],
        }
        stripped = NOVEL_PAGE.replace('<meta property="og:title" content="Meta Title"/>', "")
        stripped = stripped.replace("<title>", "").replace("</title>", "")
        fetcher = MappingFetcher({"https://e.test/novel/x": stripped})
        with pytest.raises(CrawlError) as caught:
            Interpreter(SourceSpec.model_validate(bare), fetcher).read_novel(
                "https://e.test/novel/x"
            )
        assert caught.value.field == "novel.title"

    def test_an_empty_chapter_list_is_an_error(self):
        fetcher = MappingFetcher(
            {"https://e.test/novel/x": "<html><body><h1 class='title'>T</h1></body></html>"}
        )
        with pytest.raises(CrawlError) as caught:
            Interpreter(spec(), fetcher).read_novel("https://e.test/novel/x")
        assert caught.value.field == "toc.items"

    def test_missing_optional_fields_are_warnings_not_errors(self):
        page = """<html><body><h1 class="title">T</h1>
          <ul class="list"><li class="ch"><a href="/c/1">Ch 1</a></li></ul>
        </body></html>"""
        fetcher = MappingFetcher({"https://e.test/novel/x": page})
        report = Report()
        novel = Interpreter(spec(), fetcher, report).read_novel("https://e.test/novel/x")
        # Real pages omit these often enough that failing would reject working sources.
        assert novel.title == "T"
        assert any("cover" in w for w in report.warnings)
        assert any("tags" in w for w in report.warnings)

    def test_an_empty_body_is_an_error_naming_the_field(self, site):
        interpreter = Interpreter(spec(chapter={"body": {"css": ".absent"}}), site)
        novel = interpreter.read_novel("https://e.test/novel/x")
        with pytest.raises(CrawlError) as caught:
            interpreter.download_chapter(novel, novel.chapters[0])
        assert caught.value.field == "chapter.body"


class TestReport:
    def test_skipped_rows_are_counted(self, site):
        toc = {
            "request": {"page": "novel"},
            "items": {
                "css": "li",  # matches the volume headings too
                "fields": {
                    "title": {"css": "a"},
                    "url": {"css": "a", "attr": "href"},
                },
            },
        }
        report = Report()
        novel = Interpreter(spec(toc=toc), site, report).read_novel("https://e.test/novel/x")
        assert len(novel.chapters) == 3
        # The two heading rows have no url, so they were dropped rather than emitted.
        assert report.skipped["toc"] == 2


class TestSearch:
    def test_a_source_without_a_search_stage_returns_nothing(self, site):
        assert Interpreter(spec(), site).search("anything") == []

    def test_results_carry_title_url_and_info(self):
        results_page = """<html><body><ul>
          <li class="row"><a href="/n/1" title="One">One</a><span class="i">12 ch</span></li>
          <li class="row"><a href="/n/2" title="Two">Two</a><span class="i">30 ch</span></li>
        </ul></body></html>"""
        fetcher = MappingFetcher({"https://e.test/search?q=sword": results_page})
        search = {
            "request": {"get": "{origin}/search?q={query|plus}"},
            "css": "li.row",
            "fields": {
                "title": {"css": "a", "attr": "title"},
                "url": {"css": "a", "attr": "href"},
                "info": {"css": "span.i"},
            },
        }
        results = Interpreter(spec(search=search), fetcher).search("sword")
        assert [(r.title, r.url, r.info) for r in results] == [
            ("One", "https://e.test/n/1", "12 ch"),
            ("Two", "https://e.test/n/2", "30 ch"),
        ]


class TestTocFromAlternatives:
    """`from` means "until one yields items", so the toc has to supply the predicate.

    Without it the first alternative that merely fetched won, which made the fallback list
    decorative: a Madara host whose ajax endpoint answers 200 with an empty body would have
    reported zero chapters instead of falling through to the page that has them.
    """

    def test_an_alternative_that_fetches_but_holds_no_rows_loses(self, site):
        site.pages["https://e.test/ajax"] = "<html><body><ul></ul></body></html>"
        interpreter = Interpreter(
            spec(
                toc={
                    "request": {"from": [{"get": "{origin}/ajax"}, {"page": "novel"}]},
                    "items": {
                        "css": "li.ch",
                        "fields": {"title": {"css": "a"}, "url": {"css": "a", "attr": "href"}},
                    },
                }
            ),
            site,
        )
        novel = interpreter.read_novel("https://e.test/novel/x")
        assert [c.title for c in novel.chapters] == ["Ch 1", "Ch 2", "Ch 3"]


class TestWhyAStageCameOutEmpty:
    """An alternative that was refused is the reason when the one used in its place has nothing.

    A theme keeps its chapter list behind an endpoint, and its novel page always answers. A refusal
    of the endpoint then read as "matched no chapters", which looks like a broken spec.
    """

    ROWS = {"css": "li.none", "fields": {"title": {}, "url": {"css": "a", "attr": "href"}}}

    def cause_of(self, run):
        with pytest.raises(CrawlError) as caught:
            run()
        return caught.value.__cause__

    def test_the_chapter_list(self, site):
        request = {"from": [{"page": "novel"}, {"get": "{origin}/ajax"}]}
        interpreter = Interpreter(spec(toc={"request": request, "items": self.ROWS}), site)
        cause = self.cause_of(lambda: interpreter.read_novel("https://e.test/novel/x"))
        assert isinstance(cause, ExceptionGroup)
        assert ["https://e.test/ajax" in str(each) for each in cause.exceptions] == [True]

    def test_a_chapter(self, site):
        site.pages["https://e.test/print"] = "<html><body></body></html>"
        request = {"from": [{"get": "{origin}/gone"}, {"get": "{origin}/print"}]}
        chapter = {"request": request, "body": {"css": "#content"}}
        interpreter = Interpreter(spec(chapter=chapter), site)
        novel = interpreter.read_novel("https://e.test/novel/x")
        cause = self.cause_of(lambda: interpreter.download_chapter(novel, novel.chapters[0]))
        assert isinstance(cause, ExceptionGroup)
        assert ["https://e.test/gone" in str(each) for each in cause.exceptions] == [True]

    def test_the_title(self, site):
        site.pages["https://e.test/blank"] = "<html><body></body></html>"
        request = {"from": [{"get": "{origin}/gone"}, {"get": "{origin}/blank"}]}
        interpreter = Interpreter(spec(novel={"request": request, "title": {"css": "h1"}}), site)
        cause = self.cause_of(lambda: interpreter.read_novel("https://e.test/novel/x"))
        assert isinstance(cause, ExceptionGroup)

    def test_nothing_was_refused(self, site):
        interpreter = Interpreter(
            spec(toc={"request": {"page": "novel"}, "items": self.ROWS}), site
        )
        assert self.cause_of(lambda: interpreter.read_novel("https://e.test/novel/x")) is None


class TestTheAddressOfAChapter:
    """Given for a novel's, it lacks the id that the source reads from one.

    The page itself has a title, so the crawl went on to the chapter list and ended with
    `{vars.book_id} has no value in this context`.
    """

    BOOK_ID = {"on": "url", "regex": r"/novel/(\w+)"}
    ITEMS = {"css": "li.ch", "fields": {"title": {}, "url": {"css": "a", "attr": "href"}}}
    LIST = {"get": "{origin}/api/{vars.book_id}"}

    def read(self, site, url, request, **variables):
        site.pages["https://e.test/c/1"] = "<title>Reborn as a Sword, chapter 1</title>"
        given = {"book_id": self.BOOK_ID, **variables}
        toc = {"request": request, "items": self.ITEMS}
        return Interpreter(spec(vars=given, toc=toc), site).read_novel(url)

    @pytest.mark.parametrize(
        "request_",
        [
            LIST,
            {"from": [LIST, {"get": "{origin}/list/{vars.book_id}"}]},
            {"page": "novel", "paginate": {"last": 2, "url": "{origin}/{vars.book_id}/{page}"}},
        ],
        ids=["the list", "every alternative", "a later page"],
    )
    def test_the_address_is_named_and_not_the_template(self, site, request_):
        with pytest.raises(WrongAddress, match="may be the address of a chapter") as caught:
            self.read(site, "https://e.test/c/1", request_)
        assert caught.value.field == "vars.book_id"
        assert isinstance(caught.value, CrawlError) and caught.value.__cause__ is not None

    def test_the_address_of_the_novel_is_read(self, site):
        site.pages["https://e.test/api/x"] = NOVEL_PAGE
        assert len(self.read(site, "https://e.test/novel/x", self.LIST).chapters) == 3

    def test_a_value_that_the_page_lacks_is_not_blamed_on_the_address(self, site):
        request = {"get": "{origin}/api/{vars.key}"}
        with pytest.raises(TemplateError, match="vars.key"):
            self.read(site, "https://e.test/novel/x", request, key={"css": "#key"})

    def test_an_alternative_that_failed_otherwise_keeps_its_reason(self, site):
        request = {"from": [self.LIST, {"get": "{origin}/gone"}]}
        with pytest.raises(FetchError, match="gone"):
            self.read(site, "https://e.test/c/1", request)
