"""GET /v1/cities -- city picker.

``q`` matches the canonical CBS name (``cities.name_he``) and every alias in
``city_aliases`` (other spellings such as "תל אביב" or "קריית גת"); the canonical row is
returned. Hyphens, maqaf, quotes and geresh/gershayim are folded to spaces before matching,
so "תל-אביב" and "תל אביב" are the same query. Without ``all=true`` only cities that have at
least one store are returned.

Ranking: exact name/alias match, prefix match, substring match, then trigram word
similarity, then store_count, then name.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import (
    ColumnElement,
    Integer,
    and_,
    case,
    exists,
    func,
    literal,
    or_,
    select,
)
from sqlalchemy.orm import Session

from app.api.deps import Pagination, pagination
from app.core.db import get_session
from app.models import City as CityModel
from app.models import CityAlias
from app.models import Store as StoreModel
from app.schemas.catalog import City
from app.services.geo import geog_lat, geog_lon
from app.services.search import like_escape

router = APIRouter()

# Separators folded to a single space on both sides of the comparison.
# maqaf U+05BE, en/em dash, quotes, geresh U+05F3, gershayim U+05F4, curly quotes.
_SEPARATOR_CHARS = "־–—\"'׳״“”"
_SEPARATORS_PY = re.compile("[\\s" + re.escape(_SEPARATOR_CHARS) + "-]+")
# PostgreSQL ARE bracket expression; '-' last so it is literal.
_SEPARATORS_SQL = "[[:space:]" + _SEPARATOR_CHARS + "-]+"
# Below this word similarity a fuzzy-only hit is noise.
FUZZY_THRESHOLD = 0.45


def fold_city_text(value: str) -> str:
    """Python twin of :func:`_fold`: lower-case, separators collapsed to one space."""
    return _SEPARATORS_PY.sub(" ", value).strip().lower()


def _fold(col: ColumnElement) -> ColumnElement:
    return func.lower(func.btrim(func.regexp_replace(col, _SEPARATORS_SQL, " ", "g")))


def _store_counts():
    return (
        select(
            StoreModel.city_code.label("code"),
            func.count().label("store_count"),
        )
        .where(StoreModel.city_code.is_not(None))
        .group_by(StoreModel.city_code)
        .subquery("store_counts")
    )


@router.get("/cities", response_model=list[City])
def list_cities(
    session: Annotated[Session, Depends(get_session)],
    page: Annotated[Pagination, Depends(pagination)],
    q: Annotated[
        str | None, Query(max_length=100, description="Name prefix or part")
    ] = None,
    all_: Annotated[
        bool, Query(alias="all", description="Include cities without stores")
    ] = False,
) -> list[City]:
    counts = _store_counts()
    store_count = func.coalesce(counts.c.store_count, 0)
    stmt = select(
        CityModel.code,
        CityModel.name_he,
        geog_lat(CityModel.geom).label("lat"),
        geog_lon(CityModel.geom).label("lon"),
        store_count.label("store_count"),
    ).outerjoin(counts, counts.c.code == CityModel.code)
    if not all_:
        stmt = stmt.where(counts.c.store_count > 0)

    term = fold_city_text(q) if q else ""
    order: list[ColumnElement] = []
    if term:
        name = _fold(CityModel.name_he)
        alias = _fold(CityAlias.alias)
        pattern = f"%{like_escape(term)}%"
        prefix = f"{like_escape(term)}%"
        term_lit = literal(term)

        alias_rank = (
            select(
                func.min(
                    case(
                        (alias == term_lit, 0),
                        (alias.like(prefix, escape="\\"), 1),
                        (alias.like(pattern, escape="\\"), 2),
                        else_=3,
                    )
                )
            )
            .where(CityAlias.code == CityModel.code)
            .correlate(CityModel)
            .scalar_subquery()
        )
        alias_sim = (
            select(func.max(func.word_similarity(term_lit, alias)))
            .where(CityAlias.code == CityModel.code)
            .correlate(CityModel)
            .scalar_subquery()
        )
        name_rank = case(
            (name == term_lit, 0),
            (name.like(prefix, escape="\\"), 1),
            (name.like(pattern, escape="\\"), 2),
            else_=3,
        )
        rank = func.least(name_rank, func.coalesce(alias_rank, 3)).cast(Integer)
        similarity = func.greatest(
            func.word_similarity(term_lit, name), func.coalesce(alias_sim, 0.0)
        )
        alias_hit = exists().where(
            and_(
                CityAlias.code == CityModel.code,
                or_(
                    alias.like(pattern, escape="\\"),
                    func.word_similarity(term_lit, alias) >= FUZZY_THRESHOLD,
                ),
            )
        )
        stmt = stmt.where(
            or_(
                name.like(pattern, escape="\\"),
                func.word_similarity(term_lit, name) >= FUZZY_THRESHOLD,
                alias_hit,
            )
        )
        order = [rank.asc(), similarity.desc()]
    order += [store_count.desc(), CityModel.name_he.asc()]
    stmt = stmt.order_by(*order).limit(page.limit).offset(page.offset)

    return [
        City(
            code=row.code,
            name_he=row.name_he,
            lat=row.lat,
            lon=row.lon,
            store_count=row.store_count,
        )
        for row in session.execute(stmt)
    ]
