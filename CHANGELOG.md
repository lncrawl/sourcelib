# Changelog

All notable changes to this project are documented here. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.6.9] - 2026-12-31

### Added

- `Guesser` in `engine.guess` reads a site that no spec describes, by the shape of its pages, and says how sure it is of the chapter list. The crawler had this before.
- `UndescribedFetcher`, a `ScraperFetcher` for such a site. It takes the encoding a page names in its markup, and gives a browser 45 seconds. Specs are read as before.
- `Release` in `release` installs a published release of the definitions, and says whether the copy is whole. The crawler had this before.
- `LayeredRepository` reads bases that an application keeps itself, and texts that are not saved yet, by the same rules for `extends`.

### Fixed

- `extends` with a list or the name of a folder is reported as a problem of the spec. It ended in a `TypeError` or an error of the file system.

## [0.6.8] - 2026-12-31

### Added

- A recording keeps a digest of each sampled chapter, and a replay reports other text of the same length. A recording made before this has none until it is recorded again, and stays valid.

### Changed

- A page is parsed when its tree is first read. A JSON answer is no longer parsed as markup, and a page the parser refuses fails where it is read and not where it is fetched. Recordings stay valid.
- `paragraphs` parses a paragraph again only where its text cannot be told without. The output is the same.

## [0.6.7] - 2026-12-31

### Added

- `WrongAddress`, a `CrawlError`, for an address that lacks what the source reads from a novel's, which is mostly the address of a chapter. It was a `TemplateError` about a placeholder.
- A fetcher can name the errors of a cancelled request in `cancelled`. `ScraperFetcher` does.

### Changed

- A trial says in the scraper's own words why a site or a browser gave no page, as `explain` and `new` do. It had the line meant for a log.

### Fixed

- A crawl that is cancelled ends there. The next alternative in `from` was asked, a var with `renew` was read again, and the error said that the site gave no document.
- A rendered page has the address the browser ended at and the status it came with. Relative links on a page that was redirected went to the wrong place. Recordings stay valid.
- A rendered list that ends with a `404` or `410` ends there also where `wait_for` is set. This needs `lncrawl-scraper` 1.22.1.

## [0.6.6] - 2026-12-31

### Changed

- When alternatives in `from` fail and the stage comes out empty, the error has theirs as its cause, in an `ExceptionGroup`. An app can tell from them that the site refused for a while. Recordings stay valid.

## [0.6.5] - 2026-12-31

### Fixed

- `explain` leaves out class names and ids that CSS would have to escape, such as `dark:hover:bg-gray-700`. The selectors it printed with them were not valid. Recordings stay valid.

## [0.6.4] - 2026-12-30

### Changed

- `run try`, `run record` and `new` read their sample chapters in a crawl that has not read the novel, as an app does. A spec whose chapter needs the novel's page or the list's now fails there. Recordings stay valid.
- The format says what a chapter that is read on its own can use (section 7.1).

### Fixed

- A `null` deletes an inherited key however many ancestors set it. Only the nearest one used to lose it, and the value of the one above came back. No published definition resolves differently, so recordings stay valid.
- The JSON Schema accepts `null` for a name in a mapping, such as `fields: { volume: null }`, as the format says. A definitions repository has to generate its copy again.

## [0.6.3] - 2026-12-30

### Fixed

- A chapter downloaded without reading its novel first can use a var with `on: url`, which failed with "has not been fetched yet". Recordings stay valid.

## [0.6.2] - 2026-12-30

### Changed

- Definitions are read about five times faster where PyYAML has its C parser, as its wheels do. What is accepted and what is refused stays the same. Recordings stay valid.

## [0.6.1] - 2026-12-29

### Added

- `SOURCELIB_APP_NAME` is the name given at a site that challenges every browser and lets in a client that says what it is. It is `lncrawl` by default, and an empty value never asks that way. It needs a scraper that has `app_name`.
- The hidden browser presses the box of a check that waits for a click, where the scraper can. `SOURCELIB_TICK=0` leaves the box alone.

## [0.6.0] - 2026-12-27

### Changed

