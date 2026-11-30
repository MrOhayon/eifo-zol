"""The signed-in device user's profile: ``GET /v1/me`` and ``PATCH /v1/me``."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from geoalchemy2 import WKTElement
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUserId
from app.core.db import get_session
from app.models import Chain, City, CityAlias, User
from app.schemas.me import Me, MeUpdate
from app.services.lists import user_home

router = APIRouter()


def load_user(session: Session, user_id: uuid.UUID) -> User:
    user = session.get(User, user_id)
    if user is None:  # deleted between token check and now
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="unknown user"
        )
    return user


def me_of(session: Session, user: User) -> Me:
    lat, lon = user_home(session, user.id)
    return Me(
        id=user.id,
        home_city=user.home_city,
        home_lat=lat,
        home_lon=lon,
        radius_km=user.radius_km,
        club_chains=sorted(set(user.club_chains or ())),
        channels=[c for c in ("store", "online") if c in (user.channels or ())],
    )


def canonical_city(session: Session, name: str) -> str:
    """The ``cities.name_he`` for ``name`` (exact name or a ``city_aliases`` entry)."""
    exact = session.execute(
        select(City.name_he).where(City.name_he == name)
    ).scalar_one_or_none()
    if exact is not None:
        return exact
    aliased = session.execute(
        select(City.name_he)
        .join(CityAlias, CityAlias.code == City.code)
        .where(CityAlias.alias == name)
    ).scalar_one_or_none()
    if aliased is not None:
        return aliased
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail=f"home_city: unknown city {name!r}",
    )


@router.get("/me", response_model=Me, summary="The current user's profile")
def get_me(
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
) -> Me:
    return me_of(session, load_user(session, user_id))


@router.patch(
    "/me",
    response_model=Me,
    summary="Change profile fields; only the fields present in the body change",
)
def patch_me(
    body: MeUpdate,
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
) -> Me:
    user = load_user(session, user_id)
    sent = body.model_fields_set

    if "home_city" in sent:
        user.home_city = (
            canonical_city(session, body.home_city) if body.home_city else None
        )
    if "home_lat" in sent:  # the schema guarantees home_lon is sent alongside
        if body.home_lat is None or body.home_lon is None:
            user.home_geom = None
        else:
            user.home_geom = WKTElement(
                f"POINT({body.home_lon!r} {body.home_lat!r})", srid=4326
            )
    if "radius_km" in sent and body.radius_km is not None:
        user.radius_km = body.radius_km
    if "channels" in sent and body.channels is not None:
        user.channels = list(body.channels)
    if "club_chains" in sent and body.club_chains is not None:
        if body.club_chains:
            known = set(
                session.execute(
                    select(Chain.id).where(Chain.id.in_(body.club_chains))
                ).scalars()
            )
            unknown = sorted(set(body.club_chains) - known)
            if unknown:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="club_chains: unknown chain id(s): "
                    + ", ".join(str(c) for c in unknown),
                )
        user.club_chains = list(body.club_chains)

    session.flush()
    session.commit()
    return me_of(session, user)
