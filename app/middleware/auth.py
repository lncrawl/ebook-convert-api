"""Shared-token authentication, enabled by setting API_TOKEN.

Checked before the request body is read, so a caller without the token cannot
make the server receive an upload.
"""

from __future__ import annotations

import hmac

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

# Reachable without the token: the UI shell (it asks for the token itself), the
# API docs (the schema of an open-source project) and the health probes.
PUBLIC_PATHS: frozenset[str] = frozenset(
    {
        "/",
        "/ready",
        "/health",
        "/docs",
        "/redoc",
        "/openapi.json",
    }
)


class AuthMiddleware:
    def __init__(self, app: ASGIApp, token: str) -> None:
        if not token:
            raise ValueError("AuthMiddleware needs a non-empty token")
        self.app = app
        self._token = token.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in PUBLIC_PATHS:
            await self.app(scope, receive, send)
            return

        scheme, _, credential = Headers(scope=scope).get("authorization", "").partition(" ")
        supplied = credential.strip().encode()
        if scheme.lower() == "bearer" and hmac.compare_digest(supplied, self._token):
            await self.app(scope, receive, send)
            return

        response = JSONResponse(
            {"detail": "Missing or invalid API token."},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
        await response(scope, receive, send)
