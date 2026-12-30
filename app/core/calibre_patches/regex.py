"""Stands in for the module `re` inside one module of Calibre."""

from __future__ import annotations

import re
from typing import Any


class Regex:
    """Everything of `re`, for a subclass to answer some calls in its own way."""

    def __getattr__(self, name: str) -> Any:
        return getattr(re, name)


def constants(function: Any) -> set[str]:
    """The texts written in a function, to see whether it still uses the pattern we know."""
    return {value for value in function.__code__.co_consts if isinstance(value, str)}
