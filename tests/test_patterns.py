"""A pattern a spec wrote is stopped when it runs too long (format section 11)."""

from __future__ import annotations

import re
import threading
import time

import pytest

from sourcelib.core import patterns
from sourcelib.core.document import Document
from sourcelib.core.transform import StepError, apply_pipe, validate_pipe
from sourcelib.extract import extract
from sourcelib.spec.model import Extractor

#: Backtracks twice as far for every letter added, and matches nothing.
RUNAWAY = r"^(a|aa)+$"
HAYSTACK = "a" * 60 + "!"


@pytest.fixture
def short_limit(monkeypatch):
    monkeypatch.setattr(patterns, "TIME_LIMIT", 0.2)


class TestTheSyntaxIsStillPythons:
    def test_a_match_reads_as_one_from_re(self):
        match = patterns.search(r"chapter (\d+)", "Chapter 12, chapter 13")
        assert match.group(1) == "13"
        assert match.span() == (12, 22)

    def test_every_match_is_found(self):
        found = patterns.finditer(r"\d+", "1, 22 and 333")
        assert [match.group(0) for match in found] == ["1", "22", "333"]

    def test_a_replacement_names_its_groups_as_re_does(self):
        assert patterns.sub(r"(\w+)-(?P<n>\d+)", r"\g<n>:\1", "vol-3 ch-12") == "3:vol 12:ch"

    def test_an_empty_match_is_replaced_as_re_replaces_it(self):
        assert patterns.sub(r"x*", "-", "abxd") == re.sub(r"x*", "-", "abxd")

    @pytest.mark.parametrize(
        "pattern",
        [
            r"\p{L}+",
            r"(?V1)[a-z--aeiou]",
            r"(?<name>a)",
            r"(?|(a)|(b))",
            r"a\Kb",
            r"\X",
            r"(?r)ab",
            r"\m\w+\M",
            r"(?<=a|bc)d",
        ],
    )
    def test_what_only_the_other_engine_reads_is_not_a_pattern(self, pattern):
        with pytest.raises(re.error):
            patterns.compiled(pattern)

    def test_a_step_refuses_it_before_there_is_a_page(self):
        with pytest.raises(StepError, match="not a pattern"):
            validate_pipe([{"regex": r"\p{L}+"}])

    def test_what_re_added_in_3_11_still_reads(self):
        assert patterns.search(r"a++b", "aaab").group(0) == "aaab"
        assert patterns.search(r"(?>a+)b", "aaab").group(0) == "aaab"


def spans(matches):
    return [(match.span(), match.groups()) for match in matches]


#: Each of these means one thing to `re` and, written as it is, another to the engine that runs it.
READ_TWO_WAYS = [
    (r"(?:foo){e<=1}", ["foo", "fxo", "foo{e<=1}"]),
    (r"x{e}", ["x", "x{e}", "y"]),
    (r"(?:ab){i}", ["ab", "aXb", "ab{i}"]),
    (r"(?:ab){s<=1}", ["ab", "ax", "ab{s<=1}"]),
    (r"(?:ab){1<=e<=2}", ["ab", "ax", "ab{1<=e<=2}"]),
    (r"x{2}{e}", ["xx{e}", "xx"]),
    (r"data = {d}", ["data = {d}", "data = "]),
    (r"[[:alpha:]]", ["a", ":]", "a]", "[]"]),
    (r"[[:digit:]]+", ["123", "d]"]),
    (r"[^[:space:]]x", ["ax", "a]x", " ]x"]),
    (r"(?#a [b){e}[x]", ["{e}x", "x"]),
    ("(?x) a # one [ and {e}\n b {e}", ["ab{e}", "ab"]),
    ("(?x:a # {i}\n) b{i}", ["a b{i}", "ab{i}", "a b"]),
]

#: And these mean the same to both, which has to stay so.
READ_ONE_WAY = [
    (r"a{,3}", ["a{,3}", "aaa", ""]),
    (r"a{,}", ["aaa", "a{,}"]),
    (r"a{}", ["a{}", "a"]),
    (r"a{2,}b", ["aab", "ab"]),
    (r"{a}", ["{a}"]),
    (r"\{e\}", ["{e}"]),
    (r"[:alpha:]+", ["alp", "x"]),
    (r"[]a]+", ["]a", "b"]),
    (r"[^]a]", ["]", "b"]),
    (r"[\]\[]+", ["[]"]),
    (r"[a\]{e}]+", ["a]{e}", "x"]),
    (r"[\N{EM DASH}-]", ["\u2014", "-"]),
    (r"\N{LATIN SMALL LETTER A}{2}", ["aa", "a"]),
    (r"(a)?(?(1)b|c)", ["ab", "c"]),
    (r"(?i)stra\u00dfe", ["STRASSE", "stra\u00dfe"]),
    (r"(?m)^a$", ["b\na\nc", "b\ra\rc"]),
    (r"(a|ab)(c|bcd)(d*)", ["abcd"]),
    (r"x*", ["abxd"]),
    (r"\b", ["ab cd"]),
]

