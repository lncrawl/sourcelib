"""`sourcelib new`: finding the base that reads a site from nothing but a link."""

import json
from threading import Barrier, Thread

import pytest
from click.testing import CliRunner

from sourcelib.cli import sourcelib
from sourcelib.core.document import Document
from sourcelib.net.protocol import Fetched, FetchError
from sourcelib.net.wrappers import MappingFetcher
from sourcelib.repository import Repository
from sourcelib.tools.draft import SharingFetcher, blank, draft, novel_links
from sourcelib.tools.render import format_draft


def base(rows, body):
    return (
        "spec: 1\n"
        "novel: { title: { css: h1 } }\n"
        f"toc: {{ request: {{ page: novel }}, items: {{ css: '{rows}', "
        "fields: { title: {}, url: { attr: href } } } }\n"
        f"chapter: {{ body: {{ css: '{body}' }} }}\n"
    )


def words(seed):
    return f"<p>{seed} " + "word " * 200 + "</p>"


CHAPTERS = "".join(f'<li><a href="/novel/one/{n}/">Chapter {n}</a></li>' for n in range(1, 6))
NOVEL = f"<h1>One</h1><ul class='list'>{CHAPTERS}</ul><nav><a href='/about/'>About</a></nav>"
PAGES = {
    "https://e.test/novel/one/": NOVEL,
    "https://e.test/about/": "<div id='text'>About us</div>",
    **{f"https://e.test/novel/one/{n}/": f"<div id='text'>{words(n)}</div>" for n in range(1, 6)},
}


@pytest.fixture
def repo(tmp_path):
    for folder in ("specs", "base", "disabled"):
        (tmp_path / folder).mkdir()
    bases = {
        "right": base("ul.list a", "#text"),
        # Finds more rows, but one of them is not a chapter.
        "greedy": base("a", "#text"),
        # Finds the chapters and cannot read them.
        "blind": base("ul.list a", "#elsewhere"),
        "other": base("div.rows a", "#text"),
    }
    for name, text in bases.items():
        (tmp_path / "base" / f"{name}.yaml").write_text(text, encoding="utf-8")
    return tmp_path


class TestDraft:
    def test_it_picks_the_base_that_reads_the_chapters(self, repo):
        result = draft("https://e.test/novel/one/", MappingFetcher(PAGES), repo)
        assert result.ok
        assert result.base == "right"
        assert result.host == "e.test"
        assert result.text == "spec: 1\nextends: base/right.yaml\nbase_url: https://e.test/\n"

    def test_the_text_it_writes_is_a_spec(self, repo):
        result = draft("https://e.test/novel/one/", MappingFetcher(PAGES), repo)
        assert Repository(repo).problems(repo / "specs" / "e.test.yaml", result.text) == []

    def test_a_tie_goes_to_the_base_in_wider_use(self, repo):
        (repo / "base" / "a-copy.yaml").write_text(base("ul.list a", "#text"), encoding="utf-8")
        (repo / "specs" / "known.test.yaml").write_text(
            "spec: 1\nextends: base/right.yaml\nbase_url: https://known.test/\n", encoding="utf-8"
        )
        assert draft("https://e.test/novel/one/", MappingFetcher(PAGES), repo).base == "right"

    def test_a_tie_goes_to_the_base_that_asks_only_the_site(self, repo):
        elsewhere = base("ul.list a", "#text").replace(
            "page: novel", "get: 'https://central.test/list'"
        )
        (repo / "base" / "a-central.yaml").write_text(elsewhere, encoding="utf-8")
        absolute = NOVEL.replace("href='/", "href='https://e.test/").replace(
            'href="/', 'href="https://e.test/'
        )
        pages = {**PAGES, "https://central.test/list": absolute}
        result = draft("https://e.test/novel/one/", MappingFetcher(pages), repo)
        assert result.base == "right"
        central = next(a for a in result.attempts if a.base == "a-central")
        assert central.outside
        assert central.ok

    def test_one_short_chapter_does_not_rule_a_base_out(self, repo):
        (repo / "base" / "greedy.yaml").unlink()
        pages = {**PAGES, "https://e.test/novel/one/5/": "<div id='text'>Locked</div>"}
        result = draft("https://e.test/novel/one/", MappingFetcher(pages), repo)
        assert result.base == "right"
        assert (result.attempts[0].readable, result.attempts[0].sampled) == (2, 3)

    def test_a_browser_is_opened_only_when_nothing_else_reads_the_site(self, repo):
        rendering = base("ul.list a", "#text").replace(
            "page: novel", "get: '{novel_url}', render: true"
        )
        (repo / "base" / "a-rendering.yaml").write_text(rendering, encoding="utf-8")
        site = MappingFetcher(PAGES)
        assert draft("https://e.test/novel/one/", site, repo).base == "right"
        assert "RENDER" not in [method for method, _ in site.calls]

        for name in ("right", "greedy", "blind", "other"):
            (repo / "base" / f"{name}.yaml").unlink()
        assert draft("https://e.test/novel/one/", site, repo).base == "a-rendering"
        assert "RENDER" in [method for method, _ in site.calls]

    def test_the_same_notice_for_every_chapter_is_not_a_chapter(self, repo):
        locked = {url: f"<div id='text'>{words('Log in')}</div>" for url in PAGES if "one/" in url}
        pages = {**PAGES, **locked, "https://e.test/novel/one/": NOVEL}
        result = draft("https://e.test/novel/one/", MappingFetcher(pages), repo)
        assert not result.ok

    def test_chapters_that_open_with_the_same_credits_are_chapters(self, repo):
        credits = "Translator: Someone. " * 20
        pages = {
            **PAGES,
            **{
                f"https://e.test/novel/one/{n}/": f"<div id='text'>{credits}{'word ' * 100 * n}</div>"
                for n in range(1, 6)
            },
        }
        assert draft("https://e.test/novel/one/", MappingFetcher(pages), repo).base == "right"

    def test_nothing_matching_still_gives_a_document_to_start_from(self, repo):
        pages = {"https://e.test/novel/one/": "<h1>One</h1>"}
        result = draft("https://e.test/novel/one/", MappingFetcher(pages), repo)
        assert not result.ok
        assert result.base is None
        spec = Repository(repo).raw(repo / "specs" / "e.test.yaml", result.text)
        assert spec["base_url"] == "https://e.test/"
        assert "No base reads this site" in format_draft(result)

    def test_it_follows_a_site_that_moved(self, repo):
        moved = {
            url: Fetched(url.replace("old.test", "www.e.test"), text)
            for url, text in (
                (u.replace("e.test", host), t)
                for u, t in PAGES.items()
                for host in ("old.test", "www.e.test")
            )
        }
        result = draft("https://old.test/novel/one/", MappingFetcher(moved), repo)
        assert result.host == "e.test"
        assert "base_url: https://www.e.test/" in result.text

    def test_a_front_page_leads_to_a_novel(self, repo):
        pages = {**PAGES, "https://e.test/": "<a href='/novel/one/'>One</a>"}
        result = draft("https://e.test/", MappingFetcher(pages), repo)
        assert result.url == "https://e.test/novel/one/"
        assert result.base == "right"

    def test_a_front_page_without_novels_says_what_to_do(self, repo):
        result = draft("https://e.test/", MappingFetcher({"https://e.test/": "<p>Hi</p>"}), repo)
        assert "Give a novel's address instead" in format_draft(result)

    def test_an_unreachable_page_is_raised(self, repo):
        with pytest.raises(FetchError):
            draft("https://e.test/novel/one/", MappingFetcher({}), repo)

    def test_the_result_is_json(self, repo):
        result = draft("https://e.test/novel/one/", MappingFetcher(PAGES), repo)
        data = json.loads(json.dumps(result.to_dict()))
        assert data["ok"] is True
        assert data["attempts"][0]["base"] == "right"


