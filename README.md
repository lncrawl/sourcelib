# lncrawl-sourcelib

Interpreter for declarative light-novel source definitions.

A source definition describes how to read one website as **data** rather than as code: one
YAML document per host, validated against a published schema and interpreted at runtime.
The [Source Definition Format](https://github.com/lncrawl/sourcelib/blob/main/docs/format.md)
says what a definition may contain and what it means. It lives here so that a change to it and
the code honouring it are one commit. Where the two disagree, the document wins and the package
has a bug.

The definitions themselves live in [lncrawl/sources](https://github.com/lncrawl/sources), which
also carries the guides for writing one.

```bash
pip install lncrawl-sourcelib          # validate, resolve and transform
pip install lncrawl-sourcelib[fetch]   # ...and reach a site
```

Fetching is an extra. Validating a spec needs no HTTP stack, and the definitions repository's
CI and anyone only writing YAML should not have to install a TLS impersonation library.

## What it does

Offline, on a checkout of the definitions repository:

```bash
sourcelib spec check                          # resolve and validate every document
sourcelib spec resolve specs/example.com.yaml # what a spec actually says once merged
sourcelib spec schema -o schema.json          # the JSON Schema editors read
sourcelib run replay                          # replay recorded pages
sourcelib run replay example.com              # only that host's
```

Against a live site, which is what the `fetch` extra is for:

```bash
sourcelib new <novel-url>                                # find the base that reads a site, save the spec
sourcelib explain <url>                                  # a structural digest, for writing a spec
sourcelib run try specs/example.com.yaml <novel-url>     # run one spec, field by field
sourcelib run search specs/example.com.yaml "<query>"    # the only thing that tests a search stage
sourcelib run record specs/example.com.yaml <novel-url>  # save the pages as a fixture
```

`new` tries every base in the checkout and keeps the one that reads the novel and most of the
chapters it looks at, so a site on a known platform needs no selectors. It saves nothing when no
base fits, and never replaces a file. `--dry-run` prints the spec instead of saving it.

`run try` reports each field and exits non-zero on a failure, so an agent loop needs no output
parsing. `--json` emits the same thing structurally. `--pages FILE` keeps the pages it fetches and
answers from the file on the next run, so changing a selector does not ask the site again.

```python
from sourcelib import Repository

repository = Repository(".")
for problem in repository.problems("specs/example.com.yaml"):
    print(problem.line, problem)
```

`problems`, `raw` and `read` also take the document's text, for one that is not saved yet.

`Repository` is the object every command takes: it owns the folder layout, the registry of
which spec serves which host, and the pace a host declares once `extends` is resolved.

`resolve` matters more than it looks. A spec can inherit through a chain of bases, so
"what am I actually running" has to be answerable in one command or a deep chain becomes
undebuggable.

## Development

```bash
uv sync
uv run poe test
uv run poe lint          # ruff, then pyright
uv run poe lint-fix
```

`[tool.poe.tasks]` in `pyproject.toml` is the full list.

The CLI runs from the checkout the same way, with the extra when a command reaches a site:

```bash
uv run sourcelib spec check <path-to-sources-checkout>/specs --strict
uv run --extra fetch sourcelib run try <path>/specs/example.com.yaml <novel-url>
```

To work on a spec and the interpreter together, run the CLI from the definitions checkout
against this one, so an edit here takes effect without reinstalling:

```bash
uv run --with-editable <path-to-this-checkout> --with lncrawl-scraper \
  sourcelib run try specs/example.com.yaml <novel-url>
```

The crawler resolves this package as an ordinary dependency. To point it at a checkout instead,
install it into the crawler's environment and then use `uv run --no-sync` there, because a
plain `uv run` re-syncs from the lock file and drops the override:

```bash
uv pip install -e <path-to-this-checkout>
uv run --no-sync python -m lncrawl ...
```

## Why it is its own package

It is not a feature of the crawler; it is the crawler's next core. Built inside the crawler
it would grow references into the code it replaces, and swapping it in would become a
rewrite instead of a dependency bump.

**This package never imports the crawler**, and its CI asserts that. It also means the
definitions repository can validate itself with no application in the loop.

## Licence

Apache-2.0. The crawler is GPL-3.0-or-later, and Apache-2.0 feeds a GPL-3 application
without friction. Nothing here is copied or adapted from the crawler's sources.
