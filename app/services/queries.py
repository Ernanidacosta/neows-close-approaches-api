"""Consultas de leitura usadas pela API."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, contains_eager, selectinload

from app.db.models import Asteroid, CloseApproach


class ApproachOrder(StrEnum):
    approach_at = "approach_at"
    miss_distance = "miss_distance"
    velocity = "velocity"


class SortDirection(StrEnum):
    asc = "asc"
    desc = "desc"


_ORDER_COLUMNS = {
    ApproachOrder.approach_at: CloseApproach.approach_at,
    ApproachOrder.miss_distance: CloseApproach.miss_distance_km,
    ApproachOrder.velocity: CloseApproach.velocity_km_s,
}


@dataclass(frozen=True, slots=True)
class ApproachFilters:
    start_date: date | None = None
    end_date: date | None = None
    hazardous: bool | None = None


def _start_of_day(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


def _filtered_approaches(filters: ApproachFilters) -> Select[tuple[CloseApproach]]:
    """Aproximações com o asteroide carregado via JOIN; datas são dias UTC inclusivos."""
    stmt = (
        select(CloseApproach)
        .join(CloseApproach.asteroid)
        .options(contains_eager(CloseApproach.asteroid))
    )
    if filters.start_date is not None:
        stmt = stmt.where(CloseApproach.approach_at >= _start_of_day(filters.start_date))
    if filters.end_date is not None:
        next_day = _start_of_day(filters.end_date + timedelta(days=1))
        stmt = stmt.where(CloseApproach.approach_at < next_day)
    if filters.hazardous is not None:
        stmt = stmt.where(Asteroid.is_potentially_hazardous.is_(filters.hazardous))
    return stmt


def list_approaches(
    session: Session,
    filters: ApproachFilters,
    order_by: ApproachOrder = ApproachOrder.approach_at,
    direction: SortDirection = SortDirection.asc,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[CloseApproach]]:
    base = _filtered_approaches(filters)
    total = session.scalar(select(func.count()).select_from(base.order_by(None).subquery()))

    column = _ORDER_COLUMNS[order_by]
    sort = column.desc() if direction is SortDirection.desc else column.asc()
    # `id` como desempate garante paginação estável.
    items = session.scalars(base.order_by(sort, CloseApproach.id).limit(limit).offset(offset))
    return total or 0, list(items)


def get_closest_approach(session: Session, filters: ApproachFilters) -> CloseApproach | None:
    stmt = (
        _filtered_approaches(filters)
        .order_by(CloseApproach.miss_distance_km, CloseApproach.id)
        .limit(1)
    )
    return session.scalars(stmt).first()


def get_asteroid(session: Session, neo_id: str) -> Asteroid | None:
    stmt = (
        select(Asteroid)
        .where(Asteroid.neo_id == neo_id)
        .options(selectinload(Asteroid.close_approaches))
    )
    return session.scalars(stmt).first()
