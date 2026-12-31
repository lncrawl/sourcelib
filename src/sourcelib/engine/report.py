"""What a run failed on, and what it noticed but did not fail on.

Failure is uneven by design (format section 10.2). A missing title or an empty chapter list is
an error; a missing cover, author, tag list or synopsis is a warning, because real pages omit
them often enough that failing would reject working sources.
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["CrawlError", "Report", "WrongAddress"]


class CrawlError(Exception):
    """A stage could not produce a required value, named by the spec field responsible."""

    def __init__(self, field_name: str, message: str) -> None:
        super().__init__(f"{field_name}: {message}")
        self.field = field_name


class WrongAddress(CrawlError):
    """The address given for a novel lacks what the source reads from one.

    Said of the address and not of the template that wanted the value. Nearly always somebody has
    given the address of a chapter, and the error named a placeholder of the spec.
    """

    def __init__(self, var: str) -> None:
        super().__init__(
            f"vars.{var}",
            "the address has no value for this. It may be the address of a chapter and not of "
            "the novel",
        )


@dataclass
class Report:
    """What a run noticed but did not fail on."""

    warnings: list[str] = field(default_factory=list)
    #: A large count means the selector is wrong even though the crawl succeeded.
    skipped: dict[str, int] = field(default_factory=dict)
    #: A silent cap is indistinguishable from a site with fewer pages.
    truncated: list[str] = field(default_factory=list)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def skip(self, stage: str, count: int) -> None:
        if count:
            self.skipped[stage] = self.skipped.get(stage, 0) + count
