from __future__ import annotations

import re
from typing import Any

from ..models.introspection import OptionMetadata
from ..utils.errors import InvalidOptionError

# Input formats that are never accepted, whatever Calibre supports.
# - recipe / downloaded_recipe: a recipe is a Python program that Calibre runs,
#   and it downloads from the network.
# - opf: a manifest of other files, named by path. A caller uploads one file, so
#   anything an OPF points at would have to be a file on the server.
BLOCKED_INPUT_FORMATS: frozenset[str] = frozenset(
    {
        "recipe",
        "downloaded_recipe",
        "opf",
    }
)

# Flags that are blocked whatever the caller sends.
# - debug_pipeline, extract_to: name an output directory on the worker, which
#   could be used to write files outside the job's temp dir.
# - allow_local_files_outside_root: turns off Calibre's own rule that an HTML
#   input may only pull in files from its own folder.
# - read_metadata_from_opf: takes an OPF, which in turn names other files (the
#   cover) by path or URL. The metadata options cover the same need.
_DENYLIST: frozenset[str] = frozenset(
    {
        "debug_pipeline",
        "extract_to",
        "allow_local_files_outside_root",
        "read_metadata_from_opf",
    }
)

# These flags take an *input file* path on the worker. We expose them as file
# uploads instead of free-text paths: the endpoint saves the uploaded file into
# the job's temp dir and substitutes that path before build_cli_args runs, so a
# caller can never point them at an arbitrary server path.
FILE_OPTIONS: frozenset[str] = frozenset(
    {
        "cover",
        "search_replace",
        "template_css",
        "template_html",
        "template_html_index",
        "transform_css_rules",
        "transform_html_rules",
    }
)

# These flags take *either* text or a path to a file holding that text, and
# Calibre reads the file when the value happens to name one. The caller's text
# is written to a file in the job's temp dir (with the suffix given here) and
# that path is passed instead, so the value is only ever treated as content.
TEXT_FILE_OPTIONS: dict[str, str] = {
    "extra_css": ".css",
}

# Options never surfaced to API users (Swagger form + web UI): the unsafe flags
# above, plus Calibre's Debug group (server-side diagnostics that do nothing
# useful through the API).
_HIDDEN_OPTIONS: frozenset[str] = _DENYLIST | frozenset({"verbose"})

# Values that must match a pattern. Calibre loads each Markdown extension as a
# Python module by name, and a dotted or colon name can reach any module, so
# only the plain built-in extension names are let through.
_VALUE_PATTERNS: dict[str, re.Pattern[str]] = {
    "markdown_extensions": re.compile(r"\s*([a-z0-9_]+(\s*,\s*[a-z0-9_]+)*)?\s*"),
}


def validate_options(options: dict[str, Any]) -> None:
    """Reject option values that are not safe to hand to Calibre."""
    for name, value in options.items():
        if "\x00" in str(value):
            raise InvalidOptionError(f"Option {name!r} contains a NUL character.")
        pattern = _VALUE_PATTERNS.get(name)
        if pattern is not None and not pattern.fullmatch(str(value)):
            raise InvalidOptionError(
                f"Option {name!r} must be a comma-separated list of plain names."
            )


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes", "on")


def _bool_flag(opt: OptionMetadata) -> str:
    """The switch ebook-convert registers for a boolean option.

    A boolean has exactly one switch that flips its default: Calibre exposes a
    default-True option as ``--disable-<name>`` and a default-False option as
    ``--<name>``. We derive it from the default rather than trusting the
    catalog's ``cli_flag`` for booleans, which can carry the un-negated guess.
    """
    hyphenated = opt.name.replace("_", "-")
    return f"--disable-{hyphenated}" if opt.default else f"--{hyphenated}"


def build_cli_args(
    options: dict[str, Any],
    metadata: dict[str, OptionMetadata],
) -> list[str]:
    """Map a {name: value} options dict to ebook-convert CLI arguments.

    Boolean options are emitted only when the requested value differs from the
    default (the single switch flips it). Non-boolean options use the catalog's
    ``cli_flag`` and pass the value as the next argument.
    """
    args: list[str] = []
    for name, value in options.items():
        if name in _DENYLIST:
            continue
        opt = metadata.get(name)
        if opt is None:
            continue
        if opt.type == "bool":
            if _as_bool(value) != bool(opt.default):
                args.append(_bool_flag(opt))
        else:
            args.extend([opt.cli_flag, str(value)])
    return args
