"""`--enable-heuristics`, without looking for what a chapter does not have.

To set text in italics, Calibre goes through every chapter 35 times, each time for something that
starts with other characters, such as `_` or `etc.`. Most chapters have next to none of them, which
is quick to tell.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from functools import lru_cache
from typing import Any

from .regex import Regex

# A word between spaces or tags, and a text between marks, as Calibre writes these patterns.
_WORD = re.compile(r"\(\?<=\\s\|>\)(?P<start>.+)\(\?=\\s\|<\)", re.DOTALL)
_MARKED = re.compile(r"\(\?msu\)\(\?<=\[[^]]+\]\)(?P<start>[^(\[]+)\(\?P<words>.+", re.DOTALL)


@lru_cache(maxsize=256)
def needed(pattern: str) -> str:
    """The characters that a text must have for the pattern to match, or "" if that is unknown."""
    found = _WORD.fullmatch(pattern) or _MARKED.fullmatch(pattern)
    if not found:
        return ""
    start = found["start"]
    literal = re.sub(r"\\(\W)", r"\1", start)
    # Only what is a plain text once more when it is escaped again. Any other is a real pattern.
    return literal if re.fullmatch(start, literal) and not re.search(r"\\\w", start) else ""


class _Quick(Regex):
    def sub(self, pattern: Any, repl: Any, string: str, count: int = 0, flags: int = 0) -> str:
        if isinstance(pattern, str) and needed(pattern) not in string:
            return string
        return re.sub(pattern, repl, string, count=count, flags=flags)

    def finditer(self, pattern: Any, string: str, *args: Any) -> Iterator[Any]:
        if isinstance(pattern, str) and needed(pattern) not in string:
            return iter(())
        return re.finditer(pattern, string, *args)


def apply() -> None:
    from calibre.ebooks.conversion import utils

    if utils.re is not re or not hasattr(utils.HeuristicProcessor, "markup_italicis"):
        raise RuntimeError("the heuristics have changed")
    utils.re = _Quick()
