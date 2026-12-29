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


@pytest.mark.parametrize(("raw", "expected"), [("", None), ("s3cret", "s3cret")])
def test_settings_collect_token(monkeypatch, raw, expected) -> None:
    monkeypatch.setenv("COLLECT_TOKEN", raw)

    token = Settings(_env_file=None).collect_token

    assert (token.get_secret_value() if token else None) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("", "DEMO_KEY"), ("   ", "DEMO_KEY"), ("my-real-key", "my-real-key")],
)
def test_settings_nasa_api_key(monkeypatch, raw, expected) -> None:
    monkeypatch.setenv("NASA_API_KEY", raw)

    assert Settings(_env_file=None).nasa_api_key.get_secret_value() == expected


def test_settings_nasa_api_key_defaults_to_demo_key(monkeypatch) -> None:
    monkeypatch.delenv("NASA_API_KEY", raising=False)

    assert Settings(_env_file=None).nasa_api_key.get_secret_value() == "DEMO_KEY"


def test_settings_collect_token_disabled_by_default(monkeypatch) -> None:
    monkeypatch.delenv("COLLECT_TOKEN", raising=False)

    assert Settings(_env_file=None).collect_token is None


def test_settings_normalizes_database_url_from_env(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@dpg-abc-a/neows_db")

    settings = Settings(_env_file=None)

    assert settings.database_url == "postgresql+psycopg://user:pass@dpg-abc-a/neows_db"
