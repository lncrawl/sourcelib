"""The command line: the groups, where options are accepted, and the exit codes.

`-C/--root` is a group option and so goes before the subcommand; `--json` stays on the leaf,
because scripts pass it last and every documented invocation writes it there.
"""

import json

import pytest
import yaml
from click.testing import CliRunner

from sourcelib.cli import sourcelib

SERVABLE = (
    "spec: 1\n"
    "base_url: https://example.com/\n"
    "novel: { title: { css: h1 } }\n"
    "toc: { request: { page: novel }, items: { css: a, fields: { url: { attr: href } } } }\n"
    "chapter: { body: { css: '#content' } }\n"
)


@pytest.fixture
def run():
    runner = CliRunner()

    def invoke(*args):
        return runner.invoke(sourcelib, [str(a) for a in args], catch_exceptions=False)

    return invoke


@pytest.fixture
def repo(tmp_path):
    for folder in ("specs", "base", "disabled"):
        (tmp_path / folder).mkdir()
    (tmp_path / "specs" / "example.com.yaml").write_text(SERVABLE, encoding="utf-8")
    return tmp_path


class TestGroups:
    def test_the_root_group_lists_its_subgroups(self, run):
        result = run("--help")
        assert result.exit_code == 0
        for name in ("spec", "run", "explain"):
            assert name in result.output

    def test_it_reports_a_version(self, run):
        assert run("--version").exit_code == 0

    def test_explain_is_top_level_because_it_takes_no_spec(self, run):
        assert "URL" in run("explain", "--help").output.upper()


class TestSpecCheck:
    def test_root_is_a_group_option(self, run, repo):
        result = run("-C", repo, "spec", "check", repo / "specs")
        assert result.exit_code == 0
        assert "1 of 1 documents valid" in result.output

    def test_root_is_inferred_from_a_folder_argument(self, run, repo):
        result = run("spec", "check", repo / "specs")
        assert result.exit_code == 0
        assert "1 of 1 documents valid" in result.output

    def test_a_resolved_problem_fails_and_names_the_field(self, run, repo):
        (repo / "specs" / "broken.example.yaml").write_text(
            "spec: 1\nbase_url: https://broken.example/\nnovel: {}\n", encoding="utf-8"
        )
        result = run("-C", repo, "spec", "check", repo / "specs")
        assert result.exit_code == 1
        assert "toc.items" in result.output
        assert "chapter.body" in result.output

    def test_an_unresolvable_extends_fails(self, run, repo):
        (repo / "specs" / "orphan.example.yaml").write_text(
            "spec: 1\nbase_url: https://orphan.example/\nextends: base/absent.yaml\n",
            encoding="utf-8",
        )
        result = run("-C", repo, "spec", "check", repo / "specs")
        assert result.exit_code == 1
        assert "does not exist" in result.output

    def test_nothing_found_is_only_an_error_under_strict(self, run, repo):
        assert run("-C", repo, "spec", "check", repo / "base").exit_code == 0
        assert run("-C", repo, "spec", "check", repo / "base", "--strict").exit_code == 1

    def test_a_single_file_is_accepted(self, run, repo):
        result = run("-C", repo, "spec", "check", repo / "specs" / "example.com.yaml")
        assert result.exit_code == 0
        assert "1 of 1" in result.output


