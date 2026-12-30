"""Cover every branch of the POST /convert handler."""

from __future__ import annotations

import asyncio
import io
import time
import zipfile
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import app.api.convert as convert_mod
from app import state
from app.core import introspector
from app.utils.errors import ConversionError, ConversionTimeout

FILES = {"file": ("book.txt", b"hello world", "text/plain")}


def test_partition_options_filters_and_drops_bad_file_values():
    metadata = introspector.options_by_name("epub", "epub")
    opts, files = convert_mod._partition_options(
        {
            "title": "Hi",  # scalar, valid → kept
            "cover": "/etc/passwd",  # file option, non-upload string → dropped
            "margin_top": None,  # unset → skipped
            "not_an_option": "x",  # not in metadata → skipped
        },
        metadata,
    )
    assert opts == {"title": "Hi"}
    assert files == {}


def _post(client, output="epub", file=FILES["file"], **data):
    return client.post("/convert", files={"file": file}, data={"output_format": output, **data})


def _write_output(inp, outp, args, *_):
    Path(outp).write_bytes(b"x")


def _capture(captured):
    """A fake worker that records its arguments and writes an output file."""

    def fake(inp, outp, args, *limits):
        captured.update(input=inp, output=outp, args=args, limits=limits)
        Path(outp).write_bytes(b"x")

    return fake


def test_success_returns_file(client, set_convert):
    set_convert(lambda inp, outp, args, *_: Path(outp).write_bytes(b"converted"))
    r = _post(client)
    assert r.status_code == 200, r.text
    assert r.content == b"converted"
    assert 'filename="book.epub"' in r.headers["content-disposition"]


def test_only_set_options_are_passed(client, set_convert):
    captured = {}
    set_convert(_capture(captured))
    r = _post(client, output="epub", margin_top="36")
    assert r.status_code == 200
    assert "--margin-top" in captured["args"]
    assert "36.0" in captured["args"]


def test_worker_gets_the_time_and_disk_limits(client, set_convert):
    captured = {}
    set_convert(_capture(captured))
    assert _post(client).status_code == 200
    timeout, max_workspace_bytes = captured["limits"]
    assert timeout == float(convert_mod.settings.conversion_timeout_seconds)
    assert max_workspace_bytes == convert_mod._MAX_WORKSPACE_BYTES


def test_progress_can_be_asked_for_while_it_runs(client, set_convert):
    seen = []

    def fake(inp, outp, args, *_):
        work = Path(inp).parent / "work"
        work.mkdir()
        (work / "convert.log").write_text("34% Running transforms on e-book...\n")
        seen.append(client.get("/progress/some-random-id").json())
        seen.append(client.get("/progress/some-other-id").status_code)
        Path(outp).write_bytes(b"x")

    set_convert(fake)
    r = client.post(
        "/convert?progress_id=some-random-id", files=FILES, data={"output_format": "epub"}
    )
    assert r.status_code == 200, r.text
    assert seen == [{"percent": 34, "message": "Running transforms on e-book..."}, 404]
    assert client.get("/progress/some-random-id").status_code == 404
    assert not state.running_jobs


def test_progress_id_must_be_plain(client, set_convert):
    set_convert(_write_output)
    for bad in ("short", "../../etc/passwd", "x" * 65):
        r = client.post(
            "/convert", params={"progress_id": bad}, files=FILES, data={"output_format": "epub"}
        )
        assert r.status_code == 422, bad


def test_unsupported_input_extension(client):
    r = _post(client, file=("book.xyz", b"x", "application/octet-stream"))
    assert r.status_code == 400
    assert "supported input format" in r.json()["detail"]


def test_no_extension(client):
    r = _post(client, file=("book", b"x", "application/octet-stream"))
    assert r.status_code == 400


def test_blocked_input_formats_are_refused(client, set_convert):
    # A recipe is a program Calibre would run; an OPF only points at other files.
    set_convert(_write_output)
    for name in ("news.recipe", "news.downloaded_recipe", "book.opf"):
        r = _post(client, file=(name, b"x", "application/octet-stream"))
        assert r.status_code == 400, name
        assert "supported input format" in r.json()["detail"]


