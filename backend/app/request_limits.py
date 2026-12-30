"""Bound API request bodies and prevent caching of private responses."""

from fastapi import HTTPException
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class ApiRequestLimits:
    def __init__(self, app: ASGIApp, *, max_audio_bytes: int) -> None:
        self.app = app
        self.max_multipart_bytes = max_audio_bytes + 64 * 1024

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/v1/"):
            await self.app(scope, receive, send)
            return

        async def no_cache(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        if scope["method"] not in {"POST", "PATCH"}:
            await self.app(scope, receive, no_cache)
            return

        limit = (
            self.max_multipart_bytes
            if scope["path"].rstrip("/") in {"/api/v1/transcriptions", "/api/v1/ingest/share"}
            else 1024 * 1024
        )
        detail = "Corps de requête trop volumineux."
        length = Headers(scope=scope).get("content-length", "")
        if length.isdecimal() and (len(length) > 20 or int(length) > limit):
            await JSONResponse({"detail": detail}, status_code=413)(
                scope, receive, no_cache
            )
            return

        total = 0

        async def bounded_receive() -> Message:
            nonlocal total
            message = await receive()
            total += len(message.get("body", b""))
            if total > limit:
                raise HTTPException(413, detail)
            return message

        await self.app(scope, bounded_receive, no_cache)
