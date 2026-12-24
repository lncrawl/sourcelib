"""Var scoping, caching and single-flight, per format sections 5.5 and 10.1."""

import threading

import pytest

from sourcelib.core.document import Document
from sourcelib.engine.interpreter import Interpreter
from sourcelib.engine.vars import VarCache, VarError
from sourcelib.net.wrappers import MappingFetcher
from sourcelib.spec.model import Request, SourceSpec, Var

ORIGIN = "https://e.test"


def var(**fields):
    return Var.model_validate(fields)


class TestScopes:
    def test_a_url_var_needs_no_document(self):
        cache = VarCache({"nid": var(on="url", regex=r"/novel/(\d+)")}, ORIGIN)
        cache.begin_novel("https://e.test/novel/1234/")
        assert cache["nid"] == "1234"

    def test_a_novel_var_reads_the_novel_page(self):
        cache = VarCache({"mid": var(on="novel", css="#h", attr="data-id")}, ORIGIN)
        cache.begin_novel("https://e.test/novel/x")
        cache.offer("novel", Document.from_html('<div id="h" data-id="99"></div>'))
        assert cache["mid"] == "99"

    def test_a_chapter_var_reads_the_chapter_page(self):
        cache = VarCache({"key": var(on="chapter", css="#k")}, ORIGIN)
        cache.begin_novel("https://e.test/novel/x")
        cache = cache.for_chapter()
        cache.offer("chapter", Document.from_html('<div id="k">abc</div>'))
        assert cache["key"] == "abc"

    def test_reading_a_page_that_has_not_been_fetched_is_reported(self):
        cache = VarCache({"mid": var(on="novel", css="#h")}, ORIGIN)
        cache.begin_novel("https://e.test/novel/x")
        with pytest.raises(VarError, match="has not been fetched yet"):
            cache["mid"]

    def test_an_unknown_var_lists_what_is_declared(self):
        cache = VarCache({"a": var(on="url", regex="x")}, ORIGIN)
        with pytest.raises(VarError, match="declared: \\['a'\\]"):
            cache["b"]


class TestCaching:
    def test_a_session_var_is_evaluated_once(self):
        calls = []

        def fetch(request):
            calls.append(request.get)
            return Document.from_json({"token": "t0k"})

        cache = VarCache(
            {"tok": var(on={"get": "{origin}/api/token"}, json="token")}, ORIGIN, fetch
        )
        cache.begin_novel("https://e.test/a")
        assert cache["tok"] == "t0k"
        cache.begin_novel("https://e.test/b")
        # Still cached across novels, because its scope is the session.
        assert cache["tok"] == "t0k"
        assert len(calls) == 1

    def test_a_novel_var_is_discarded_when_the_novel_changes(self):
        cache = VarCache({"mid": var(on="novel", css="#h")}, ORIGIN)
        cache.begin_novel("https://e/a")
        cache.offer("novel", Document.from_html('<div id="h">first</div>'))
        assert cache["mid"] == "first"
        cache.begin_novel("https://e/b")
        cache.offer("novel", Document.from_html('<div id="h">second</div>'))
        assert cache["mid"] == "second"

    def test_a_chapter_var_is_discarded_between_chapters(self):
        # Caching this for the session would reuse chapter one's value for every chapter, and
        # that reads as intermittent site trouble rather than a caching bug.
        cache = VarCache({"k": var(on="chapter", css="#k")}, ORIGIN)
        cache.begin_novel("https://e/a")
        cache = cache.for_chapter()
        cache.offer("chapter", Document.from_html('<div id="k">one</div>'))
        assert cache["k"] == "one"
        cache = cache.for_chapter()
        cache.offer("chapter", Document.from_html('<div id="k">two</div>'))
        assert cache["k"] == "two"

    def test_a_novel_var_survives_a_chapter_change(self):
        cache = VarCache({"mid": var(on="novel", css="#h")}, ORIGIN)
        cache.begin_novel("https://e/a")
        cache.offer("novel", Document.from_html('<div id="h">v</div>'))
        assert cache["mid"] == "v"
        cache = cache.for_chapter()
        cache.offer("chapter", Document.from_html("<div/>"))
        assert cache["mid"] == "v"


