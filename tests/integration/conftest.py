"""Infraestrutura dos testes de integração: PostgreSQL real, schema criado via Alembic.

TEST_DATABASE_URL aponta para o banco de testes (criado automaticamente se não existir).
Sem PostgreSQL acessível os testes são pulados com aviso — exceto com REQUIRE_DB=1 (CI),
quando falham.
"""

import os
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.clients.nasa_neows import NearEarthObject, parse_feed
from app.core.config import normalize_database_url

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TEST_DATABASE_URL = "postgresql+psycopg://neows:neows@localhost:5433/neows_test"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if Path(str(item.fspath)).is_relative_to(Path(__file__).parent):
            item.add_marker(pytest.mark.integration)


def _ensure_database(url: str) -> None:
    target = make_url(url)
    admin = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            exists = conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": target.database},
            )
            if not exists:
                conn.execute(text(f'CREATE DATABASE "{target.database}"'))
    finally:
        admin.dispose()


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    raw_url = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL)
    url = normalize_database_url(raw_url)
    try:
        _ensure_database(url)
    except OperationalError as exc:
        message = f"PostgreSQL de teste indisponível ({make_url(url).render_as_string()}): {exc}"
        if os.environ.get("REQUIRE_DB") == "1":
            pytest.fail(message)
        pytest.skip(message)

    config = Config(str(ROOT / "alembic.ini"))
    # URL como veio do ambiente: com TEST_DATABASE_URL no formato `postgresql://` (como no CI e
    # no Render), a normalização do alembic/env.py também é exercitada.
    config.set_main_option("sqlalchemy.url", raw_url)
    config.attributes["configure_logger"] = False
    command.downgrade(config, "base")
    command.upgrade(config, "head")

    test_engine = create_engine(url)
    yield test_engine
    test_engine.dispose()


@pytest.fixture
def session_factory(engine: Engine) -> sessionmaker[Session]:
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE close_approaches, asteroids RESTART IDENTITY CASCADE"))
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def db_session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as session:
        yield session


class FakeFeedClient:
    """Substitui a NASA nos testes de integração devolvendo objetos pré-definidos."""

    def __init__(self, neos: list[NearEarthObject]) -> None:
        self.neos = neos
        self.calls: list[tuple[date, date]] = []

    def fetch_feed(self, start: date, end: date) -> list[NearEarthObject]:
        self.calls.append((start, end))
        return self.neos


@pytest.fixture
def fake_client(feed_payload) -> FakeFeedClient:
    return FakeFeedClient(parse_feed(feed_payload))
