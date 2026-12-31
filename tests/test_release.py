"""A published release, and the copy of it that a client keeps."""

import hashlib
import json
import os
import sys
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from sourcelib import release as module
from sourcelib.release import ARCHIVE, BUNDLE, MANIFEST, VERSION, Release

FILES = {
    "specs/a.example.yaml": "spec: 1\nbase_url: https://a.example/\nextends: base/theme.yaml\n",
    "specs/b.example.yaml": "spec: 1\nbase_url: https://b.example/\n",
    "base/theme.yaml": "spec: 1\nrate_limit: 2\n",
    "hooks/lib/crypto.py": "KEY = 'one'\n",
    "hooks/sites/a.example.py": "from hooks.lib.crypto import KEY\n",
}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def manifest_of(files, **extra):
    def entries(folder, key):
        return {
            key(name): {"file": name, "sha": sha(text)}
            for name, text in files.items()
            if name.startswith(folder)
        }

    def stem(name):
        return name.split("/")[-1].removesuffix(".yaml")

    return {
        "specs": entries("specs/", stem),
        "disabled": {},
        "bases": entries("base/", stem),
        "hooks": {n: {"sha": sha(t)} for n, t in files.items() if n.startswith("hooks/")},
        **extra,
    }


def archive_of(files=FILES, tag="v1.0.0", manifest=None, without=()):
    """A release as the definitions repository publishes it."""
    content = {
        VERSION: tag + "\n",
        MANIFEST: json.dumps(manifest_of(files) if manifest is None else manifest),
        **files,
    }
    packed = BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, text in content.items():
            if name not in without:
                bundle.writestr(name, text)
    packed.seek(0)
    return packed


def there(root):
    """Every file under *root* that came from a release."""
    kept = (VERSION, MANIFEST, BUNDLE)
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in root.rglob("*")
        if path.is_file() and path.name not in kept
    }


def hook_modules():
    return [name for name in sys.modules if name.split(".")[0] == "hooks"]


@pytest.fixture
def no_hooks(monkeypatch):
    """Without the hooks that other tests imported from their own folders, or these after it."""
    others = [place for place in sys.path if (Path(place) / "hooks").is_dir()]
    monkeypatch.setattr(sys, "path", [place for place in sys.path if place not in others])
    for name in hook_modules():
        del sys.modules[name]
    yield
    for name in hook_modules():
        del sys.modules[name]


@pytest.fixture(autouse=True)
def a_new_process(monkeypatch):
    monkeypatch.setattr(module, "_checked", {})


@pytest.fixture
def release(tmp_path):
    return Release(tmp_path / "copy")


@pytest.fixture
def installed(release):
    release.install(archive_of())
    return release