- **The `regex` package is now required**, 2022.10.31 or newer, and an app has to allow `lncrawl-sourcelib` 0.6 to take this release.
- **A hook path must name a file in `hooks/`**, as the repository contract says. Any other Python file in the checkout is refused.
- Fetching needs `lncrawl-scraper` 1.12.0 or newer. With it a challenged host is solved with Chrome on a plain `fetch` install, which never had the `websockets` package the solver used to wait for.
- A pattern in a spec is stopped after ten seconds on one text, as an error that names it. It used to run until it finished, and nothing else in the program moved meanwhile.
- A pattern is still read by the rules of Python's `re`, and one that `re` refuses is refused. It is now run by `regex`, whose `\w`, `\b` and `\s` part from `re` on a few characters: a combining mark counts as part of a word, and a superscript or a fraction does not. No pattern in the published definitions reads its recorded pages differently, so recordings stay valid.
- One stage reads at most 10 000 pages, and a walk that would pass that is an error. `Client(max_pages=...)` sets another number.
- Only `http` and `https` addresses are requested, also where a link on a page or a form's `action` gives the address.
- A recording and a `--pages` file no longer hold `Set-Cookie` headers. One made before keeps its own until it is recorded again.

### Fixed

- A placeholder reads each name of its path as a key and never as an attribute, so a spec can no longer read this program's own modules or environment through a path such as `{vars.x.__class__}`. Recordings stay valid.
- A document whose aliases stand for more than 100 000 values, or name the value they are inside, is refused instead of being read for hours.
- A `while` walk no longer ends at a page that could not be fetched, which left a novel with only the chapters before that page and no error. It ends at a page with no items, or one the site answers with 404 or 410, and any other failure is an error. A site that answers a page past its last one with another status now fails where it used to stop. Recordings stay valid.
- A pager naming an enormous last page is an error before anything is fetched, where it used to run out of memory.
- A `"` in a value that `lines_to_html` writes as an attribute no longer ends the attribute. Recordings stay valid.

## [0.5.10] - 2026-12-27

### Changed

- **Python 3.11.5 or newer is required**, because `soupsieve` 4 needs it.
- Fetching needs `lncrawl-scraper` 1.11.0 or newer. With it, a page fetched with `render` opens a window in the `headed` browser mode.

### Fixed

- A small page of nested elements can no longer keep a selector busy for minutes (CVE-2026-126190). `soupsieve` 4.0.0 or newer is required for that. Recordings stay valid.

## [0.5.9] - 2026-12-26

### Added

- `sourcelib run try --pages FILE` keeps every page it fetches in the file and answers from it on the next run, so a spec can be changed without asking the site again.
- `sourcelib run replay` takes hosts or spec paths and replays only those. With none it replays every recording, as before.

## [0.5.8] - 2026-12-26

### Changed

- The JSON Schema no longer has `x-generator`, so it changes only when the format does.
- `sourcelib spec schema --check` compares the content of the file and ignores its formatting.

### Fixed

- A definition whose `spec` is newer than this version reads is refused, also where only a base it extends is newer.

## [0.5.7] - 2026-12-26

### Fixed

- A cover read from JSON-LD is a working address where the page gives an `ImageObject` or a list, and is left out where it gives neither that nor text.
- Authors read from JSON-LD are kept where the page gives a list of them or a plain name.
- A JSON-LD `description` that is an object no longer ends the crawl, and a `name` that is one no longer becomes the title.
- **Make the recording again for a site that got no authors before and gets them now.** Other recordings stay valid.

## [0.5.6] - 2026-12-25

### Fixed

- **Volume 1 holds the first chapters on a site that lists the newest first.** Volumes were numbered in the order of the page and the chapters turned around after that, so the volumes ran backwards while the chapters did not. This applies to volumes made from `chapters_per_volume` and from headings. A number that the site gives is kept, and recordings stay valid.

## [0.5.5] - 2026-12-25

### Changed

- **Fetching needs `lncrawl-scraper` 1.10.0 or newer.** Where a site needs a click, its browser window opens after 45 seconds at most, and the terminal says so. What a definition produces does not change, so recordings stay valid.

## [0.5.4] - 2026-12-25

### Fixed

- **A table keeps its rows and cells.** `paragraphs` ended a paragraph inside a cell, which broke the table around it into loose pieces, so the status screens of many stories lost their layout. A table with two or more filled cells now stays one, and a table with a single cell becomes ordinary paragraphs. **Recordings with a table in a chapter need to be made again.**

## [0.5.3] - 2026-12-25

### Fixed

- **A page reads the same on Windows as elsewhere.** The parser in Windows builds of `lxml` kept the line endings some sites send, so text from them had stray characters and their recordings failed to replay there. Nothing changes on Linux and macOS.

## [0.5.2] - 2026-12-25

