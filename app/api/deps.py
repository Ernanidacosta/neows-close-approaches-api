import logging
import secrets
from collections.abc import Iterator
from datetime import date
from typing import Annotated

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from app.clients.nasa_neows import NeoWsClient
from app.core.config import Settings, get_settings
from app.core.dates import today_utc
from app.db.session import get_sessionmaker
from app.services.collector import FeedClient

logger = logging.getLogger(__name__)

COLLECT_TOKEN_HEADER = "X-Collect-Token"

collect_token_header = APIKeyHeader(
    name=COLLECT_TOKEN_HEADER,
    scheme_name="CollectToken",
    description=(
        "Necessário apenas na demo pública, que é somente leitura: os dados são atualizados "
        "automaticamente todos os dias. Para testar a coleta, rode o projeto localmente com "
        "Docker, onde ela não exige token."
    ),
    auto_error=False,
)


def get_today() -> date:
    """ "Hoje" em UTC, resolvido a cada requisição (substituível nos testes)."""
    return today_utc()


def get_db() -> Iterator[Session]:
    with get_sessionmaker()() as session:
        yield session


def get_feed_client() -> Iterator[FeedClient]:
    settings = get_settings()
    with NeoWsClient(
        api_key=settings.nasa_api_key.get_secret_value(),
        base_url=settings.nasa_base_url,
        timeout=settings.http_timeout_seconds,
        max_retries=settings.http_max_retries,
    ) as client:
        yield client


def require_collect_token(
    provided: Annotated[str | None, Security(collect_token_header)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    """Exige `X-Collect-Token` igual a `COLLECT_TOKEN`, se este estiver configurado."""
    expected = settings.collect_token
    if expected is None:
        return
    if provided is not None and secrets.compare_digest(
        provided.encode(), expected.get_secret_value().encode()
    ):
        return
    # Nunca registra o valor recebido nem o esperado.
    reason = "missing" if provided is None else "invalid"
    logger.warning("collect rejected: %s %s header", reason, COLLECT_TOKEN_HEADER)
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing collect token")