class TestInstalling:
    def test_every_file_is_written(self, release):
        done = release.install(archive_of())
        assert there(release.root) == FILES
        assert (done.tag, done.updated, done.removed, done.changed) == ("v1.0.0", 5, 0, True)
        assert release.tag == "v1.0.0" and release.is_whole()

    def test_an_archive_on_disk_is_read_too(self, release, tmp_path):
        (tmp_path / ARCHIVE).write_bytes(archive_of().getvalue())
        assert release.install(tmp_path / ARCHIVE).updated == 5

    def test_only_what_changed_is_written(self, installed):
        same = installed.root / "specs" / "b.example.yaml"
        os.utime(same, (1000, 1000))
        files = {**FILES, "base/theme.yaml": "spec: 1\nrate_limit: 9\n"}
        done = installed.install(archive_of(files, "v1.1.0"))
        assert (done.updated, done.removed) == (1, 0)
        assert there(installed.root) == files
        # Its date is what a client compares, so a file that is the same has to keep it.
        assert same.stat().st_mtime == 1000

    def test_what_is_no_longer_published_goes(self, installed):
        files = {name: text for name, text in FILES.items() if name != "specs/b.example.yaml"}
        done = installed.install(archive_of(files, "v1.1.0"))
        assert (done.updated, done.removed, done.changed) == (0, 1, True)
        assert there(installed.root) == files

    def test_the_same_release_again_changes_nothing(self, installed):
        done = installed.install(archive_of())
        assert (done.updated, done.removed, done.changed) == (0, 0, False)

    def test_a_manifest_alone_can_be_new(self, installed):
        manifest = manifest_of(FILES, disabled={"dead.example": {"reason": "closed"}})
        done = installed.install(archive_of(tag="v1.0.1", manifest=manifest))
        assert (done.updated, done.removed, done.changed) == (0, 0, True)
        assert installed.disabled() == {"dead.example": "closed"}

    def test_a_file_that_is_damaged_here_is_put_right(self, installed):
        (installed.root / "base" / "theme.yaml").write_text("broken", encoding="utf-8")
        module._checked.clear()
        assert installed.install(archive_of()).updated == 1
        assert there(installed.root) == FILES

    def test_the_date_of_the_release_stays_when_it_is_the_same(self, installed):
        os.utime(installed.root / VERSION, (1000, 1000))
        installed.install(archive_of())
        assert installed.installed_at == 1000

    def test_new_hooks_are_imported_again(self, installed, no_hooks, monkeypatch):
        monkeypatch.syspath_prepend(str(installed.root))
        from hooks.lib.crypto import KEY  # type: ignore[import-not-found]

        assert KEY == "one"
        # Of another size, because the compiled copy is told apart by its date in seconds.
        files = {**FILES, "hooks/lib/crypto.py": "KEY = 'the second'\n"}
        installed.install(archive_of(files, "v1.1.0"))
        assert not hook_modules()
        from hooks.lib.crypto import KEY  # type: ignore[import-not-found]

        assert KEY == "the second"


class TestRefusing:
    """All or nothing: a release that is not intact leaves the copy as it was."""

    def refused(self, release, archive, match):
        before = there(release.root)
        with pytest.raises(ValueError, match=match):
            release.install(archive)
        assert there(release.root) == before
        assert release.tag == ("v1.0.0" if before else None)

    def test_a_file_that_is_not_the_one_listed(self, installed):
        files = {**FILES, "base/theme.yaml": "spec: 1\nrate_limit: 9\n"}
        archive = archive_of({**files, "base/theme.yaml": "swapped"}, manifest=manifest_of(files))
        self.refused(installed, archive, "does not match its published digest")

    def test_a_file_that_is_missing(self, release):
        self.refused(release, archive_of(without=["base/theme.yaml"]), "damaged")

    @pytest.mark.parametrize("name", [VERSION, MANIFEST])
    def test_an_archive_without(self, release, name):
        self.refused(release, archive_of(without=[name]), "damaged")

    def test_something_that_is_no_archive(self, installed):
        self.refused(installed, BytesIO(b"<html>Not found</html>"), "damaged")

    def test_an_archive_with_damaged_bytes(self, release):
        packed = bytearray(archive_of().getvalue())
        at = packed.index(b"specs/a.example.yaml") + len("specs/a.example.yaml")
        packed[at : at + 12] = b"\xff" * 12
        self.refused(release, BytesIO(bytes(packed)), "damaged")

    def test_a_manifest_of_another_shape(self, release):
        self.refused(release, archive_of(manifest=["specs"]), "damaged")

    def test_a_manifest_that_lists_nothing(self, installed):
        # Or one bad build would take every source from every client.
        self.refused(installed, archive_of(manifest=manifest_of({})), "lists no sources")

    @pytest.mark.parametrize(
        "name",
        [
            "../outside.yaml",
            "specs/../../outside.yaml",
            "/specs/a.yaml",
            "C:/specs/a.yaml",
            "specs\\..\\a.yaml",
            "specs/a.py",
            "hooks/a.yaml",
            "disabled/a.yaml",
            "manifest.json",
            "a.yaml",
        ],
    )
    def test_a_path_that_is_not_in_its_folder(self, release, name):
        manifest = manifest_of(FILES)
        manifest["specs"]["a.example"]["file"] = name
        archive = archive_of(manifest=manifest)
        self.refused(release, archive, "unexpected file in the published manifest")


