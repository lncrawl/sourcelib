"""Reading a site that no spec describes."""

import pytest

from sourcelib.core.document import Document
from sourcelib.engine.guess import VERDICT, Guesser, find_body, find_chapters
from sourcelib.models import Chapter, Novel
from sourcelib.net.protocol import Fetched, FetchError
from sourcelib.net.wrappers import MappingFetcher

NOVEL = "https://e.test/novel/one"


def links(*pairs, tag="li"):
    return "".join(f'<{tag}><a href="{url}">{title}</a></{tag}>' for url, title in pairs)


def chapters(*numbers):
    return links(*((f"/novel/one/chapter-{n}", f"Chapter {n}") for n in numbers))


def page(body, head=""):
    return f"<html><head>{head}</head><body>{body}</body></html>"


def found(body, url=NOVEL):
    return find_chapters(Document.from_html(page(body), url=url), url)


def prose(count=6):
    return "".join(f"<p>{n} " + "word " * 40 + "</p>" for n in range(count))


class TestTheChapterList:
    def test_it_is_read_in_the_order_of_its_numbers(self):
        verdict = found(f"<ul class='chapters'>{chapters(3, 1, 5, 2, 4)}</ul>")
        assert [title for title, _ in verdict.chapters] == [f"Chapter {n}" for n in range(1, 6)]
        assert verdict.chapters[0][1] == "https://e.test/novel/one/chapter-1"
        assert (verdict.complete, verdict.confidence) == (True, "high")

    def test_a_list_without_numbers_keeps_the_order_of_the_page(self):
        names = ["Dawn", "Noon", "Dusk"]
        verdict = found(f"<ul>{links(*((f'/novel/one/{n.lower()}', n) for n in names))}</ul>")
        assert [title for title, _ in verdict.chapters] == names

    def test_genres_and_other_novels_are_not_chapters(self):
        genres = links(*((f"/genre/kind-{n}", f"Kind {n}") for n in range(40)), tag="span")
        others = links(*((f"/novel/other-{c}", f"Novel {c}") for c in "abcdefghijklmn"), tag="div")
        verdict = found(f"<div>{genres}</div><aside>{others}</aside><ul>{chapters(1, 2, 3)}</ul>")
        assert [title for title, _ in verdict.chapters] == ["Chapter 1", "Chapter 2", "Chapter 3"]

    def test_the_chapters_of_another_novel_in_the_same_list_are_kept_apart(self):
        other = links(*((f"/novel/two/chapter-{n}", f"Two {n}") for n in range(1, 6)))
        verdict = found(f"<ul>{other}{chapters(1, 2, 3, 4, 5)}</ul>")
        assert len(verdict.chapters) == 5
        assert all("/one/" in url for _, url in verdict.chapters)

    def test_buttons_and_links_to_the_page_itself_are_not_chapters(self):
        buttons = links(
            ("#top", "Skip"), (NOVEL + "?share=x", "Send"), ("/novel/one/1", "Read now")
        )
        verdict = found(f"<ul>{buttons}</ul>")
        assert verdict.chapters == []
        assert verdict.confidence == "low"

    def test_an_address_that_cannot_be_read_is_passed_over(self):
        verdict = found(f"<ul>{links(('http://[broken', 'Odd'))}{chapters(1, 2)}</ul>")
        assert len(verdict.chapters) == 2


class TestWhatIsMissing:
    @pytest.mark.parametrize(
        ("body", "says"),
        [
            (f"<ul>{chapters(1, 2, 3, 57)}</ul>", "numbers reach 57 but only 4 links were found"),
            (f"<ul>{chapters(1, 2, 4)}</ul>", "the numbering has gaps"),
            (f"<ul>{chapters(1, 2, 3)}</ul><button>Show 54 more</button>", "Show 54 more"),
            (f"<ul>{chapters(1, 2, 3)}</ul><a href='?page=2'>2</a>", "more pages"),
        ],
    )
    def test_a_list_that_may_be_cut_off_says_so(self, body, says):
        verdict = found(body)
        assert not verdict.complete
        assert verdict.confidence != "high"
        assert says in verdict.summary()


class TestTheBody:
    def test_it_is_the_densest_run_of_prose(self):
        comments = "".join("<p>nice</p>" for _ in range(30))
        document = Document.from_html(
            page(f"<div id='c'>{comments}</div><div id='text'>{prose()}</div>")
        )
        body = find_body(document)
        assert body is not None
        assert body["id"] == "text"

    def test_lines_that_only_breaks_part_are_read_as_well(self):
        text = "<br>".join("word " * 30 for _ in range(8))
        body = find_body(Document.from_html(page(f"<div id='text'>{text}</div>")))
        assert body is not None
        assert body["id"] == "text"

    @pytest.mark.parametrize(
        "body",
        [
            "<div><p>Log in</p><p>to read</p><p>this</p></div>",
            f"<div class='sidebar'>{prose()}</div>",
            "<div>" + "<p><a href='/x'>" + "word " * 60 + "</a></p>" * 5 + "</div>",
        ],
        ids=["a notice", "a sidebar", "links"],
    )
    def test_what_is_no_chapter_is_not_taken_for_one(self, body):
        assert find_body(Document.from_html(page(body))) is None


