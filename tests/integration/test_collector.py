import logging
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.clients.nasa_neows import InvalidDateRangeError
from app.db.models import Asteroid, CloseApproach
from app.services.collector import collect_feed

START, END = date(2026, 12, 29), date(2026, 12, 30)


def _counts(session) -> tuple[int, int]:
    return (
        session.scalar(select(func.count()).select_from(Asteroid)),
        session.scalar(select(func.count()).select_from(CloseApproach)),
    )


def test_collect_persists_asteroids_and_approaches(db_session, fake_client) -> None:
    result = collect_feed(db_session, fake_client, START, END)

    assert fake_client.calls == [(START, END)]
    assert result.asteroids_upserted == 3
    assert result.approaches_received == 4
    assert result.approaches_inserted == 4
    assert _counts(db_session) == (3, 4)

    approach = db_session.scalars(
        select(CloseApproach).where(CloseApproach.neo_id == "3177201").limit(1)
    ).one()
    assert approach.approach_at == datetime(2026, 12, 29, 23, 51, tzinfo=UTC)
    # NUMERIC preserva todas as casas decimais recebidas da NASA.
    assert approach.miss_distance_km == Decimal("43967184.876039304")
    assert approach.collected_at is not None


def test_collect_logs_summary(db_session, fake_client, caplog) -> None:
    caplog.set_level(logging.INFO, logger="app.services.collector")

    collect_feed(db_session, fake_client, START, END)

    assert [r.message for r in caplog.records if r.name == "app.services.collector"] == [
        "Collected 2026-12-29..2026-12-30: 3 asteroids upserted, 4/4 approaches inserted"
    ]


def test_collect_is_idempotent(db_session, fake_client) -> None:
    collect_feed(db_session, fake_client, START, END)

    second = collect_feed(db_session, fake_client, START, END)

    assert second.asteroids_upserted == 3
    assert second.approaches_received == 4
    assert second.approaches_inserted == 0
    assert _counts(db_session) == (3, 4)


def test_collect_updates_revised_asteroid_data(db_session, fake_client) -> None:
    collect_feed(db_session, fake_client, START, END)
    first_updated_at = db_session.get(Asteroid, "2099942").updated_at
    db_session.expire_all()

    fake_client.neos = [
        replace(neo, name="Apophis (revised)", is_potentially_hazardous=False)
        if neo.neo_id == "2099942"
        else neo
        for neo in fake_client.neos
    ]
    collect_feed(db_session, fake_client, START, END)

    asteroid = db_session.get(Asteroid, "2099942")
    assert asteroid.name == "Apophis (revised)"
    assert asteroid.is_potentially_hazardous is False
    assert asteroid.updated_at > first_updated_at
    assert _counts(db_session) == (3, 4)


def test_collect_with_empty_feed(db_session, fake_client) -> None:
    fake_client.neos = []

    result = collect_feed(db_session, fake_client, START, END)

    assert (result.asteroids_upserted, result.approaches_inserted) == (0, 0)
    assert _counts(db_session) == (0, 0)


def test_collect_rejects_invalid_range_without_calling_api(db_session, fake_client) -> None:
    with pytest.raises(InvalidDateRangeError):
        collect_feed(db_session, fake_client, date(2026, 1, 1), date(2026, 1, 10))

    assert fake_client.calls == []