class TestSingleFlight:
    def test_concurrent_readers_evaluate_a_var_once(self):
        started = threading.Barrier(8)
        calls = []
        lock = threading.Lock()

        def fetch(request):
            with lock:
                calls.append(1)
            return Document.from_json({"token": "t0k"})

        cache = VarCache({"tok": var(on={"get": "{origin}/t"}, json="token")}, ORIGIN, fetch)
        cache.begin_novel("https://e/a")

        results = []

        def read():
            started.wait()
            results.append(cache["tok"])

        threads = [threading.Thread(target=read) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Eight threads, one fetch. Without single-flight this is one per worker, which is a
        # burst against the one endpoint that must not be antagonised.
        assert len(calls) == 1
        assert results == ["t0k"] * 8


class TestRenew:
    def cache(self, tokens, **fields):
        answers = iter(tokens)
        return VarCache(
            {"tok": var(on={"get": "{origin}/t"}, json="t", **fields)},
            ORIGIN,
            lambda request: Document.from_json({"t": next(answers)}),
        )

    def test_renew_replaces_the_refused_value(self):
        cache = self.cache(["first", "second"], renew=True)
        assert cache["tok"] == "first"
        assert cache.renew_stale({"tok": "first"}) is True
        assert cache["tok"] == "second"

    def test_a_value_another_thread_already_replaced_is_not_fetched_again(self):
        cache = self.cache(["first", "second"], renew=True)
        assert cache["tok"] == "first"
        cache.renew_stale({"tok": "first"})
        # A third evaluation would raise StopIteration.
        assert cache.renew_stale({"tok": "first"}) is True
        assert cache["tok"] == "second"

    def test_an_unchanged_value_is_not_worth_a_retry(self):
        cache = self.cache(["same", "same"], renew=True)
        assert cache["tok"] == "same"
        assert cache.renew_stale({"tok": "same"}) is False

    def test_a_var_without_renew_is_left_alone(self):
        cache = self.cache(["first"])
        assert cache["tok"] == "first"
        assert cache.renew_stale({"tok": "first"}) is False


class TestOwnRequest:
    def test_it_needs_a_fetcher(self):
        cache = VarCache({"tok": var(on={"get": "{origin}/t"}, json="t")}, ORIGIN)
        cache.begin_novel("https://e/a")
        with pytest.raises(VarError, match="no fetcher was given"):
            cache["tok"]

    def test_the_request_reaches_the_fetcher_intact(self):
        seen = {}

        def fetch(request):
            seen["get"] = request.get
            return Document.from_json({"t": "ok"})

        cache = VarCache({"tok": var(on={"get": "{origin}/api/t"}, json="t")}, ORIGIN, fetch)
        cache.begin_novel("https://e/a")
        cache["tok"]
        assert isinstance(seen["get"], str) and seen["get"].endswith("/api/t")


class TestLazyMapping:
    def test_an_unused_var_is_never_evaluated(self):
        calls = []

        def fetch(request):
            calls.append(1)
            return Document.from_json({"t": "x"})

        cache = VarCache(
            {
                "used": var(on="url", regex=r"/(\d+)"),
                "unused": var(on={"get": "{origin}/t"}, json="t"),
            },
            ORIGIN,
            fetch,
        )
        cache.begin_novel("https://e/novel/7")
        mapping = cache
        assert mapping["used"] == "7"
        assert calls == []

    def test_it_reports_what_is_declared(self):
        cache = VarCache({"a": var(on="url", regex="x"), "b": var(on="url", regex="y")}, ORIGIN)
        mapping = cache
        assert set(mapping) == {"a", "b"}
        assert len(mapping) == 2
        assert "a" in mapping and "z" not in mapping

    def test_it_works_as_a_render_context(self):
        from sourcelib.core.template import render

        cache = VarCache({"nid": var(on="url", regex=r"/novel/(\d+)")}, ORIGIN)
        cache.begin_novel("https://e.test/novel/42/")
        context = {"origin": ORIGIN, "vars": cache}
        assert render("{origin}/api/{vars.nid}", context) == "https://e.test/api/42"


class TestRequestScope:
    def test_a_request_backed_var_is_session_scoped(self):
        spec = var(on=Request.model_validate({"get": "{origin}/t"}), json="t")
        cache = VarCache({"t": spec}, ORIGIN, lambda r: Document.from_json({"t": "v"}))
        cache.begin_novel("https://e/a")
        assert cache["t"] == "v"


def test_a_header_built_from_a_var_is_left_off_the_request_that_reads_it():
    site = MappingFetcher(
        {
            f"{ORIGIN}/token": '{"token": "t0k"}',
            f"{ORIGIN}/novel/x": "<h1>Title</h1><a href='/c/1'>1</a>",
        }
    )
    spec = SourceSpec.model_validate(
        {
            "spec": 1,
            "base_url": ORIGIN,
            "headers": {"X-Token": "{vars.tok}", "X-App": "1"},
            "vars": {"tok": {"on": {"get": "{origin}/token"}, "json": "token"}},
            "novel": {"title": {"css": "h1"}},
            "toc": {
                "request": {"page": "novel"},
                "items": {"css": "a", "fields": {"url": {"attr": "href"}}},
            },
            "chapter": {"body": {"css": "p"}},
        }
    )
    Interpreter(spec, site).read_novel(f"{ORIGIN}/novel/x")
    sent = {url: body["headers"] for (_, url), body in zip(site.calls, site.bodies, strict=True)}
    assert sent[f"{ORIGIN}/token"] == {"X-App": "1"}
    assert sent[f"{ORIGIN}/novel/x"] == {"X-Token": "t0k", "X-App": "1"}