REPLACEMENTS = [
    (r"(a)(b)?", r"\2\1", "ab a"),
    (r"(a)(b)?", r"[\g<2>]", "a"),
    (r"(a)", r"\g<1>0", "a"),
    (r"(?P<x>a)", r"\g<x>\n\t\\", "a"),
    (r"a", r"\101\0", "a"),
    (r"a", r"\g<0>!", "a"),
    (r"a", r"$1 {0} \\1", "a"),
    (r"x*", r"-", "abxd"),
    (r"", r"-", "abc"),
    (r"\b", r"|", "ab cd"),
    (r"$", r"!", "ab\n"),
    (r"(?m)^", r">", "a\nb\n"),
    (r"a|", r"-", "baab"),
    (r"x{e}", r"{e}", "x{e} x"),
]


class TestItReadsAPatternAsReDoes:
    @pytest.mark.filterwarnings("ignore::FutureWarning")
    @pytest.mark.parametrize("pattern,texts", READ_TWO_WAYS + READ_ONE_WAY)
    def test_the_same_matches_in_the_same_places(self, pattern, texts):
        for text in texts:
            assert spans(patterns.finditer(pattern, text)) == spans(re.finditer(pattern, text))
            found, expected = patterns.search(pattern, text), re.search(pattern, text)
            assert (found and found.span()) == (expected and expected.span())

    @pytest.mark.parametrize("pattern,replacement,text", REPLACEMENTS)
    def test_the_same_replacement(self, pattern, replacement, text):
        assert patterns.sub(pattern, replacement, text) == re.sub(pattern, replacement, text)

    @pytest.mark.parametrize("replacement", [r"\q", r"\d", r"\x41", r"\u0041", r"\N{DIGIT ONE}"])
    def test_a_replacement_re_refuses_is_refused(self, replacement):
        with pytest.raises(re.error):
            patterns.sub("a", replacement, "no match in here")

    def test_a_group_that_is_not_there_is_refused(self):
        with pytest.raises(re.error):
            patterns.sub("(a)", r"\2", "a")


class TestARunawayPatternIsStopped:
    def test_it_is_an_error_naming_the_pattern(self, short_limit):
        began = time.perf_counter()
        with pytest.raises(patterns.PatternError) as raised:
            patterns.search(RUNAWAY, HAYSTACK)
        assert time.perf_counter() - began < 5
        assert RUNAWAY in str(raised.value)
        assert "61 characters" in str(raised.value)

    def test_it_is_not_read_as_a_failure_of_the_network(self, short_limit):
        with pytest.raises(patterns.PatternError) as raised:
            patterns.search(RUNAWAY, HAYSTACK)
        assert not isinstance(raised.value, OSError)

    @pytest.mark.parametrize(
        "run",
        [
            lambda: patterns.finditer(RUNAWAY, HAYSTACK),
            lambda: patterns.sub(RUNAWAY, "", HAYSTACK),
            lambda: apply_pipe(HAYSTACK, [{"regex": RUNAWAY}]),
            lambda: apply_pipe(HAYSTACK, [{"reject": RUNAWAY}]),
            lambda: apply_pipe(HAYSTACK, [{"replace": {"pattern": RUNAWAY, "with": ""}}]),
            lambda: extract(Extractor(regex=RUNAWAY), Document.from_html(HAYSTACK)),
        ],
        ids=["finditer", "sub", "regex step", "reject step", "replace step", "extractor"],
    )
    def test_wherever_a_spec_puts_it(self, short_limit, run):
        with pytest.raises(patterns.PatternError):
            run()

    def test_the_other_threads_run_while_it_works(self, monkeypatch):
        monkeypatch.setattr(patterns, "TIME_LIMIT", 1.0)
        turns = 0
        done = threading.Event()

        def count():
            nonlocal turns
            while not done.is_set():
                turns += 1
                time.sleep(0.01)

        other = threading.Thread(target=count)
        other.start()
        try:
            before = turns
            with pytest.raises(patterns.PatternError):
                patterns.search(RUNAWAY, HAYSTACK)
            during = turns - before
        finally:
            done.set()
            other.join()
        # `re` gave the other thread no turn at all in the same second.
        assert during > 10
