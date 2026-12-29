import pytest

from app.core.config import Settings, normalize_database_url


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        # Formato do Render (connectionString) e variante curta do Heroku/Render.
        (
            "postgresql://user:pass@dpg-abc-a:5432/neows_db",
            "postgresql+psycopg://user:pass@dpg-abc-a:5432/neows_db",
        ),
        ("postgres://user:pass@host:5432/db", "postgresql+psycopg://user:pass@host:5432/db"),
        # URLs com driver explícito não mudam.
        (
            "postgresql+psycopg://u:p@localhost:5433/db",
            "postgresql+psycopg://u:p@localhost:5433/db",
        ),
        ("postgresql+psycopg2://u:p@localhost/db", "postgresql+psycopg2://u:p@localhost/db"),
        ("sqlite:///local.db", "sqlite:///local.db"),
    ],
)
def test_normalize_database_url(url: str, expected: str) -> None:
    assert normalize_database_url(url) == expected


def test_settings_normalizes_database_url_from_env(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@dpg-abc-a/neows_db")

    settings = Settings(_env_file=None)

    assert settings.database_url == "postgresql+psycopg://user:pass@dpg-abc-a/neows_db"
