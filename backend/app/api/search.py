"""GET /v1/search -- products by text or barcode with price aggregates in range."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import LocationFilter, Pagination, location_filter, pagination
from app.core.db import get_session
from app.schemas.search import SearchResponse
from app.services.search import MIN_QUERY_LEN, normalize_query, search_products

router = APIRouter()

MAX_QUERY_LEN = 100


@router.get("/search", response_model=SearchResponse)
def search(
    session: Annotated[Session, Depends(get_session)],
    loc: Annotated[LocationFilter, Depends(location_filter)],
    page: Annotated[Pagination, Depends(pagination)],
    q: Annotated[
        str,
        Query(
            min_length=MIN_QUERY_LEN,
            max_length=MAX_QUERY_LEN,
            description="Text or barcode, at least 2 characters",
        ),
    ],
) -> SearchResponse:
    term = normalize_query(q)
    if not term:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="q must not be empty",
        )
    if len(term) < MIN_QUERY_LEN:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"q must be at least {MIN_QUERY_LEN} characters",
        )
    return search_products(session, term, loc, page.limit, page.offset)
