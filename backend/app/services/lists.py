"""Shopping lists of a user: CRUD helpers and the list basket (docs/contracts.md section 5).

Every lookup is scoped to the owner: a list that belongs to someone else behaves exactly
like a list that does not exist, so the routers answer 404 in both cases.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.deps import LocationFilter, default_radius_km
from app.models import ListItem, Product, ShoppingList, User
from app.schemas.basket import MAX_BASKET_ITEMS, BasketResponse, ListBasketRequest
from app.schemas.common import ALL_CHANNELS
from app.schemas.lists import ListDetail, ListSummary
from app.schemas.lists import ListItem as ListItemOut
from app.schemas.location import MAX_RADIUS_KM, normalize_channels
from app.services.basket import compute_basket
from app.services.geo import geog_lat, geog_lon
from app.services.products import resolve_barcode

MAX_LISTS_PER_USER = 100
MAX_ITEMS_PER_LIST = MAX_BASKET_ITEMS


class ListLimitError(Exception):
    """The user already has ``MAX_LISTS_PER_USER`` lists."""


class ListFullError(Exception):
    """The list already holds ``MAX_ITEMS_PER_LIST`` items."""


class UnknownProductError(LookupError):
    """The barcode is not in ``products``."""


def _items_count():
    return (
        select(func.count())
        .select_from(ListItem)
        .where(ListItem.list_id == ShoppingList.id)
        .correlate(ShoppingList)
        .scalar_subquery()
    )


def list_summaries(session: Session, user_id: uuid.UUID) -> list[ListSummary]:
    """All lists of the user, most recently changed first."""
    rows = session.execute(
        select(ShoppingList.id, ShoppingList.name, _items_count().label("items_count"))
        .where(ShoppingList.owner_id == user_id)
        .order_by(ShoppingList.updated_at.desc(), ShoppingList.created_at.desc())
    ).all()
    return [
        ListSummary(id=r.id, name=r.name, items_count=int(r.items_count)) for r in rows
    ]


def summary_of(session: Session, shopping_list: ShoppingList) -> ListSummary:
    count = session.execute(
        select(func.count())
        .select_from(ListItem)
        .where(ListItem.list_id == shopping_list.id)
    ).scalar_one()
    return ListSummary(
        id=shopping_list.id, name=shopping_list.name, items_count=int(count)
    )


def create_list(session: Session, user_id: uuid.UUID, name: str) -> ShoppingList:
    existing = session.execute(
        select(func.count())
        .select_from(ShoppingList)
        .where(ShoppingList.owner_id == user_id)
    ).scalar_one()
    if existing >= MAX_LISTS_PER_USER:
        raise ListLimitError
    shopping_list = ShoppingList(owner_id=user_id, name=name)
    session.add(shopping_list)
    session.flush()
    session.refresh(shopping_list)
    return shopping_list


def get_owned_list(
    session: Session, user_id: uuid.UUID, list_id: uuid.UUID
) -> ShoppingList | None:
    """The list if it exists and belongs to ``user_id``, else None."""
    return session.execute(
        select(ShoppingList).where(
            ShoppingList.id == list_id, ShoppingList.owner_id == user_id
        )
    ).scalar_one_or_none()


def list_item_rows(session: Session, list_id: uuid.UUID) -> list[ListItemOut]:
    rows = session.execute(
        select(ListItem.barcode, ListItem.qty, Product.name_he)
        .join(Product, Product.barcode == ListItem.barcode)
        .where(ListItem.list_id == list_id)
        .order_by(ListItem.created_at, ListItem.barcode)
    ).all()
    return [ListItemOut(barcode=r.barcode, name_he=r.name_he, qty=r.qty) for r in rows]


def list_detail(session: Session, shopping_list: ShoppingList) -> ListDetail:
    return ListDetail(
        id=shopping_list.id,
        name=shopping_list.name,
        items=list_item_rows(session, shopping_list.id),
    )


def _touch(session: Session, list_id: uuid.UUID) -> None:
    session.execute(
        update(ShoppingList)
        .where(ShoppingList.id == list_id)
        .values(updated_at=func.now())
        .execution_options(synchronize_session=False)
    )


def rename_list(session: Session, shopping_list: ShoppingList, name: str) -> None:
    shopping_list.name = name
    shopping_list.updated_at = func.now()
    session.flush()
    session.refresh(shopping_list)


def delete_list(session: Session, shopping_list: ShoppingList) -> None:
    session.execute(delete(ShoppingList).where(ShoppingList.id == shopping_list.id))
    session.expunge(shopping_list)


def set_item(
    session: Session, shopping_list: ShoppingList, barcode: str, qty: Decimal
) -> ListItemOut:
    """Add ``barcode`` to the list or change its quantity.

    ``barcode`` is resolved like a scan (:func:`app.services.products.resolve_barcode`), so
    a UPC-A read as EAN-13 lands on the stored key; the returned item carries that key.
    """
    stored = resolve_barcode(session, barcode)
    if stored is None:
        raise UnknownProductError(barcode)
    barcode = stored
    name_he = session.execute(
        select(Product.name_he).where(Product.barcode == barcode)
    ).one()
    already = session.execute(
        select(ListItem.barcode).where(
            ListItem.list_id == shopping_list.id, ListItem.barcode == barcode
        )
    ).scalar_one_or_none()
    if already is None:
        count = session.execute(
            select(func.count())
            .select_from(ListItem)
            .where(ListItem.list_id == shopping_list.id)
        ).scalar_one()
        if count >= MAX_ITEMS_PER_LIST:
            raise ListFullError
    stmt = insert(ListItem).values(list_id=shopping_list.id, barcode=barcode, qty=qty)
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[ListItem.list_id, ListItem.barcode],
            set_={"qty": stmt.excluded.qty},
        )
    )
    _touch(session, shopping_list.id)
    return ListItemOut(barcode=barcode, name_he=name_he[0], qty=qty)


def remove_item(session: Session, shopping_list: ShoppingList, barcode: str) -> bool:
    """Remove ``barcode`` from the list. False when it was not in the list."""
    result = session.execute(
        delete(ListItem).where(
            ListItem.list_id == shopping_list.id, ListItem.barcode == barcode
        )
    )
    if not result.rowcount:
        return False
    _touch(session, shopping_list.id)
    return True


def user_home(
    session: Session, user_id: uuid.UUID
) -> tuple[float | None, float | None]:
    """(lat, lon) of the user's saved home point, or (None, None)."""
    row = session.execute(
        select(geog_lat(User.home_geom), geog_lon(User.home_geom)).where(
            User.id == user_id, User.home_geom.is_not(None)
        )
    ).one_or_none()
    if row is None:
        return None, None
    return float(row[0]), float(row[1])