class TestIsWhole:
    def test_nothing_is_there_yet(self, release):
        assert not release.is_whole()
        assert release.tag is None and release.installed_at is None

    @pytest.mark.parametrize("damage", ["changed", "gone", "added"])
    def test_a_copy_that_was_touched(self, installed, damage):
        module._checked.clear()
        path = installed.root / "specs" / "b.example.yaml"
        if damage == "changed":
            path.write_text("spec: 1\n", encoding="utf-8")
        elif damage == "gone":
            path.unlink()
        else:
            path.with_name("c.example.yaml").write_text("spec: 1\n", encoding="utf-8")
        assert not installed.is_whole()

    def test_the_files_are_compared_once_in_a_process(self, installed):
        (installed.root / "specs" / "b.example.yaml").write_text("spec: 1\n", encoding="utf-8")
        assert installed.is_whole()
        module._checked.clear()
        assert not installed.is_whole()

    def test_a_manifest_that_cannot_be_read(self, installed):
        for text in ("{", "[]", '{"specs": []}'):
            (installed.root / MANIFEST).write_text(text, encoding="utf-8")
            assert not installed.is_whole()

    def test_an_installation_that_was_cut_short(self, installed):
        # The tag is written last, so without it the next check downloads the release again.
        (installed.root / VERSION).unlink()
        assert installed.tag is None
        installed.install(archive_of())
        assert installed.tag == "v1.0.0"


class TestReading:
    def test_the_texts_are_those_of_the_definitions(self, installed):
        texts = installed.texts()
        assert texts is not None
        assert {name: text for name, (_, text) in texts.items()} == {
            name: text for name, text in FILES.items() if name.endswith(".yaml")
        }
        path = installed.root / "base" / "theme.yaml"
        assert texts["base/theme.yaml"][0] == int(path.stat().st_mtime)

    def test_the_texts_follow_an_update(self, installed):
        files = {**FILES, "base/theme.yaml": "spec: 1\nrate_limit: 9\n"}
        del files["specs/b.example.yaml"]
        installed.install(archive_of(files, "v1.1.0"))
        texts = installed.texts()
        assert texts is not None and "specs/b.example.yaml" not in texts
        assert texts["base/theme.yaml"][1] == files["base/theme.yaml"]

    def test_there_are_no_texts_of_another_release(self, installed):
        (installed.root / MANIFEST).write_text("{}", encoding="utf-8")
        assert installed.texts() is None

    def test_there_are_no_texts_that_are_damaged(self, installed):
        (installed.root / BUNDLE).write_text('{"manifest":', encoding="utf-8")
        assert installed.texts() is None

    def test_the_texts_come_back_when_the_files_are_whole(self, installed):
        (installed.root / BUNDLE).unlink()
        module._checked.clear()
        assert installed.is_whole() and installed.texts() is not None

    def test_the_files_of_a_checkout_are_read_themselves(self, installed):
        (installed.root / ".git").mkdir()
        assert installed.texts() is None

    def test_why_and_since_when(self, release):
        manifest = manifest_of(FILES, disabled={"dead.example": {"reason": "gone", "updated": 5}})
        manifest["specs"]["a.example"]["updated"] = 7
        release.install(archive_of(manifest=manifest))
        assert release.disabled() == {"dead.example": "gone"}
        assert release.dates() == {"a.example": 7, "dead.example": 5}

    def test_a_manifest_that_cannot_be_read(self, installed, caplog):
        for text in ("{", "[]", "{}"):
            (installed.root / MANIFEST).write_text(text, encoding="utf-8")
            caplog.clear()
            assert installed.disabled() == {} and installed.dates() == {}
            assert len(caplog.records) == 2

    def test_a_checkout_says_itself_what_is_turned_off(self, tmp_path, caplog):
        folder = tmp_path / "disabled"
        folder.mkdir()
        (folder / "dead.example.yaml").write_text(
            "spec: 1\nbase_url: https://www.dead.example/\ndisabled: closed\n", encoding="utf-8"
        )
        (folder / "odd.example.yaml").write_text("spec: 1\n", encoding="utf-8")
        assert Release(tmp_path).disabled() == {"dead.example": "closed"}
        assert "odd.example.yaml" in caplog.text
        assert Release(tmp_path).dates() == {}
