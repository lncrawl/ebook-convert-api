from __future__ import annotations

import asyncio
import logging
import re
import zipfile
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import HTTPBearer
from starlette.datastructures import UploadFile as StarletteUploadFile

from .. import state
from ..config import settings
from ..core import introspector, options_schema
from ..core.converter import convert, read_progress
from ..core.formats import MIME_TYPES
from ..core.options_builder import (
    FILE_OPTIONS,
    TEXT_FILE_OPTIONS,
    build_cli_args,
    validate_options,
)
from ..models.introspection import OptionMetadata
from ..models.progress import Progress
from ..utils.errors import ConversionError, ConversionTimeout, InvalidOptionError
from ..utils.tempfiles import ConversionTempDir

logger = logging.getLogger(__name__)

router = APIRouter()

_MAX_UPLOAD_BYTES = settings.max_upload_mb * 1024 * 1024
_MAX_WORKSPACE_BYTES = settings.max_workspace_mb * 1024 * 1024

# The worker enforces the conversion timeout itself and kills the process. The
# request waits this much longer before giving up on a worker that did not.
_TIMEOUT_GRACE_SECONDS = 30.0

# A file-option upload keeps its suffix (Calibre uses it, e.g. to tell a cover's
# image type) only when it is a plain short extension.
_SAFE_SUFFIX = re.compile(r"\.[A-Za-z0-9]{1,10}")


def _safe_suffix(filename: str | None) -> str:
    suffix = Path(filename or "").suffix
    return suffix.lower() if _SAFE_SUFFIX.fullmatch(suffix) else ""


def _partition_options(
    options: dict[str, object],
    metadata: dict[str, OptionMetadata],
) -> tuple[dict[str, object], dict[str, StarletteUploadFile]]:
    """Split submitted options into scalar values and file uploads.

    Only options the user actually set and that are valid for this format pair
    are kept (the form exposes the union of all options, but Calibre rejects
    cross-format flags). File-path options must arrive as an actual upload; a
    stray non-upload value (e.g. a string path) is dropped so a caller can't
    point the flag at a server-side path. (The multipart parser yields
    Starlette's UploadFile, of which FastAPI's is a subclass, so match the base.)
    """
    opts_dict: dict[str, object] = {}
    file_uploads: dict[str, StarletteUploadFile] = {}
    for name, value in options.items():
        if value is None or name not in metadata:
            continue
        if name in FILE_OPTIONS:
            if isinstance(value, StarletteUploadFile) and value.filename:
                file_uploads[name] = value
        else:
            opts_dict[name] = value
    return opts_dict, file_uploads


async def _save_upload(upload: StarletteUploadFile, dest: Path) -> None:
    """Stream an upload to ``dest``, enforcing the global per-file size limit."""
    bytes_read = 0
    with dest.open("wb") as fh:
        while chunk := await upload.read(1024 * 64):
            bytes_read += len(chunk)
            if bytes_read > _MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"Upload exceeds {settings.max_upload_mb} MB limit.",
                )
            fh.write(chunk)


def _pack_directory(source: Path, dest: Path) -> None:
    """Zip a directory output. Links are skipped so only real output is packed."""
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for child in sorted(source.rglob("*")):
            if child.is_file() and not child.is_symlink():
                zf.write(child, child.relative_to(source))


