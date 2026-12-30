"""Conversion integration tests: POST /convert against a live container."""

from __future__ import annotations

import io
import random
import threading
import zipfile
from uuid import uuid4

import httpx2
import pytest

from .conftest import BLOCKED_INPUT_FORMATS, INPUT_FIXTURES, OUTPUT_FORMATS

# ---------------------------------------------------------------------------
# EPUB → every supported output format
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("out_fmt", OUTPUT_FORMATS)
def test_epub_to_output_format(
    client: httpx2.Client,
    epub_fixture: tuple[str, bytes],
    out_fmt: str,
) -> None:
    filename, data = epub_fixture
    resp = client.post(
        "/convert",
        files={"file": (filename, data, "application/epub+zip")},
        data={"output_format": out_fmt},
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.content) > 0
    cd = resp.headers.get("content-disposition", "")
    assert f".{out_fmt}" in cd


def test_pdf_tells_how_far_it_is(
    client: httpx2.Client,
) -> None:
    """Only the renderer changed by app/core/calibre_patches/pdf.py counts the files."""
    # An EPUB has a file for each chapter. The HTML itself would be rendered as a single file, whose
    # one message is gone before anyone can ask for it.
    page = "".join(f"<h1>Chapter {n}</h1>" + "<p>Some text.</p>" * 40 for n in range(60))
    book = client.post(
        "/convert",
        files={"file": ("book.html", f"<html><body>{page}</body></html>".encode(), "text/html")},
        data={"output_format": "epub"},
    )
    assert book.status_code == 200, book.text
    progress_id = uuid4().hex
    seen: list[str] = []
    done = threading.Event()

    def watch() -> None:
        while not done.wait(0.05):
            resp = client.get(f"/progress/{progress_id}")
            if resp.status_code == 200:
                seen.append(resp.json()["message"])

    watcher = threading.Thread(target=watch)
    watcher.start()
    try:
        resp = client.post(
            "/convert",
            params={"progress_id": progress_id},
            files={"file": ("book.epub", book.content, "application/epub+zip")},
            data={"output_format": "pdf"},
        )
    finally:
        done.set()
        watcher.join()
    assert resp.status_code == 200, resp.text
    assert any(message.endswith(" of 60 files") for message in seen), sorted(set(seen))
    assert client.get(f"/progress/{progress_id}").status_code == 404


@pytest.mark.parametrize("out_fmt", ["mobi", "azw3", "pdb", "tcr"])
def test_compressed_text_reads_back(client: httpx2.Client, out_fmt: str) -> None:
    """These are compressed by native/, and Calibre has to get the same text out of them."""
    words = "the cat sat on a mat while Rain fell over old towns, and nobody came by. ".split()
    chance = random.Random(1)
    lines = [f"Line {n} " + " ".join(chance.choices(words, k=40)) for n in range(400)]
    data = "".join(f"<p>{line}</p>" for line in lines).encode()
    resp = client.post(
        "/convert",
        files={"file": ("book.html", b"<html><body>" + data + b"</body></html>", "text/html")},
        data={"output_format": out_fmt},
    )
    assert resp.status_code == 200, resp.text
    resp = client.post(
        "/convert",
        files={"file": (f"book.{out_fmt}", resp.content, "application/octet-stream")},
        data={"output_format": "txt", "max_line_length": "0"},
    )
    assert resp.status_code == 200, resp.text
    text = " ".join(resp.content.decode("utf-8-sig").split())
    assert [line for line in lines if line not in text] == []


# ---------------------------------------------------------------------------
# Every input format we have a fixture for → EPUB
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("in_fmt", [f for f in INPUT_FIXTURES if f != "epub"])
def test_input_format_to_epub(client: httpx2.Client, in_fmt: str) -> None:
    filename, data = INPUT_FIXTURES[in_fmt]
    resp = client.post(
        "/convert",
        files={"file": (filename, data, "application/octet-stream")},
        data={"output_format": "epub"},
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.content) > 0


# ---------------------------------------------------------------------------
# Conversion options
# ---------------------------------------------------------------------------


def test_conversion_with_options(
    client: httpx2.Client,
    epub_fixture: tuple[str, bytes],
) -> None:
    filename, data = epub_fixture
    resp = client.post(
        "/convert",
        files={"file": (filename, data, "application/epub+zip")},
        data={
            "output_format": "epub",
            "margin_top": "36",
            "margin_bottom": "36",
            "base_font_size": "12",
        },
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.content) > 0


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------


def test_unsupported_output_format(
    client: httpx2.Client,
    epub_fixture: tuple[str, bytes],
) -> None:
    filename, data = epub_fixture
    resp = client.post(
        "/convert",
        files={"file": (filename, data, "application/epub+zip")},
        data={"output_format": "xyz_bogus"},
    )
    # output_format is an enum, so FastAPI rejects an unknown value at validation time.
    assert resp.status_code == 422


