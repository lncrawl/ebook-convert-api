"""Cover the core helpers: options_builder, options_schema, introspector,
converter, tempfiles."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

from app.core import converter, introspector, options_schema
from app.core.converter import convert
from app.core.options_builder import _as_bool, _bool_flag, build_cli_args, validate_options
from app.models.introspection import OptionMetadata
from app.utils.errors import ConversionError, ConversionTimeout, InvalidOptionError
from app.utils.tempfiles import ConversionTempDir


def _meta(name, type_, default=None, cli_flag=None, choices=None):
    return OptionMetadata(
        name=name,
        cli_flag=cli_flag or f"--{name.replace('_', '-')}",
        help="",
        type=type_,
        default=default,
        choices=choices,
    )


# --- options_builder -------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, True),
        ("true", True),
        ("1", True),
        ("yes", True),
        ("on", True),
        (False, False),
        ("no", False),
    ],
)
def test_as_bool(value, expected):
    assert _as_bool(value) is expected


def test_bool_flag_polarity():
    assert _bool_flag(_meta("dehyphenate", "bool", default=True)) == "--disable-dehyphenate"
    assert _bool_flag(_meta("enable_heuristics", "bool", default=False)) == "--enable-heuristics"


def test_build_cli_args_scalar_and_bool():
    meta = {
        "margin_top": _meta("margin_top", "int", default=5),
        "dehyphenate": _meta("dehyphenate", "bool", default=True),
        "enable_heuristics": _meta("enable_heuristics", "bool", default=False),
    }
    args = build_cli_args(
        {"margin_top": 36, "dehyphenate": "false", "enable_heuristics": "true"}, meta
    )
    assert args == ["--margin-top", "36", "--disable-dehyphenate", "--enable-heuristics"]


def test_build_cli_args_skips_bool_equal_to_default():
    meta = {"dehyphenate": _meta("dehyphenate", "bool", default=True)}
    assert build_cli_args({"dehyphenate": "true"}, meta) == []


def test_build_cli_args_skips_denylisted_and_unknown():
    meta = {"margin_top": _meta("margin_top", "int", default=5)}
    # "extract_to" is denylisted; "mystery" has no metadata → both dropped.
    assert build_cli_args({"extract_to": "/etc/passwd", "mystery": "x"}, meta) == []


def test_build_cli_args_skips_denylisted_even_with_metadata():
    # The denylist holds even if a flag's metadata somehow reaches the builder.
    meta = {
        "allow_local_files_outside_root": _meta(
            "allow_local_files_outside_root", "bool", default=False
        ),
        "read_metadata_from_opf": _meta("read_metadata_from_opf", "str"),
    }
    args = build_cli_args(
        {"allow_local_files_outside_root": "true", "read_metadata_from_opf": "/x.opf"}, meta
    )
    assert args == []


def test_validate_options():
    validate_options({"title": "A book", "markdown_extensions": "footnotes, tables, toc"})
    validate_options({"markdown_extensions": ""})
    with pytest.raises(InvalidOptionError):
        validate_options({"markdown_extensions": "some.module"})
    with pytest.raises(InvalidOptionError):
        validate_options({"markdown_extensions": "pkg:Class"})
    with pytest.raises(InvalidOptionError):
        validate_options({"title": "bad\x00title"})


# --- options_schema --------------------------------------------------------


def test_describe_variants():
    assert options_schema._describe(_meta("a", "str", default="x")) == " (default: x)".strip()
    helped = options_schema._describe(
        OptionMetadata(name="a", cli_flag="--a", help="Do a thing", type="str", default="x")
    )
    assert helped == "Do a thing (default: x)"
    no_default = OptionMetadata(
        name="a", cli_flag="--a", help="Just help", type="str", default=None
    )
    assert options_schema._describe(no_default) == "Just help"
    empty = OptionMetadata(name="a", cli_flag="--a", help="", type="str", default=None)
    assert options_schema._describe(empty) == ""


def test_annotation_for_choice_and_fallback():
    choice = options_schema._annotation_for(_meta("c", "choice", choices=["a", "b"]))
    assert choice is not None
    weird = options_schema._annotation_for(_meta("c", "weird-type"))
    assert weird is not None  # falls back to str | None


def test_convert_signature_has_fixed_params():
    params = options_schema.convert_signature().parameters
    assert {"background_tasks", "file", "output_format"} <= set(params)


# --- introspector ----------------------------------------------------------


def test_introspector_format_lists_and_version():
    assert introspector.input_formats()
    assert introspector.output_formats()
    assert isinstance(introspector.calibre_version(), str)


def test_combined_and_by_name_for_known_pair():
    in_fmt = introspector.input_formats()[0]
    out_fmt = introspector.output_formats()[0]
    groups = introspector.combined_options(in_fmt, out_fmt)
    assert groups
    by_name = introspector.options_by_name(in_fmt, out_fmt)
    assert by_name and all(isinstance(v, OptionMetadata) for v in by_name.values())


def test_file_options_are_retyped_for_display():
    # File-path options must be served as "file" so the UI renders a picker and
    # the endpoint substitutes the uploaded path.
    by_name = introspector.options_by_name("epub", "pdf")
    assert by_name["cover"].type == "file"
    assert by_name["search_replace"].type == "file"
    # The HTML output's templates are files too, so they are uploads as well.
    by_name = introspector.options_by_name("epub", "zip")
    assert by_name["template_css"].type == "file"
    assert by_name["template_html"].type == "file"
    assert by_name["template_html_index"].type == "file"
    # Text that Calibre would also accept as a path stays a text field.
    assert by_name["extra_css"].type == "str"


_NEVER_EXPOSED = {
    "extract_to",
    "verbose",
    "debug_pipeline",
    "allow_local_files_outside_root",
    "read_metadata_from_opf",
}


def test_hidden_options_are_not_exposed():
    # Unsafe flags and Calibre's Debug group must never reach users, neither in
    # the per-pair options (UI + validation) nor the Debug group itself.
    # epub->epub is a pair whose output owns extract_to; html input owns
    # allow_local_files_outside_root.
    for in_fmt in ("epub", "html"):
        by_name = introspector.options_by_name(in_fmt, "epub")
        assert _NEVER_EXPOSED.isdisjoint(by_name)
    groups = {g.group for g in introspector.combined_options("epub", "epub")}
    assert "Debug" not in groups


def test_convert_signature_omits_hidden_params():
    params = set(options_schema.convert_signature().parameters)
    assert _NEVER_EXPOSED.isdisjoint(params)
    # Options that only the blocked recipe input has are gone with it.
    assert {"username", "password", "recipe_specific_option"}.isdisjoint(params)


def test_combined_options_unknown_pair_is_empty_of_format_groups():
    groups = introspector.combined_options("nope_in", "nope_out")
    names = {g.group for g in groups}
    assert "Input" not in names and "Output" not in names


def test_ordered_common_groups_appends_unknown():
    order = introspector._ordered_common_groups({"Metadata": [1], "Custom Extra": [1]})
    assert order[-1] == "Custom Extra"


# --- converter -------------------------------------------------------------


# A stand-in for ebook-convert, run as a real process so the limits are exercised
# for real. Its behaviour is picked by the first option after the two paths.
_STAND_IN = r"""
import os, subprocess, sys, time

