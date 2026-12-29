"""Coleta do /feed da NASA e persistência idempotente no PostgreSQL."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.clients.nasa_neows import NearEarthObject, validate_date_range
from app.db.models import Asteroid, CloseApproach

logger = logging.getLogger(__name__)


class FeedClient(Protocol):
    def fetch_feed(self, start: date, end: date) -> list[NearEarthObject]: ...


@dataclass(frozen=True, slots=True)
class CollectResult:
    start_date: date
    end_date: date
    asteroids_upserted: int
    approaches_received: int
    approaches_inserted: int


def collect_feed(session: Session, client: FeedClient, start: date, end: date) -> CollectResult:
    """Busca o intervalo na NASA e grava. Pode ser executado várias vezes sem duplicar dados."""
    validate_date_range(start, end)
    neos = client.fetch_feed(start, end)
    result = save_feed(session, neos, start, end)
    logger.info(
        "Collected %s..%s: %d asteroids upserted, %d/%d approaches inserted",
        start,
        end,
        result.asteroids_upserted,
        result.approaches_inserted,
        result.approaches_received,
    )
    return result


def save_feed(
    session: Session, neos: Sequence[NearEarthObject], start: date, end: date
) -> CollectResult:
    """Persiste em uma única transação.

    - asteroids: `INSERT ... ON CONFLICT (neo_id) DO UPDATE` (dados podem ser revisados pela NASA);
    - close_approaches: `INSERT ... ON CONFLICT (neo_id, approach_at) DO NOTHING`.
    """
    # Deduplica por chave: o PostgreSQL rejeita ON CONFLICT DO UPDATE que afete a mesma
    # linha duas vezes no mesmo comando.
    asteroids = {neo.neo_id: neo for neo in neos}
    approaches = {
        (neo.neo_id, a.approach_at): {
            "neo_id": neo.neo_id,
            "approach_at": a.approach_at,
            "velocity_km_s": a.velocity_km_s,
            "miss_distance_km": a.miss_distance_km,
            "miss_distance_lunar": a.miss_distance_lunar,
            "orbiting_body": a.orbiting_body,
        }
        for neo in asteroids.values()
        for a in neo.close_approaches
    }

    inserted = 0
    if asteroids:
        stmt = insert(Asteroid).values(
            [
                {
                    "neo_id": neo.neo_id,
                    "name": neo.name,
                    "absolute_magnitude_h": neo.absolute_magnitude_h,
                    "diameter_min_m": neo.diameter_min_m,
                    "diameter_max_m": neo.diameter_max_m,
                    "is_potentially_hazardous": neo.is_potentially_hazardous,
                    "nasa_jpl_url": neo.nasa_jpl_url,
                }
                for neo in asteroids.values()
            ]
        )
        updatable = (
            "name",
            "absolute_magnitude_h",
            "diameter_min_m",
            "diameter_max_m",
            "is_potentially_hazardous",
            "nasa_jpl_url",
        )
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Asteroid.neo_id],
                set_={**{c: stmt.excluded[c] for c in updatable}, "updated_at": func.now()},
            )
        )
    if approaches:
        stmt = (
            insert(CloseApproach)
            .values(list(approaches.values()))
            .on_conflict_do_nothing(
                index_elements=[CloseApproach.neo_id, CloseApproach.approach_at]
            )
            .returning(CloseApproach.id)
        )
        inserted = len(session.execute(stmt).all())
    session.commit()

    return CollectResult(
        start_date=start,
        end_date=end,
        asteroids_upserted=len(asteroids),
        approaches_received=len(approaches),
        approaches_inserted=inserted,
    )
