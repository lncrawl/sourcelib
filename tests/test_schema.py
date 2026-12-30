"""The published JSON Schema.

Editors and models read this, so what matters is that it exposes document keys, refuses
unknown ones, and carries the descriptions that drive autocompletion.
"""

import json

import pytest

from sourcelib.core.transform import REGISTRY
from sourcelib.core.version import __version__
from sourcelib.spec.schema import TEMPLATES_KEY, build, is_current, render, write


class TestKeys:
    def test_document_keys_are_exposed_not_private_names(self):
        defs = build()["$defs"]
        assert "while" in defs["Paginate"]["properties"]
        assert "while_" not in defs["Paginate"]["properties"]
        assert "from" in defs["Request"]["properties"]
        assert "from_" not in defs["Request"]["properties"]
        assert "json" in defs["Extractor"]["properties"]
        assert "json_" not in defs["Extractor"]["properties"]

    def test_every_node_refuses_unknown_keys(self):
        # This is what makes an editor flag a typo, and what rejects a trailing underscore.
        for name, definition in build()["$defs"].items():
            if definition.get("type") == "object" or "properties" in definition:
                assert definition.get("additionalProperties") is False, name


class TestDescriptions:
    def test_every_root_field_is_documented(self):
        undocumented = [
            name
            for name, prop in build()["properties"].items()
            if not prop.get("description") and "$ref" not in prop
        ]
        assert undocumented == []

    def test_nested_fields_are_documented(self):
        for name, definition in build()["$defs"].items():
            for field, prop in definition.get("properties", {}).items():
                assert prop.get("description") or "$ref" in prop, f"{name}.{field}"


class TestStability:
    def test_render_is_deterministic(self):
        assert render() == render()

    def test_render_is_valid_json_with_a_trailing_newline(self):
        text = render()
        assert text.endswith("\n")
        assert json.loads(text)["$id"].endswith("source.v1.json")

    def test_it_declares_a_draft_and_a_title(self):
        schema = build()
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["title"] == "Source definition"

    def test_it_is_a_valid_schema(self):
        jsonschema = pytest.importorskip("jsonschema")
        jsonschema.Draft202012Validator.check_schema(build())

    def test_it_does_not_name_the_version_that_made_it(self):
        # Otherwise every release changes the copy in the definitions repository.
        assert __version__ not in render()


class TestIsCurrent:
    def test_formatting_does_not_matter(self, tmp_path):
        target = tmp_path / "source.v1.json"
        target.write_text(json.dumps(build(), indent=4), encoding="utf-8")
        assert is_current(target)
        assert not write(target)

    def test_a_different_content_does(self, tmp_path):
        target = tmp_path / "source.v1.json"
        target.write_text(json.dumps({**build(), "title": "Other"}), encoding="utf-8")
        assert not is_current(target)
        assert write(target)
        assert is_current(target)

    @pytest.mark.parametrize("content", ["", "{", "not json"])
    def test_a_damaged_file_is_replaced(self, tmp_path, content):
        target = tmp_path / "source.v1.json"
        target.write_text(content, encoding="utf-8")
        assert not is_current(target)
        assert write(target)