### Fixed

- **Text in angle brackets is no longer lost from a chapter.** `paragraphs` wrote the text of a page without escaping it, so `<Fire Ball>` or `<Status>` in a story came out as an unknown tag, which readers do not show. A stray `<!` could also break the e-book made from it. `lines_to_html` had the same fault. Chapters that hold a `<`, `>` or `&` now come out different, so download them again to get the missing words.

## [0.5.1] - 2026-12-25

### Added

- **A hook can send raw bytes**, with `ctx.session.fetch("POST", url, data=...)`, which is what a site with a binary API needs. What existing specs produce is unchanged.

## [0.5.0] - 2026-12-25

### Added

- **A definition can read a novel's `status`, `alt_titles` and `translators`.** The status becomes `ongoing`, `completed`, `hiatus` or `cancelled` whatever language the site uses. Recordings made before this still replay.

### Changed

- **Python 3.11 or newer is required.** Older versions no longer get security fixes, and the fixed versions of several dependencies have dropped them.

## [0.4.3] - 2026-12-25

### Added

- **The JSON Schema names the pipe steps with what they do, the hook points, the usual fields of a row, and the placeholders of each stage**, so an editor can suggest them. What a spec produces is unchanged.

## [0.4.2] - 2026-12-25

### Fixed

- `sourcelib new` opens a browser only when no base reads the site without one. Where a browser was installed, one base waited about a minute in it on every site.

## [0.4.1] - 2026-12-25

### Added

- `sourcelib.tools.draft.blank` gives a document to fill in by hand, for a site that cannot be reached to draft from.

## [0.4.0] - 2026-12-25

`spec` is still 1, and no source produces anything different.

### Added

- `sourcelib new <novel-url>` writes the spec for a site on a known platform. It tries every base in the checkout and saves the one that reads the novel and its chapters. `sourcelib.tools.draft` does the same from Python.
- `Repository.problems` lists everything wrong with a document, each with its line. `spec check` prints those lines.
- `Repository.raw`, `Repository.read`, `run_trial` and `run_search_trial` take a document's text, for one that is not saved yet.

### Changed

- `spec check` refuses a document in `specs/` or `disabled/` whose `base_url` is for another host than its filename.

## [0.3.0] - 2026-12-24

`spec` is still 1. Every published source validates and replays as before.

### Changed

- The format is now the **Source Definition Format**, in `docs/format.md`. It was RFC-0001. The repository contract and the design notes are separate documents.
- More mistakes are refused at load: a `User-Agent` header, a duplicate request name, an undeclared var, a var that names another var, a broken selector or pattern, a wrong step argument, a named pipe with a step's name, and a served list without rows or a `url` field.
- `{username}` and `{password}` are gone. No template could use them.

### Fixed

- `default` applies after `fallback`. It came first, so a `fallback` beside it never ran.
- A row missing what its `url` template needs is skipped. It ended the crawl.
- A volume heading with a declared but empty title is skipped.
- A spec-level header built from a var no longer goes with the request that reads the var.
- A search made only of hooks runs, and `search.request` is given the query.
- A language declared by a spec is reduced to its primary subtag, as a detected one was.

## [0.2.0] - 2026-12-24

A rewrite of the layout, the request engine and the command line. `spec: 1` keeps its meaning and gains a few keys.

### Added

- `*` in a JSON path reads every entry, so `genres.*.name` and `volumes.*.chapters` need no hook.
- `regex` with `json` decodes the JSON after a match, for data in `window.__DATA__ = {...};`. Works on fields and on item lists.
- `{page}` in a stage's own request pages a POST, a form or a GET without a separate `paginate.url`.
- A field of a JSON row may use `css`, `regex`, `attr` and `fallback`. They were ignored.

### Fixed

- Pages after the first now carry the spec's headers and encoding.
- A chapter-scoped var is no longer shared between chapters downloading in parallel.
- `renew` works. It was documented and never called.
- `{chapter.*}` resolves in a chapter field's `const`.
- A var may use a named pipe, and `{origin}` in its `const`.
- Placeholders inside a nested `payload` are filled in and validated.
- `regex` reads the page as served. It read re-serialised markup, so a pattern may now meet an entity such as `&nbsp;` where it met the character.
- `render` with `post` or `form` is refused at load, since a browser sends no body.
- A `paginate` that never ends or never advances is refused at load.

### Changed