def test_unrecognized_input_filename(client: httpx2.Client) -> None:
    resp = client.post(
        "/convert",
        files={"file": ("book.xyz_bogus", b"irrelevant", "application/octet-stream")},
        data={"output_format": "epub"},
    )
    assert resp.status_code == 400


def test_option_wrong_type_rejected(
    client: httpx2.Client,
    epub_fixture: tuple[str, bytes],
) -> None:
    filename, data = epub_fixture
    resp = client.post(
        "/convert",
        files={"file": (filename, data, "application/epub+zip")},
        data={"output_format": "epub", "base_font_size": "not-a-number"},
    )
    assert resp.status_code == 422


def _zip_text(data: bytes) -> str:
    """Every member of a ZIP-based output, decoded and joined."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return "\n".join(zf.read(n).decode("utf-8", errors="replace") for n in zf.namelist())


# ---------------------------------------------------------------------------
# Options that take content rather than a path
# ---------------------------------------------------------------------------


def test_extra_css_is_applied_as_css(
    client: httpx2.Client,
    epub_fixture: tuple[str, bytes],
) -> None:
    filename, data = epub_fixture
    resp = client.post(
        "/convert",
        files={"file": (filename, data, "application/epub+zip")},
        data={
            "output_format": "epub",
            "extra_css": "p { color: #1a2b3c }",
        },
    )
    assert resp.status_code == 200, resp.text
    text = _zip_text(resp.content)
    # The text reached Calibre as a stylesheet, not as the name of the file the
    # server keeps it in.
    assert "#1a2b3c" in text.lower()
    assert "opt-extra_css" not in text


def test_extra_css_naming_a_server_file_is_not_read(
    client: httpx2.Client,
    epub_fixture: tuple[str, bytes],
) -> None:
    filename, data = epub_fixture
    resp = client.post(
        "/convert",
        files={"file": (filename, data, "application/epub+zip")},
        data={
            "output_format": "epub",
            # The image's own Python version file: harmless, and always there.
            "extra_css": "/app/.venv/pyvenv.cfg",
        },
    )
    assert resp.status_code == 200, resp.text
    assert "include-system-site-packages" not in _zip_text(resp.content)


def test_template_css_is_an_upload(
    client: httpx2.Client,
    epub_fixture: tuple[str, bytes],
) -> None:
    filename, data = epub_fixture
    resp = client.post(
        "/convert",
        files={
            "file": (filename, data, "application/epub+zip"),
            "template_css": ("style.css", b"body { color: #4d5e6f }", "text/css"),
        },
        data={"output_format": "zip"},
    )
    assert resp.status_code == 200, resp.text
    assert "#4d5e6f" in _zip_text(resp.content).lower()

    as_text = client.post(
        "/convert",
        files={"file": (filename, data, "application/epub+zip")},
        data={"output_format": "zip", "template_css": "/app/.venv/pyvenv.cfg"},
    )
    assert as_text.status_code == 422


def test_markdown_extensions_names_only(client: httpx2.Client) -> None:
    filename, data = INPUT_FIXTURES["md"]
    ok = client.post(
        "/convert",
        files={"file": (filename, data, "text/markdown")},
        data={"output_format": "epub", "markdown_extensions": "footnotes, tables"},
    )
    assert ok.status_code == 200, ok.text
    bad = client.post(
        "/convert",
        files={"file": (filename, data, "text/markdown")},
        data={"output_format": "epub", "markdown_extensions": "os.path"},
    )
    assert bad.status_code == 422


# ---------------------------------------------------------------------------
# Refused inputs and error details
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", sorted(BLOCKED_INPUT_FORMATS))
def test_blocked_input_format_is_refused(client: httpx2.Client, fmt: str) -> None:
    resp = client.post(
        "/convert",
        files={"file": (f"book.{fmt}", b"irrelevant", "application/octet-stream")},
        data={"output_format": "epub"},
    )
    assert resp.status_code == 400


def test_conversion_error_does_not_name_server_paths(client: httpx2.Client) -> None:
    resp = client.post(
        "/convert",
        files={"file": ("book.epub", b"this is not an epub", "application/epub+zip")},
        data={"output_format": "mobi"},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail  # Calibre's own explanation is still there
    assert "/tmp/ebook-convert-" not in detail


def test_option_invalid_choice_rejected(
    client: httpx2.Client,
    epub_fixture: tuple[str, bytes],
) -> None:
    filename, data = epub_fixture
    resp = client.post(
        "/convert",
        files={"file": (filename, data, "application/epub+zip")},
        data={"output_format": "epub", "epub_version": "9"},
    )
    assert resp.status_code == 422
