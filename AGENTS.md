# AGENTS.md

`lncrawl-sourcelib`: the interpreter for source definitions. It reads one YAML document per website, and produces a novel, a
chapter list and chapter texts. The definitions are in [lncrawl/sources](https://github.com/lncrawl/sources), and the app that
uses this is [Lightnovel Crawler](https://github.com/lncrawl/lightnovel-crawler).

- **[docs/format.md](docs/format.md) is the rule.** Where the code disagrees, the code is wrong, and a change to the format
  starts there. It is long: find the section with `grep -n "^#" docs/format.md` and read only that.
- [docs/repository.md](docs/repository.md) is the contract with repositories of definitions, and
  [docs/design.md](docs/design.md) has the reasons.
- `tests/test_documentation.py` compares the names in the format and in the code.

## Skills

In `.claude/skills/<name>/SKILL.md`: `extend-the-format` for a new step, hook point, placeholder or key, and `releasing`.

## Commands

```bash
uv sync
uv run poe lint          # ruff and pyright. Run it before you finish
uv run poe lint-fix
uv run poe test
uv run poe schema        # regenerate the JSON Schema
uv run --extra fetch sourcelib run try <spec> <novel-url>     # [fetch] is needed for anything that reaches a site
uv run --extra fetch sourcelib explain <url>
```

`sourcelib spec ...` reads documents offline, and `sourcelib run ...` runs one. `-C <folder>` goes before the subcommand,
`--json` last.

## Two hard rules

1. **Never `import lncrawl`** (`tests/test_decoupling.py`). The app uses the models of this package as they are, so changing
   one changes the app. `scraper` is an extra: import it inside a function, never where a validation-only install gets to.
2. **Imports go down or sideways, never up** (`tests/test_layering.py`). Add a new module to `RANKS` there.

| Rank | Path                                          | Holds                                                         |
| ---- | --------------------------------------------- | ------------------------------------------------------------- |
| 0    | `models.py`, `core/`                          | the models, and steps, templates, documents, addresses        |
| 1    | `spec/`                                       | the format only: model, parsing, `extends`, validation, schema |
| 2    | `extract.py`, `items.py`, `repository.py`, `release.py` | reading values and rows, a checkout, a release      |
| 3    | `net/`                                        | every request and its later pages (`client.py`)               |
| 4    | `engine/`                                     | the crawl: stages, hooks, vars, and guessing without a spec   |
| 5, 6 | `tools/`, `cli/`                              | drafts, trials, fixtures, and the commands                    |

## Invariants that break without an error

Each was wrong once.

- **Hook points follow from the stages, but the calls are written by hand.** A new stage field adds a point that nothing calls.
  The test over `hook_points()` finds it.
- **A filter that does not match yields nothing. A cleanup yields its input unchanged**, also when there is nothing *safe* to
  remove: `drop_leading` once took a whole chapter for its heading. `FILTERS` in `core/transform.py` is the list.
- **Pages load in parallel, and the pace of the spec is the limit.** They are put together by page number, never in the order
  they arrive. `while` walks ahead, and drops everything after the first empty page.
- **A `while` walk ends at a page without items, or a 404 or 410.** Any other failure is raised (format section 6.9).
- **Chapters load in parallel**, so what one reads goes through `Crawl.for_chapter()`, never on the shared `Crawl`.
- **Every request goes through `net/client.py`**, which applies the headers, the encoding and `render` of the spec.
- **The order of evaluation is part of the format**: `all` before `pipe`.
- **A step that reads the children of a node goes through `_content_root`.** `lxml` adds `<html><body>`, and `html.parser`
  does not.
- **Specs and pages are not trusted** (format section 11). A path is read by key, never with `getattr`. A page count has a
  ceiling, an address is `http` or `https`, and a pattern runs through `core.patterns`, never `re`, which cannot be stopped.
- **An unknown step, key or hook name is an error when the spec loads**, never later.
- **YAML is read as 1.2**, where `on:` is a word and not a boolean. **Hosts use IDNA2008**, not the codec of Python.
- **The pace of a host comes from the merged document** (`Repository.pace`), since a spec can inherit it.

## Compatibility

Definitions update by themselves, and apps do not (`tests/test_compatibility.py`).

- **Every spec that works keeps working.** Within `spec: 1` nothing is removed, renamed, narrowed, made required, or given
  another meaning or default. `tests/spec-1.txt` lists it all: add lines, never change or remove one.
- **Installed apps get patch releases.** What they import, and how they call it, stays the same within a minor version. A new
  parameter is optional. Anything else needs a new minor version, and then a release of the app.
- A new check at load time can refuse a spec that works. Run `sourcelib spec check` over all definitions first.
- Definitions cannot use what you add until the oldest supported app can read it. Publish no `spec: 2` while an app with
  version 0.5.7 or older is supported, as it would read it as 1.
- **A change to what a spec produces makes every fixture in the definitions repository wrong.** Say so in the changelog. Release
  here first, then raise the lock file and record again there.

## Conventions

- **Never raise `requires-python`** for a dependency or a type checker.
- **Describe a field with `Field(description=...)`**, not in a comment: it ends up in the schema and in editors.
- Comments are rare, and say why.
- `CHANGELOG.md` becomes the release notes. Never wrap a line in it. A bullet says what changed, and stops. Only what somebody
  has to do when they upgrade gets more, in bold.
- Links in `README.md` are absolute, as it is also the page on PyPI.
- **Never commit or push unless the user asks for it in that moment.** Draft the message instead: an imperative subject without
  a type prefix, bullets for a change that is not trivial, no AI attribution.