def location_for_user(
    session: Session, user: User, body: ListBasketRequest
) -> LocationFilter:
    """The body's location, with the user's saved profile filling what the body omits.

    * no ``lat``/``lon``/``city`` in the body -> the saved home point, else the home city
    * no ``radius_km`` -> the saved radius
    * no ``channels`` -> the saved channels
    * no ``club_chains`` -> the saved club chains
    """
    sent = body.model_fields_set
    lat, lon, city = body.lat, body.lon, body.city
    if lat is None and lon is None and city is None:
        lat, lon = user_home(session, user.id)
        if lat is None:
            city = user.home_city

    if body.radius_km is not None:
        radius = float(body.radius_km)
    elif user.radius_km:
        radius = min(float(user.radius_km), MAX_RADIUS_KM)
    else:
        radius = default_radius_km()

    if "channels" in sent:
        channels = tuple(body.channels)
    else:
        try:
            channels = tuple(normalize_channels(list(user.channels or ())))
        except ValueError:
            channels = ALL_CHANNELS

    if "club_chains" in sent:
        club_chains = tuple(body.club_chains)
    else:
        club_chains = tuple(sorted(set(user.club_chains or ())))

    return LocationFilter(
        lat=lat,
        lon=lon,
        city=city,
        radius_km=radius,
        channels=channels,
        club_chains=club_chains,
    )


def list_basket(
    session: Session, user: User, shopping_list: ShoppingList, body: ListBasketRequest
) -> BasketResponse:
    """Basket comparison for the list's items (same rules as ``POST /v1/basket``)."""
    items: list[tuple[str, Decimal]] = [
        (barcode, qty)
        for barcode, qty in session.execute(
            select(ListItem.barcode, ListItem.qty)
            .where(ListItem.list_id == shopping_list.id)
            .order_by(ListItem.created_at, ListItem.barcode)
        ).all()
    ]
    if not items:
        return BasketResponse(stores=[], items_count=0)
    loc = location_for_user(session, user, body)
    return compute_basket(session, items, loc, loc.club_chains)
