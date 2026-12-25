"""The repository object: the layout, and the facts every command used to re-derive."""

from pathlib import Path

import pytest

from sourcelib.repository import Repository

BASE = "spec: 1\nrate_limit: 0.5\nbase_url: https://paced.example/\n"
CHILD = "spec: 1\nbase_url: https://paced.example/\nextends: base/engine.yaml\n"
PLAIN = "spec: 1\nbase_url: https://plain.example/\n"


@pytest.fixture
def repo(tmp_path):
    for folder in ("specs", "base", "disabled"):
        (tmp_path / folder).mkdir()
    (tmp_path / "base" / "engine.yaml").write_text(BASE, encoding="utf-8")
    (tmp_path / "specs" / "paced.example.yaml").write_text(CHILD, encoding="utf-8")
    (tmp_path / "specs" / "plain.example.yaml").write_text(PLAIN, encoding="utf-8")
    return tmp_path


class TestFindingTheRoot:
    def test_a_folder_argument_names_its_root(self, repo):
        assert Repository.containing(repo / "specs").root == repo

    def test_a_document_names_its_root(self, repo):
        assert Repository.containing(repo / "specs" / "plain.example.yaml").root == repo

    def test_a_path_in_no_known_folder_falls_back_to_the_working_directory(self, tmp_path):
        assert Repository.containing(tmp_path / "elsewhere").root == Path.cwd()

    def test_the_first_path_that_answers_wins(self, repo, tmp_path):
        assert Repository.containing(tmp_path, repo / "base").root == repo


class TestPace:
    def test_the_rate_comes_through_extends(self, repo):
        # The whole point: a child declaring nothing inherits the pace its base sets, and
        # reading the raw file would give the default instead.
        pace = Repository(repo).pace(repo / "specs" / "paced.example.yaml")
        assert pace.rate_limit == 0.5
        assert pace.origin == "https://paced.example"

    def test_a_spec_declaring_none_gets_the_model_default(self, repo):
        assert Repository(repo).pace(repo / "specs" / "plain.example.yaml").rate_limit == 3.0

    def test_a_document_that_will_not_load_yields_an_empty_pace(self, repo):
        broken = repo / "specs" / "broken.example.yaml"
        broken.write_text("spec: 1\nnovel:\n  title: a\n  title: b\n", encoding="utf-8")
        pace = Repository(repo).pace(broken)
        assert pace.origin == "" and pace.rate_limit == 0.0


class TestLayout:
    def test_documents_defaults_to_the_standard_folders(self, repo):
        found = {p.name for p in Repository(repo).documents()}
        assert found == {"engine.yaml", "paced.example.yaml", "plain.example.yaml"}

    def test_documents_accepts_an_explicit_subset(self, repo):
        found = Repository(repo).documents(repo / "base")
        assert [p.name for p in found] == ["engine.yaml"]

    def test_a_spec_path_is_derived_from_the_host(self, repo):
        assert Repository(repo).spec_path("WWW.Plain.Example") == (
            repo / "specs" / "plain.example.yaml"
        )

    def test_hooks_resolve_against_the_root_not_the_hooks_folder(self, repo):
        # A spec writes `hooks/sites/x.py` in full; resolving against `hooks/` would accept a
        # path that escapes it.
        assert Repository(repo).hooks_root == repo

    def test_fixtures_live_under_the_root(self, repo):
        assert Repository(repo).fixtures_root() == repo / "fixtures"


class TestRegistry:
    def test_it_indexes_the_served_specs(self, repo):
        registry = Repository(repo).registry()
        assert registry.hosts == ["paced.example", "plain.example"]
        assert registry.serves("https://plain.example/book/1")

    def test_a_base_document_is_not_indexed(self, repo):
        assert "engine" not in Repository(repo).registry().hosts


class TestProblems:
    """What an editor shows beside the line that is wrong."""

    GOOD = (
        "spec: 1\n"
        "base_url: https://e.test/\n"
        "novel: { title: { css: h1 } }\n"
        "toc: { request: { page: novel }, items: { css: a, fields: { url: { attr: href } } } }\n"
        "chapter: { body: { css: p } }\n"
    )

    @pytest.fixture
    def problems(self, tmp_path):
        for folder in ("specs", "base"):
            (tmp_path / folder).mkdir()
        path = tmp_path / "specs" / "e.test.yaml"

        def check(text):
            return [(p.line, p.field) for p in Repository(tmp_path).problems(path, text)]

        return check

    def test_a_good_document_has_none(self, problems):
        assert problems(self.GOOD) == []

    def test_an_unknown_key_is_on_its_line(self, problems):
        assert problems(self.GOOD + "nonsense: 1\n") == [(6, "nonsense")]

    def test_broken_yaml_is_on_its_line(self, problems):
        assert problems(self.GOOD + "language: [en\n")[0][0] in (6, 7)

    def test_a_repeated_key_is_on_its_line(self, problems):
        assert problems(self.GOOD + "spec: 1\n") == [(6, "")]

    def test_a_missing_base_is_on_the_line_naming_it(self, problems):
        text = "spec: 1\nextends: base/none.yaml\nbase_url: https://e.test/\n"
        assert problems(text) == [(2, "extends")]

    def test_a_broken_selector_is_on_its_line(self, problems):
        [(line, field)] = problems(self.GOOD.replace("css: h1", "css: 'h1['"))
        assert line == 3
        assert field.startswith("novel.title")

    def test_another_sites_address_is_wrong_for_the_file(self, problems):
        assert problems(self.GOOD.replace("e.test", "other.test")) == [(2, "base_url")]

    def test_a_missing_stage_is_named(self, problems):
        found = problems("spec: 1\nbase_url: https://e.test/\nnovel: { title: { css: h1 } }\n")
        assert {field for _, field in found} >= {"toc.items", "chapter.body"}

    @pytest.mark.parametrize("text", ["", "just words", "- a\n- b\n"])
    def test_something_that_is_not_a_spec_never_raises(self, problems, text):
        assert problems(text)
