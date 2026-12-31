"""The scraper-backed Fetcher.

Tested against a stand-in session rather than the real scraper, because what matters here is
the adaptation: which arguments reach the layer below, and what comes back.
"""

import pytest

from sourcelib.net.protocol import FetchError
from sourcelib.net.scraper import (
    ScraperFetcher,
    UndescribedFetcher,
    _form_body,
    _requested_mode,
    config,
    failure_text,
    requires_scraper,
    solver,
)


class FakeResponse:
    def __init__(self, url, text, headers=None, status_code=200, content=b""):
        self.url = url
        self.text = text
        self.content = content
        self.headers = headers or {}
        self.status_code = status_code
        self.encoding = "utf-8"


class FakeSession:
    def __init__(self):
        self.fetched = []
        self.rendered = []
        self.closed = False

    def fetch(self, method, url, **options):
        self.fetched.append((method, url, options))
        return FakeResponse(url, "<html>ok</html>", {"x-total": "3"})

    def render(self, url, wait_for=None):
        self.rendered.append((url, wait_for))
        return "<html>rendered</html>"

    def close(self):
        self.closed = True


@pytest.fixture
def session():
    return FakeSession()


class TestFetch:
    def test_a_get_passes_only_what_it_needs(self, session):
        ScraperFetcher(session).fetch("GET", "https://e/x")
        method, url, options = session.fetched[0]
        assert (method, url) == ("GET", "https://e/x")
        assert options == {}

    def test_headers_are_forwarded(self, session):
        ScraperFetcher(session).fetch("GET", "https://e/x", headers={"x-a": "b"})
        assert session.fetched[0][2]["headers"] == {"x-a": "b"}

    def test_a_form_body_becomes_data(self, session):
        ScraperFetcher(session).fetch("POST", "https://e/x", form={"q": "a"})
        assert session.fetched[0][2]["data"] == {"q": "a"}
        assert "json" not in session.fetched[0][2]

    def test_a_json_body_stays_json(self, session):
        ScraperFetcher(session).fetch("POST", "https://e/x", json={"q": True})
        assert session.fetched[0][2]["json"] == {"q": True}
        assert "data" not in session.fetched[0][2]

    def test_the_method_is_upper_cased(self, session):
        ScraperFetcher(session).fetch("get", "https://e/x")
        assert session.fetched[0][0] == "GET"

    def test_the_response_is_reduced_to_what_a_spec_reads(self, session):
        result = ScraperFetcher(session).fetch("GET", "https://e/x")
        assert result.url == "https://e/x"
        assert result.text == "<html>ok</html>"
        assert result.headers == {"x-total": "3"}
        assert result.status == 200

    def test_an_encoding_is_applied_to_the_response(self, session):
        # A site serving a legacy encoding usually declares none, or declares it wrongly.
        class Recording(FakeSession):
            def fetch(self, method, url, **options):
                self.response = FakeResponse(url, "text")
                return self.response

        recording = Recording()
        ScraperFetcher(recording).fetch("GET", "https://e/x", encoding="gbk")
        assert recording.response.encoding == "gbk"


class TestRender:
    def test_it_passes_the_wait_selector_through(self, session):
        result = ScraperFetcher(session).render("https://e/app", wait_for=".ready")
        assert session.rendered == [("https://e/app", ".ready")]
        assert result.text == "<html>rendered</html>"

    def test_it_works_without_a_wait_selector(self, session):
        ScraperFetcher(session).render("https://e/app")
        assert session.rendered == [("https://e/app", None)]


class TestASiteWithoutASpec:
    """Nothing says its encoding, so a page in GBK that names it in its markup was unreadable."""

    @staticmethod
    def encoding(markup, content_type="text/html", undescribed=True):
        response = FakeResponse("https://e/x", "", {"Content-Type": content_type}, content=markup)

        class Session:
            def fetch(self, method, url):
                return response

        fetcher = UndescribedFetcher if undescribed else ScraperFetcher
        fetcher(Session()).fetch("GET", "https://e/x")
        return response.encoding

    def test_the_encoding_is_the_one_the_page_names(self):
        assert self.encoding(b"<meta charset='gbk'>") == "gbk"
        old = b'<meta http-equiv="Content-Type" content="text/html; charset=euc-kr">'
        assert self.encoding(old) == "euc-kr"

    @pytest.mark.parametrize(
        ("markup", "content_type"),
        [
            (b"<meta charset='gbk'>", "text/html; charset=utf-8"),
            (b"<meta charset='no-such-thing'>", "text/html"),
            (b"<p>nothing</p>", "text/html"),
        ],
        ids=["the header says", "unknown", "none"],
    )
    def test_otherwise_it_is_left_alone(self, markup, content_type):
        assert self.encoding(markup, content_type) == "utf-8"

    def test_a_spec_is_read_as_before(self):
        assert self.encoding(b"<meta charset='gbk'>", undescribed=False) == "utf-8"

    def test_a_browser_gets_less_time(self):
        given = []

        class Session:
            def render(self, url, wait_for=None, timeout=None):
                given.append(timeout)
                return ""

        UndescribedFetcher(Session()).render("https://e/app")
        assert given == [45]


