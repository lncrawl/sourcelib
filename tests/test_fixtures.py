"""Recording a site and replaying it offline.

The value of a fixture is that a difference means the *spec* changed. So the tests are about
what a replay notices and what it deliberately does not.
"""

import pytest
from click.testing import CliRunner

from sourcelib.cli import sourcelib
from sourcelib.net.protocol import FetchError
from sourcelib.net.wrappers import MappingFetcher
from sourcelib.tools.fixtures import (
    KeptFetcher,
    Recording,
    RecordingFetcher,
    compare,
    hosts,
    load,
    replay,
    save,
)
from sourcelib.tools.trial import run_trial

SPEC_YAML = """spec: 1
base_url: https://e.test/
novel:
  title: { css: h1 }
  cover: { css: figure img, attr: data-src }
toc:
  request: { page: novel }
  items:
    css: ul.list li
    fields:
      title: { css: a }
      url: { css: a, attr: href }
chapter:
  body: { css: "#content" }
"""

NOVEL = """<html><body>
  <h1>Reborn</h1>
  <figure><img data-src="/c.jpg"/></figure>
  <ul class="list">
    <li><a href="/c/1">Ch 1</a></li>
    <li><a href="/c/2">Ch 2</a></li>
    <li><a href="/c/3">Ch 3</a></li>
  </ul>
</body></html>"""

BODY = '<html><body><div id="content"><p>Words here.</p></div></body></html>'


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "specs").mkdir()
    (tmp_path / "specs" / "e.test.yaml").write_text(SPEC_YAML, encoding="utf-8")
    return tmp_path


@pytest.fixture
def live():
    pages = {"https://e.test/novel/x": NOVEL}
    pages.update({f"https://e.test/c/{n}": BODY for n in range(1, 4)})
    return MappingFetcher(pages)


def record(repo, live, url="https://e.test/novel/x"):
    recorder = RecordingFetcher(live)
    trial = run_trial(repo / "specs" / "e.test.yaml", url, recorder, root=repo)
    assert trial.ok, trial.error
    save(repo, "e.test", Recording(url, recorder.pages, trial.summary))
    return trial


class TestRecording:
    def test_it_keeps_every_page_the_spec_fetched(self, repo, live):
        record(repo, live)
        recording = load(repo, "e.test")
        # The novel page plus the three chapters it sampled.
        assert len(recording.pages) == 4

    def test_it_keys_by_the_requested_url(self, repo, live):
        record(repo, live)
        assert "https://e.test/novel/x" in load(repo, "e.test").pages

    def test_it_stores_the_result_that_was_known_good(self, repo, live):
        record(repo, live)
        expected = load(repo, "e.test").expected
        assert expected["title"] == "Reborn"
        assert expected["chapters"] == 3

    def test_it_stores_the_length_and_digest_of_a_body_rather_than_the_body(self, repo, live):
        record(repo, live)
        bodies = load(repo, "e.test").expected["bodies"]
        assert len(bodies) == 3
        assert all(set(b) == {"id", "characters", "digest"} for b in bodies)

    @pytest.mark.parametrize("keeper", ["recording", "kept"])
    def test_a_cookie_is_never_written_down(self, keeper, tmp_path):
        # A recording is committed where anyone can read it, and a cookie is somebody's session.
        url = "https://e.test/novel/x"
        answer = (NOVEL, {"Set-Cookie": "session=abc", "X-Total-Pages": "3"})
        inner = MappingFetcher({url: answer})
        fetcher = (
            RecordingFetcher(inner) if keeper == "recording" else KeptFetcher(inner, tmp_path / "p")
        )
        response = fetcher.fetch("GET", url)
        assert fetcher.pages[url]["headers"] == {"X-Total-Pages": "3"}
        # The crawl itself still sees what the site sent.
        assert response.headers["Set-Cookie"] == "session=abc"

    def test_it_is_listed_by_host(self, repo, live):
        record(repo, live)
        assert hosts(repo) == ["e.test"]

    def test_no_fixtures_folder_lists_nothing(self, repo):
        assert hosts(repo) == []

    def test_writing_the_same_recording_twice_is_byte_identical(self, repo, live):
        # mtime=0, so re-recording unchanged bytes is not a diff in the repository.
        record(repo, live)
        first = (repo / "fixtures" / "e.test" / "recording.json.gz").read_bytes()
        record(repo, live)
        assert (repo / "fixtures" / "e.test" / "recording.json.gz").read_bytes() == first