class Browser(MappingFetcher):
    """A site whose pages are empty until a browser opens them."""

    def __init__(self, pages, rendered, error: type[Exception] = FetchError):
        super().__init__(pages)
        self.rendered = rendered
        self.error = error
        self.cancelled = ()
        self.waits = []

    def render(self, url, *, wait_for=None):
        self.waits.append(wait_for)
        if wait_for not in self.rendered:
            raise self.error("it never appeared")
        return Fetched(url, self.rendered[wait_for])


class TestGuesser:
    HEAD = (
        "<meta property='og:title' content='One'><meta property='og:image' content='/one.jpg'>"
        "<meta name='description' content='About one'>"
    )

    def test_it_reads_a_novel(self):
        body = f"<h1>Not this</h1><a href='/author/a'>Some One</a><ul>{chapters(1, 2, 3)}</ul>"
        novel = Guesser(MappingFetcher({NOVEL: page(body, self.HEAD)})).read_novel(NOVEL)
        assert (novel.title, novel.author) == ("One", "Some One")
        assert novel.cover_url == "https://e.test/one.jpg"
        assert novel.synopsis == "<p>About one</p>"
        assert [(c.id, c.title) for c in novel.chapters] == [
            (1, "Chapter 1"),
            (2, "Chapter 2"),
            (3, "Chapter 3"),
        ]
        assert novel.extras[VERDICT].startswith("3 chapters, medium confidence")

    def test_a_page_that_says_nothing_leaves_everything_empty(self):
        novel = Guesser(MappingFetcher({NOVEL: ""})).read_novel(NOVEL)
        assert (novel.title, novel.authors, novel.chapters) == ("", [], [])
        assert "no chapter-shaped links" in novel.extras[VERDICT]

    def test_it_reads_a_chapter(self):
        url = NOVEL + "/chapter-1"
        text = (
            "<div><h2>Chapter 1</h2><script>x()</script><p>One <a href='/x'>two</a></p>"
            f"<p><img src='/wait.gif' data-src='/a.png'></p>{prose()}<div class='ads'>Buy</div></div>"
        )
        chapter = Chapter(id=1, url=url)
        Guesser(MappingFetcher({url: page(text)})).download_chapter(Novel(url=NOVEL), chapter)
        assert chapter.success
        assert chapter.body is not None
        assert chapter.body.startswith('<p>Chapter 1</p><p>One two</p><p><img src="/a.png"/></p>')
        assert "x()" not in chapter.body
        assert "Buy" not in chapter.body

    def test_a_mark_hidden_in_the_text_is_left_out(self):
        url = NOVEL + "/chapter-1"
        text = f"<div><p>Fang\u200b\u200c\u200b stopped</p>{prose()}</div>"
        chapter = Guesser(MappingFetcher({url: page(text)})).download_chapter(
            Novel(url=NOVEL), Chapter(id=1, url=url)
        )
        assert chapter.body is not None
        assert chapter.body.startswith("<p>Fang stopped</p>")

    def test_the_fields_of_a_form_are_left_out(self):
        url = NOVEL + "/chapter-1"
        fields = "<fieldset><div>Email</div><input name='email'></fieldset>"
        chapter = Guesser(
            MappingFetcher({url: page(f"<div>{fields}{prose()}</div>")})
        ).download_chapter(Novel(url=NOVEL), Chapter(id=1, url=url))
        assert chapter.body is not None
        assert "Email" not in chapter.body

    def test_a_chapter_without_text_is_left_empty(self):
        url = NOVEL + "/chapter-1"
        chapter = Chapter(id=1, url=url)
        Guesser(MappingFetcher({url: page("<p>Locked</p>")})).download_chapter(
            Novel(url=NOVEL), chapter
        )
        assert (chapter.success, chapter.body) == (False, None)

    def test_an_empty_shell_is_opened_in_a_browser(self):
        full = page(f"<h1>One</h1><ul>{chapters(1, 2, 3)}</ul>")
        site = Browser({NOVEL: page("<div id='app'></div>")}, {"main a[href]": full})
        novel = Guesser(site).read_novel(NOVEL)
        assert (novel.title, len(novel.chapters)) == ("One", 3)
        assert site.waits == ["a[href*='chapter']", "main a[href]"]

    def test_the_text_of_a_chapter_is_waited_for_too(self):
        url = NOVEL + "/chapter-1"
        site = Browser({url: page("")}, {"main p": page(f"<main>{prose()}</main>")})
        chapter = Guesser(site).download_chapter(Novel(url=NOVEL), Chapter(id=1, url=url))
        assert chapter.success

    def test_a_page_with_a_list_is_not_opened_in_a_browser(self):
        site = Browser({NOVEL: page(f"<ul>{chapters(1, 2)}</ul>")}, {})
        Guesser(site).read_novel(NOVEL)
        assert site.waits == []

    def test_a_crawl_that_is_cancelled_ends_there(self):
        class Stopped(Exception):
            pass

        site = Browser({NOVEL: page("")}, {}, error=Stopped)
        site.cancelled = (Stopped,)  # type: ignore[assignment]
        with pytest.raises(Stopped):
            Guesser(site).read_novel(NOVEL)
        assert len(site.waits) == 1
