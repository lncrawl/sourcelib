---
name: releasing
description: Release lncrawl-sourcelib to PyPI. Use for a version bump, its workflows, or when lncrawl/sources needs a fix from here.
---

# Releasing sourcelib

1. `uv run poe lint` and `uv run poe test`.
2. **Patch or minor?** Installed apps get patch releases, so one never removes or changes what they import
   (`tests/test_compatibility.py`).
3. **Does a spec now produce something else?** Then say so in the changelog, and see below.
4. Write the section in `CHANGELOG.md`. It becomes the release notes as it is, so **never wrap a line**. Add the `compare` link at
   the bottom.
5. Run **Bump Version** in the Actions tab. It commits, pushes the tag and starts **Release**, and that starts **Publish**.

PyPI can answer 404 for a minute after the upload. Look for `200 OK` in the log before you call it a failure, and install with
`--no-cache`.

`spec:` is the version of the format, not of the package (`extend-the-format` skill).

## Afterwards, in `lncrawl/sources`

Its lock file holds the version that runs the checks. So for it to use this release:

1. `uv lock --upgrade-package lncrawl-sourcelib`, then `uv sync`. A plain `uv sync` puts the old one back.
2. `uv run sourcelib spec schema -o schema/source.v1.json`.
3. If specs produce something else now, record the fixtures again, and run `poe all`.