async def convert_file(
    background_tasks: BackgroundTasks,
    file: UploadFile,
    output_format: str,
    progress_id: str | None = None,
    **options: object,
) -> FileResponse:
    # Detect input format from upload filename
    suffix = Path(file.filename or "").suffix.lstrip(".").lower()
    if not suffix or suffix not in introspector.input_formats():
        raise HTTPException(
            status_code=400,
            detail=f"Cannot determine a supported input format from filename {file.filename!r}. "
            f"Rename the file to include a supported extension.",
        )

    # output_format is already constrained to the supported set by the enum annotation.
    output_format = output_format.lower()

    metadata = introspector.options_by_name(suffix, output_format)
    opts_dict, file_uploads = _partition_options(options, metadata)
    try:
        validate_options(opts_dict)
    except InvalidOptionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Take a worker slot without waiting: 503 immediately if all are busy.
    # (Semaphore.locked() is True exactly when no permits remain, and acquiring
    # a free one does not yield, so the check and the acquire cannot be split.)
    # The slot is held from here on, so no more jobs than workers ever have
    # files on disk.
    semaphore = state.get_semaphore()
    if semaphore.locked():
        raise HTTPException(
            status_code=503,
            detail="All conversion workers are busy. Retry after a moment.",
            headers={"Retry-After": "5"},
        )
    await semaphore.acquire()

    tmp = ConversionTempDir()
    try:
        tmp_path = tmp.__enter__()
        if progress_id:
            state.running_jobs[progress_id] = tmp_path

        # Stream the main upload into the temp dir, enforcing the size limit.
        input_path = tmp_path / f"input.{suffix}"
        await _save_upload(file, input_path)

        # Save any file-path option uploads alongside it and point the flag at
        # the saved path.
        for name, upload in file_uploads.items():
            dest = tmp_path / f"opt-{name}{_safe_suffix(upload.filename)}"
            await _save_upload(upload, dest)
            opts_dict[name] = str(dest)

        # Options that Calibre reads as "text, or a path to it": always hand it
        # a file of ours holding the caller's text, never the caller's value.
        for name, text_suffix in TEXT_FILE_OPTIONS.items():
            if name in opts_dict:
                dest = tmp_path / f"opt-{name}{text_suffix}"
                dest.write_text(str(opts_dict[name]), encoding="utf-8")
                opts_dict[name] = str(dest)

        cli_args = build_cli_args(opts_dict, metadata)

        output_path = tmp_path / f"output.{output_format}"

        timeout = float(settings.conversion_timeout_seconds)
        loop = asyncio.get_running_loop()
        executor = state.get_executor()
        try:
            await asyncio.wait_for(
                loop.run_in_executor(
                    executor,
                    convert,
                    str(input_path),
                    str(output_path),
                    cli_args,
                    timeout,
                    _MAX_WORKSPACE_BYTES,
                ),
                timeout=timeout + _TIMEOUT_GRACE_SECONDS,
            )
        except (TimeoutError, ConversionTimeout) as exc:
            raise HTTPException(
                status_code=504,
                detail=f"Conversion timed out after {settings.conversion_timeout_seconds}s",
            ) from exc
        except BrokenProcessPool as exc:
            # A worker crashed (e.g. OOM/segfault), poisoning the pool. Rebuild
            # it so the service recovers instead of failing every later request.
            state.reset_executor(broken=executor)
            raise HTTPException(
                status_code=503,
                detail="A conversion worker crashed; the pool was reset. Please retry.",
                headers={"Retry-After": "2"},
            ) from exc
        except ConversionError as exc:
            # Calibre's own account of what was wrong with the input.
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # Some output formats (e.g. oeb) write a directory of files rather than a
        # single file. Pack the directory into a ZIP so FileResponse can serve it.
        if output_path.is_dir():
            packed = output_path.parent / f"output.{output_format}.zip"
            _pack_directory(output_path, packed)
            output_path = packed

        if not output_path.exists():
            raise HTTPException(status_code=500, detail="Conversion produced no output file")

        media_type = MIME_TYPES.get(output_format, "application/octet-stream")
        stem = Path(file.filename or "converted").stem
        download_name = f"{stem}.{output_format}"

        response = FileResponse(
            path=str(output_path),
            media_type=media_type,
            filename=download_name,
        )
        background_tasks.add_task(tmp.cleanup)
        return response

    except HTTPException:
        tmp.cleanup()
        raise
    except Exception as exc:
        # Not a conversion failure: keep the details in the server log only.
        logger.exception("Unexpected error while converting")
        tmp.cleanup()
        raise HTTPException(status_code=500, detail="Internal error during conversion") from exc
    finally:
        if progress_id:
            state.running_jobs.pop(progress_id, None)
        semaphore.release()


@router.get("/progress/{progress_id}")
def get_progress(progress_id: str) -> Progress:
    """How far a conversion is that was started with this `progress_id`.

    `404` before its upload has arrived and after it has ended.
    """
    job_dir = state.running_jobs.get(progress_id)
    if job_dir is None:
        raise HTTPException(status_code=404, detail="No conversion runs under this id")
    percent, message = read_progress(job_dir)
    return Progress(percent=percent, message=message)


# Replace the placeholder signature with one field per catalog option so FastAPI
# renders each as a typed multipart form field in the Swagger docs.
convert_file.__signature__ = options_schema.convert_signature()  # type: ignore[attr-defined]

# The token itself is checked by AuthMiddleware, before the body is read. This
# only tells the docs page about it, so "Authorize" there sends the header.
_docs_auth = [Depends(HTTPBearer(auto_error=False))] if settings.api_token else []
router.post("/convert", dependencies=_docs_auth)(convert_file)
