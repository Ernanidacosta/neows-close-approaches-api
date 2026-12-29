from collections.abc import Iterator

from sqlalchemy.orm import Session

from app.clients.nasa_neows import NeoWsClient
from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.services.collector import FeedClient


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
