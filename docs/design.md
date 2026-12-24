# Design notes

Why the [Source Definition Format](format.md) is the way it is. Nothing here is a requirement. Read it
before proposing a change, since most of the obvious ones have been considered.

## Data, not code

A crawler written as code has to be trusted and run to be checked. A spec can be validated, compared and
tried without either, so anyone may write one, and a failed run can point at a line instead of a stack
trace.

That lasts only while a spec cannot do things. Hence no conditionals, no expressions and no arithmetic:
formats like this one tend to grow into poor programming languages one reasonable request at a time. A
site that needs a branch gets a hook, and a hook gets a review.

## Two layers

Reading a value, making a request, paging, transforming and inheriting have nothing to do with books. The
four stages and their fields do. The two are kept apart, so another kind of source could reuse the first
layer with its own stages. For that reason no step or request key may depend on the name of a stage or
field.

## What earns a key

A new key needs five real sites that want it, counted on the sites and by the shape of the problem.
"Offset pagination" once looked like one gap in 26 hosts. It was three: 18 only counted from zero, 7
advanced by a page size, and one was unlike the rest. Two of them became `first` and `step`, and the last
stayed a hook.

## Unknown names are refused

If an unknown key were ignored, a spec using a new one would run on an old interpreter and quietly do the
wrong thing. Refusing it is what allows a key to be added without a new `spec` number. A new number would be
worse: an old client skips such a spec, and one in a base takes every spec that extends it out of service.

## Mistakes surface at load

A misspelled var, a broken selector or a wrong step argument is wrong on every page. Found during a crawl
it looks like the site changed, usually as a list with no rows, and is reported once per chapter.

## Reading

- **`attr` steps aside for a node step**, because otherwise `body: { css: "#content" }` would be flattened
  to text before `paragraphs` could see a paragraph.
- **`regex` with `json` marks a start, never an end.** The object may hold a whole chapter, and a pattern
  looking for the closing brace would stop at one in the prose. The JSON decoder knows where it ends.
- **`script` is separate from `css` on a list**, because `json` with `css` there already means the opposite:
  read markup out of JSON, then select in it.
- **`fallback` lists join on inheritance and pipes do not.** Trying one more selector first is always safe.
  Adding a step to the front of someone else's pipe is not.
- **`default` is last.** Anywhere earlier it would hide the alternatives after it.

## Requests

- **Every page of a walk gets the headers and encoding of the first**, since they describe the site.
- **`last` is preferred to `while`.** Nothing says where a `while` ends, so an interpreter fetching in
  parallel asks for a few pages too many.
- **`first` exists because getting it wrong looks like success.** A site counting from zero loses a page of
  chapters, and every field still produces something.
- **`from` moves on after any failure**, because an endpoint that this installation lacks answers 404, and
  that is the case the list is written for.
- **Slashes collapse in URLs only.** Some sites answer a doubled slash with a 404, and a template cannot
  know whether the value before its slash ends in one. In a query string a `//` can be data.

## Rows

Skipping a row without a `url` lets a selector be loose. Links in a menu and a "latest chapters" panel fall
away without a perfect selector. A volume heading has no `url` to fail on, which is why an untitled one is
skipped instead.

Sorting is numeric only. Guessing the kind of comparison from the data would let one odd row change how all
the others compare.

## Language and direction

What a page declares about itself beats what a file says about the site, because one host may carry several
languages. Text direction follows from the language and has no key.

## Default pipes

The default for a body removes `a`, `span` and similar elements and keeps their text. In a chapter they are
layout or links to a donation page. It is a visible default rather than part of `paragraphs`, so a site that
needs its links can write its own pipe.

Two things are left out on purpose. Titles are not re-cased, because sites mostly get them right and a rule
would break acronyms. Advertisements are not removed, because their selectors belong to a site family and so
to its base.

## Hooks

`ctx` is a parameter and never looked up. A hook file is loaded once and shared by every crawl, so a token
kept in the module would, under load, hand one novel another's credentials.

`state` has no declared fields. It never leaves the process, and has to hold things such as a live client.
