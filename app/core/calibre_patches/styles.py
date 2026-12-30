"""Remembers what Calibre works out again for every element of a book: sizes and property names."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from typing import Any


def _remember(function: Callable[..., Any]) -> Callable[..., Any]:
    # `typed`, because 1 and 1.0 are the same key otherwise, and are not written the same.
    known = lru_cache(maxsize=4096, typed=True)(function)

    def call(*args: Any, **kwargs: Any) -> Any:
        try:
            return known(*args, **kwargs)
        except TypeError:  # an argument that cannot be a key
            return function(*args, **kwargs)

    return call


def apply() -> None:
    import css_parser.css.cssproperties as properties
    from calibre import ebooks

    if ebooks.unit_convert("2em", 100, 12, 96) != 24:
        raise RuntimeError("sizes are converted in another way")
    if properties._toDOMname("font-size") != "fontSize":
        raise RuntimeError("the names of properties are made in another way")

    ebooks.unit_convert = _remember(ebooks.unit_convert)
    properties._toDOMname = _remember(properties._toDOMname)
