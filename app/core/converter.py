"""Calls ebook-convert CLI in a subprocess. Runs inside a ProcessPoolExecutor worker."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from ..utils.errors import ConversionError, ConversionTimeout

# The program to run, as an argument list so tests can swap in a stand-in.
_COMMAND: list[str] = ["ebook-convert"]

# How often the running conversion is checked against its time and disk limits.
_POLL_SECONDS = 0.5

# How much of the end of a failed conversion's output is returned to the caller.
_LOG_TAIL_BYTES = 8192

# Never handed to the conversion: it runs untrusted documents.
_SECRET_ENV = ("API_TOKEN",)


def convert(
    input_path: str,
    output_path: str,
    args: list[str],
    timeout: float,
    max_workspace_bytes: int,
) -> None:
    """Run one conversion inside the job directory that holds ``input_path``.

    Everything the conversion writes (its home, its scratch files, its log)
    lands under that directory, so removing the directory removes all of it.
    The process and anything it started are killed when it runs past
    ``timeout`` seconds or the directory grows past ``max_workspace_bytes``.
    """
    job_dir = Path(input_path).parent
    work = job_dir / "work"
    home = work / "home"
    scratch = work / "tmp"
    home.mkdir(parents=True, exist_ok=True)
    scratch.mkdir(parents=True, exist_ok=True)
    log_path = work / "convert.log"

    env = {
        **os.environ,
        "HOME": str(home),
        "TMPDIR": str(scratch),
        "CALIBRE_TEMP_DIR": str(scratch),
    }
    for name in _SECRET_ENV:
        env.pop(name, None)

    cmd = [*_COMMAND, input_path, output_path, *args]
    with log_path.open("wb") as log:
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=env,
                cwd=str(scratch),
                # Its own process group, so helpers it starts (the PDF renderer)
                # can be killed with it.
                start_new_session=True,
            )
        except FileNotFoundError as exc:
            raise ConversionError("ebook-convert not found. Is Calibre installed?") from exc
        try:
            _wait(proc, job_dir, timeout, max_workspace_bytes)
        finally:
            _kill_group(proc)

    if proc.returncode != 0:
        raise ConversionError(_log_tail(log_path, job_dir) or "ebook-convert failed")


def _wait(
    proc: subprocess.Popen[bytes],
    job_dir: Path,
    timeout: float,
    max_workspace_bytes: int,
) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            proc.wait(timeout=_POLL_SECONDS)
            return
        except subprocess.TimeoutExpired:
            pass
        if time.monotonic() >= deadline:
            _kill_group(proc)
            raise ConversionTimeout(f"Conversion timed out after {timeout:g}s")
        if _exceeds(job_dir, max_workspace_bytes):
            _kill_group(proc)
            limit_mb = max_workspace_bytes // (1024 * 1024)
            raise ConversionError(f"Conversion used more than the {limit_mb} MB of disk allowed")


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    """Kill the conversion and every process it started, then reap it.

    Also called after a normal exit, to stop any helper left running.
    """
    if sys.platform != "win32":
        try:
            # start_new_session made the process the leader of its own group.
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError, PermissionError:
            pass
    elif proc.poll() is None:  # no process groups there; the service runs on Linux
        proc.kill()
    proc.wait()


def _exceeds(root: Path, limit: int) -> bool:
    """Whether the files under ``root`` take more than ``limit`` bytes of disk."""
    total = 0
    pending = [str(root)]
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(entry.path)
                            continue
                        stat = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue  # removed while we were looking
                    # Blocks actually allocated, where the platform reports them,
                    # so a sparse file counts for what it really uses.
                    blocks = getattr(stat, "st_blocks", None)
                    total += stat.st_size if blocks is None else blocks * 512
                    if total > limit:
                        return True
        except OSError:
            continue
    return False


def _log_tail(log_path: Path, job_dir: Path) -> str:
    """The end of the conversion log, with the job directory's path removed."""
    try:
        with log_path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - _LOG_TAIL_BYTES))
            text = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return text.replace(str(job_dir) + os.sep, "").replace(str(job_dir), "").strip()