class Page(str):
    """What the scraper returns: the markup, and what the visit was."""

    url = ""
    status = 0


class TestWhatARenderedPageIs:
    """It had the address asked for and status 200, whatever the browser had met."""

    @staticmethod
    def rendered(asked, landed, status=200):
        page = Page("<html>rendered</html>")
        page.url, page.status = landed, status

        class Session:
            def render(self, url, wait_for=None):
                return page

        return ScraperFetcher(Session()).render(asked)

    def test_it_has_the_address_the_browser_ended_at(self):
        result = self.rendered("https://e/old", "https://e/novel/new/", 404)
        assert (result.url, result.status) == ("https://e/novel/new/", 404)
        assert type(result.text) is str

    def test_a_fragment_that_a_script_added_is_left_out(self):
        assert self.rendered("https://e/n", "https://e/n#chapters").url == "https://e/n"
        # An application that keeps its pages there was asked for one.
        assert self.rendered("https://e/#/n", "https://e/#/n/1").url == "https://e/#/n/1"

    def test_a_solver_that_says_nothing_leaves_what_was_asked(self):
        result = self.rendered("https://e/n", "", 0)
        assert (result.url, result.status) == ("https://e/n", 200)


def test_a_cancel_is_named_by_the_error_of_the_scraper(session):
    scraper = pytest.importorskip("scraper")
    assert ScraperFetcher(session).cancelled == (scraper.Aborted,)


class TestWhyATrialEnded:
    def test_the_site_is_told_in_the_words_of_the_scraper(self):
        scraper = pytest.importorskip("scraper")
        refused = scraper.Exhausted(scraper.Layer.IP_REPUTATION, "blocked by a rule", "https://e/x")
        said = failure_text(refused)
        assert said.startswith(scraper.summarise(refused)[0])
        assert "\n" not in said and "Exhausted" not in said

    def test_a_fault_of_a_hook_keeps_its_type(self):
        assert failure_text(KeyError("volume")) == "KeyError: 'volume'"
        assert failure_text(FetchError("no form")) == "FetchError: no form"


class TestLifecycle:
    def test_it_closes_the_session(self, session):
        ScraperFetcher(session).close()
        assert session.closed

    def test_it_is_a_context_manager(self, session):
        with ScraperFetcher(session) as fetcher:
            assert fetcher.session is session
        assert session.closed

    def test_closing_a_session_without_close_is_harmless(self):
        class Bare:
            def fetch(self, *a, **k):  # pragma: no cover - never called
                raise AssertionError

        ScraperFetcher(Bare()).close()


class TestMissingExtra:
    def test_it_explains_how_to_install_the_extra(self, monkeypatch):
        import builtins

        real_import = builtins.__import__

        def refuse(name, *args, **kwargs):
            if name == "scraper":
                raise ImportError("no scraper")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", refuse)
        with pytest.raises(FetchError, match=r"lncrawl-sourcelib\[fetch\]"):
            requires_scraper()


