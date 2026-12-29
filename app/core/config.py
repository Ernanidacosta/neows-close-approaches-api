from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_NASA_API_KEY = "DEMO_KEY"
_PSYCOPG_SCHEME = "postgresql+psycopg://"
_BARE_POSTGRES_SCHEMES = ("postgres://", "postgresql://")


def normalize_database_url(url: str) -> str:
    """Usa o driver psycopg 3 em URLs PostgreSQL sem driver explícito.

    Provedores como o Render entregam `postgresql://...` (ou `postgres://...`); para o
    SQLAlchemy isso significaria psycopg2, que não é dependência do projeto. URLs que já
    indicam driver (`postgresql+...://`) ficam como estão.
    """
    for scheme in _BARE_POSTGRES_SCHEMES:
        if url.startswith(scheme):
            return _PSYCOPG_SCHEME + url.removeprefix(scheme)
    return url


class Settings(BaseSettings):
    """Configuração da aplicação, lida de variáveis de ambiente (ou de um arquivo `.env`)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://neows:neows@localhost:5433/neows"
    nasa_api_key: SecretStr = SecretStr(DEFAULT_NASA_API_KEY)
    nasa_base_url: str = "https://api.nasa.gov/neo/rest/v1"
    http_timeout_seconds: float = Field(default=15.0, gt=0)
    http_max_retries: int = Field(default=3, ge=0)
    log_level: str = "INFO"
    collect_token: SecretStr | None = None
    """Se definido, `POST /collect` exige o header `X-Collect-Token` com este valor."""

    @field_validator("database_url")
    @classmethod
    def _use_psycopg_driver(cls, value: str) -> str:
        return normalize_database_url(value)

    @field_validator("nasa_api_key", mode="before")
    @classmethod
    def _empty_key_means_demo_key(cls, value: object) -> object:
        # `NASA_API_KEY=` vazio enviaria `api_key=` à NASA (403); usa a DEMO_KEY no lugar.
        if value is None or (isinstance(value, str) and not value.strip()):
            return DEFAULT_NASA_API_KEY
        return value

    @field_validator("collect_token", mode="before")
    @classmethod
    def _empty_token_means_disabled(cls, value: object) -> object:
        # `COLLECT_TOKEN=` vazio (ex.: compose sem valor) equivale a não configurar.
        return None if value in ("", None) else value


@lru_cache
def get_settings() -> Settings:
    return Settings()
