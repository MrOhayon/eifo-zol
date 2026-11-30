"""GET /v1/chains -- every chain with its number of stores (online stores included)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.models import Chain as ChainModel
from app.models import Store as StoreModel
from app.schemas.catalog import Chain

router = APIRouter()


@router.get("/chains", response_model=list[Chain])
def list_chains(session: Annotated[Session, Depends(get_session)]) -> list[Chain]:
    store_count = func.count(StoreModel.id).label("store_count")
    stmt = (
        select(
            ChainModel.id,
            ChainModel.slug,
            ChainModel.chain_code,
            ChainModel.name_he,
            store_count,
        )
        .outerjoin(StoreModel, StoreModel.chain_id == ChainModel.id)
        .group_by(ChainModel.id)
        .order_by(ChainModel.name_he.asc().nulls_last(), ChainModel.id)
    )
    return [
        Chain(
            id=row.id,
            slug=row.slug,
            chain_code=row.chain_code,
            name_he=row.name_he,
            store_count=row.store_count,
        )
        for row in session.execute(stmt)
    ]
