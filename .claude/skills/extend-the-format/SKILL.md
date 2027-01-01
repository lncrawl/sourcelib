---
name: extend-the-format
description: Add or change a step, hook point, placeholder or key of the source definition format in sourcelib. Use when the format has to change, not a spec.
---

# Changing the format

**In this order: the document, the model, the code, the tests.** Requirements go in `docs/format.md`, in few words. Reasons go in
`docs/design.md`.

## 1. Does it earn its place?

**A new key needs five or more real sites that want it.** Until then the answer is a hook.

- **Count the shape on the sites, not the symptom.** "Offset pagination" looked like one gap at 26 hosts. 18 were numbered from
  zero (`paginate.first`), 7 advanced by the page size (`paginate.step`), and 1 was something else. Counting `json.loads` in old
  crawlers once found nine hosts for a key that almost none needed: it shows how somebody solved a problem, not what a site
  serves.
- **When you decline, write the count down here**, so that nobody counts again:
  - a step that decodes base64: 2 hosts on 2026-12-26 (`sakuranovel.id`, `dreame.com`). Four other hooks decode it on the way to
    decrypting, and would stay.
- **No control flow**: no conditions, loops, expressions or arithmetic. `paginate` is the only iteration. A site that needs an
  `if` uses a hook.
- Steps apply to each item of a list by themselves, so there is no `map`.
- If more than about 15% of specs have a hook, extend the format.

## 2. Does `spec:` change?

`spec: 1` covers the model, the steps and the hook points together.

- **Adding a key, a step or a point does not change it.** An old interpreter refuses a name it does not know when the spec loads,
  and says which. Do not ask for a new number here: an old app would skip every spec that extends such a base.
- **Changing a meaning does**, and so does removing, renaming, narrowing, another default, or a new required key. Then the old
  text stays beside the new one as `docs/format-v1.md`.
- Add the lines that the tests print to `tests/spec-1.txt`. Never remove one.

An addition edits `docs/format.md` and its revision date.

## 3. A new step (`core/transform.py`)

- It imports nothing of ours.
- **Declare what it takes and gives.** `_check_pipes` in `spec/validate.py` uses that to refuse a wrong pipe when the spec loads.
- **Is it a filter or a cleanup?** A filter that does not match yields nothing. A cleanup yields its input unchanged. The wrong one
  deletes rows while the crawl reports success. See `FILTERS`, and format section 8.5.
- To read the children of a node, go through `_content_root`.
- Copy nothing from `cleaner.py` of the crawler, which has another licence.

## 4. A new hook point

- Points follow from the stages in `spec/model.py`. **The calls do not**, so a new point is legal and does nothing until you write
  one. `tests/test_hooked_crawl.py` runs over `hook_points()`: check that yours fires.
- `login` and `check_response` belong to the session (`SESSION_HOOK_POINTS`). `SessionFetcher` wraps the fetcher for them. Do not
  widen the `Fetcher` protocol.
- What has to reach every request goes in `net/client.py`.

## 5. Afterwards

- `uv run poe lint`, `uv run poe test`, and `uv run poe schema` for the difference that others will see.
- If a spec now produces something else, say so in the changelog: every fixture in the definitions repository is then wrong.
- Definitions cannot use a new name at once. `poe compat` there refuses it until the oldest supported app knows it.
