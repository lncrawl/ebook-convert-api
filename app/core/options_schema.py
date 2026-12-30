"""Build the POST /convert endpoint signature from the Calibre option catalog.

Every catalog option becomes an individual, typed keyword-only parameter so that
FastAPI renders it as a flattened multipart form field in the OpenAPI/Swagger docs
(number/boolean inputs, enum dropdowns for `choice` options, per-option help text).
"""

from __future__ import annotations

import html
import inspect
from typing import Annotated, Any, Literal

from fastapi import BackgroundTasks, File, Form, Query, UploadFile

from ..models.introspection import OptionMetadata
from .introspector import get_catalog, output_formats
from .options_builder import _HIDDEN_OPTIONS, FILE_OPTIONS

# Map a catalog `type` string to the Python annotation used for its form field.
_SCALAR_TYPES: dict[str, type] = {
    "bool": bool,
    "int": int,
    "float": float,
    "str": str,
}

# Required output_format rendered as an enum dropdown in Swagger.
OutputFormat = Literal[tuple(output_formats())]  # type: ignore[valid-type]

# Fixed endpoint parameters — a catalog option sharing one of these names (e.g.
# `output_format`) is skipped to avoid a duplicate parameter in the signature.
_RESERVED = frozenset({"background_tasks", "file", "output_format", "progress_id"})

# Chosen by the caller, who is the only one to know it, so it should be a random one.
ProgressId = Annotated[
    str | None,
    Query(
        pattern=r"^[A-Za-z0-9_-]{8,64}$",
        description="A random id to ask `GET /progress/{progress_id}` with while this runs",
    ),
]


def _annotation_for(opt: OptionMetadata) -> object:
    inner: Any
    if opt.type == "choice" and opt.choices:
        inner = Literal[tuple(opt.choices)]
    else:
        inner = _SCALAR_TYPES.get(opt.type, str)
    return inner | None


def _describe(opt: OptionMetadata) -> str:
    help_text = opt.help or ""
    help_text = html.escape(help_text)
    if opt.default not in (None, ""):
        suffix = f" (default: {opt.default})"
        return f"{help_text}{suffix}" if help_text else suffix.strip()
    return help_text


def _option_parameters() -> list[inspect.Parameter]:
    """One keyword-only Form parameter per unique catalog option (denylist excluded)."""
    catalog = get_catalog()
    seen: set[str] = set(_RESERVED)
    params: list[inspect.Parameter] = []
    for group in (
        *catalog.common_options.values(),
        *catalog.input_plugins.values(),
        *catalog.output_plugins.values(),
    ):
        for opt in group:
            if opt.name in _HIDDEN_OPTIONS or opt.name in seen:
                continue
            seen.add(opt.name)
            if opt.name in FILE_OPTIONS:
                # A file-path option: render as an optional upload, not free text.
                annotation = Annotated[UploadFile | None, File(description=_describe(opt))]
            else:
                annotation = Annotated[_annotation_for(opt), Form(description=_describe(opt))]
            params.append(
                inspect.Parameter(
                    opt.name,
                    inspect.Parameter.KEYWORD_ONLY,
                    default=None,
                    annotation=annotation,
                )
            )
    return params


def convert_signature() -> inspect.Signature:
    """Signature for the /convert endpoint: file + output_format + every option field.

    The leading parameters mirror the real function so FastAPI's introspection and the
    actual call agree; the option fields are collected by the function's ``**options``.
    """
    fixed = [
        inspect.Parameter(
            "background_tasks", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=BackgroundTasks
        ),
        inspect.Parameter("file", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=UploadFile),
        inspect.Parameter(
            "output_format",
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            annotation=Annotated[OutputFormat, Form(description="Target output format")],
        ),
        inspect.Parameter(
            "progress_id",
            inspect.Parameter.KEYWORD_ONLY,
            default=None,
            annotation=ProgressId,
        ),
    ]
    return inspect.Signature([*fixed, *_option_parameters()])