- **The package is laid out as a dependency order, and a test enforces it.** Every module has a rank and an import may go down or sideways, never up. Previously `spec/` held the extraction engine while `fetch` and `runtime` sat beside it, so nothing said which way anything pointed and the layout could only be learned by reading all of it. `models` and `core` are rank 0, `spec` is 1, `extract`/`items`/`repository` are 2, `net` 3, `engine` 4, `tools` 5, `cli` 6.

- **Every import path moved.** `sourcelib.runtime` is `sourcelib.engine.interpreter`, `sourcelib.http` is `sourcelib.net.scraper`, `sourcelib.fetch` splits into `sourcelib.net.{protocol,client,wrappers}`, `sourcelib.registry` is `sourcelib.repository`, `sourcelib.transform` and `sourcelib.interpolate` are `sourcelib.core.{transform,template}`, `sourcelib.spec.{extract,items}` are top-level, and `spec.{loader,resolve,checks}` are `spec.{parse,inherit,validate}`. `Interpreter`, `Registry`, `Novel` and the rest are re-exported from `sourcelib` itself, which is the import worth using.

- **The command line is click, and its commands are grouped.** `sourcelib spec check|resolve|schema` for documents, `sourcelib run try|search|record|replay` for executing one, and `explain` at the top level because it takes a URL and no spec. `try-search` is `run search`; `check --fixtures` is `run replay`, which it should always have been, since as a flag it ignored `check`'s own arguments. `-C/--root` is now one group option instead of being declared on six commands; `--json` stays on the leaf commands, because scripts pass it last.

- **`Repository` is a type.** The folder layout, the host-to-filename rule, the registry, the fixture location and the pace a host declares were known in five modules that never referenced each other. One of those facts, the declared `rate_limit`, was resolved only inside a command line helper and only for `try`, so any other caller reaching a site ignored a pace its base had set on purpose.

- **The interpreter is four stage modules over a shared `Crawl`.** It was one 500-line class in which the chapter-and-volume assembly appeared twice, once for a declared table of contents and once for a hooked one, so a fix to either reached one of them.

- **The Python floor is 3.10**, and the annotations are `list[str]` and `X | None` throughout.

- **`lncrawl-scraper` 1.9 or newer** for the `fetch` extra, where a browser can be launched on a tor-pool exit. Under 1.8 a challenged host held on a pool endpoint failed the solve it needed and `render` raised on the first call.

- **A failed retrieval is diagnosed by the scraper.** `explain` reported `str(error)`, which collapsed a block, a challenge, a DNS failure and a 404 into one line. It now reports through `scraper.failure`, and falls back to the old text where the extra is absent.

- **Emptiness has one definition.** Four modules each had their own and two disagreed about an empty mapping, which now counts as blank everywhere. The one reachable difference is `drop_empty` over a list of JSON objects, which now drops `{}` rather than keeping it. No recording in the definitions repository exercises it: all 104 replay unchanged.

### Removed

- `{hook: <path>}` as a pipe step. It passed validation and failed on every chapter.
- `request` on `toc.items` and `toc.volumes`, which nothing read.

- `read_items`, `load_file` and `interpolate.context_for`, which nothing but the tests called. `read_items` was `read_rows` followed by `sort_rows`, which is what the interpreter does directly.
- `RecordedFetcher` and `ReplayFetcher` are one `net.wrappers.MappingFetcher`. They were near-identical classes in two modules, so a fix to how a replayed response is built reached only one of them.
- `spec.checks.derived_capabilities` is `spec.validate.capabilities`.

## [0.1.11] - 2026-08-12

### Added

- `SOURCELIB_BROWSER=headed` forces the solver to open a window up front, for a run someone is watching.

### Fixed

- `render` reached only a stage's first page. The pages after it came from a plain GET, which a challenged host refuses.
- A field template naming a sibling declared below it is refused at load time. It rendered empty, and where the field was required every row dropped.

## [0.1.10] - 2026-08-12

### Fixed

- **A form was always sent as UTF-8, whatever `encoding` said.** RFC-0001 section 3.6 requires the opposite — values in `form` are encoded with the source's `encoding` before percent-encoding — and a site serving a legacy encoding expects its search terms in it. Nothing failed: measured against a GBK host, the search endpoint answered 1,336 bytes and no rows for a UTF-8 body and 3,954 bytes with the novel for the same query as GBK, so the stage returned an empty result rather than an error. A query the named encoding cannot spell, or a codec that does not exist, falls back to the old behaviour rather than failing a stage the caller can still use. The request body changes, so a recorded search on a source that declares a non-UTF-8 `encoding` has to be re-recorded.

