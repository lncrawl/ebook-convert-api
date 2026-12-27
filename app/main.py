from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import convert, formats, health, ui
from .config import settings
from .middleware.auth import AuthMiddleware
from .middleware.guards import BodySizeLimitMiddleware, CrossSiteGuardMiddleware
from .state import set_executor, set_semaphore

# Room on top of MAX_UPLOAD_MB for the multipart framing and the text fields.
_BODY_OVERHEAD_BYTES = 1024 * 1024


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    executor = ProcessPoolExecutor(max_workers=settings.max_concurrent_jobs)
    semaphore = asyncio.Semaphore(settings.max_concurrent_jobs)
    set_executor(executor)
    set_semaphore(semaphore)
    try:
        yield
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def create_app() -> FastAPI:
    app = FastAPI(
        title="ebook-convert-api",
        description="HTTP API wrapping Calibre's ebook-convert pipeline",
        version="0.3.0",
        lifespan=lifespan,
    )

    # The middleware added last runs first. A request therefore meets, in order:
    # CORS, the token check, the cross-site guard, then the body size limit. So
    # nothing of an upload is read from a caller who failed an earlier check.
    origins = settings.cors_origin_list
    app.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=settings.max_upload_mb * 1024 * 1024 + _BODY_OVERHEAD_BYTES,
    )
    app.add_middleware(CrossSiteGuardMiddleware, allowed_origins=origins)
    if settings.api_token:
        app.add_middleware(AuthMiddleware, token=settings.api_token)
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
            expose_headers=["Content-Disposition"],
        )

    app.include_router(convert.router, tags=["Request"])
    app.include_router(formats.router, tags=["Metadata"])
    app.include_router(health.router, tags=["Server"])
    app.include_router(ui.router, include_in_schema=False)

    return app


app = create_app()
