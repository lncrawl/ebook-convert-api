"""Request guards that run before the endpoint sees anything."""

from __future__ import annotations

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class _BodyTooLarge(Exception):
    pass


class BodySizeLimitMiddleware:
    """Refuse a request whose body is larger than ``max_bytes``.

    The multipart parser stores a whole upload on disk before the endpoint
    runs, so the endpoint's own size check comes too late to save the disk.
    This one stops at the declared Content-Length, or for a body sent without
    one, as soon as the limit is passed.
    """

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in _WRITE_METHODS:
            await self.app(scope, receive, send)
            return

        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > self.max_bytes:
            await self._refuse(scope, receive, send)
            return

        received = 0
        exceeded = False
        started = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    exceeded = True
                    raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal started
            if exceeded:
                # Whatever the app makes of the aborted read (the framework turns
                # it into a 400), the answer is ours to give.
                return
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyTooLarge:
            pass
        if exceeded and not started:
            await self._refuse(scope, receive, send)

    async def _refuse(self, scope: Scope, receive: Receive, send: Send) -> None:
        limit_mb = self.max_bytes // (1024 * 1024)
        response = JSONResponse(
            {"detail": f"Request body exceeds the {limit_mb} MB limit."},
            status_code=413,
            headers={"Connection": "close"},
        )
        await response(scope, receive, send)


class CrossSiteGuardMiddleware:
    """Refuse write requests that a browser sends on behalf of another site.

    A page on any site can make a visitor's browser POST a form to this
    service; CORS only stops that page reading the answer. Browsers label such
    a request ``Sec-Fetch-Site: cross-site``, so those are refused unless the
    page's origin is one the operator allowed. Requests from the bundled UI
    (same-origin) and from non-browser clients (no such header) pass.
    """

    def __init__(self, app: ASGIApp, allowed_origins: list[str]) -> None:
        self.app = app
        self.allow_all = "*" in allowed_origins
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in _WRITE_METHODS and not self.allow_all:
            headers = Headers(scope=scope)
            if (
                headers.get("sec-fetch-site", "").lower() == "cross-site"
                and headers.get("origin", "").rstrip("/") not in self.allowed_origins
            ):
                response = JSONResponse(
                    {"detail": "Cross-site requests are not allowed."},
                    status_code=403,
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
