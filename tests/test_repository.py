"""The repository object: the layout, and the facts every command used to re-derive."""

from pathlib import Path

import pytest

from sourcelib.repository import LayeredRepository, Repository
from sourcelib.spec.inherit import MAX_DEPTH, ResolveError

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


class TestLayers:
    """Documents that an application reads from elsewhere than the published ones."""

    @pytest.fixture
    def local(self, tmp_path_factory):
        folder = tmp_path_factory.mktemp("local")
        for name in ("specs", "base"):
            (folder / name).mkdir()
        return folder

    @pytest.fixture
    def spec(self, repo):
        return repo / "specs" / "paced.example.yaml"

    def test_without_layers_it_reads_what_the_repository_does(self, repo):
        plain, layered = Repository(repo), LayeredRepository(repo)
        for path in plain.documents():
            assert layered.raw(path) == plain.raw(path)

    def test_a_base_of_its_own_comes_before_the_published_one(self, repo, local, spec):
        (local / "base" / "engine.yaml").write_text("spec: 1\nrate_limit: 7\n", encoding="utf-8")
        texts = {"base/engine.yaml": BASE}
        assert LayeredRepository(repo, local).read(spec).rate_limit == 7
        assert LayeredRepository(repo, local, texts=texts).read(spec).rate_limit == 7
        assert Repository(repo).read(spec).rate_limit == 0.5

    def test_a_base_that_is_only_kept_here_can_be_extended(self, repo, local):
        (local / "base" / "mine.yaml").write_text("spec: 1\nrate_limit: 7\n", encoding="utf-8")
        text = CHILD.replace("engine", "mine")
        path = repo / "specs" / "paced.example.yaml"
        assert LayeredRepository(repo, local).read(path, text).rate_limit == 7

    def test_a_spec_of_its_own_is_not_what_others_extend(self, repo, local):
        (local / "specs" / "plain.example.yaml").write_text(
            PLAIN + "rate_limit: 7\n", encoding="utf-8"
        )
        text = CHILD.replace("base/engine", "specs/plain.example")
        path = repo / "specs" / "paced.example.yaml"
        assert LayeredRepository(repo, local).read(path, text).rate_limit == 3.0

    def test_a_draft_comes_before_both(self, repo, local, spec):
        (local / "base" / "engine.yaml").write_text("spec: 1\nrate_limit: 7\n", encoding="utf-8")
        drafts = {"base/engine.yaml": "spec: 1\nrate_limit: 9\n"}
        assert LayeredRepository(repo, local, drafts).read(spec).rate_limit == 9

    def test_a_text_that_is_known_is_not_read_again(self, repo, spec):
        (repo / "base" / "engine.yaml").unlink()
        layered = LayeredRepository(repo, texts={"base/engine.yaml": "spec: 1\nrate_limit: 4\n"})
        assert layered.read(spec).rate_limit == 4

    def test_it_says_what_was_extended(self, repo, spec):
        layered = LayeredRepository(repo)
        layered.read(repo / "specs" / "plain.example.yaml")
        assert layered.used == set()
        layered.read(spec)
        assert layered.used == {"base/engine.yaml"}

    def test_a_base_that_many_extend_is_not_changed_by_one(self, repo, spec):
        layered = LayeredRepository(repo)
        text = CHILD + "rate_limit: 8\nextends_nothing_else: null\n"
        assert layered.raw(spec, text)["rate_limit"] == 8
        assert layered.raw(spec)["rate_limit"] == 0.5

    @pytest.mark.parametrize(
        ("reference", "match"),
        [
            ("base/absent.yaml", "does not exist"),
            ("../base/engine.yaml", "escapes the repository"),
            ("disabled/engine.yaml", "must name a document in"),
            ("base", "must name a document in"),
            ("[base/engine.yaml]", "must name one document"),
            ("specs/paced.example.yaml", "cycle"),
        ],
    )
    def test_the_rules_are_those_of_the_repository(self, repo, spec, reference, match):
        text = CHILD.replace("base/engine.yaml", reference)
        for kind in (Repository, LayeredRepository):
            with pytest.raises(ResolveError, match=match):
                kind(repo).raw(spec, text)
            assert [p.field for p in kind(repo).problems(spec, text)] == ["extends"]

    def test_a_base_of_a_newer_version_is_refused(self, repo, local, spec):
        (local / "base" / "engine.yaml").write_text("spec: 2\n", encoding="utf-8")
        with pytest.raises(ResolveError, match=r"base/engine\.yaml: version 2 needs a newer"):
            LayeredRepository(repo, local).raw(spec)

    def test_a_copy_outside_the_repository_is_in_its_cycles(self, repo, local):
        # It has another path than the document it stands for, but is the same one.
        copy = local / "base" / "engine.yaml"
        copy.write_text("spec: 1\nextends: base/other.yaml\n", encoding="utf-8")
        (repo / "base" / "other.yaml").write_text(
            "spec: 1\nextends: base/engine.yaml\n", encoding="utf-8"
        )
        with pytest.raises(
            ResolveError, match="base/engine.yaml -> base/other.yaml -> base/engine"
        ):
            LayeredRepository(repo, local).raw(copy)

    def test_a_chain_has_the_same_limit(self, repo, spec):
        drafts = {
            f"base/l{i}.yaml": f"spec: 1\nextends: base/l{i + 1}.yaml\n" for i in range(MAX_DEPTH)
        }
        layered = LayeredRepository(repo, drafts={**drafts, f"base/l{MAX_DEPTH}.yaml": "spec: 1\n"})
        assert layered.raw(spec, CHILD.replace("engine", "l1"))
        with pytest.raises(ResolveError, match="deeper than"):
            layered.raw(spec, CHILD.replace("engine", "l0"))
