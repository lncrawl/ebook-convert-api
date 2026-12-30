"""The parts of app/core/calibre_patches that run without Calibre, against the patterns they replace.

That they still fit the installed Calibre is checked while the image is built.
"""

from __future__ import annotations

import random
import re

import pytest

from app.core.calibre_patches import heuristics, markup

_PML_PARTS = [
    *("\\x", "\\X0", "\\X4", '\\C0="t"', '\\C1 = "two\nlines"', '\\Q="a"', "\\p", " ", "\n"),
    *("text", '"', "\\"),
]


def _texts(parts: list[str], count: int) -> list[str]:
    chance = random.Random(1)
    return ["".join(chance.choices(parts, k=chance.randrange(1, 60))) for _ in range(count)]


def test_contents_in_headings_are_dropped_as_calibre_does() -> None:
    def as_calibre(text: str) -> str:
        return re.sub(markup._PML_CONTENTS, r"\g<t>\g<a>\g<b>\g<t>", text)

    texts = _texts(_PML_PARTS, 5000)
    assert [markup.drop_contents_in_headings(text) for text in texts] == list(
        map(as_calibre, texts)
    )
    assert any(as_calibre(text) != text for text in texts)


def test_a_long_book_without_contents_is_read_once() -> None:
    # Every heading made Calibre read to the end of the book: minutes for this one.
    text = "\\x" * 100_001 + "some text " * 100_000 + '\\C0="t"'
    assert markup.drop_contents_in_headings(text) == text


def test_only_anchors_without_a_link_are_dropped() -> None:
    text = '<A NAME="a"></A>one<A NAME="b"></A>two<A HREF="#b">three</A><A NAME="a"></A>'
    assert (
        markup.drop_unused_anchors(text, r'<A NAME="(.+?)"></A>', markup._RB_LINKS)
        == 'one<A NAME="b"></A>two<A HREF="#b">three</A>'
    )


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        (r"(?<=\s|>)" + re.escape("et al.") + r"(?=\s|<)", "et al."),
        (r'(?msu)(?<=[\s>"“\'])_\*/(?P<words>[^\*_]+)/\*_', "_*/"),
        (r'(?msu)(?<=[\s>"“\'])\|:(?P<words>[^:\|]+):\|', "|:"),
        (r"(?<=\s|>)a+(?=\s|<)", ""),
        (r"(?<=\s|>)\d(?=\s|<)", ""),
        (r"<[^>]*>", ""),
    ],
)
def test_what_a_pattern_needs(pattern: str, expected: str) -> None:
    assert heuristics.needed(pattern) == expected
