"""The human-readable forms of what `trial` and `explain` produce.

Separate from the modules that compute them so a caller wanting the data does not pull in the
formatting, and so both readable outputs are written in one place.
"""

from __future__ import annotations

from sourcelib.tools.draft import Draft
from sourcelib.tools.explain import Digest
from sourcelib.tools.trial import Trial

__all__ = ["format_digest", "format_draft", "format_trial"]


def format_trial(trial: Trial) -> str:
    subject = trial.url or f"search {trial.query!r}"
    out: list[str] = [f"{trial.host}  {subject}", ""]

    for finding in trial.findings:
        mark = "ok  " if finding.ok else ("FAIL" if finding.required else "none")
        detail = f"  {finding.detail}" if finding.detail else ""
        out.append(f"  {mark}  {finding.field}{detail}{finding.where()}")
        if finding.preview:
            out.append(f"          {finding.preview}")

    tail: list[str] = []
    if trial.url:
        tail.append(f"  {trial.chapters} chapters in {trial.volumes} volume(s)")

    for stage, count in sorted(trial.skipped.items()):
        if count:
            tail.append(f"  {count} row(s) skipped in {stage}: check the selector")

    for stage in trial.truncated:
        tail.append(f"  {stage} was truncated by a limit")

    for warning in trial.warnings:
        tail.append(f"  warning: {warning}")

    if tail:
        out.append("")
        out.extend(tail)

    if trial.error:
        out += ["", f"  error: {trial.error}"]

    out += ["", "  PASSED" if trial.ok else "  FAILED", ""]
    out.append(
        "  Read the result titles before believing the count."
        if not trial.url
        else "  Read the chapter titles before believing the count, and read one body."
    )
    return "\n".join(out)


def format_draft(draft: Draft) -> str:
    out = [f"{draft.host}  {draft.url}", ""]
    for attempt in draft.attempts:
        if not attempt.chapters:
            continue
        read = f", {attempt.readable} of {attempt.sampled} read" if attempt.sampled else ""
        out.append(f"  {attempt.base:20} {attempt.chapters} chapters{read}")
    silent = sum(not attempt.chapters for attempt in draft.attempts)
    if silent:
        out.append(f"  {silent} other base(s) found no chapters")
    if not draft.attempts:
        out.append("  No link on that page looks like a novel's. Give a novel's address instead.")
    out += ["", f"  Best match: {draft.base}" if draft.base else "  No base reads this site", ""]
    return "\n".join(out)


def format_digest(digest: Digest) -> str:
    out: list[str] = [
        f"{digest.url}",
        f"  {digest.bytes:,} bytes" + (f", lang={digest.lang}" if digest.lang else ""),
    ]

    if digest.title:
        out += ["", "TITLE TAG", f"  {digest.title}"]

    if digest.meta or digest.json_ld:
        out += ["", "METADATA  (the interpreter falls back to these, so a spec may omit the field)"]
        for key, value in sorted(digest.meta.items()):
            out.append(f"  {key:22} {value}")
        if digest.json_ld:
            out.append(f"  {'ld+json keys':22} {', '.join(digest.json_ld)}")

    if digest.data_scripts:
        out += ["", "DATA SCRIPTS  (css selects the script, json reads into it)"]
        for entry in digest.data_scripts:
            out.append(f"  {entry['selector']}  ({entry['bytes']:,} bytes)")
            if entry.get("keys"):
                out.append(f"      keys: {', '.join(entry['keys'])}")
            if entry.get("row_keys"):
                out.append(f"      row keys: {', '.join(entry['row_keys'])}")
            if entry.get("note"):
                out.append(f"      {entry['note']}")

    if digest.headings:
        out += ["", "HEADINGS"]
        for heading in digest.headings:
            out.append(f"  {heading['selector']:30} {heading['text']}")

    if digest.covers:
        out += ["", "LIKELY COVER"]
        for cover in digest.covers:
            out.append(f"  {cover['selector']:30} attr: {cover['attr']}")
            out.append(f"      {cover['value']}")

    if digest.groups:
        out += ["", "REPEATED STRUCTURES  (the chapter list is usually the largest)"]
        for group in digest.groups:
            out.append(f"  {group.rows:>5} rows  {group.selector}")
            if group.sample_text:
                out.append(f"           text: {group.sample_text}")
            if group.sample_href:
                out.append(f"           href: {group.sample_href}")
            if group.attributes:
                out.append(f"           other attributes: {', '.join(group.attributes)}")

    if digest.pagination:
        out += ["", "PAGINATION"]
        for entry in digest.pagination:
            out.append(f"  {entry['selector']}")
            if entry.get("highest"):
                out.append(f"      {entry['numeric']} numeric links, highest {entry['highest']}")
            if entry.get("next_text"):
                out.append(f"      next-looking link: {entry['next_text']}")
            if entry.get("hint"):
                out.append(f"      {entry['hint']}")

    if not digest.groups:
        out += [
            "",
            "  No repeated structure found. The chapter list may be built by scripts,",
            "  in which case try `render: true`, or it may live behind another request.",
        ]

    return "\n".join(out)
