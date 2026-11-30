"""Favorites with an optional target price (in-app alerts, no push in the MVP).

``current_min_price`` is the lowest ``best_public_price`` among the stores inside a location
filter: the list price or a valid public promotion, per unit, exactly as product detail
reports it (:func:`app.services.offers.best_public_ranges`). Club prices do not count. ``GET /v1/favorites`` accepts the shared location query params;
when none of them is given, the user's saved profile (home point or home city, radius,
channels) is used. ``below_target`` is true when a target is set and the current minimum is
at or below it.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.deps import LocationFilter, location_filter
from app.core.auth import CurrentUserId
from app.core.db import get_session
from app.models import Favorite, Product, User
from app.schemas.basket import ListBasketRequest
from app.schemas.favorites import Favorite as FavoriteOut
from app.schemas.favorites import FavoritePut
from app.services.lists import location_for_user
from app.services.offers import best_public_ranges
from app.services.products import resolve_barcode

router = APIRouter()

MAX_FAVORITES_PER_USER = 500
BARCODE_MAX_LENGTH = 64
_LOCATION_PARAMS = frozenset({"lat", "lon", "city", "radius_km", "channels"})


def _min_prices(
    session: Session, barcodes: Sequence[str], loc: LocationFilter
) -> dict[str, Decimal]:
    if not barcodes:
        return {}
    ranges = best_public_ranges(session, barcodes, loc, datetime.now(UTC))
    return {barcode: r.min_price for barcode, r in ranges.items()}


def _favorite_out(
    barcode: str,
    name_he: str | None,
    target: Decimal | None,
    current: Decimal | None,
) -> FavoriteOut:
    return FavoriteOut(
        barcode=barcode,
        name_he=name_he,
        target_price=target,
        current_min_price=current,
        below_target=target is not None and current is not None and current <= target,
    )


def _profile_location(session: Session, user_id: uuid.UUID) -> LocationFilter:
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="unknown user"
        )
    return location_for_user(session, user, ListBasketRequest())


def _check_barcode(barcode: str) -> str:
    barcode = barcode.strip()
    if not barcode or len(barcode) > BARCODE_MAX_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="product not found"
        )
    return barcode


@router.get(
    "/favorites",
    response_model=list[FavoriteOut],
    summary="The user's favorites with the current minimum price",
)
def list_favorites(
    request: Request,
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
    query_loc: Annotated[LocationFilter, Depends(location_filter)],
) -> list[FavoriteOut]:
    if _LOCATION_PARAMS.intersection(request.query_params.keys()):
        loc = query_loc
    else:
        loc = _profile_location(session, user_id)
    rows = session.execute(
        select(Favorite.barcode, Product.name_he, Favorite.target_price)
        .join(Product, Product.barcode == Favorite.barcode)
        .where(Favorite.user_id == user_id)
        .order_by(Favorite.created_at.desc(), Favorite.barcode)
    ).all()
    prices = _min_prices(session, [r.barcode for r in rows], loc)
    return [
        _favorite_out(r.barcode, r.name_he, r.target_price, prices.get(r.barcode))
        for r in rows
    ]


@router.put(
    "/favorites/{barcode}",
    response_model=FavoriteOut,
    summary="Add a favorite or change its target price (null clears the target)",
)
def put_favorite(
    barcode: str,
    body: FavoritePut,
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
) -> FavoriteOut:
    # A scanned UPC-A (EAN-13 with a leading zero) is stored under the chain's key.
    stored = resolve_barcode(session, _check_barcode(barcode))
    if stored is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="product not found"
        )
    barcode = stored
    name = session.execute(
        select(Product.name_he).where(Product.barcode == barcode)
    ).one()
    exists = session.execute(
        select(Favorite.barcode).where(
            Favorite.user_id == user_id, Favorite.barcode == barcode
        )
    ).scalar_one_or_none()
    if exists is None:
        count = session.execute(
            select(func.count())
            .select_from(Favorite)
            .where(Favorite.user_id == user_id)
        ).scalar_one()
        if count >= MAX_FAVORITES_PER_USER:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"a user can have at most {MAX_FAVORITES_PER_USER} favorites",
            )
    stmt = insert(Favorite).values(
        user_id=user_id, barcode=barcode, target_price=body.target_price
    )
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[Favorite.user_id, Favorite.barcode],
            set_={"target_price": stmt.excluded.target_price},
        )
    )
    session.commit()
    loc = _profile_location(session, user_id)
    current = _min_prices(session, [barcode], loc).get(barcode)
    return _favorite_out(barcode, name[0], body.target_price, current)


@router.delete(
    "/favorites/{barcode}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Remove a favorite",
)
def delete_favorite(
    barcode: str,
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
) -> Response:
    barcode = _check_barcode(barcode)
    result = session.execute(
        delete(Favorite).where(Favorite.user_id == user_id, Favorite.barcode == barcode)
    )
    if not result.rowcount:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="favorite not found"
        )
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