class TestReplay:
    def test_an_unchanged_spec_replays_clean(self, repo, live):
        record(repo, live)
        ok, differences = replay(repo, "e.test", repo / "specs" / "e.test.yaml")
        assert ok and differences == []

    def test_it_needs_no_network(self, repo, live):
        record(repo, live)
        # Nothing but the recording: the live fetcher is not passed in at all.
        ok, _ = replay(repo, "e.test", repo / "specs" / "e.test.yaml")
        assert ok

    def test_a_broken_selector_is_reported_as_a_difference(self, repo, live):
        record(repo, live)
        spec = repo / "specs" / "e.test.yaml"
        spec.write_text(SPEC_YAML.replace("css: figure img", "css: figure.absent img"))
        ok, differences = replay(repo, "e.test", spec)
        assert not ok
        assert any("cover_url" in d for d in differences)

    def test_a_changed_chapter_count_is_reported(self, repo, live):
        record(repo, live)
        spec = repo / "specs" / "e.test.yaml"
        spec.write_text(SPEC_YAML.replace("css: ul.list li", "css: ul.list li:first-child"))
        ok, differences = replay(repo, "e.test", spec)
        assert not ok
        assert any("chapters: expected 3, got 1" in d for d in differences)

    def test_changed_text_of_the_same_length_is_reported(self, repo, live):
        record(repo, live)
        spec = repo / "specs" / "e.test.yaml"
        pipe = 'css: "#content", pipe: [paragraphs, { replace: { pattern: Words, with: Sword } }]'
        spec.write_text(SPEC_YAML.replace('css: "#content"', pipe))
        ok, differences = replay(repo, "e.test", spec)
        assert not ok
        assert differences[0] == "chapter 1: body has other text of the same length"

    def test_a_spec_reaching_an_unrecorded_url_says_to_re_record(self, repo, live):
        record(repo, live)
        spec = repo / "specs" / "e.test.yaml"
        spec.write_text(
            SPEC_YAML.replace('css: "#content"', 'css: "#content"').replace(
                "  request: { page: novel }", "  request: { get: '{origin}/toc' }"
            )
        )
        ok, differences = replay(repo, "e.test", spec)
        assert not ok
        assert any("Re-record" in d for d in differences)

    def test_a_missing_page_raises_rather_than_passing_quietly(self, repo, live):
        record(repo, live)
        fetcher = load(repo, "e.test").fetcher()
        with pytest.raises(FetchError, match="nothing recorded for"):
            fetcher.fetch("GET", "https://e.test/never-seen")


class TestCompare:
    def test_identical_summaries_differ_in_nothing(self):
        summary = {"title": "T", "chapters": 3, "bodies": []}
        assert compare(summary, dict(summary)) == []

    def test_a_difference_names_both_sides(self):
        differences = compare({"title": "Old"}, {"title": "New"})
        assert differences == ["title: expected 'Old', got 'New'"]

    def test_a_long_value_is_shortened(self):
        differences = compare({"synopsis": "x" * 200}, {"synopsis": "y"})
        assert all(len(d) < 160 for d in differences)

    def test_a_body_length_change_is_reported_per_chapter(self):
        expected = {"bodies": [{"id": 1, "characters": 100}]}
        actual = {"bodies": [{"id": 1, "characters": 40}]}
        assert "chapter 1: body was 100 characters, now 40" in compare(expected, actual)[0]

    def test_other_text_of_the_same_length_is_reported(self):
        expected = {"bodies": [{"id": 1, "characters": 5, "digest": "a"}]}
        actual = {"bodies": [{"id": 1, "characters": 5, "digest": "b"}]}
        assert compare(expected, actual) == ["chapter 1: body has other text of the same length"]

    def test_a_body_without_a_digest_is_compared_by_length_alone(self):
        # A recording made before digests, and a summary built by a definitions repository.
        without = {"bodies": [{"id": 1, "characters": 5}]}
        with_one = {"bodies": [{"id": 1, "characters": 5, "digest": "a"}]}
        assert compare(without, with_one) == compare(with_one, without) == []

    def test_a_key_absent_from_the_recording_is_not_compared(self):
        # An older recording lacking a field should not fail against a newer summary.
        assert compare({"title": "T"}, {"title": "T", "language": "en"}) == []