def test_busy_returns_503(client):
    # Replace the semaphore with an exhausted one so the fast-path busy check trips.
    state.set_semaphore(asyncio.Semaphore(0))
    r = _post(client)
    assert r.status_code == 503
    assert r.headers["Retry-After"] == "5"


def test_worker_slot_is_released_after_each_outcome(client, set_convert):
    semaphore = asyncio.Semaphore(1)
    state.set_semaphore(semaphore)

    def boom(inp, outp, args, *_):
        raise ConversionError("nope")

    set_convert(boom)
    assert _post(client).status_code == 400
    assert not semaphore.locked()
    set_convert(_write_output)
    assert _post(client).status_code == 200
    assert not semaphore.locked()


def test_upload_too_large(client, monkeypatch, set_convert):
    set_convert(_write_output)
    monkeypatch.setattr(convert_mod, "_MAX_UPLOAD_BYTES", 4)
    r = _post(client, file=("book.txt", b"way too many bytes", "text/plain"))
    assert r.status_code == 413


def test_conversion_error_returns_400(client, set_convert):
    def boom(inp, outp, args, *_):
        raise ConversionError("calibre exploded")

    set_convert(boom)
    r = _post(client)
    assert r.status_code == 400
    assert "calibre exploded" in r.json()["detail"]


def test_worker_timeout_returns_504(client, set_convert):
    # The worker kills a conversion that runs too long and reports it.
    def too_slow(inp, outp, args, *_):
        raise ConversionTimeout("Conversion timed out after 300s")

    set_convert(too_slow)
    r = _post(client)
    assert r.status_code == 504


def test_stuck_worker_returns_504(client, monkeypatch, set_convert):
    # Backstop: a worker that never reports back does not hold the request open.
    monkeypatch.setattr(convert_mod.settings, "conversion_timeout_seconds", 0.01)
    monkeypatch.setattr(convert_mod, "_TIMEOUT_GRACE_SECONDS", 0.0)

    def slow(inp, outp, args, *_):
        time.sleep(0.5)

    set_convert(slow)
    r = _post(client)
    assert r.status_code == 504


def test_broken_pool_resets_and_returns_503(client, monkeypatch, set_convert):
    reset_calls = []
    original_reset = state.reset_executor

    def tracking_reset(broken=None):
        reset_calls.append(broken)
        original_reset(broken=None)

    monkeypatch.setattr(state, "reset_executor", tracking_reset)

    def crash(inp, outp, args, *_):
        raise BrokenProcessPool("worker died")

    set_convert(crash)
    r = _post(client)
    assert r.status_code == 503
    assert reset_calls  # reset_executor was invoked


def test_directory_output_is_zipped(client, set_convert):
    def make_dir(inp, outp, args, *_):
        d = Path(outp)
        d.mkdir()
        (d / "index.html").write_text("<html></html>")
        (d / "sub").mkdir()
        (d / "sub" / "a.css").write_text("body{}")

    set_convert(make_dir)
    r = _post(client, output="oeb")
    assert r.status_code == 200
    assert zipfile.is_zipfile(io.BytesIO(r.content))
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert sorted(zf.namelist()) == ["index.html", "sub/a.css"]


def test_missing_output_returns_500(client, set_convert):
    set_convert(lambda inp, outp, args, *_: None)  # writes nothing
    r = _post(client)
    assert r.status_code == 500
    assert "no output file" in r.json()["detail"]


def test_unknown_output_format_rejected(client):
    r = _post(client, output="not_a_format")
    assert r.status_code == 422  # constrained by the enum annotation


