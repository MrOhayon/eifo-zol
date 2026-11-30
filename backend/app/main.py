"""FastAPI application: ``uvicorn app.main:app``."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

from app.api import (
    auth,
    basket,
    chains,
    cities,
    favorites,
    health,
    ingest,
    lists,
    me,
    products,
    search,
    stores,
)
from app.core.config import settings
from app.core.middleware import IngestPreAuthMiddleware, RejectNulMiddleware

logger = logging.getLogger(__name__)

API_PREFIX = "/v1"

MAX_JSON_BODY_BYTES = 1_048_576
"""Request body cap for every route (413 above it). The biggest legit JSON body is a
200-item basket, a few KB. ``POST /v1/ingest/files`` sets its own, larger
``max_body_size`` on the route, which overrides this app-wide default."""


class UTF8JSONResponse(JSONResponse):
    """JSON with Hebrew emitted as-is (``ensure_ascii=False``) and an explicit charset."""

    media_type = "application/json; charset=utf-8"


ROUTERS = (
    (health.router, "health"),
    (chains.router, "chains"),
    (cities.router, "cities"),
    (stores.router, "stores"),
    (search.router, "search"),
    (products.router, "products"),
    (basket.router, "basket"),
    (auth.router, "auth"),
    (me.router, "me"),
    (favorites.router, "favorites"),
    (lists.router, "lists"),
    (ingest.router, "ingest"),
)


def _cors_origins() -> list[str]:
    raw: Any = getattr(settings, "cors_origins", None)
    if raw is None:
        return []
    if isinstance(raw, str):
        return [o.strip() for o in raw.split(",") if o.strip()]
    return [str(o).strip() for o in raw if str(o).strip()]


def _format_validation_error(exc: RequestValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(
            str(p) for p in err.get("loc", ()) if p != "body" or len(err["loc"]) == 1
        )
        msg = str(err.get("msg", "invalid value"))
        msg = msg.removeprefix("Value error, ")
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts) or "invalid request"


async def _validation_error_handler(
    request: Request, exc: Exception
) -> UTF8JSONResponse:
    assert isinstance(exc, RequestValidationError)
    return UTF8JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": _format_validation_error(exc)},
    )


async def _data_error_handler(request: Request, exc: Exception) -> UTF8JSONResponse:
    """PostgreSQL rejected a value (NUL in text, numeric overflow, ...): bad input, 422.

    Validation catches the known cases first; this keeps any other one from becoming a 500.
    """
    logger.warning(
        "database rejected input on %s %s: %s",
        request.method,
        request.url.path,
        getattr(exc, "orig", exc),
    )
    return UTF8JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": "invalid value in request"},
    )


async def _unhandled_error_handler(
    request: Request, exc: Exception
) -> UTF8JSONResponse:
    logger.exception(
        "unhandled error on %s %s", request.method, request.url.path, exc_info=exc
    )
    return UTF8JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=jsonable_encoder({"detail": "internal server error"}),
    )


def create_app() -> FastAPI:
    application = FastAPI(
        title="Eifo Zol API",
        version="0.1.0",
        description="Israeli supermarket price comparison (איפה זול?).",
        default_response_class=UTF8JSONResponse,
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
        openapi_url=f"{API_PREFIX}/openapi.json",
        max_body_size=MAX_JSON_BODY_BYTES,
    )
    # Innermost first: both answer before the body is read; CORS (below) wraps them.
    application.add_middleware(
        IngestPreAuthMiddleware,
        path=f"{API_PREFIX}/ingest/files",
        max_body_size=ingest.MAX_UPLOAD_BYTES + ingest.MULTIPART_OVERHEAD_BYTES,
    )
    application.add_middleware(RejectNulMiddleware)
    origins = _cors_origins()
    if origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials="*" not in origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    application.add_exception_handler(RequestValidationError, _validation_error_handler)
    application.add_exception_handler(DataError, _data_error_handler)
    application.add_exception_handler(Exception, _unhandled_error_handler)
    for router, tag in ROUTERS:
        application.include_router(router, prefix=API_PREFIX, tags=[tag])
    return application


app = create_app()
