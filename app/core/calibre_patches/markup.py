"""The last clean-up of RB and PMLZ, in one pass over the book.

Calibre goes through the whole text again for each anchor that nothing links to, which is one for
every chapter. For PMLZ it also reads on to the end of the book from every heading.
"""

from __future__ import annotations

import re
from typing import Any

from .regex import Regex, constants

_RB_ANCHORS = r'(?<=<A NAME=").+?(?="></A>)'
_RB_LINKS = r'(?<=<A HREF="#).+?(?=">)'

_PML_PAGE_BREAKS = r"\\p\s*\\p"
_PML_ANCHORS = r'(?<=\\Q=").+?(?=")'
_PML_LINKS = r'(?<=\\q="#).+?(?=")'
_PML_CONTENTS = r'(?msu)(?P<t>\\(x|X[0-4]))(?P<a>.*?)(?P<c>\\C[0-4]\s*=\s*"[^"]*")(?P<b>.*?)(?P=t)'
_HEADING = re.compile(r"\\(?:x|X[0-4])")
_CONTENTS = re.compile(r'\\C[0-4]\s*=\s*"[^"]*"')


def drop_unused_anchors(text: str, anchor: str, links: str) -> str:
    """Remove each `anchor`, a pattern with the name as its group, whose name is not in `links`."""
    linked = set(re.findall(links, text))
    return re.sub(anchor, lambda found: found[0] if found[1] in linked else "", text)


def drop_contents_in_headings(text: str) -> str:
    r"""What `_PML_CONTENTS` removes: the first \Cn="..." after a \x or \Xn that is closed later on.

    One that is not found from here is not found from further on either, so each part of the text is
    looked at once.
    """
    out: list[str] = []
    copied = 0
    unclosed: set[str] = set()
    contents = _CONTENTS.search(text)
    heading = _HEADING.search(text)
    while heading and contents:
        if contents.start() < heading.end():
            contents = _CONTENTS.search(text, heading.end())
            continue
        tag = heading[0]
        end = -1 if tag in unclosed else text.find(tag, contents.end())
        if end < 0:
            unclosed.add(tag)
            heading = _HEADING.search(text, heading.start() + 1)
            continue
        out += (text[copied : contents.start()], text[contents.end() : end + len(tag)])
        copied = end + len(tag)
        heading = _HEADING.search(text, copied)
    out.append(text[copied:])
    return "".join(out)


class _Pml(Regex):
    def sub(self, pattern: Any, repl: Any, string: str, count: int = 0, flags: int = 0) -> str:
        if pattern == _PML_CONTENTS:
            return drop_contents_in_headings(string)
        string = re.sub(pattern, repl, string, count=count, flags=flags)
        if pattern == _PML_PAGE_BREAKS:
            # Right before Calibre looks for them itself, and then finds none to remove.
            string = drop_unused_anchors(string, r'\\Q="(.+?)"', _PML_LINKS)
        return string


def apply() -> None:
    from calibre.ebooks.pml import pmlml
    from calibre.ebooks.rb import rbml

    if not {_RB_ANCHORS, _RB_LINKS} <= constants(rbml.RBMLizer.clean_text):
        raise RuntimeError("the clean-up of RB has changed")
    if not {_PML_PAGE_BREAKS, _PML_ANCHORS, _PML_LINKS, _PML_CONTENTS} <= constants(
        pmlml.PMLMLizer.clean_text
    ):
        raise RuntimeError("the clean-up of PML has changed")

    def clean_rb(self: Any, text: str) -> str:
        return drop_unused_anchors(text, r'<A NAME="(.+?)"></A>', _RB_LINKS)

    rbml.RBMLizer.clean_text = clean_rb
    pmlml.re = _Pml()
