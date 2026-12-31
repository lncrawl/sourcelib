# Repository contract

How a set of [source definitions](format.md) is named, laid out and published. It binds the repository
that holds them, its CI, and every client that reads them. The words MUST, SHOULD and MAY are used as in
[the format, §1.3](format.md#13-conformance).

## 1. Host names

One function turns a URL into a host, and everything uses it: lower case, without the scheme, user
information, port, trailing slash or leading `www.`, and in A-label form by IDNA2008 [RFC5890] [RFC5891].

IDNA2003 maps `ß` and `ς` differently, and so gives another host. It MUST NOT be used.

`http`, `https` and `www.` addresses of a site are one host, with one spec.

## 2. Layout

| Path                    | Holds                                                                 |
| ----------------------- | --------------------------------------------------------------------- |
| `specs/<host>.yaml`     | Served specs                                                          |
| `disabled/<host>.yaml`  | Specs of hosts that are not served                                    |
| `base/<name>.yaml`      | Abstract specs                                                        |
| `hooks/sites/<host>.py` | Hooks for one host                                                    |
| `hooks/shared/`         | Hooks for several hosts                                               |
| `hooks/lib/`            | Modules that hooks import. A spec never names one                     |
| `fixtures/<host>/`      | Recorded pages. Their format is the interpreter's own                 |
| `schema/`               | The generated JSON Schema                                             |

A spec's path follows from its host and nothing else, so any client can work it out.

File names in `hooks/lib/` and `hooks/shared/` MUST be valid Python module names, because they are
imported by name.

## 3. Invariants

CI MUST enforce these:

1. The name of a file in `specs/` or `disabled/` is the host of its `base_url`.
2. Every spec in `disabled/` has a `disabled` reason, and none in `specs/` does.
3. No host is in both folders.
4. No spec in `base/` has a `base_url`.
5. Every `extends` names a file in `specs/` or `base/`.
6. Every hook path names a file in `hooks/`.
7. Every file in `hooks/sites/` and `hooks/shared/` is used by a spec, or imported by a hook that is.
8. The committed JSON Schema has the content that the interpreter generates. Its formatting does not matter.
9. Every spec passes [the format's load-time checks](format.md#37-load-time-checks).
10. Every spec in `specs/` also passes them in the interpreter of the oldest client that is still supported.

1 to 7 SHOULD be checked without an interpreter, so that they still run when one cannot be installed.

## 4. Disabling a host

Disabling moves a spec to `disabled/` and adds the reason. The work is kept, and moving it back restores
it. A host nobody has written a spec for can be there too, with `base_url` and `disabled` only.

A site that was redesigned needs its spec repaired, not disabled. A site that did not answer once is not
closed: check from more than one place first.

## 5. The manifest

Clients poll a manifest to learn what changed. It is generated when publishing and MUST NOT be committed.

```json
{
  "rev": "…",
  "specs": {
    "<host>": { "file": "…", "sha": "…", "spec": 1, "extends": "…", "hooks": ["…"] }
  },
  "disabled": { "<host>": { "file": "…", "sha": "…", "spec": 1, "reason": "…" } },
  "bases": { "<name>": { "file": "…", "sha": "…" } },
  "hooks": { "<path>": { "sha": "…" } }
}
```

- `sha` is the SHA-256 [FIPS180] of the file as published, in lower-case hexadecimal. A file is out of date
  when its digest differs.
- `rev` changes when any entry does and otherwise stays the same.
- `extends` and `hooks` are there only where the spec has them.
- An entry in `specs` or `disabled` MAY have `updated`: when the file last changed, in UNIX seconds.
- Hooks are listed by path. Every Python file under `hooks/` MUST be listed, `hooks/lib/` included, or a
  client would install a hook without what it imports.

A client resolves specs itself. When a digest changes it MUST fetch that file again, and it MUST have
every base and hook its specs need, including what those hooks import.

A release is also published as one archive, `sources.zip`, and `VERSION` beside it holds the tag. The archive
has `VERSION`, `manifest.json` and every file that the manifest lists outside `disabled`. A client that
installs it MUST compare each file with its digest before writing any, and MUST refuse a path that is not in
`specs/`, `base/` or `hooks/`.

## 6. Versions

A client MUST skip a spec whose `spec` is newer than its interpreter implements, and SHOULD say that an
update is available. It skips that spec only, and goes on reading the others.

## 7. Beside older crawlers

Where a client also has crawlers written as code, the specs come first:

- A host with a spec uses the spec, whatever the versions or file dates say.
- A host in `disabled/` is unavailable. It MUST NOT fall back to an older crawler, since someone turned it
  off on purpose.

## 8. Stored content

A client that stamps stored novels with a crawler version, to tell when they are out of date:

- MUST accept a digest as a version;
- MUST compare versions only within one kind of source, so that a host moving from code to a spec does not
  make its stored novels look out of date;
- MUST treat a version it cannot read as unknown, and not as out of date.

A digest is not a date. A client that shows when a source last changed needs a separate timestamp.

## 9. Licence

[lncrawl/sources](https://github.com/lncrawl/sources) is Apache-2.0, and the crawler it takes over from is
GPL-3.0-or-later. A spec or hook MUST NOT be copied or adapted from the crawler's code. Reading that code to
learn how a site works is fine, and so is implementing the site's own scheme.

## 10. References

| Tag       | Reference                                                                          |
| --------- | ---------------------------------------------------------------------------------- |
| [RFC5890] | "Internationalized Domain Names for Applications (IDNA): Definitions", August 2010 |
| [RFC5891] | "Internationalized Domain Names in Applications (IDNA): Protocol", August 2010     |
| [FIPS180] | "Secure Hash Standard", FIPS PUB 180-4, August 2015                                |