## [0.1.9] - 2026-08-11

### Changed

- The `fetch` extra requires scraper 1.8, where `on_decoy: "warn"` reports a suspected decoy without refusing it and a verdict expires. Under 1.7 a page the guard flagged once was refused on every later run, which took whole hosts out of reach: a chapter whose prose shares little vocabulary with the table of contents it was found on reads as off-topic, and three measured at 13,403, 11,210 and 13,190 characters were refused on the run after they were read successfully.

## [0.1.8] - 2026-08-10

### Added

- `count`, a list step giving how many entries arrived. For the pager that reports its length by how many options it has rather than by what any of them says: several themes render one `<option>` per page and give every one the same `value`, leaving the page total in the count and nowhere else. Such a stage had to fall back to `while`, which walks speculatively; on one host the same novel took over ten minutes that way and twenty-one seconds with `last`.

## [0.1.7] - 2026-08-06

### Added

- The browser solver runs in `auto` mode: hidden first, a window only when that fails and only where a display exists, so a challenge that wants a person can be cleared by one.
- `ItemList.script`, naming an element whose JSON carries the rows, for a page that renders its list from a payload rather than into markup. RFC-0001 section 3.8.

### Fixed

- A stage's default request no longer renders the address it was given. A URL read off a page went through the template renderer a second time, so a site whose markup contains braces had its own text read as a placeholder and the crawl failed naming a placeholder the spec never wrote.
- A solver is configured only when its transport is installed too. Without it the solver was built and raised on first use, so a host the browser never reached looked like a host that refused.

## [0.1.6] - 2026-08-05

### Added

- `try-search`, running a spec's search stage against a live query. Takes a path and a query, no novel URL.
- A browser solver is configured when the machine has one, so `request.render` works and a challenged host can be reached. Needs `lncrawl-scraper[cdp]` and a Chromium-family build; absent, nothing changes.

### Fixed

- `json` with `css` on one item list parses, then selects. It selected first and found nothing.
- An extraction no longer edits the document. A node pipe rewrote the shared tree, so a stage reusing it through `page` read a page an earlier stage had rewritten: one host's chapter list went from 77 rows to none, and the toc was blamed.
- `const` is interpolated, as section 3.4 has always said, so a field can be produced from `vars` alone.
- Templates are validated at load time. An unknown placeholder, an unknown filter and a placeholder used outside its stage all passed `check` and were found by a crawl.

### Changed

- A var's `const` may not name another var, and is refused at load time. RFC-0001 section 3.5.

## [0.1.5] - 2026-08-05

### Added

- `paginate.step`, how much `{page}` advances between pages.
- `require` on an item list, naming further fields a row cannot do without.
- A `strip_matching` step, removing an element whose text matches a pattern.
- `check_response` and `login` are called.

### Fixed

- A pipe naming a step that does not exist passed validation.
- A `require` naming an undeclared field is refused at load time.
- The JSON Schema rejected the `null` that deletes an inherited key.
- A pipe fed by `all: true` was type-checked as though it took a scalar.

### Changed

- `spec` increments on a change in meaning, not on an addition.

## [0.1.4] - 2026-08-05

### Changed

- `paginate.count` is renamed `last`, and `paginate.limit` is gone.

### Added

- A `min` transform step, the counterpart to `max`.
- `paginate.first`, the number a site gives its first page.
- Pages are fetched in parallel wherever the termination condition allows. `paginate.concurrent: false` turns it off.
- `try --toc-pages N` caps the chapter-list walk.

### Fixed

- `rate_limit` was never passed to the fetcher.
- `--sample` capped at three. Samples now spread evenly across the list.
- `drop_leading` could delete a whole chapter and still report `ok`.

## [0.1.3] - 2026-08-04

### Changed

- `lxml` is the default parser, and a dependency. **A fixture recorded before this release will not replay.**

### Fixed

- Five hook points were legal, bindable and never called.
- A parsed fragment carried the parser's `<html><body>` wrapper into its output.
- `paragraphs` leaked a BeautifulSoup warning to stderr.

## [0.1.2] - 2026-08-04

### Fixed

- `from` gave up on the first alternative that failed unexpectedly.
- `from` never checked whether an alternative produced items.
- A URL template's doubled slash reached the site.
- A `page` naming a request that had not run failed mid-crawl rather than at load time.