class TestDeletionIsRepresentable:
    """A raw document may set any key to null to delete what an ancestor set.

    The schema validates raw documents, so it has to permit that. It did not, which made the one
    mechanism for "not this" fail CI on a spec that resolved correctly: a novelfull child replacing
    the inherited `from` with a `page` had no other way to remove it.
    """

    def test_a_list_valued_field_accepts_null(self):
        schema = build()
        request = schema["$defs"]["Request"]["properties"]["from"]
        assert {"type": "null"} in request["anyOf"]

    def test_a_nested_model_field_accepts_null(self):
        schema = build()
        toc = schema["properties"]["toc"]
        assert {"type": "null"} in toc["anyOf"]

    def test_spec_does_not(self):
        # Deleting the version a document declares is never meaningful.
        assert "anyOf" not in build()["properties"]["spec"]

    def test_the_description_survives_the_wrapping(self):
        # Descriptions are what supply editor hover text, so losing them to the rewrite would
        # quietly remove the format's own documentation.
        assert build()["$defs"]["Paginate"]["properties"]["step"].get("description")

    def test_a_document_deleting_an_inherited_key_validates(self):
        jsonschema = pytest.importorskip("jsonschema")
        document = {
            "spec": 1,
            "base_url": "https://e.test/",
            "toc": {"request": {"from": None, "page": "novel"}},
        }
        jsonschema.Draft202012Validator(build()).validate(document)

    @pytest.mark.parametrize(
        "part",
        [
            {"headers": {"Referer": None}},
            {"vars": {"slug": None}},
            {"pipes": {"clean_body": None}},
            {"hooks": {"novel.cover": None}},
            {"toc": {"items": {"fields": {"volume": None}}}},
            {"toc": {"items": {"fields": {"date": None}}}},
            {"search": {"request": {"payload": {"searchkey": None}, "headers": {"Referer": None}}}},
        ],
        ids=lambda part: next(iter(part)),
    )
    def test_a_document_deleting_one_name_of_a_mapping_validates(self, part):
        jsonschema = pytest.importorskip("jsonschema")
        jsonschema.Draft202012Validator(build()).validate({"spec": 1, **part})

    def test_a_name_of_a_mapping_still_takes_only_its_own_type(self):
        jsonschema = pytest.importorskip("jsonschema")
        validator = jsonschema.Draft202012Validator(build())
        for part in (
            {"hooks": {"novel.cover": 1}},
            {"headers": {"Referer": 1}},
            {"vars": {"a": 1}},
        ):
            assert not validator.is_valid({"spec": 1, **part}), part


class TestVocabulary:
    """What an editor can only suggest because the schema spells it out."""

    def entries(self):
        *bare, mapped, _pipe = build()["$defs"]["Step"]["anyOf"]
        return {entry["const"]: entry["description"] for entry in bare}, mapped

    def test_every_step_is_named_and_explained(self):
        bare, mapped = self.entries()
        steps = {**bare, **{k: v["description"] for k, v in mapped["properties"].items()}}
        assert set(steps) == set(REGISTRY)
        assert all(steps.values())

    def test_a_step_without_a_use_as_a_bare_name_is_not_offered_as_one(self):
        bare, mapped = self.entries()
        assert "trim" in bare
        assert not {"regex", "strip_css", "join"} & set(bare)
        assert set(mapped["properties"]["replace"]["anyOf"][1]["properties"]) == {"pattern", "with"}

    def test_rows_keep_accepting_fields_of_their_own(self):
        rows = build()["$defs"]["ItemList"]["properties"]["fields"]["anyOf"][0]
        assert set(rows["properties"]) == {"title", "url", "volume"}
        assert rows["additionalProperties"]

    def test_attributes_are_suggested_inside_a_list_too(self):
        attr = build()["$defs"]["Extractor"]["properties"]["attr"]
        listed = attr["anyOf"][0]["anyOf"][1]["items"]
        assert listed["examples"] == attr["examples"]

    def test_placeholders_follow_the_stage(self):
        templates = build()[TEMPLATES_KEY]
        assert "query" in templates["stages"]["search"]
        assert "query" not in templates["stages"]["toc"]
        assert templates["paginate"] == ["page", "request_url"]
        assert templates["fields"] == ["item"]

    def test_it_refuses_nothing_the_model_accepts(self):
        jsonschema = pytest.importorskip("jsonschema")
        document = {
            "spec": 1,
            "hooks": {"chapter.body": "hooks/a.py"},
            "pipes": {"own": ["trim", {"regex": {"pattern": "a", "group": 0}}]},
            "novel": {"title": {"css": "h1", "attr": "data-x", "pipe": ["own", {"join": ", "}]}},
            "toc": {"items": {"css": "a", "fields": {"date": {"css": "i"}, "url": "{origin}/x"}}},
        }
        jsonschema.Draft202012Validator(build()).validate(document)
