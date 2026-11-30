"""Shopping lists of the signed-in user, their items, and the list basket.

A list owned by another user is answered exactly like a missing one (404).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.auth import CurrentUserId
from app.core.db import get_session
from app.models import ShoppingList, User
from app.schemas.basket import BasketResponse, ListBasketRequest
from app.schemas.lists import (
    ListCreate,
    ListDetail,
    ListItem,
    ListItemPut,
    ListSummary,
    ListUpdate,
)
from app.services import lists as svc

router = APIRouter()

BARCODE_MAX_LENGTH = 64


def _owned(session: Session, user_id: uuid.UUID, list_id: uuid.UUID) -> ShoppingList:
    shopping_list = svc.get_owned_list(session, user_id, list_id)
    if shopping_list is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="list not found"
        )
    return shopping_list


def _barcode(barcode: str) -> str:
    barcode = barcode.strip()
    if not barcode or len(barcode) > BARCODE_MAX_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="product not found"
        )
    return barcode


@router.get("/lists", response_model=list[ListSummary], summary="The user's lists")
def get_lists(
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
) -> list[ListSummary]:
    return svc.list_summaries(session, user_id)


@router.post(
    "/lists",
    response_model=ListSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Create an empty list",
)
def create_list(
    body: ListCreate,
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
) -> ListSummary:
    try:
        shopping_list = svc.create_list(session, user_id, body.name)
    except svc.ListLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"a user can have at most {svc.MAX_LISTS_PER_USER} lists",
        ) from exc
    session.commit()
    return ListSummary(id=shopping_list.id, name=shopping_list.name, items_count=0)


@router.get(
    "/lists/{list_id}", response_model=ListDetail, summary="A list with its items"
)
def get_list(
    list_id: uuid.UUID,
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
) -> ListDetail:
    return svc.list_detail(session, _owned(session, user_id, list_id))


@router.patch("/lists/{list_id}", response_model=ListSummary, summary="Rename a list")
def rename_list(
    list_id: uuid.UUID,
    body: ListUpdate,
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
) -> ListSummary:
    shopping_list = _owned(session, user_id, list_id)
    svc.rename_list(session, shopping_list, body.name)
    summary = svc.summary_of(session, shopping_list)
    session.commit()
    return summary


@router.delete(
    "/lists/{list_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a list and its items",
)
def delete_list(
    list_id: uuid.UUID,
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
) -> Response:
    svc.delete_list(session, _owned(session, user_id, list_id))
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/lists/{list_id}/items/{barcode}",
    response_model=ListItem,
    summary="Add an item to the list or set its quantity",
)
def put_item(
    list_id: uuid.UUID,
    barcode: str,
    body: ListItemPut,
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
) -> ListItem:
    shopping_list = _owned(session, user_id, list_id)
    try:
        item = svc.set_item(session, shopping_list, _barcode(barcode), body.qty)
    except svc.UnknownProductError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="product not found"
        ) from exc
    except svc.ListFullError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"a list can hold at most {svc.MAX_ITEMS_PER_LIST} items",
        ) from exc
    session.commit()
    return item


@router.delete(
    "/lists/{list_id}/items/{barcode}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Remove an item from the list",
)
def delete_item(
    list_id: uuid.UUID,
    barcode: str,
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
) -> Response:
    shopping_list = _owned(session, user_id, list_id)
    if not svc.remove_item(session, shopping_list, _barcode(barcode)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="item not in list"
        )
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/lists/{list_id}/basket",
    response_model=BasketResponse,
    summary="Where the list is cheapest (same rules as POST /v1/basket)",
    description=(
        "Body: the location part of a basket request. Fields left out fall back to the "
        "user's saved profile (home point or home city, radius, channels, club chains)."
    ),
)
def list_basket(
    list_id: uuid.UUID,
    user_id: CurrentUserId,
    session: Annotated[Session, Depends(get_session)],
    body: ListBasketRequest | None = None,
) -> BasketResponse:
    shopping_list = _owned(session, user_id, list_id)
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="unknown user"
        )
    return svc.list_basket(session, user, shopping_list, body or ListBasketRequest())