def test_a_blank_document_needs_only_an_address():
    assert "base_url: https://e.test/\n" in blank("https://e.test/novel/one/?page=2")


class TestNovelLinks:
    def test_it_keeps_novels_on_the_same_site(self):
        page = Document.from_html(
            "<a href='/novel/a/'>A</a><a href='/novel/a/?x=1'>A</a><a href='/novel/a/chapter-1/'>1</a>"
            "<a href='/category/b'>B</a><a href='https://x.test/novel/c/'>C</a><a href='/about/'>D</a>",
            url="https://www.e.test/",
        )
        assert novel_links(page) == ["https://www.e.test/novel/a/", "https://www.e.test/category/b"]


class TestSharingFetcher:
    def test_one_request_however_many_ask_at_once(self):
        inner = MappingFetcher({"https://e.test/": "x"})
        shared, start, got = SharingFetcher(inner), Barrier(8), []

        def ask():
            start.wait()
            got.append(shared.fetch("GET", "https://e.test/").text)

        threads = [Thread(target=ask) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert got == ["x"] * 8
        assert len(inner.calls) == 1

    def test_a_failure_is_remembered(self):
        inner = MappingFetcher({})
        shared = SharingFetcher(inner)
        for _ in range(3):
            with pytest.raises(FetchError):
                shared.fetch("GET", "https://e.test/")
        assert len(inner.calls) == 1

    def test_a_different_form_is_a_different_request(self):
        inner = MappingFetcher({"https://e.test/": "x"})
        shared = SharingFetcher(inner)
        shared.fetch("POST", "https://e.test/", form={"id": 1})
        shared.fetch("POST", "https://e.test/", form={"id": 2})
        assert len(inner.calls) == 2


class TestCommand:
    @pytest.fixture
    def run(self, repo, monkeypatch):
        class Stub(MappingFetcher):
            def __init__(self, **_):
                super().__init__(PAGES)

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return None

        monkeypatch.setattr("sourcelib.net.scraper.ScraperFetcher", Stub)

        def invoke(*args):
            return CliRunner().invoke(
                sourcelib, ["-C", str(repo), "new", *args], catch_exceptions=False
            )

        return invoke

    def test_it_saves_and_tries_the_spec(self, run, repo):
        result = run("https://e.test/novel/one/")
        assert result.exit_code == 0
        assert (repo / "specs" / "e.test.yaml").read_text(encoding="utf-8").startswith("spec: 1\n")
        assert "PASSED" in result.output

    @pytest.mark.parametrize("folder", ["specs", "disabled"])
    def test_it_never_replaces_a_known_site(self, run, repo, folder):
        known = repo / folder / "e.test.yaml"
        known.write_text("spec: 1\nbase_url: https://e.test/\n", encoding="utf-8")
        result = run("https://www.e.test/novel/one/")
        assert result.exit_code == 1
        assert "already exists" in result.output
        assert known.read_text(encoding="utf-8") == "spec: 1\nbase_url: https://e.test/\n"

    @pytest.mark.parametrize("flag", ["--dry-run", "--json"])
    def test_a_preview_saves_nothing(self, run, repo, flag):
        result = run("https://e.test/novel/one/", flag)
        assert result.exit_code == 0
        assert "base/right.yaml" in result.output
        assert not list((repo / "specs").iterdir())
