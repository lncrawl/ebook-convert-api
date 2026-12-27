"""Tripwire for the option catalog.

The catalog is generated from whatever Calibre release the image installs, so a
Calibre bump can add an option that reads or writes a path on the server. Every
free-text option, and every option whose help talks about files, has to be
classified here before it can ship. When one of these tests fails after a
catalog regeneration, read the new option's help, then either add it to the
policy sets in ``app/core/options_builder.py`` or to the reviewed lists below.
"""

from __future__ import annotations

import re

from app.core import introspector
from app.core.options_builder import (
    _DENYLIST,
    BLOCKED_INPUT_FORMATS,
    FILE_OPTIONS,
    TEXT_FILE_OPTIONS,
)
from app.models.introspection import OptionMetadata

# Options the service already treats specially (blocked, upload, or text-to-file).
_POLICY = _DENYLIST | FILE_OPTIONS | frozenset(TEXT_FILE_OPTIONS)

# Free-text options reviewed as taking plain text only: names, numbers, dates,
# encodings, CSS, XPath, regular expressions, HTML templates. None is a path.
_REVIEWED_TEXT = frozenset(
    {
        "author_sort",
        "authors",
        "book_producer",
        "chapter",
        "comic_image_size",
        "comments",
        "custom_size",
        "docx_custom_page_size",
        "embed_font_family",
        "epub_max_image_size",
        "filter_css",
        "font_size_mapping",
        "header_format",
        "input_encoding",
        "isbn",
        "kepub_max_image_size",
        "language",
        "level1_toc",
        "level2_toc",
        "level3_toc",
        "markdown_extensions",  # value pattern enforced, see options_builder
        "mono_family",
        "page_breaks_before",
        "pdb_output_encoding",
        "pdf_footer_regex",
        "pdf_footer_template",
        "pdf_header_regex",
        "pdf_header_template",
        "pdf_mono_family",
        "pdf_page_number_map",
        "pdf_sans_family",
        "pdf_serif_family",
        "personal_doc",
        "pml_output_encoding",
        "pubdate",
        "publisher",
        "rating",
        "replace_scene_breaks",
        "sans_family",
        "series",
        "series_index",
        "serif_family",
        "snb_output_encoding",
        "sr1_replace",
        "sr1_search",
        "sr2_replace",
        "sr2_search",
        "sr3_replace",
        "sr3_search",
        "start_reading_at",
        "tags",
        "tcr_output_encoding",
        "timestamp",
        "title",
        "title_sort",
        "toc_filter",
        "toc_title",
        "txt_output_encoding",
    }
)

# Options that are not free text but whose help mentions files, folders or URLs,
# reviewed as only describing the book's own contents or the output file.
_REVIEWED_MENTIONS_FILES = frozenset(
    {
        "add_alt_text_to_img",
        "breadth_first",
        "change_justification",
        "colors",
        "dont_compress",
        "dont_package",
        "dont_split_on_page_breaks",
        "epub_flatten",
        "epub_version",
        "expand_css",
        "flow_size",
        "htmlz_class_style",
        "htmlz_title_filename",
        "insert_blank_line",
        "max_levels",
        "mobi_file_type",
        "mobi_keep_original_images",
        "no_default_epub_cover",
        "no_sort",
        "pdf_hyphenate",
        "pdf_page_numbers",
        "prefer_metadata_cover",
        "remove_paragraph_spacing",
        "sectionize",
        "subset_embedded_fonts",
        "use_auto_toc",
    }
)

_MENTIONS_FILES = re.compile(r"\b(paths?|files?|folders?|director(y|ies)|urls?)\b", re.IGNORECASE)


def _all_options() -> dict[str, OptionMetadata]:
    catalog = introspector.get_catalog()
    options: dict[str, OptionMetadata] = {}
    for group in (
        *catalog.common_options.values(),
        *catalog.input_plugins.values(),
        *catalog.output_plugins.values(),
    ):
        for opt in group:
            options.setdefault(opt.name, opt)
    return options


def test_every_free_text_option_is_classified():
    unclassified = sorted(
        name
        for name, opt in _all_options().items()
        if opt.type == "str" and name not in _POLICY and name not in _REVIEWED_TEXT
    )
    assert not unclassified, f"review these free-text options: {unclassified}"


def test_every_option_that_mentions_files_is_classified():
    reviewed = _POLICY | _REVIEWED_TEXT | _REVIEWED_MENTIONS_FILES
    unclassified = sorted(
        name
        for name, opt in _all_options().items()
        if _MENTIONS_FILES.search(opt.help) and name not in reviewed
    )
    assert not unclassified, f"review these options that mention files: {unclassified}"


def test_blocked_input_formats_are_gone_everywhere():
    assert BLOCKED_INPUT_FORMATS.isdisjoint(introspector.input_formats())
    assert BLOCKED_INPUT_FORMATS.isdisjoint(introspector.get_catalog().input_plugins)
    # Options only the recipe plugin has must not be advertised either.
    assert {"username", "password", "recipe_specific_option"}.isdisjoint(_all_options())


def test_policy_sets_do_not_overlap():
    assert _DENYLIST.isdisjoint(FILE_OPTIONS)
    assert _DENYLIST.isdisjoint(TEXT_FILE_OPTIONS)
    assert FILE_OPTIONS.isdisjoint(TEXT_FILE_OPTIONS)
