# Source Definition Format

| Version | `spec: 1`                                                                                 |
| ------- | ----------------------------------------------------------------------------------------- |
| Revised | 2026-12-26                                                                                |
| Schema  | [source.v1.json](https://github.com/lncrawl/sources/blob/main/schema/source.v1.json)      |
| Related | [Repository contract](repository.md) (normative), [Design notes](design.md) (informative) |

## 1. Introduction

### 1.1 Scope

A **source definition** says how to read one website: where a novel's title is, how to find its
chapters, which element holds the text. It is data. It can be validated, compared, generated and
tested without running any code of its own.

This document defines what a definition may contain and what each part means. Where definitions are
kept and how they reach a reader is the [repository contract](repository.md). Why the format is shaped
this way is in the [design notes](design.md).

### 1.2 What the format leaves out

There are no conditionals, no expressions, no arithmetic and no user-defined loops. Pagination
(§6.9) is the only iteration, and it is declared rather than written. A site that needs more uses a
hook (§9), which is code and is reviewed as code.

### 1.3 Conformance

MUST, MUST NOT, SHOULD, SHOULD NOT and MAY are requirements as BCP 14 [RFC2119] [RFC8174] describes,
and only when they are in capitals.

| Conforms as       | When it                                                                              |
| ----------------- | ------------------------------------------------------------------------------------ |
| **A spec**        | Resolves (§3.6) and passes every check in §3.7                                       |
| **An interpreter** | Refuses every spec that does not conform, and reads the rest as this document says  |

An interpreter may be written in any language. Hook files (§9) are Python, so an interpreter that
cannot run Python MUST refuse a spec that binds one rather than crawl without it.

Paragraphs beginning **Note** are informative.

### 1.4 Versions

`spec` names the version of the whole contract: the keys, placeholders and filters (§3 to §7), the steps
(§8), and the hook points with what a hook is given (§9).

| Change       | What it does to any of them                                                | `spec`          |
| ------------ | -------------------------------------------------------------------------- | --------------- |
| **Breaking** | Removes or renames one, changes its meaning or default, accepts less, or requires more | MUST increase |
| **Additive** | Adds one, or accepts more, and leaves the others as they were              | MUST NOT change |

So a spec that conforms to a version conforms to it for good, and every later interpreter reads it. What
has been replaced keeps working, and its description SHOULD name the replacement. Correcting an
interpreter that does not do what this document says is neither kind of change.

An interpreter MUST refuse a version newer than it implements, in a spec or in any of its ancestors
(§3.6), and MUST go on reading the older ones.

An addition is safe because an interpreter that does not know a name refuses it at load (§3.7) instead
of ignoring it.

## 2. Terms

| Term              | Meaning                                                                            |
| ----------------- | ---------------------------------------------------------------------------------- |
| **Spec**          | One source definition document                                                     |
| **Host**          | A normalised hostname ([repository contract §1](repository.md#1-host-names))       |
| **Resolved spec** | What a spec says once merged with its ancestors (§3.6)                             |
| **Interpreter**   | Software that reads a site by following a spec                                     |
| **Document**      | One response: its URL, its headers, its text, and that text parsed as markup or JSON |
| **Node**          | An element of parsed markup                                                        |
| **Row**           | One entry of a repeated structure: a node or a JSON value (§7.2)                   |
| **Scope**         | What a value is read from: a row inside a list, and otherwise the document         |
| **Empty**         | Absent, `null`, text that is only whitespace, or a list or mapping with no entries. `0` and `false` are not empty |

## 3. Documents

### 3.1 Syntax

A spec is one mapping, written in YAML 1.2 [YAML] or JSON. Both give the same model. In YAML 1.2 only
`true` and `false` are booleans, so `on`, `off`, `yes` and `no` are strings and the key `on` is a key.

An alias that names the value it is inside MUST be refused. A document whose aliases stand for more than
100 000 values, counting an aliased value each time it is named, SHOULD be refused: a few lines of nested
aliases stand for more than can be read.

Keys are spelled exactly as they are here. An implementation whose language reserves `while` or `from`
may use another name internally, and MUST NOT accept that name in a spec.

An unknown key MUST be refused, at every level, by an error naming it.

These types are used throughout:

| Type          | Is                                                                                   |
| ------------- | ------------------------------------------------------------------------------------ |
| `Template`    | A string that may hold placeholders (§5)                                             |
| `UrlTemplate` | A `Template` that produces a URL (§5.4)                                              |
| `RepoPath`    | A path from the repository root, which MUST exist and MUST NOT leave the repository  |
| `Step`        | A step name, or a mapping of one step name to its argument (§8.1)                    |
| `Pipe`        | The name of a named pipe, or a list of `Step` (§8)                                   |

### 3.2 Top-level keys

| Key                   | Type                          | Default | Meaning                                                               |
| --------------------- | ----------------------------- | ------- | --------------------------------------------------------------------- |
| `spec`                | integer                       |         | Required. The format version (§1.4)                                   |
| `extends`             | `RepoPath`                    |         | The parent spec (§3.6)                                                |
| `base_url`            | URL                           |         | The site's root, absolute, `http` or `https`                          |
| `language`            | string                        |         | An ISO 639-1 code [ISO639], used where the page gives none (§7.4)     |
| `rate_limit`          | number above 0                | `3.0`   | The most requests per second to this host                             |
| `chapters_per_volume` | integer above 0               | `100`   | Volume size where the site declares no volumes (§7.6)                 |
| `has_manga`           | boolean                       | `false` | Chapters are images rather than text                                  |
| `has_mtl`             | boolean                       | `false` | The text is machine-translated                                        |
| `parser`              | string                        | `lxml`  | The markup parser. `html.parser` suits a page `lxml` rearranges       |
| `encoding`            | string                        |         | The character encoding, for a site that declares it wrongly (§6.5)    |
| `headers`             | mapping of `Template`         | `{}`    | Sent with every request (§6.5)                                        |
| `can_search`          | boolean                       |         | Overrides the derived capability (§3.5)                               |
| `can_login`           | boolean                       |         | Overrides the derived capability (§3.5)                               |
| `disabled`            | string                        |         | Why the host is not served                                            |
| `vars`                | mapping of `Var`              | `{}`    | Named values (§5.5)                                                   |
| `pipes`               | mapping of lists of `Step`    | `{}`    | Named pipes (§8.7)                                                    |
| `hooks`               | `RepoPath`, or a mapping of point to `RepoPath` | `{}` | Code for what cannot be declared (§9)                  |
| `search`              | `SearchStage`                 |         | How to search the site (§7.3)                                         |
| `novel`               | `NovelStage`                  |         | How to read a novel's details (§7.4)                                  |
| `toc`                 | `TocStage`                    |         | How to read the chapter list (§7.5)                                   |
| `chapter`             | `ChapterStage`                |         | How to read one chapter (§7.7)                                        |

### 3.3 Kinds of spec

| Kind         | Has                       | Is                                                      |
| ------------ | ------------------------- | ------------------------------------------------------- |
| **Served**   | `base_url`, no `disabled` | A site that can be read                                 |
| **Disabled** | `base_url` and `disabled` | A site that is known and is not read, with the reason   |
| **Abstract** | no `base_url`             | A shared base that other specs extend                   |

An interpreter MUST report a disabled host as known but unavailable, with its reason, and never as
unknown.

### 3.4 What a served spec must produce

A served spec, once resolved, MUST be able to produce:

- a novel, from a `novel` stage or a hook on one of its points. The stage may be empty, since the page's
  own metadata may be enough (§7.4);
- chapters, from `toc.items` or a hook on it;
- a chapter's text, from `chapter.body` or a hook on it.

This applies to the resolved spec only. An alias that says no more than `extends` and `base_url` is
complete once merged.

### 3.5 Capabilities

A source can search when it has a `search` stage or a hook on one of that stage's points, and can log in
when it has a `login` hook. `can_search: false` and `can_login: false` turn an inherited capability off.
`true` MUST be refused where the capability is not there.

### 3.6 Inheritance

`extends` names one parent, in `specs/` or `base/`. The parent is resolved first and the child is merged
over it. The merge is of raw documents and comes before any check that needs a complete spec.

| Case                       | Result                                     |
| -------------------------- | ------------------------------------------ |
| Both are mappings          | Merged key by key, by these same rules     |
| Both are `fallback` lists  | The child's entries, then the parent's     |
| The child's value is `null` | The key is removed                        |
| Anything else              | The child's value replaces the parent's    |

A cycle MUST be refused. An interpreter MAY limit the length of a chain, to no fewer than 8 ancestors.

An interpreter MUST be able to print a resolved spec.

### 3.7 Load-time checks

An interpreter MUST refuse a spec for any of the following, before making a request, with an error that
names the field:

1. An unknown key, a missing `spec` or one that is too new (§1.4), or a value of the wrong type.
2. A combination of keys this document forbids.
3. A selector that does not parse (§4.3), or a regular expression that does not compile.
4. A template naming an unknown placeholder, filter or var, or a placeholder not available there (§5.2).
5. A step that does not exist, an argument its step does not take, or steps that do not connect (§8).
6. A hook point that does not exist, or a hook file that does not define a point bound to it (§9.2).
7. `page` naming a document that is not fetched by then, or a request name used twice (§6.7).
8. Pagination with no end, or whose pages would all be the same (§6.9).
9. `require` or `sort_by` naming a field the list does not declare, or a field template naming one
   declared after it (§7.2).
10. A served spec that cannot produce what §3.4 asks for, or has a list with no source of rows or no
    `url` field.
11. A `User-Agent` header (§6.5).
12. A capability claimed and not there (§3.5).

Checks 2 to 9, 11 and 12 also apply to an abstract or disabled spec, as far as what it declares.

### 3.8 JSON Schema

The [JSON Schema](https://github.com/lncrawl/sources/blob/main/schema/source.v1.json) [JSONSCHEMA] is
generated from the implementation's model. It validates raw documents, so every key but `spec` also accepts
`null`. It covers check 1 and not the rest. It also names the steps, hook points, usual row fields and
placeholders, for editors to suggest.

Where the schema and this document disagree, this document is right.

## 4. Reading a value

### 4.1 Extractor

An Extractor reads one value.

| Key        | Type                    | Default  | Meaning                                                  |
| ---------- | ----------------------- | -------- | -------------------------------------------------------- |
| `css`      | selector                |          | Select an element (§4.3)                                 |
| `json`     | JSON path               |          | Read a value out of JSON (§4.4)                          |
| `regex`    | regular expression      |          | Match text, or mark where JSON starts (§4.2)             |
| `header`   | string                  |          | Read a response header, by name, in any case             |
| `const`    | any                     |          | A literal. Strings in it, or in a list, are templates    |
| `attr`     | string, or list         | `text`   | What to take from an element (§4.5)                      |
| `all`      | boolean                 | `false`  | Take every match, as a list                              |
| `pipe`     | `Pipe`                  |          | Transforms to apply. Absent means the default (§8.8)     |
| `fallback` | list of `Extractor`     | `[]`     | Alternatives, tried in order while the result is empty   |
| `default`  | any                     |          | The value where everything above came out empty           |

`const` and `header` MUST NOT be combined with another source. With no source at all, the value is the
scope itself, which is how a field reads the row it is in.

To follow a redesign, add the new selector and keep the old one as a `fallback`. A page still serving the
old markup then reads correctly.

### 4.2 Sources

What the sources read depends on what is in scope:

| Sources          | In a document or an element                                        | In a row that is a JSON value                              |
| ---------------- | ------------------------------------------------------------------ | ---------------------------------------------------------- |
| `css`            | The first matching element                                         | The row parsed as markup, then the first matching element  |
| `json`           | A path in the document's body, parsed as JSON                      | A path in the row                                          |
| `regex`          | A match in the raw text as served, entities included, or in the row's markup | A match in the row's text, or its JSON where it is not text |
| `css` + `json`   | A path in the JSON the element holds                               | `json` names markup in the row, and `css` selects in it    |
| `css` + `regex`  | A match in the element's text                                      | A match in the text of the element `css` selects           |
| `regex` + `json` | A path in the JSON that follows the match                          | A match in what `json` names                               |
| all three        | A path in the JSON that follows the match in the element's text    | `json`, then `css`, then `regex`                           |

`regex` gives capture group 1 where the pattern has a group, and the whole match where it has none.

**`regex` with `json`** reads data a page assigns in a script. The pattern marks where the JSON starts.
Exactly one JSON value is decoded from there, after any whitespace, and what follows it is ignored. No
match, or no value after it, gives an empty result.

```yaml
title:
  css: "script#__NEXT_DATA__"
  json: props.pageProps.novel.title

body:
  regex: 'window\.__INITIAL_STATE__\s*='
  json: novels.page.content
```

### 4.3 Selectors

Selectors are CSS Selectors Level 3 [SELECTORS] with three additions. An interpreter MUST support these
and MUST NOT add others.

| Selector                    | Matches                                                                                  |
| --------------------------- | ---------------------------------------------------------------------------------------- |
| `:-soup-contains("text")`   | An element whose text, descendants included, contains `text`, compared exactly [SOUPSIEVE] |
| `:has(S)`                   | An element for which `S` matches something. `S` may start with a combinator [SELECTORS4] |
| `:scope`                    | The node in scope, so `:scope > div` is its direct children [SELECTORS4]                 |

### 4.4 JSON paths

```abnf
path    = "$" / segment *( "." segment )
segment = "*" / index / key
index   = [ "-" ] 1*DIGIT      ; into a list, from the end where negative
key     = 1*( any character but "." )
```

`$` is the whole value. A leading `$.` is allowed and means nothing more. In an object a segment is
always a key, digits included. A path that does not resolve is empty, and never an error.

`*` reads the rest of the path out of every entry of a list, or every value of an object, and gives one
flat list. An entry in which the rest does not resolve is left out, and one that gives a list contributes
its items. `genres.*.name` is every genre's name, and `volumes.*.chapters` is every chapter of every
volume, in order.

A key containing a `.` cannot be written.

### 4.5 Attributes

| `attr`         | Takes                                                 |
| -------------- | ----------------------------------------------------- |
| `text`         | The text of the element and its descendants           |
| `html`         | The markup inside the element                         |
| `outer_html`   | The element's own markup                              |
| anything else  | The attribute of that name                            |

A list is tried in order and the first that is present wins, so `[data-src, src]` prefers the deferred
image. `attr` has no effect on a value that is not an element.

**Where `attr` is absent and the pipe's first step takes a node, the element itself goes into the pipe.**
`body: { css: "#content" }` therefore keeps its paragraphs, since the default pipe for a body takes a
node. Write `attr: text` to flatten it first.

### 4.6 Evaluation order

An interpreter MUST evaluate an Extractor in this order:

1. Read the source, taking every match where `all` is set.
2. Apply `attr`, unless §4.5 passes the element on.
3. Where the value is not empty, or came from `const`, apply `pipe`.
4. While the result is empty, evaluate each `fallback` in turn, in full, by these same steps.
5. Where it is still empty, use `default`, as written.

An empty result is not an error here. Whether it matters is for the stage (§10.2).

The same document MUST always give the same value. A pipe works on a copy, so one field's transforms
never change what another field reads.

### 4.7 URLs

Every URL read from a document MUST be resolved against that document's own URL, after redirects, and
never against `base_url`. This applies to the fields `url` and `cover`, and to `paginate.next`.

## 5. Templates and vars

### 5.1 Syntax

```abnf
template    = *( literal / placeholder )
placeholder = "{" *SP path *( *SP "|" *SP filter ) *SP "}"
path        = name *( "." name )
```

`{query|lower|plus}` applies `lower`, then `plus`. There is no way to write a literal brace.

Templates are allowed in `get`, `post`, `paginate.url`, `chapter.url`, item fields given as a string,
`const`, and every string in `payload` and `headers` at any depth. Nowhere else.

### 5.2 Placeholders

| Placeholder     | Is                                                          | Available in                                                  |
| --------------- | ----------------------------------------------------------- | ------------------------------------------------------------- |
| `{origin}`      | The scheme and host of `base_url`                           | Everywhere                                                    |
| `{vars.*}`      | A var, by name (§5.5)                                       | Everywhere but another var                                    |
| `{query}`       | What is being searched for                                  | `search`                                                      |
| `{novel_url}`   | The novel's URL                                             | `novel`, `toc`, `chapter`                                     |
| `{chapter.*}`   | `id`, `url`, `title`, `volume`, and any extra field (§7.2)  | `chapter`                                                     |
| `{item.*}`      | A field of the same row, declared earlier                   | A field of an item list                                       |
| `{page}`        | The page number (§6.9)                                      | `paginate.url`, and a paginated request whose `first` is a literal |
| `{request_url}` | The URL the stage's first page came from                    | `paginate.url`                                                |

Spec-level `headers` go with every request, so only `{origin}` and `{vars.*}` are available in them.

A placeholder with no value when it is needed is an error naming it, with one exception: an item field
naming an empty sibling is itself empty (§7.2).

### 5.3 Filters

| Filter           | Effect                                                                      |
| ---------------- | --------------------------------------------------------------------------- |
| `plus`           | Spaces become `+`, and nothing else is escaped                              |
| `urlencode`      | Percent-encoded [RFC3986], spaces as `%20`                                  |
| `urlencode_plus` | Percent-encoded, spaces as `+`                                              |
| `lower`          | Lower case                                                                  |
| `slug`           | Lower case, each run of anything but `a-z` and `0-9` becomes one `-`, trimmed |

### 5.4 URL templates

After the placeholders are filled in, a run of slashes in the path becomes one. `{novel_url}/chapters/` is
then right whether or not the novel's URL ends in a slash. The scheme and the query string are not
touched. This applies to a `UrlTemplate` and to an item field named `url`, and to no other template.

### 5.5 Vars

A Var is an Extractor with a name, read as `{vars.<name>}`. It has two more keys:

| Key     | Type                                         | Default | Meaning                                             |
| ------- | -------------------------------------------- | ------- | --------------------------------------------------- |
| `on`    | `url`, `novel`, `chapter`, or a `Request`    | `novel` | What it reads                                       |
| `renew` | boolean                                      | `false` | Read it again when a request that used it fails     |

| `on`        | Reads                                   | Kept for            |
| ----------- | --------------------------------------- | ------------------- |
| `url`       | The novel's URL, as text                | the novel           |
| `novel`     | The novel's document                    | the novel           |
| `chapter`   | The chapter's document                  | that chapter alone  |
| a `Request` | The document that request fetches       | the session         |

A var MUST be evaluated when first used and at most once for as long as it is kept, however many threads
ask for it. Chapters are read in parallel, so one chapter MUST NOT see another's value.

**`renew`** is for a credential that expires during a crawl. When a request fails, the interpreter MUST
read again those vars that the request used and that declare `renew`, and repeat the request once if any
of them changed. Threads that fail together MUST share one new value.

A var MUST NOT name another var. A var's own request MUST NOT use `page`, nor any placeholder but
`{origin}`.

## 6. Requests

### 6.1 Request

| Key        | Type                 | Default | Meaning                                                      |
| ---------- | -------------------- | ------- | ------------------------------------------------------------ |
| `get`      | `UrlTemplate`        |         | GET this address                                             |
| `post`     | `UrlTemplate`        |         | POST to this address                                         |
| `page`     | string               |         | Use a document already fetched (§6.7)                        |
| `from`     | list of `Request`    | `[]`    | Alternatives (§6.8)                                          |
| `payload`  | mapping              | `{}`    | The body (§6.3)                                              |
| `form`     | selector             |         | A form to fill in and send (§6.4)                            |
| `headers`  | mapping of `Template` | `{}`   | Merged over the spec's own (§6.5)                            |
| `encoding` | string               |         | Replaces the spec's own (§6.5)                               |
| `render`   | boolean              | `false` | Run the page's scripts first (§6.6)                          |
| `wait_for` | selector             |         | What to wait for when rendering (§6.6)                       |
| `name`     | string               |         | Lets `page` refer to this request (§6.7)                     |
| `paginate` | `Paginate`           |         | More pages after the first (§6.9)                            |

### 6.2 Address

At most one of `get`, `post`, `page` and `from` may be set. With none, the stage gives the address:

| Stage     | Default address                                     |
| --------- | --------------------------------------------------- |
| `novel`   | The novel's URL                                     |
| `chapter` | The chapter's URL (§7.7)                            |
| `search`  | None. The request MUST name one, or be a hook       |
| `toc`     | None. The request MUST name one, or be a hook       |

A chapter that spans several pages therefore declares `paginate` and nothing else.

### 6.3 Body

`payload` is allowed with `post`, and with `get` where `form` is set. How it is sent follows from what it
holds:

| `payload`                                               | Sent as         |
| ------------------------------------------------------- | --------------- |
| Every value is a string                                 | A form          |
| Any value is a number, a boolean, a list or a mapping   | JSON            |

A `content-type` header overrides this: JSON where it names JSON, and a form otherwise. That is how a
flat body is sent as JSON.

```yaml
payload: { text: "{query}" }
headers: { content-type: application/json }
```

### 6.4 Forms

`form` selects a form whose own values have to be sent back, such as a token. Every named `input`,
`select` and `textarea` contributes its `value`, `payload` is applied over them, and the result is POSTed
as a form.

| With   | The form is on                                                          | It is sent to       |
| ------ | ----------------------------------------------------------------------- | ------------------- |
| `get`  | The page that GET fetches                                               | The form's `action`, or that page where it has none |
| `post` | The novel's document, or the search document where there is no novel yet | The `post` address  |

```yaml
search:
  request:
    get: "{origin}/search.html"
    form: ".search-container form"
    payload: { keyword: "{query}" }
```

### 6.5 Headers and encoding

A request's headers merge over the spec's. A spec MUST NOT set `User-Agent`, in any case: the client's
identity belongs to the HTTP layer, and a header that contradicts it gives the client away.

A spec-level header that names a var is left out of the requests that vars make for themselves, since that
var may be what the request is for.

`encoding` applies both ways. The response is decoded with it, and a form body is encoded with it before
percent-encoding.

### 6.6 Rendering

`render` loads the page in a browser and reads what its scripts produced. `wait_for` names an element to
wait for, SHOULD be set with `render`, and MUST NOT be set without it. A browser loads an address and
sends no body, so `render` MUST NOT be combined with `post` or `form`. The document has the address the
browser ended at, as after a redirect.

Rendering is slow and needs a browser. A spec SHOULD NOT use it where a plain request works.

### 6.7 Reusing a document

`page` names a stage, or a request that declared a `name`, and uses the document it fetched. The most
common use is `page: novel`, for a chapter list on the novel's own page.

Stages run in the order `search`, `novel`, `toc`, `chapter`, and `page` MUST name an earlier one. A
request's `name` MUST be unique in the resolved spec and MUST NOT be a stage's name.

### 6.8 Alternatives

`from` lists requests to try in order, for a site family whose installations differ.

- An alternative that fails, for any reason, loses to the next.
- In a stage with an item list, an alternative that yields no items loses to the next. Other stages take
  the first that fetches.
- Where none yields items and some fetched, the last that fetched is used.
- Where all fail, the error MUST say what each one did.
- A crawl that is cancelled ends there. That is no failure, and no other alternative is asked.

### 6.9 Pagination

| Key          | Type                     | Default | Meaning                                                   |
| ------------ | ------------------------ | ------- | --------------------------------------------------------- |
| `while`      | `has_items`              |         | Go on until a page has no items                           |
| `last`       | integer or `Extractor`   |         | Go on up to this page number                              |
| `next`       | `Extractor`              |         | Go on while the page links to a next one                  |
| `first`      | integer or `Extractor`   | `1`     | The number the site gives its first page                  |
| `step`       | integer, at least 1      | `1`     | How much the number grows from page to page               |
| `url`        | `UrlTemplate`            |         | The address of the pages after the first                  |
| `concurrent` | boolean                  |         | Whether pages may be fetched in parallel                  |

A resolved spec MUST set exactly one of `while`, `last` and `next`. `last` is best where the site says how
many pages there are, since it fetches nothing it does not need.

**Page numbers are the site's own.** The stage's request fetches page `first`. The pages after it are
`first + step`, `first + 2 × step` and so on, up to and including `last`. A site counting from zero sets
`first: 0`. A site addressing a page by its first row sets `step` to the number of rows on a page, which
MUST be a number the site honours.

`first` and `last` may be read from the first page. Of several numbers the largest is used, and anything
that is not a whole number is ignored. Where nothing is left, `first` is 1, and a missing `last` ends the
walk at the first page.

**The pages after the first** come from:

| Declared       | Later pages                                                                             |
| -------------- | --------------------------------------------------------------------------------------- |
| `url`          | A GET of `url`                                                                          |
| `next`         | A GET of the link it reads. `url` MUST NOT be set                                       |
| neither        | The stage's own request again, with `{page}` advanced. This is how a POST is paged      |

With `while` or `last`, `{page}` MUST appear in `url`, or in the request where there is no `url`. Every
page is sent with the same headers and encoding as the first, and rendered if it was.

```yaml
request:
  post: "{origin}/wp-admin/admin-ajax.php"
  payload: { action: chapters, novel: "{vars.id}", page: "{page}" }
  paginate: { while: has_items }
```

**When it ends.** `while` ends at the first page that has no items, or that the site answers is not there,
which is status 404 or 410. That page and anything after it is discarded. A page that cannot be fetched
for any other reason is an error, and a refusal, a wait the site asks for and a failed connection are such
reasons: none of them says the list has ended, and ending there would leave a list cut short and no word
of it. With `render`, a page on which `wait_for` never appears is one that could not be fetched, unless the
site answered it with one of the two. `next` ends where there is no link, or the link leads to a page
already read. With `last`, a page that cannot be fetched is an error.

**How far.** How many pages there are is the site's to say, as a number on its pager or as one more link.
An interpreter MUST set a most that one stage reads, and a walk that would pass it is an error, decided
before anything is fetched where `last` gives the number. It SHOULD be far above any real list. This
interpreter reads 10 000.

**In parallel.** With `while` or `last`, pages may be fetched in parallel unless `concurrent` is `false`.
With `next` they cannot, and `concurrent: true` MUST be refused. Pages MUST be put together in page order,
whatever order they arrive in, and the host's `rate_limit` holds regardless.

An interpreter that stops early for its own reasons SHOULD say so.

## 7. Stages

### 7.1 Order

A crawl runs `novel`, then `toc`, then `chapter` once for each chapter wanted. `search` stands alone. Each
stage makes its request, then reads its fields from the document, or its items from every page.

A chapter may also be read on its own, in a later crawl that has only the novel's URL and what the list
gave for that chapter. An interpreter MUST support this. A chapter stage therefore SHOULD NOT use a var with
`on: novel`, or `page` with `novel` or `toc`, since neither document is there.

### 7.2 Item lists

An item list reads a repeated structure: where the rows are, and what to read from each.

| Key       | Type                                   | Default | Meaning                                            |
| --------- | -------------------------------------- | ------- | -------------------------------------------------- |
| `css`     | selector                               |         | Select the rows                                    |
| `json`    | JSON path                              |         | The rows, in JSON                                  |
| `script`  | selector                               |         | An element whose text is the JSON                  |
| `regex`   | regular expression                     |         | Marks where the JSON starts (§4.2)                 |
| `fields`  | mapping of `Extractor` or `Template`   | `{}`    | What to read from each row                         |
| `require` | list of field names                    | `[]`    | Fields a row cannot do without                     |
| `sort_by` | field name                             |         | Order the rows by this number                      |
| `reverse` | boolean                                | `false` | Reverse the rows, after any sorting                |

**Where the rows are:**

| Set                         | Rows                                                                                  |
| --------------------------- | ------------------------------------------------------------------------------------- |
| `css`                       | Every element it matches                                                              |
| `json`                      | The entries of the list it names in the body                                          |
| `json` + `css`              | `json` names markup, or a list of it. It is parsed, and `css` selects in it           |
| `script`, `regex` or both   | The JSON in the first element `script` matches, or in the page's raw text without it. It starts after the `regex` match where there is one. `json` is a path in it, `$` where absent |

`script` MUST NOT be combined with `css`. JSON that does not parse gives no rows, and is not an error.

```yaml
search:
  request: { post: "{origin}/search", payload: { q: "{query}" } }
  json: resultview # a string of markup
  css: ".novel-item a"
  fields:
    title: { css: .novel-title }
    url: { attr: href }

toc:
  request: { page: novel }
  items:
    script: "script#__NEXT_DATA__"
    json: props.pageProps.novel.chapters
    fields: { title: { json: name }, url: { json: link } }
```

**Fields** are read in the order they are declared, each with the row in scope. A field given as a string
is a template, and may name fields declared before it. Where one of those is empty, so is the field.

```yaml
fields:
  id: { json: raw_id }
  slug: { json: slug }
  url: "{origin}/novel/{item.id}/{item.slug}"
```

Fields beyond those the stage uses are kept. On a chapter they can be read later as `{chapter.<name>}`.

**Skipping.** A row in which a required field is empty MUST be skipped. `url` is required in `search` and
`toc.items`, and `require` adds others. A loose selector can therefore be narrowed by a pipe that rejects:

```yaml
items:
  css: 'a[href*="/chapters/"]'
  fields:
    title: {}
    url: { attr: href, pipe: [{ regex: { pattern: '.*/chapters/[^/]+/\d+-.*' } }] }
```

An interpreter SHOULD report how many rows it skipped. A large number means the selector is wrong even
though the crawl worked.

**Order.** Rows keep the order of the document. `sort_by` orders them by the first number in that field,
smallest first, and a row without a number comes after every row with one. Rows that tie keep their order.

### 7.3 Search

`search` is an item list with a `request`. It reads `title`, `url` and `info`, and only `url` is required.

### 7.4 Novel

| Key        | Reads                              | Where the spec gives nothing                                         |
| ---------- | ---------------------------------- | -------------------------------------------------------------------- |
| `request`  |                                    | A GET of the novel's URL                                             |
| `title`    | The title. Required                | `og:title`, then JSON-LD `name`, then the document's title           |
| `cover`    | The cover's URL                    | `og:image`, then JSON-LD `image`                                     |
| `authors`  | The authors' names                 | JSON-LD `author`                                                     |
| `tags`     | Genres and tags                    | None                                                                 |
| `synopsis` | The description                    | `og:description`, then the `description` meta tag, then JSON-LD `description` |
| `language` | The novel's language               | See below                                                            |
| `status`   | Whether the novel is still going   | None                                                                 |
| `alt_titles` | Other titles of the novel        | None                                                                 |
| `translators` | The translators' names          | None                                                                 |

The last column also applies where a declared field comes out empty. A spec declares a field only where
the page does not describe itself well.

**JSON-LD** gives a value as text, as an object that holds the text, or as a list of either. The text of
an object is its `url` or else its `contentUrl` for `image`, its `name` for `author`, and its `text` for
`description`. `authors` takes every entry of a list, and the other fields take the first one that has
text. Any other value MUST be treated as empty.

**Language** is the first of these that is present: `<html lang>`, then `og:locale`, then
`novel.language`, then the spec's `language`. Only the primary subtag is kept, so `en-US` is `en`. With
none, the language is unknown.

**Status** becomes one of four values, by the first of these words in what was read, in any case. Where the
script separates words, a word next to another letter does not count. Text around the word is fine, as in
`336 Chapters (Ongoing)`, and text without any of them is no status.

| Value       | Words |
| ----------- | ----- |
| `ongoing`   | `ongoing`, `on going`, `on-going`, `in progress`, `releasing`, `publishing`, `active`, `en curso`, `em andamento`, `en cours`, `berjalan`, `devam ediyor`, `đang tiến hành`, `đang ra`, `в процессе`, `продолжается`, `активен`, `连载`, `連載`, `연재` |
| `completed` | `completed`, `complete`, `finished`, `ended`, `completado`, `finalizado`, `completo`, `concluído`, `terminé`, `tamat`, `tamamlandı`, `hoàn thành`, `завершен`, `завершён`, `завершено`, `完结`, `完結`, `已完成`, `完本`, `완결` |
| `hiatus`    | `hiatus`, `on hold`, `on-hold`, `paused`, `pausado`, `en pause`, `tạm ngưng`, `заморожен`, `приостановлен`, `休刊`, `휴재` |
| `cancelled` | `cancelled`, `canceled`, `dropped`, `discontinued`, `abandoned`, `cancelado`, `abandonné`, `đã dừng`, `заброшен` |

A title in `alt_titles` that is the novel's own title is left out.

### 7.5 Table of contents

| Key       | Type        | Reads                              |
| --------- | ----------- | ---------------------------------- |
| `request` | `Request`   | The document or pages of the list  |
| `items`   | item list   | The chapters: `title`, `url`, and optionally `volume` |
| `volumes` | item list   | Volume headings: `title` (§7.6)    |

`items` is the only source of chapters. Chapters are numbered from 1 in their final order, after sorting.
A chapter without a title is called `Chapter <number>`.

### 7.6 Volumes

| The site                                                  | The spec                             |
| --------------------------------------------------------- | ------------------------------------ |
| Has no volumes                                            | Nothing. Every `chapters_per_volume` chapters make one |
| Gives a volume number on each chapter                     | A `volume` field in `items.fields`   |
| Has headings between the chapters, or around them         | `volumes`, selecting the heading or the element that wraps the volume |

With `volumes`, both lists read the same document, and each chapter belongs to the last volume that starts
before it. An element starts before what it contains. Chapters before the first heading are in volume 1. A
heading whose `title` is declared and empty MUST be skipped. A chapter's own `volume` wins over its
position.

Chapters are matched to headings in document order, across all pages, before `sort_by` and `reverse`. The
volumes are numbered after that, in the order of their chapters, so volume 1 holds the first chapters also
on a page that lists the newest first. Volumes of `chapters_per_volume` are counted from the first chapter.
A number that the site gives is kept.

### 7.7 Chapter

| Key       | Type                          | Default                 | Meaning                                |
| --------- | ----------------------------- | ----------------------- | -------------------------------------- |
| `request` | `Request`                     | A GET of `url`          | The chapter's page or pages            |
| `url`     | `Extractor` or `UrlTemplate`  | The URL from the list   | The chapter's address. An Extractor reads the list's document |
| `body`    | `Extractor`                   |                         | The text, as HTML                      |
| `join`    | string                        | `""`                    | Goes between the bodies of a chapter with several pages |

## 8. Pipes

A pipe is a list of steps, each working on what the one before it gave. Any extracted value may have one.

```yaml
title: { css: h1, pipe: [trim, { strip_suffix: " - Read Online" }] }
authors: { css: .author, all: true, pipe: [{ strip_prefix: "Author:" }, trim, drop_empty] }
```

### 8.1 Steps

A step is a name, or a mapping of one name to its argument:

```yaml
- trim                                    # no argument
- { strip_prefix: "Author:" }             # the first parameter
- { regex: { pattern: '\d+', group: 0 } } # named parameters
```

### 8.2 Types

Each step takes one kind of value and gives one: `node`, `html`, `text` or `list`. A step MUST be able to
take what the one before it gives. `html` is accepted where `text` is taken, and a list is accepted where
`node` or `text` is taken (§8.6). A pipe on an Extractor with `all` starts from a list. Any other start is
not checked.

| Takes → gives   | Steps                                                                                          |
| --------------- | ---------------------------------------------------------------------------------------------- |
| `node` → `node` | `strip_tags`, `strip_css`, `strip_matching`, `unwrap`, `unwrap_all`, `keep_attrs`, `unlazy_images`, `drop_leading`, `drop_empty_nodes` |
| `node` → `html` | `paragraphs`, `inner_html`                                                                     |
| `node` → `text` | `text`                                                                                         |
| `text` → `node` | `parse_html`                                                                                   |
| `text` → `text` | `trim`, `collapse_spaces`, `lower`, `title_case`, `normalize_unicode`, `strip_prefix`, `strip_suffix`, `replace`, `regex`, `reject` |
| `text` → `list` | `split`                                                                                        |
| `list` → `list` | `drop_empty`, `unique`                                                                         |
| `list` → `text` | `join`, `max`, `min`, `count`                                                                  |
| `list` → `html` | `lines_to_html`                                                                                |

### 8.3 Step reference

A parameter ending in `?` may be left out. `names` and `selectors` are a string or a list.

| Step                                | Does                                                                                     |
| ----------------------------------- | ---------------------------------------------------------------------------------------- |
| `strip_tags(names)`                 | Removes these elements **and their content**                                             |
| `strip_css(selectors)`              | The same, by selector                                                                    |
| `strip_matching(pattern?, tags?)`   | Removes elements whose text matches, and their content. Considers `tags`, or without it only elements that contain no others, since every ancestor of a match matches too. Without `pattern`, does nothing |
| `unwrap(names)`                     | Removes these elements **and keeps their content**                                       |
| `unwrap_all`                        | Removes every element inside the node and keeps the text                                 |
| `keep_attrs(names)`                 | Removes every other attribute, from the node and everything in it                        |
| `unlazy_images`                     | Sets each image's `src` to the first of `data-lazy-src`, `data-src` and `src` that is not empty, and removes the other two |
| `drop_leading(matches, within?)`    | Removes the first of the node's leading `within` (default 1) child elements whose text matches, if it looks like a heading: it holds no block element and less than 90% of the node's text |
| `drop_empty_nodes`                  | Removes elements with no text and no image                                               |
| `paragraphs(block_tags?, preserve?)` | Rebuilds the content as paragraphs (§8.4)                                               |
| `inner_html`                        | The markup inside the node                                                               |
| `text`                              | The text of the node and its descendants, with nothing added between them                |
| `parse_html(parser?)`               | Parses text as markup                                                                    |
| `trim`                              | Removes whitespace at both ends                                                          |
| `collapse_spaces`                   | Turns each run of whitespace into one space, and trims. Line breaks, no-break spaces and zero-width spaces count |
| `lower`                             | Lower case                                                                               |
| `title_case`                        | Upper-cases the first letter of each word and leaves the rest                            |
| `normalize_unicode(form?)`          | Normalises to `NFC`, `NFD`, `NFKC` or `NFKD`. The default is `NFKC`                      |
| `strip_prefix(prefix)`              | Removes this text from the start, if it is there                                         |
| `strip_suffix(suffix)`              | Removes this text from the end, if it is there                                           |
| `replace(pattern, with?)`           | Replaces every match. `with` defaults to nothing and may name groups as `\1`             |
| `regex(pattern, group?)`            | Gives that group (default 1), or the whole match where the pattern has none. Empty where nothing matches |
| `reject(pattern)`                   | Empty where the pattern matches, and otherwise unchanged                                 |
| `split(separator)`                  | Splits at every separator and keeps empty entries                                        |
| `drop_empty`                        | Removes empty entries                                                                    |
| `unique`                            | Keeps the first of each entry, in order                                                  |
| `join(separator)`                   | Joins the entries                                                                        |
| `max`, `min`                        | The largest or smallest of the first numbers found in each entry, spelled as it was. Empty where there are none |
| `count`                             | How many entries there are                                                               |
| `lines_to_html(tag?, attr?)`        | Wraps each entry that is not empty in `tag` (default `p`), or in an empty `tag` with the entry as its `attr`. A `<` that starts no HTML element is escaped, and so is a `"` in an `attr` |

Regular expressions are Python's [PYRE], and match anywhere unless anchored. The syntax is that module's
and no more: an interpreter that runs a pattern with another engine MUST refuse what [PYRE] refuses, and
MUST read the rest as [PYRE] does. Which characters `\w`, `\b` and `\s` take, and which letters are the
same when case is ignored, MAY follow the engine's own Unicode tables, so a spec SHOULD NOT rest on a
character where two tables part: a combining mark, a superscript or a fraction. An interpreter stops a
pattern that runs too long (§11).

### 8.4 `paragraphs`

`paragraphs` decides what most chapters look like. It walks the node's content:

- A comment, `script` or `style` is dropped.
- An element in `preserve` is kept whole, attributes included. The default is `img`, `pre`, `canvas`.
- An element in `block_tags`, and any `br` or `hr`, ends one paragraph and starts the next. The default is
  `article`, `aside`, `div`, `h1` to `h6`, `main`, `p`, `section`.
- A `table` in which two or more cells hold something is kept as a table, between the paragraphs. Its rows
  and cells stay, with no attribute but `colspan` and `rowspan`, and a cell is walked like the content
  itself. A cell that comes to one paragraph holds it without the `p`. Any other `table`, and one with text
  outside its cells, is walked as if its rows and cells were in `block_tags`. A `table` named in
  `block_tags` or `preserve` follows that rule instead.
- Any other element stays around its content, without its attributes, so `em` and `b` survive.
- Text is kept, with its `<`, `>` and `&` escaped, so that `<Fire Ball>` in a story stays on the page.

Each paragraph comes out in a `p`. A paragraph, a row or a table with neither text nor an image is dropped.

### 8.5 Filters and cleanups

No step fails because it found nothing to do. What it gives instead depends on what it is for:

- A **filter** (`regex`, `reject`) MUST give an empty value. That is what drops a row (§7.2) or ends a
  walk (§6.9).
- **Every other step** MUST give its input unchanged, or the plain result of applying it. `split` with no
  separator present gives a list of one.

### 8.6 Lists

A step that takes `node` or `text` and is given a list MUST be applied to each entry.

### 8.7 Named pipes

`pipes` names lists of steps for reuse. Used as a step, or as a whole `pipe`, a name stands for its steps,
at any depth. A pipe MUST NOT contain itself, and MUST NOT have the name of a step.

### 8.8 Default pipes

A field with no `pipe` gets the default for its name, wherever it is declared:

| Field              | Default pipe                                                          |
| ------------------ | --------------------------------------------------------------------- |
| `url`, `cover`     | `trim`                                                                |
| `tags`, `alt_titles`, `translators` | `trim`, `collapse_spaces`, `drop_empty`, `unique`    |
| `synopsis`, `body` | `unwrap` of `a`, `abbr`, `acronym`, `label`, `span`, `time`, then `paragraphs` |
| anything else      | `trim`, `collapse_spaces`                                             |

Where the default takes a node and the value is text, as it is for a body read from JSON, `parse_html` goes
in front. This is for defaults only. A declared pipe is used exactly as written, and replaces the default
rather than adding to it.

## 9. Hooks

A hook is a Python function that does one thing the format cannot declare, such as decrypting a chapter or
signing a request.

### 9.1 Points

A hook serves one of a closed set of points:

| Point                                                                                              | Replaces or changes         |
| -------------------------------------------------------------------------------------------------- | --------------------------- |
| `search.request`, `novel.request`, `toc.request`, `chapter.request`                                | How the stage's document is fetched |
| `search.items`, `toc.items`, `toc.volumes`                                                         | The stage's rows            |
| `novel.title`, `novel.cover`, `novel.authors`, `novel.tags`, `novel.synopsis`, `novel.language`, `novel.status`, `novel.alt_titles`, `novel.translators` | A field of the novel |
| `chapter.url`, `chapter.body`                                                                      | A field of the chapter      |
| `login`                                                                                            | Signing in                  |
| `check_response`                                                                                   | Telling a page from a refusal |

### 9.2 Binding

```yaml
hooks: hooks/sites/example.com.py # every point the file defines
```

```yaml
hooks: # or point by point
  login: hooks/sites/example.com.py
  chapter.body: hooks/shared/decrypt.py
```

The function has the point's name with `_` for `.`, so `chapter.body` is served by `chapter_body`. A file
MUST define every point bound to it, and one bound as a whole MUST define at least one.

A spec cannot name any other code to run.

### 9.3 Signatures

| Point                                      | Function                             | Is given                                        | Returns                          |
| ------------------------------------------ | ------------------------------------ | ----------------------------------------------- | -------------------------------- |
| `*.request`                                | `(target, ctx)`                      | The stage's address, or the query for `search`  | A document                       |
| `novel.*`, `chapter.url`, `chapter.body`   | `(value, doc, ctx)`                  | What the spec produced, which may be empty      | The value to use                 |
| `search.items`                             | `(value, doc, ctx)`                  | The rows the spec produced                      | Rows, as mappings                |
| `toc.items`                                | `(value, doc, ctx)`                  | An empty list                                   | Rows, as mappings, in final order |
| `toc.volumes`                              | `(value, doc, ctx)`                  | An empty list                                   | Mappings with a `title`, volume 1 first |
| `login`                                    | `(ctx)`                              |                                                 | Nothing                          |
| `check_response`                           | `(response, ctx)`                    | Every response of the crawl                     | A reason, or nothing for a page  |

- `doc` is the stage's document. For `chapter.url` it is the table of contents.
- `chapter.body` is called once for each page of a chapter.
- `toc.items` replaces the declared list, its sorting and its pagination. Where the spec declares no `toc`,
  `doc` is the novel's URL, fetched again.
- `login` runs once, before the first request. How credentials reach it is up to the application.
- A reason from `check_response` makes the request fail, so `from` and `renew` act on it. Requests a hook
  makes through `ctx.session` are not checked.

### 9.4 Context

`ctx` is given to every call, and is the only way a hook can tell which crawl it is serving. It MUST have:

| Attribute | Is                                                                   |
| --------- | -------------------------------------------------------------------- |
| `session` | The fetcher, for requests of the hook's own                          |
| `spec`    | The resolved spec. MUST NOT be changed                               |
| `vars`    | The vars, as templates see them                                      |
| `state`   | A mapping for the hook's own use, kept for one crawl                 |
| `key(n)`  | The name `n` prefixed with the hook file's own name                  |

`session.fetch(method, url)` returns a response with `url`, `text`, `headers` and `status`, and takes
`headers`, one of `form`, `json` or `data` for the body, and `encoding`. `data` is bytes sent as they are.
Reading the answer with `encoding="latin-1"` gives one character for each byte, so a hook can speak a
binary protocol.

`state` takes any value, is safe to use from several threads, and MUST offer an atomic update. Hooks from
different files share it, so a key SHOULD come from `ctx.key`. A chapter MUST NOT depend on what another
chapter put there, since chapters run in parallel.

### 9.5 Rules for hooks

- A hook MUST NOT keep anything in a module-level variable that changes. The module is loaded once and
  shared by every crawl and every thread, so one novel would get another's credentials.
- A hook MAY import from `hooks/lib/` and `hooks/shared/`, and MUST NOT import from `hooks/sites/`. An
  interpreter MUST make the first two importable, and MUST refuse the third before running the file.
- An interpreter MUST load a hook file by its path, since a file named for a host is seldom a valid module
  name.
- A hook SHOULD NOT use any part of the interpreter beyond `ctx` and what it is given.

## 10. Running a crawl

### 10.1 Concurrency

An interpreter may crawl several novels at once, and read a novel's pages and chapters in parallel.

- A resolved spec is shared, so an interpreter MUST NOT change it.
- The result MUST NOT depend on which thread finishes first.
- `rate_limit` applies to the host as a whole, however many threads there are.

### 10.2 Failures

| What came out empty                                                | Is        |
| ------------------------------------------------------------------ | --------- |
| The novel's title, the chapter list, a chapter's body              | An error  |
| The cover, the authors, the tags, the synopsis                     | A warning |
| A row's required field                                             | A skipped row (§7.2) |

An error MUST name the spec field responsible, and SHOULD give the file and line that declared it. Where a
request needs a var `on: url` that has no value, the error SHOULD say that the address is at fault: it is
often the address of a chapter, given for that of the novel.

## 11. Security

A spec holds no code. It can be checked and tried without a sandbox, and accepted from someone who is not
trusted to write code. To keep that true:

- An interpreter MUST NOT let a spec read a file outside its repository. This covers `extends` and `hooks`,
  symbolic links included.
- An interpreter MUST read each name of a placeholder's path (§5.1) as a key of the value before it, and
  MUST NOT read one as an attribute, a method or anything else its own language puts on that value. A name
  that is no key has no value (§5.2).
- A service that runs a submitted spec MUST take hooks only from files already installed with it, and MUST
  NOT accept Python in a request.
- A new or changed hook is code, and MUST be reviewed as code.
- An interpreter MUST request `http` and `https` addresses only, whoever gave the address.
- An interpreter MUST stop a pattern (§8.3) that is still running after the time it allows, as an error that
  names the pattern, and SHOULD let its other work go on while one runs. A pattern can be written, without
  meaning to, so that a short text keeps it busy for hours. This interpreter allows ten seconds for one use.

A spec does choose the addresses that are requested, and so does the site: a link on a page is requested
like any other. A service that runs submitted specs SHOULD refuse addresses on its own network, and where
the request is made rather than where the novel's address is given.

What a spec produces is the site's markup. `paragraphs` leaves out `script` elements, but keeps what it
preserves whole, an image with every attribute it had, and `inner_html` keeps everything. An application
that shows a body or a synopsis MUST treat it as untrusted.

## 12. References

Normative:

| Tag          | Reference                                                                            |
| ------------ | ------------------------------------------------------------------------------------ |
| [RFC2119]    | "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, March 1997       |
| [RFC8174]    | "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, May 2017        |
| [RFC3986]    | "Uniform Resource Identifier (URI): Generic Syntax", January 2005                    |
| [YAML]       | "YAML Ain't Markup Language", version 1.2                                            |
| [JSONSCHEMA] | "JSON Schema: A Media Type for Describing JSON Documents", draft 2020-12             |
| [SELECTORS]  | W3C, "Selectors Level 3", November 2018                                              |
| [SELECTORS4] | W3C, "Selectors Level 4", for `:has()` and `:scope` only                             |
| [SOUPSIEVE]  | The Soup Sieve library, for `:-soup-contains()` only                                 |
| [PYRE]       | Python's `re` module                                                                 |
| [ISO639]     | ISO 639-1, two-letter language codes                                                 |

## Appendix A. A complete spec

```yaml
spec: 1
base_url: https://example.com/
language: en

search:
  request: { get: "{origin}/search?q={query|urlencode_plus}" }
  css: .result
  fields:
    title: { css: h3 }
    url: { css: "h3 a", attr: href }
    info: { css: .latest }

novel:
  title: { css: h1, pipe: [trim, { strip_suffix: " - Example" }] }
  cover: { css: .cover img, attr: [data-src, src] }
  authors: { css: .author a, all: true }
  tags: { css: .genres a, all: true }
  synopsis: { css: .summary }

toc:
  request:
    get: "{novel_url}/chapters"
    paginate:
      last: { css: .pager a, all: true, pipe: [max] }
      url: "{request_url}?page={page}"
  items:
    css: "ul.chapters a"
    reverse: true
    fields:
      title: {}
      url: { attr: href }

chapter:
  body:
    css: "#content"
    pipe:
      - { strip_css: [.ads, .share] }
      - paragraphs
```

## Appendix B. Changes in this revision

This document replaces `0001-source-definition.md`, which was called RFC-0001. `spec` is still 1. Every
published spec reads as it did before.

Corrected, where the draft contradicted itself or the implementation:

- `default` comes after `fallback` (§4.6). It came before, which made every `fallback` beside it
  unreachable.
- An item field built from an empty sibling is empty, and its row is skipped (§7.2). It ended the crawl.
- `{username}` and `{password}` are gone. There was nowhere a spec could use them.
- `search.request` is given the query (§9.3).

Added: `status`, `alt_titles` and `translators` of the novel (§7.4).

Written down for the first time: what counts as empty (§2), the syntax of JSON paths (§4.4) and templates
(§5.1), what each combination of sources reads (§4.2), what each hook is given and returns (§9.3), how a
walk ends (§6.9), and the full list of load-time checks (§3.7).

Checked at load, where the draft asked for it and nothing did it: `User-Agent`, request names, undeclared
vars, selectors, patterns and step arguments.