inp, outp, mode = sys.argv[1], sys.argv[2], sys.argv[3]
if mode == "--ok":
    with open(outp, "w", encoding="utf-8") as fh:
        for name in ("HOME", "TMPDIR", "CALIBRE_TEMP_DIR", "API_TOKEN"):
            fh.write(name + "=" + os.environ.get(name, "<unset>") + "\n")
        fh.write("CWD=" + os.getcwd() + "\n")
elif mode == "--progress":
    print("1% Converting input to HTML...")
    print("50% of the readers like " + inp)
    print("no progress, 99% sure")
elif mode == "--fail":
    print("could not read " + inp)
    sys.exit(3)
elif mode == "--sleep":
    time.sleep(120)
elif mode == "--spawn":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    with open(outp + ".pid", "w") as fh:
        fh.write(str(child.pid))
    time.sleep(120)
elif mode == "--fill":
    with open(os.path.join(os.environ["TMPDIR"], "big.bin"), "wb") as fh:
        fh.write(b"x" * (3 * 1024 * 1024))
        fh.flush()
        os.fsync(fh.fileno())
    time.sleep(120)
"""

_MB = 1024 * 1024


@pytest.fixture
def job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    """A job dir with an input file, and the stand-in wired in as the converter."""
    script = tmp_path / "stand_in.py"
    script.write_text(_STAND_IN, encoding="utf-8")
    monkeypatch.setattr(converter, "_COMMAND", [sys.executable, str(script)])
    monkeypatch.setattr(converter, "_POLL_SECONDS", 0.05)
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    (job_dir / "input.epub").write_bytes(b"book")
    return str(job_dir / "input.epub"), str(job_dir / "output.pdf")


def test_converter_success_runs_inside_the_job_dir(job, monkeypatch):
    inp, outp = job
    monkeypatch.setenv("API_TOKEN", "s3cret")
    convert(inp, outp, ["--ok"], 30, 100 * _MB)
    seen = dict(line.split("=", 1) for line in Path(outp).read_text().splitlines())
    job_dir = Path(inp).parent.resolve()
    # Home, scratch space and working dir are all under the job dir, so removing
    # it removes everything the conversion wrote.
    for name in ("HOME", "TMPDIR", "CALIBRE_TEMP_DIR", "CWD"):
        assert job_dir in Path(seen[name]).resolve().parents, name
    # The service's secret is not handed to a process that runs untrusted input.
    assert seen["API_TOKEN"] == "<unset>"


def test_converter_nonzero_raises_with_scrubbed_log(job):
    inp, outp = job
    with pytest.raises(ConversionError) as err:
        convert(inp, outp, ["--fail"], 30, 100 * _MB)
    message = str(err.value)
    assert "could not read input.epub" in message
    assert str(Path(inp).parent) not in message


def test_converter_missing_binary_raises(job, monkeypatch):
    inp, outp = job
    monkeypatch.setattr(converter, "_COMMAND", ["no-such-ebook-convert-binary"])
    with pytest.raises(ConversionError, match="not found"):
        convert(inp, outp, [], 30, 100 * _MB)


def test_converter_kills_on_timeout(job):
    inp, outp = job
    started = time.monotonic()
    with pytest.raises(ConversionTimeout):
        convert(inp, outp, ["--sleep"], 0.5, 100 * _MB)
    # Returned because the process was killed, not because it finished.
    assert time.monotonic() - started < 30


@pytest.mark.skipif(os.name == "nt", reason="process groups are POSIX-only")
def test_converter_kills_helper_processes_too(job):
    inp, outp = job
    with pytest.raises(ConversionTimeout):
        convert(inp, outp, ["--spawn"], 1.5, 100 * _MB)
    child_pid = int(Path(outp + ".pid").read_text())
    for _ in range(100):
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            return
        # A killed child of a killed parent may linger as a zombie until init
        # reaps it; a zombie is dead for our purposes.
        stat = Path(f"/proc/{child_pid}/stat")
        if stat.exists() and stat.read_text().rsplit(")", 1)[-1].split()[0] == "Z":
            return
        time.sleep(0.1)
    pytest.fail("helper process survived the timeout")


def test_converter_kills_when_workspace_is_over_the_limit(job):
    inp, outp = job
    started = time.monotonic()
    with pytest.raises(ConversionError, match="disk"):
        convert(inp, outp, ["--fill"], 60, 1 * _MB)
    assert time.monotonic() - started < 30


def test_the_command_names_a_script_that_exists():
    assert Path(converter._COMMAND[2]).is_file()


def test_read_progress_is_the_last_line_that_tells_it(job):
    inp, outp = job
    job_dir = Path(inp).parent
    assert converter.read_progress(job_dir) == (0, "")
    convert(inp, outp, ["--progress"], 30, 100 * _MB)
    # Without the path of the job, like every other message that leaves the service.
    assert converter.read_progress(job_dir) == (50, "of the readers like input.epub")


def test_exceeds_counts_nested_files(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / "f.bin").write_bytes(b"x" * 300_000)
    assert converter._exceeds(tmp_path, 100_000)
    assert not converter._exceeds(tmp_path, 50 * _MB)
    assert not converter._exceeds(tmp_path / "missing", 1)


# --- tempfiles -------------------------------------------------------------


def test_conversion_tempdir_lifecycle():
    tmp = ConversionTempDir()
    with tmp as path:
        assert path.exists()
        (path / "f.txt").write_text("x")
    assert not path.exists()


def test_conversion_tempdir_cleanup_method():
    tmp = ConversionTempDir()
    path = tmp.__enter__()
    assert path.exists()
    tmp.cleanup()
    assert not path.exists()


def test_conversion_tempdir_exit_without_enter():
    # Exiting before entering (path is None) is a safe no-op.
    tmp = ConversionTempDir()
    tmp.__exit__(None, None, None)
    assert tmp.path is None