def test_file_option_upload_is_saved_and_passed(client, set_convert):
    captured = {}

    def fake(inp, outp, args, *_):
        idx = args.index("--cover")
        path = args[idx + 1]
        captured["path"] = path
        captured["input"] = inp
        captured["bytes"] = Path(path).read_bytes()
        Path(outp).write_bytes(b"x")

    set_convert(fake)
    r = client.post(
        "/convert",
        files={
            "file": ("book.txt", b"hello", "text/plain"),
            "cover": ("art.jpg", b"\xff\xd8imagedata", "image/jpeg"),
        },
        data={"output_format": "epub"},
    )
    assert r.status_code == 200, r.text
    # The flag points at a file saved in the job temp dir, keeping the suffix,
    # and holds exactly the uploaded bytes, not a caller-supplied server path.
    assert captured["path"].endswith(".jpg")
    assert Path(captured["path"]).parent == Path(captured["input"]).parent
    assert captured["bytes"] == b"\xff\xd8imagedata"


def test_file_option_odd_suffix_is_dropped(client, set_convert):
    captured = {}
    set_convert(_capture(captured))
    r = client.post(
        "/convert",
        files={
            "file": ("book.txt", b"hello", "text/plain"),
            "cover": ("art.j-pg", b"\xff\xd8", "image/jpeg"),
        },
        data={"output_format": "epub"},
    )
    assert r.status_code == 200, r.text
    path = captured["args"][captured["args"].index("--cover") + 1]
    assert Path(path).name == "opt-cover"


def test_file_option_as_plain_string_is_rejected(client, set_convert):
    set_convert(_write_output)
    # A file-path option may not be smuggled in as a free-text server path.
    r = _post(client, output="epub", cover="/etc/passwd")
    assert r.status_code == 422
    # The same goes for the HTML output's template files.
    r = _post(client, output="zip", template_css="/etc/passwd")
    assert r.status_code == 422


def test_extra_css_is_passed_as_a_file_of_ours(client, set_convert):
    captured = {}

    def fake(inp, outp, args, *_):
        path = Path(args[args.index("--extra-css") + 1])
        captured.update(path=path, input=Path(inp), text=path.read_text(encoding="utf-8"))
        Path(outp).write_bytes(b"x")

    set_convert(fake)
    # Calibre reads this flag as "CSS, or a path to CSS". Whatever the caller
    # sends is only ever the content of a file in the job dir.
    for value in ("p { color: red }", "/etc/passwd"):
        r = _post(client, output="epub", extra_css=value)
        assert r.status_code == 200, r.text
        assert captured["text"] == value
        assert captured["path"].parent == captured["input"].parent
        assert captured["path"].name == "opt-extra_css.css"


def test_blocked_options_are_never_passed(client, set_convert):
    captured = {}
    set_convert(_capture(captured))
    r = _post(
        client,
        file=("book.html", b"<p>hi</p>", "text/html"),
        allow_local_files_outside_root="true",
        read_metadata_from_opf="/etc/passwd",
        extract_to="/tmp/x",
        debug_pipeline="/tmp/y",
    )
    assert r.status_code == 200, r.text
    assert captured["args"] == []


def test_markdown_extensions_must_be_plain_names(client, set_convert):
    captured = {}
    set_convert(_capture(captured))
    md = ("book.md", b"# hi", "text/markdown")
    r = _post(client, file=md, markdown_extensions="footnotes, tables")
    assert r.status_code == 200, r.text
    assert "footnotes, tables" in captured["args"]
    # A dotted or colon name would make Calibre import a module of that name.
    for bad in ("os.path", "pkg.mod:Cls", "tables;x"):
        r = _post(client, file=md, markdown_extensions=bad)
        assert r.status_code == 422, bad


def test_unexpected_error_returns_500_without_details(client, set_convert, monkeypatch):
    set_convert(lambda inp, outp, args, *_: Path(outp).write_bytes(b"converted"))

    # A non-HTTPException raised after a successful conversion (here, building the
    # response) is a 500, the temp dir is still cleaned up, and the exception
    # text stays in the server log.
    def boom(*a, **k):
        raise RuntimeError("kaboom /srv/secret/path")

    monkeypatch.setattr(convert_mod, "FileResponse", boom)
    r = _post(client)
    assert r.status_code == 500
    assert "kaboom" not in r.text
    assert "secret" not in r.text