## [0.1.1] - 2026-08-04

### Fixed

- A chapter body was unreadable whenever its pipe began with one of six steps.
- `explain` answered a failed retrieval with a traceback.

## [0.1.0] - 2026-08-04

First release. Implements [RFC-0001](docs/0001-source-definition.md) at `spec: 1`.

### Added

- The source definition model, with the JSON Schema generated from it and stamped with the version that produced it.
- `extends` resolution: scalars replace, mappings merge, `fallback` prepends, every other list replaces.
- The transform registry, typed, with a pipe whose types do not connect refused at validation time.
- The extractor engine: `css`, `json`, `regex`, `header` and `const`.
- Requests and pagination: three termination conditions, `from` alternatives, and form harvesting.
- The interpreter, producing a novel, a table of contents with volumes, and bodies joined across pages.
- Hooks, bound by point name and refused if they import another host's implementation.
- `sourcelib try`, reporting what every field produced and naming the spec field that failed.
- `sourcelib explain`, a structural digest of a page.
- `sourcelib record` and offline replay.

### Notes

- YAML is read as 1.2, not PyYAML's 1.1.
- IDNA2008 is required, not the standard library's codec.
- Fetching is an extra. A base install validates, resolves and transforms with no HTTP stack.

[0.6.9]: https://github.com/lncrawl/sourcelib/compare/v0.6.8...v0.6.9
[0.6.8]: https://github.com/lncrawl/sourcelib/compare/v0.6.7...v0.6.8
[0.6.7]: https://github.com/lncrawl/sourcelib/compare/v0.6.6...v0.6.7
[0.6.6]: https://github.com/lncrawl/sourcelib/compare/v0.6.5...v0.6.6
[0.6.5]: https://github.com/lncrawl/sourcelib/compare/v0.6.4...v0.6.5
[0.6.4]: https://github.com/lncrawl/sourcelib/compare/v0.6.3...v0.6.4
[0.6.3]: https://github.com/lncrawl/sourcelib/compare/v0.6.2...v0.6.3
[0.6.2]: https://github.com/lncrawl/sourcelib/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/lncrawl/sourcelib/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/lncrawl/sourcelib/compare/v0.5.10...v0.6.0
[0.5.10]: https://github.com/lncrawl/sourcelib/compare/v0.5.9...v0.5.10
[0.5.9]: https://github.com/lncrawl/sourcelib/compare/v0.5.8...v0.5.9
[0.5.8]: https://github.com/lncrawl/sourcelib/compare/v0.5.7...v0.5.8
[0.5.7]: https://github.com/lncrawl/sourcelib/compare/v0.5.6...v0.5.7
[0.5.6]: https://github.com/lncrawl/sourcelib/compare/v0.5.5...v0.5.6
[0.5.5]: https://github.com/lncrawl/sourcelib/compare/v0.5.4...v0.5.5
[0.5.4]: https://github.com/lncrawl/sourcelib/compare/v0.5.3...v0.5.4
[0.5.3]: https://github.com/lncrawl/sourcelib/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/lncrawl/sourcelib/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/lncrawl/sourcelib/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/lncrawl/sourcelib/compare/v0.4.3...v0.5.0
[0.4.3]: https://github.com/lncrawl/sourcelib/compare/v0.4.2...v0.4.3
[0.4.2]: https://github.com/lncrawl/sourcelib/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/lncrawl/sourcelib/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/lncrawl/sourcelib/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/lncrawl/sourcelib/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/lncrawl/sourcelib/compare/v0.1.11...v0.2.0
[0.1.11]: https://github.com/lncrawl/sourcelib/compare/v0.1.10...v0.1.11
[0.1.10]: https://github.com/lncrawl/sourcelib/compare/v0.1.9...v0.1.10
[0.1.9]: https://github.com/lncrawl/sourcelib/compare/v0.1.8...v0.1.9
[0.1.8]: https://github.com/lncrawl/sourcelib/compare/v0.1.7...v0.1.8
[0.1.7]: https://github.com/lncrawl/sourcelib/compare/v0.1.6...v0.1.7
[0.1.6]: https://github.com/lncrawl/sourcelib/compare/v0.1.5...v0.1.6
[0.1.5]: https://github.com/lncrawl/sourcelib/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/lncrawl/sourcelib/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/lncrawl/sourcelib/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/lncrawl/sourcelib/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/lncrawl/sourcelib/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/lncrawl/sourcelib/releases/tag/v0.1.0