class TestBrowserSolver:
    """A configured browser is what makes `render` and a challenged host reachable at all."""

    def install(self, monkeypatch, chromium, solver_class):
        import sys
        from types import SimpleNamespace

        # `from x import y` reads an attribute off whatever sys.modules holds, so a namespace
        # stands in for the module without the extra being installed.
        monkeypatch.setitem(
            sys.modules, "scraper.browsers", SimpleNamespace(pick_chromium=lambda: chromium)
        )
        monkeypatch.setitem(sys.modules, "scraper.cdp", SimpleNamespace(CdpSolver=solver_class))

    def test_a_machine_with_a_browser_gets_a_solver(self, monkeypatch):
        class Solver:
            def __init__(self, **options):
                self.options = options

        self.install(monkeypatch, "/usr/bin/chromium", Solver)
        made = solver()
        assert isinstance(made, Solver)
        # Hidden first, a window only where one would be seen and only when it is needed.
        assert made.options == {"mode": "auto", "tick": True}

    @pytest.mark.parametrize("given", ["0", "false", "No", " off "])
    def test_the_box_of_a_check_is_left_alone_when_told_to(self, monkeypatch, given):
        class Solver:
            def __init__(self, **options):
                self.options = options

        self.install(monkeypatch, "/usr/bin/chromium", Solver)
        monkeypatch.setenv("SOURCELIB_TICK", given)
        assert solver().options["tick"] is False

    def test_an_older_scraper_is_not_given_what_it_does_not_know(self, monkeypatch):
        # The extra allows releases from before `tick`, and theirs would raise a TypeError.
        class Solver:
            def __init__(self, *, mode="auto"):
                self.mode = mode

        self.install(monkeypatch, "/usr/bin/chromium", Solver)
        assert solver().mode == "auto"

    def test_a_solver_is_made_without_websockets(self, monkeypatch):
        import builtins
        import sys

        class Solver:
            def __init__(self, **options):
                self.options = options

        self.install(monkeypatch, "/usr/bin/chromium", Solver)
        monkeypatch.delitem(sys.modules, "websockets", raising=False)

        real = builtins.__import__

        def refuse(name, *args, **kwargs):
            if name == "websockets":
                raise ImportError(name)
            return real(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", refuse)
        # Chrome is driven over a pipe since scraper 1.12, and the `fetch` extra never brought
        # this package. Waiting for it left every plain install with no solver at all.
        assert isinstance(solver(), Solver)

    def test_no_browser_installed_is_not_an_error(self, monkeypatch):
        self.install(monkeypatch, None, object)
        # A browser is heavy and most runs never need one, so absent must not refuse to fetch.
        assert solver() is None

    def test_without_the_extra_it_is_absent(self, monkeypatch):
        import builtins

        real = builtins.__import__

        def refuse(name, *args, **kwargs):
            if name.startswith("scraper."):
                raise ImportError(name)
            return real(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", refuse)
        assert solver() is None


class TestTheNameItGives:
    """A site that challenges every browser may let in a client that says what it is."""

    def install(self, monkeypatch, config_class):
        import sys
        from types import SimpleNamespace

        monkeypatch.setitem(sys.modules, "scraper", SimpleNamespace(ScraperConfig=config_class))
        monkeypatch.setattr("sourcelib.net.scraper.solver", lambda: None)

    def test_the_apps_own_name_by_default(self, monkeypatch):
        # A definition is tried and recorded as the app will read the site.
        self.install(monkeypatch, lambda **options: options)
        monkeypatch.delenv("SOURCELIB_APP_NAME", raising=False)
        assert config() == {"browser": None, "app_name": "lncrawl"}

    def test_another_name_from_the_environment(self, monkeypatch):
        self.install(monkeypatch, lambda **options: options)
        monkeypatch.setenv("SOURCELIB_APP_NAME", " shelf-sync/2.1 ")
        assert config()["app_name"] == "shelf-sync/2.1"

    def test_an_empty_name_asks_under_none(self, monkeypatch):
        self.install(monkeypatch, lambda **options: options)
        monkeypatch.setenv("SOURCELIB_APP_NAME", "")
        assert config() == {"browser": None}

    def test_an_older_scraper_is_not_given_a_name(self, monkeypatch):
        def older(*, browser=None):
            return {"browser": browser}

        self.install(monkeypatch, older)
        assert config() == {"browser": None}


class TestFormEncoding:
    """A form is sent in the source's own encoding, not always UTF-8."""

    def test_a_form_is_encoded_the_way_the_source_reads_it(self):
        body = _form_body({"keyboard": "梦魇", "show": "title"}, "gbk")
        assert body == "keyboard=%C3%CE%F7%CA&show=title"

    def test_no_encoding_leaves_the_mapping_for_the_client(self):
        assert _form_body({"a": "b"}, None) == {"a": "b"}

    def test_utf8_leaves_the_mapping_for_the_client(self):
        # Naming the default must not change how the request is built.
        assert _form_body({"a": "梦"}, "utf-8") == {"a": "梦"}

    def test_an_unknown_codec_falls_back_rather_than_failing_the_stage(self):
        assert _form_body({"a": "梦"}, "no-such-codec") == {"a": "梦"}

    def test_a_query_the_encoding_cannot_spell_falls_back(self):
        # GBK has no emoji. Sending UTF-8 finds nothing, which is what this did before; refusing
        # would fail a search the caller could otherwise still run against other sources.
        assert _form_body({"a": "😀"}, "gbk") == {"a": "😀"}


class TestBrowserMode:
    """`SOURCELIB_BROWSER` decides how the solver presents itself.

    Unattended, `auto` spends most of its budget hidden and then waits out the rest for a person
    who is not there, so a host only a person can clear reads as permanently blocked. Forcing
    `headed` is how someone at the machine says otherwise.
    """

    def test_auto_is_the_default(self, monkeypatch):
        monkeypatch.delenv("SOURCELIB_BROWSER", raising=False)
        assert _requested_mode() == "auto"

    @pytest.mark.parametrize("given", ["headed", "HEADED", " headed "])
    def test_headed_is_honoured_however_it_is_spelled(self, monkeypatch, given):
        monkeypatch.setenv("SOURCELIB_BROWSER", given)
        assert _requested_mode() == "headed"

    def test_headless_is_honoured(self, monkeypatch):
        monkeypatch.setenv("SOURCELIB_BROWSER", "headless")
        assert _requested_mode() == "headless"

    def test_anything_else_falls_back_rather_than_failing(self, monkeypatch):
        # A typo in an environment variable must not stop a crawl that never needed a browser.
        monkeypatch.setenv("SOURCELIB_BROWSER", "windowed")
        assert _requested_mode() == "auto"
