# AGENTS.md

Guidance for agents working in this repo: **`lncrawl-sourcelib`**, the interpreter for declarative
source definitions. It reads one YAML document per website and produces a novel, a chapter list and
chapter bodies. It is not a feature of a crawler; it is
[Lightnovel Crawler](https://github.com/lncrawl/lightnovel-crawler)'s next core, which is why it
lives on its own.

[docs/format.md](docs/format.md), the Source Definition Format, is **normative**. This package
implements it, so where the two disagree the document is right and the code has a bug. A format change
starts there. [docs/repository.md](docs/repository.md) is the contract with the repositories that hold
definitions, and [docs/design.md](docs/design.md) says why things are as they are. Code cites them as
"format section 6.9" and "repository contract section 2", and
[tests/test_documentation.py](tests/test_documentation.py) fails when a key, step, point, placeholder or
cited section exists on one side only.

The definitions this interprets live in [lncrawl/sources](https://github.com/lncrawl/sources), which
also carries the author-facing guides. This file is about the interpreter.

## Skills

Deep, task-scoped knowledge lives in `.claude/skills/`. **Read the matching skill before starting
work in its area.**

| Skill                 | Use when                                                                |
| --------------------- | ----------------------------------------------------------------------- |
| `extend-the-format`   | Adding a step, a hook point, a placeholder or a model field              |
| `releasing`           | Cutting a release, changing CI, or shipping a fix a definitions repo needs |

## The one hard rule

**Never `import lncrawl`.** CI asserts it ([tests/test_decoupling.py](tests/test_decoupling.py)), and
the consequence is that the models, the crawler protocol and the transform registry all live here. The
crawler has no copies of its own: it uses these models as they are, so changing one changes the app.

`scraper` ([lncrawl-scraper](https://pypi.org/project/lncrawl-scraper/)) is the only sibling
dependency, and it is an **extra**: validating, resolving and transforming need no HTTP stack, so
`pip install lncrawl-sourcelib` stays light and `[fetch]` adds one. Import it lazily, never at module
scope in a path a validation-only install reaches.

## Commands

Toolchain: [uv](https://docs.astral.sh/uv/). [pyproject.toml](pyproject.toml) is the source of truth
for the task list, the lint rules, the Python floor and the dependencies.

```bash
uv sync
uv run poe test
uv run poe lint          # ruff, then pyright
uv run poe lint-fix
uv run poe schema        # regenerate the published JSON Schema
```

The CLI runs from the checkout, with the extra for anything that reaches a site:

```bash
uv run --extra fetch sourcelib run try <spec> <novel-url>
uv run --extra fetch sourcelib run search <spec> "<query>"
uv run --extra fetch sourcelib explain <url>
uv run --extra fetch sourcelib -C <definitions> new <novel-url>
```

Commands are grouped by what they act on. `sourcelib spec …` reads documents and is offline;
`sourcelib run …` executes one against a host or its recording; `explain` and `new` are top-level
because they take a URL and no spec. `-C/--root` is a group option and goes before the subcommand;
`--json` stays on the leaf, because scripts pass it last.

## Layout

**The layout is a dependency order, and [tests/test_layering.py](tests/test_layering.py)
enforces it.** Every module has a rank; an import may go down or sideways, never up. Add a
module to `RANKS` there or its test fails.

| Rank | Path            | What it holds                                                      |
| ---- | --------------- | ------------------------------------------------------------------ |
| 0    | `models.py`     | What a crawl produces: Novel, Chapter, Volume, SearchResult        |
| 0    | `core/`         | `transform` (the typed step registry, importing nothing of ours), `template`, `patterns`, `document`, `urls`, `values`, `version` |
| 1    | `spec/`         | `model`, `parse` (YAML 1.2), `inherit` (`extends`), `validate`, `schema`, `lines`, `layout` |
| 2    | `extract.py`    | The extractor engine and the evaluation order                      |
| 2    | `items.py`      | Row reading, volume assignment, sorting                            |
| 2    | `repository.py` | A definitions checkout: the folders, the registry, a host's pace, and `LayeredRepository` for an application with bases of its own |
| 2    | `release.py`    | A published release, and the copy of it that a client keeps        |
| 3    | `net/`          | `protocol` (the Fetcher seam), `client` (every request and its later pages), `wrappers`, `scraper` |
| 4    | `engine/`       | `crawl` (per-crawl state), `stages/` one per stage, `interpreter`, `hooks`, `vars`, `report`, and `guess` for a site without a spec |
| 5    | `tools/`        | `trial`, `draft` (a spec from a link), `explain`, `fixtures`, and `render` for the readable forms |
| 6    | `cli/`          | The click groups                                                    |

Two placements are worth knowing. `Document` is in `core` rather than beside the extractor,
because `net` builds and compares documents without evaluating one. And `spec/` holds the
format only: extraction is rank 2 because it depends on both the model and the registry.

## Invariants that break silently

Each of these has already been got wrong once, and none of them failed loudly.

- **Hook points are derived from the stage set, and the calls honouring them are hand-written.**
  So the enum grows on its own while the code that consults it does not. Five points were once legal,
  bindable and dead, which a spec author cannot debug from outside. The test is parametrised over
  `hook_points()` so a point added later is covered without anyone remembering.
- **A filter yields nothing; a cleanup yields its input unchanged.** Get that backwards and a step
  deletes rows while the crawl still reports success. `FILTERS` in `core/transform.py` is the list.

  The corollary bites harder: **a cleanup with nothing *safe* to do must also change nothing.**
  `drop_leading` removed the first block matching a heading pattern, and on a theme wrapping the whole
  chapter in one element opening with its title that block was the body. A 5435-character chapter came
  out as a 172-character notice with every field reporting `ok`. Any step that removes something needs
  to ask whether what it found is the thing it was looking for.
- **Parallelism is a default, and the rate limit is the constraint.** Pages fetch concurrently
  wherever the termination condition allows, so a worker pool smaller than the declared pace paces
  *slower than the spec asked for*. `while` walks speculatively and must discard anything past the
  first empty page, however tempting the rows on it look, or the chapter list gains a gap.
- **Chapters download in parallel, so nothing a chapter reads may land on the shared `Crawl`.** Go through
  `Crawl.for_chapter()`. A chapter-scoped var used to be shared, and one chapter got another's key.
- **A request goes through `net/client.py`, always.** It is the one place that applies the spec's headers,
  encoding and `render`. A second path is how pages after the first lost all three.
- **Evaluation order is normative, not incidental.** `all` resolves before `pipe` so a pipe maps
  element-wise over a list. Swapping them changes what an existing spec means.
- **A parser wraps fragments and the depth is its choice.** `lxml` adds `<html><body>` and
  `html.parser` adds nothing, so any step reading a node's children must go through `_content_root`
  or it treats scaffolding as content. This produced `<p><html><body>text</body></html></p>` in a
  real recording, and separately made `drop_leading` find no blocks at all.
- **A spec is written by someone not trusted to write code, and a page by nobody at all.** A
  placeholder path once fell back to `getattr`, and `{vars.x.__init__.__globals__}` walked from an
  element to the environment while validation passed. Whatever a spec or a site supplies is read as
  data: a path by key, a page count against a ceiling, an address only as `http` or `https`
  (format section 11). A pattern a spec wrote runs through `core.patterns`, which stops it after ten
  seconds, and never through `re`, which cannot be stopped and holds every other thread meanwhile.
- **An unrecognised step or hook name is a load-time error, never a runtime one.** A spec using
  something this version does not know must fail before the crawl, not per chapter at 3am.
- **Concurrent pages are assembled by page index, never by completion order.** Chapter numbering is
  what a consumer stores and compares, so ordering by completion renumbers a library on every run.
- **A `while` walk ends only where the list does.** At a page with no items, or one the site answers
  with 404 or 410. Any other failure is raised: ending there once gave a novel the chapters before a
  rate-limited page and reported success (format section 6.9).
- **YAML is read as 1.2.** Under 1.1 `on: url` parses as a boolean key and a var silently loses its
  scope, so a document would read correctly in a JavaScript parser and wrongly here.
- **IDNA2008, not the standard library's codec.** That one implements IDNA2003 and maps
  `faß.example` to `fass.example`, which is a different host rather than a different spelling.
- **`spec: 1` versions the model, the step registry and the hook points together.** It moves when the
  meaning of an existing one changes, and not when one is added.
- **A host's pace comes from the *resolved* document.** A three-line spec declares neither
  `base_url` nor `rate_limit` and its base declares both, so anything reading the raw file paces a
  spec that inherits one wrongly. `Repository.pace` is the only place that answers it.

## Backward compatibility

Definitions update themselves and apps do not, so old and new meet in both directions.
[tests/test_compatibility.py](tests/test_compatibility.py) enforces the first two rules.

- **Every spec that works keeps working.** Within `spec: 1` nothing a spec can say is removed, renamed,
  narrowed, made required, or given another meaning or default. [tests/spec-1.txt](tests/spec-1.txt) lists
  all of it. Adding a line is fine. Removing or changing one breaks published specs and needs `spec: 2`
  (format section 1.4), so keep the old name working beside the new one instead.
- **Installed apps get patch releases.** The app accepts every later release of the same minor version, so
  what it imports, and how it calls it, stays within one. A new parameter is optional. Breaking any of it
  takes a new minor version here, and then a release of the app.
- **A new load-time check breaks specs too**, if it refuses one that works. No list can show that, so run
  `sourcelib spec check` over the definitions before releasing one.
- **What is added here cannot be used at once.** An installed app refuses a spec that names something newer
  than its interpreter. `poe compat` in the definitions repository holds specs back until the oldest
  supported app can read them.
- **`spec: 2` has to wait longer.** Version 0.5.7 and older read any number as 1, so they would load such a
  spec and misread it. `poe compat` cannot see that. Publish none while an app with one is supported.

## Anything that changes what a spec produces

The definitions repository records fixtures of real pages and replays them in CI. A change to
extraction, transformation or parsing therefore **invalidates every recording made before it**. That
repository stays on the interpreter in its `uv.lock` until someone upgrades it.

So say it in the changelog entry, plainly, and expect the sequence to be: release here, then upgrade
the lockfile and re-record there. There is no way to have one fixture that satisfies both versions.

## Conventions

- **ruff** and **pyright**, configured in [pyproject.toml](pyproject.toml), which owns line length
  and target version. Markdown is excluded from the formatter: the YAML
  blocks in `docs/` are laid out by hand.
- **Support the lowest Python the package can.** Never raise `requires-python` to satisfy a
  dependency or quiet a type-checker. Users run old interpreters.
- **Field documentation goes in `Field(description=...)`**, not in a comment. Those descriptions
  become the JSON Schema's, which is what drives editor hover text and what a model reads. A `#`
  comment is invisible to all of them.
- **Comments earn their place.** Default to zero. A comment is justified by a *why* the code cannot
  show: the alternative that looks right and is not, the behaviour that forced an odd choice.
- **`CHANGELOG.md`: one line per bullet, kept short.** Never hard-wrap, because the release workflow
  lifts a section out verbatim and the renderer turns a single newline into a line break. A bullet
  states what changed and stops. No bold lead, no rationale, no measurements: those belong in the
  reply or the plan. The one bullet that earns more is an upgrade action, written as a bold clause.
- **`README.md` is the PyPI long description**, so every link in it must be absolute. Relative paths
  resolve on GitHub and 404 there.
- Prose reads like a person wrote it. Sparing em-dashes; prefer a full stop, a colon or a comma.

## Commits

- **Never commit or push automatically.** When work is done, pause and draft a commit message for
  the user. Only run `git commit` when asked in that moment; prior approval does not carry over.
- **No AI attribution trailers.**
- Imperative subject, no type prefix. Body bullets for anything non-trivial. The reasoning belongs in
  the reply or the code, not in git history.