class TestSpecResolve:
    def test_it_prints_yaml_by_default(self, run, repo):
        result = run("-C", repo, "spec", "resolve", repo / "specs" / "example.com.yaml")
        assert result.exit_code == 0
        assert yaml.safe_load(result.output)["base_url"] == "https://example.com/"

    def test_yaml_is_the_default_because_a_script_greps_it(self, run, repo):
        # search_health.py in the definitions repo greps this output for `can_search: false`
        # and for a `search:` key, so the shape is a contract rather than a preference.
        result = run("-C", repo, "spec", "resolve", repo / "specs" / "example.com.yaml")
        assert "base_url:" in result.output

    def test_it_prints_json_on_request(self, run, repo):
        result = run("-C", repo, "spec", "resolve", repo / "specs" / "example.com.yaml", "--json")
        assert json.loads(result.output)["spec"] == 1

    def test_it_shows_what_was_inherited(self, run, repo):
        (repo / "base" / "engine.yaml").write_text(
            "spec: 1\nrate_limit: 7\nnovel: { cover: { css: img } }\n", encoding="utf-8"
        )
        (repo / "specs" / "child.example.yaml").write_text(
            "spec: 1\nbase_url: https://child.example/\nextends: base/engine.yaml\n",
            encoding="utf-8",
        )
        result = run("-C", repo, "spec", "resolve", repo / "specs" / "child.example.yaml")
        parsed = yaml.safe_load(result.output)
        assert parsed["rate_limit"] == 7
        assert parsed["novel"]["cover"]["css"] == "img"
        assert "extends" not in parsed

    def test_a_bad_document_reports_rather_than_raising(self, run, repo):
        bad = repo / "specs" / "bad.example.yaml"
        bad.write_text("spec: 1\nnovel:\n  title: x\n  title: y\n", encoding="utf-8")
        result = run("-C", repo, "spec", "resolve", bad)
        assert result.exit_code == 1
        assert "duplicate key" in result.output


class TestSpecSchema:
    def test_it_prints_to_stdout(self, run):
        result = run("spec", "schema")
        assert result.exit_code == 0
        assert json.loads(result.output)["title"] == "Source definition"

    def test_it_writes_a_file(self, run, tmp_path):
        target = tmp_path / "source.v1.json"
        assert run("spec", "schema", "-o", target).exit_code == 0
        assert json.loads(target.read_text())["x-generator"].startswith("lncrawl-sourcelib==")

    def test_check_fails_when_the_file_is_missing_or_stale(self, run, tmp_path):
        target = tmp_path / "source.v1.json"
        assert run("spec", "schema", "-o", target, "--check").exit_code == 1
        target.write_text("{}\n", encoding="utf-8")
        result = run("spec", "schema", "-o", target, "--check")
        assert result.exit_code == 1
        assert "out of date" in result.output

    def test_check_passes_on_a_freshly_written_file(self, run, tmp_path):
        target = tmp_path / "source.v1.json"
        run("spec", "schema", "-o", target)
        assert run("spec", "schema", "-o", target, "--check").exit_code == 0


class TestRunGroup:
    def test_try_search_record_and_replay_are_all_present(self, run):
        listed = run("run", "--help").output
        for name in ("try", "search", "record", "replay"):
            assert name in listed

    def test_json_is_a_leaf_option_not_a_group_one(self, run, repo):
        # Moving it to the group would put it before the subcommand and break every
        # documented invocation and the scripts that parse the output.
        assert "--json" in run("run", "search", "--help").output
        assert "--json" not in run("--help").output


class TestPacingReachesTheFetcher:
    """The declared `rate_limit` was resolved in a command line helper and only for `try`.

    A base sets it because the host challenges bursts, so a command that reaches a site and
    ignores it is the failure worth a test rather than a comment.
    """

    def test_run_try_builds_the_fetcher_from_the_resolved_pace(self, run, repo, monkeypatch):
        (repo / "base" / "slow.yaml").write_text("spec: 1\nrate_limit: 0.25\n", encoding="utf-8")
        (repo / "specs" / "example.com.yaml").write_text(
            SERVABLE + "extends: base/slow.yaml\n", encoding="utf-8"
        )
        seen = {}

        class Recorder:
            def __init__(self, origin="", rate_limit=0.0):
                seen["origin"] = origin
                seen["rate_limit"] = rate_limit

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return None

        monkeypatch.setattr("sourcelib.net.scraper.ScraperFetcher", Recorder)
        monkeypatch.setattr(
            "sourcelib.tools.trial.run_trial",
            lambda *a, **k: __import__("sourcelib.tools.trial", fromlist=["Trial"]).Trial(
                host="example.com", url="https://example.com/x", ok=True
            ),
        )

        run("-C", repo, "run", "try", repo / "specs" / "example.com.yaml", "https://example.com/x")
        assert seen == {"origin": "https://example.com", "rate_limit": 0.25}
