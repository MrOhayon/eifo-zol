"""Pure ASGI middlewares that answer before the request body is read.

* :class:`RejectNulMiddleware` -- 422 when the path or the query string contains NUL
  (``%00``). PostgreSQL text cannot hold U+0000, so such input would otherwise reach the
  database and come back as a 500. JSON bodies are checked by ``RequestModel``.
* :class:`IngestPreAuthMiddleware` -- 401 for ``POST /v1/ingest/files`` without a valid
  INGEST_TOKEN, before FastAPI parses (and spools to disk) the multipart body. The route
  dependency still checks the token as well.

Both reply ``{"detail": "..."}`` like every other API error (docs/contracts.md section 5).
"""

from __future__ import annotations

import json

from starlette.datastructures import Headers
from starlette.middleware.body_limit import RequestBodyLimitMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.auth import ingest_token_error

JSON_UTF8 = "application/json; charset=utf-8"
NUL_DETAIL = "request must not contain NUL characters"


async def send_json_error(
    send: Send,
    status_code: int,
    detail: str,
    extra_headers: list[tuple[bytes, bytes]] | None = None,
) -> None:
    body = json.dumps({"detail": detail}, ensure_ascii=False).encode("utf-8")
    headers = [
        (b"content-type", JSON_UTF8.encode("ascii")),
        (b"content-length", str(len(body)).encode("ascii")),
        *(extra_headers or []),
    ]
    await send(
        {"type": "http.response.start", "status": status_code, "headers": headers}
    )
    await send({"type": "http.response.body", "body": body})


def has_nul(scope: Scope) -> bool:
    """NUL in the decoded path, or ``%00`` / a raw NUL in the query string."""
    path: str = scope.get("path", "")
    query: bytes = scope.get("query_string", b"")
    return "\x00" in path or b"%00" in query or b"\x00" in query


class RejectNulMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and has_nul(scope):
            await send_json_error(send, 422, NUL_DETAIL)
            return
        await self.app(scope, receive, send)


class IngestPreAuthMiddleware:
    """Reject unauthenticated uploads to ``path`` before any body byte is received.

    ``max_body_size`` is the ingest route's own body limit. The app-wide body cap wraps
    the user middleware and replaces any response with a plain-text 413 when the request's
    Content-Length is above *its* limit; the rejection is therefore sent through a
    ``RequestBodyLimitMiddleware`` with the route's limit (the same way a route-level limit
    overrides the app-wide one), so a wrong token on a large upload still reads 401.
    """

    def __init__(
        self,
        app: ASGIApp,
        path: str = "/v1/ingest/files",
        max_body_size: int | None = None,
    ) -> None:
        self.app = app
        self.path = path.rstrip("/")
        self.max_body_size = max_body_size

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope.get("method") == "POST"
            and scope.get("path", "").rstrip("/") == self.path
        ):
            error = ingest_token_error(Headers(scope=scope).get("authorization"))
            if error is not None:

                async def reject(scope: Scope, receive: Receive, send: Send) -> None:
                    await send_json_error(
                        send, 401, error, [(b"www-authenticate", b"Bearer")]
                    )

                responder: ASGIApp = (
                    reject
                    if self.max_body_size is None
                    else RequestBodyLimitMiddleware(
                        reject, max_body_size=self.max_body_size
                    )
                )
                await responder(scope, receive, send)
                return
        await self.app(scope, receive, send)