class TestCliReplay:
    """`run replay` is its own command: as a flag on `check` it ignored check's arguments."""

    @staticmethod
    def _replay(repo, *extra):
        return CliRunner().invoke(
            sourcelib, ["-C", str(repo), "run", "replay", *extra], catch_exceptions=False
        )

    def test_it_replays_everything(self, repo, live):
        record(repo, live)
        result = self._replay(repo)
        assert result.exit_code == 0
        assert "1 of 1 recordings replay unchanged" in result.output

    def test_it_fails_on_a_regression(self, repo, live):
        record(repo, live)
        (repo / "specs" / "e.test.yaml").write_text(SPEC_YAML.replace("css: h1", "css: h2"))
        result = self._replay(repo)
        assert result.exit_code == 1
        assert "e.test" in result.output

    def test_a_recording_whose_spec_is_gone_is_reported(self, repo, live):
        record(repo, live)
        (repo / "specs" / "e.test.yaml").unlink()
        result = self._replay(repo)
        assert result.exit_code == 1
        assert "is gone" in result.output

    def test_no_recordings_is_only_an_error_under_strict(self, repo):
        assert self._replay(repo).exit_code == 0
        assert self._replay(repo, "--strict").exit_code == 1


class TestCliReplayOne:
    @staticmethod
    def _replay(repo, *extra):
        return CliRunner().invoke(
            sourcelib, ["-C", str(repo), "run", "replay", *extra], catch_exceptions=False
        )

    @staticmethod
    def _second_host(repo, live):
        (repo / "specs" / "other.test.yaml").write_text(
            SPEC_YAML.replace("css: h1", "css: h2"), encoding="utf-8"
        )
        recording = load(repo, "e.test")
        save(repo, "other.test", Recording(recording.url, recording.pages, recording.expected))

    def test_a_host_replays_only_that_one(self, repo, live):
        record(repo, live)
        self._second_host(repo, live)
        assert self._replay(repo).exit_code == 1
        result = self._replay(repo, "e.test")
        assert result.exit_code == 0
        assert "1 of 1 recordings replay unchanged" in result.output

    def test_the_path_of_a_spec_names_its_host(self, repo, live):
        record(repo, live)
        self._second_host(repo, live)
        result = self._replay(repo, str(repo / "specs" / "other.test.yaml"))
        assert result.exit_code == 1
        assert "other.test: novel.title" in result.output
        assert "0 of 1" in result.output

    def test_a_host_with_no_recording_fails(self, repo, live):
        record(repo, live)
        result = self._replay(repo, "e.test", "absent.test")
        assert result.exit_code == 1
        assert "absent.test: no recording" in result.output
        assert "1 of 2" in result.output


class TestKeptPages:
    def test_a_second_run_asks_the_site_for_nothing(self, repo, live, tmp_path):
        spec, url, file = (
            repo / "specs" / "e.test.yaml",
            "https://e.test/novel/x",
            tmp_path / "p.gz",
        )
        first = KeptFetcher(live, file)
        assert run_trial(spec, url, first, root=repo).ok
        first.save()
        assert first.fetched == 4

        gone = MappingFetcher({})
        second = KeptFetcher(gone, file)
        assert run_trial(spec, url, second, root=repo).ok
        assert (second.fetched, gone.calls) == (0, [])

    def test_a_page_not_kept_is_fetched_and_added(self, repo, live, tmp_path):
        spec, url, file = (
            repo / "specs" / "e.test.yaml",
            "https://e.test/novel/x",
            tmp_path / "p.gz",
        )
        first = KeptFetcher(live, file)
        run_trial(spec, url, first, root=repo, sample=1)
        first.save()

        second = KeptFetcher(live, file)
        run_trial(spec, url, second, root=repo, sample=3)
        assert second.fetched == 3 - len([k for k in first.pages if "/c/" in k])
        assert len(second.pages) == 4

    def test_a_post_is_kept_per_body(self, tmp_path):
        inner = MappingFetcher({"https://e.test/api": "x"})
        kept = KeptFetcher(inner, tmp_path / "p.gz")
        kept.fetch("POST", "https://e.test/api", form={"page": 1})
        kept.fetch("POST", "https://e.test/api", form={"page": 2})
        kept.fetch("POST", "https://e.test/api", form={"page": 1})
        assert len(inner.calls) == 2

    def test_try_keeps_pages_in_the_file_named(self, repo, live, tmp_path, monkeypatch):
        import contextlib
        import sys

        # The package's own `run` is the click group, which hides the module of that name.
        monkeypatch.setattr(
            sys.modules["sourcelib.cli.run"], "_fetcher", lambda *_: contextlib.nullcontext(live)
        )
        file = tmp_path / "pages.gz"
        arguments = ["run", "try", str(repo / "specs" / "e.test.yaml"), "https://e.test/novel/x"]
        result = CliRunner().invoke(sourcelib, [*arguments, "--pages", str(file)])
        assert result.exit_code == 0, result.output
        assert file.exists()
        assert "4 page(s) fetched, 4 kept" in result.output
        calls = len(live.calls)
        result = CliRunner().invoke(sourcelib, [*arguments, "--pages", str(file)])
        assert "0 page(s) fetched, 4 kept" in result.output
        assert len(live.calls) == calls
