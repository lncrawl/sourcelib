"""The words a site uses for a novel's status (section 7.4)."""

import re
import unicodedata

import pytest
from test_documentation import rows, section

from sourcelib.core.status import WORDS, parse_status


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("Status: ONGOING", "ongoing"),
        ("336 Chapters (Ongoing)", "ongoing"),
        ("Completed at 35 Chapters", "completed"),
        ("Complete", "completed"),
        ("101Completed", "completed"),
        ("On\n Hold", "hiatus"),
        ("dropped", "cancelled"),
        ("Devam Ediyor", "ongoing"),
        ("Hoàn thành", "completed"),
        ("Завершён", "completed"),
        ("状态：连载中", "ongoing"),
        ("已完结", "completed"),
        ("Incomplete", None),
        ("Hot", None),
        ("", None),
    ],
)
def test_a_status_is_recognised(text, status):
    assert parse_status(text) == status
    assert parse_status(unicodedata.normalize("NFD", text)) == status


def test_the_words_are_the_documented_ones():
    documented = {
        cells[0].strip("`"): tuple(re.findall("`([^`]+)`", cells[1]))
        for cells in rows(section("7.4"))
        if cells[0].strip("`") in WORDS
    }
    assert documented == WORDS


def test_no_word_stands_for_two_statuses():
    words = [word for group in WORDS.values() for word in group]
    assert len(words) == len(set(words))
    assert all(parse_status(word) == status for status, group in WORDS.items() for word in group)
