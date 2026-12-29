"""Linha de comando do coletor.

Uso:
    python -m app.cli collect [--start YYYY-MM-DD] [--end YYYY-MM-DD]

Sem argumentos coleta hoje (UTC) + 6 dias, a janela máxima aceita pela NASA. Só --start:
start + 6 dias. Só --end: end - 6 dias .. end.
"""

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import date
from typing import NoReturn

from app.clients.nasa_neows import NasaApiError, NeoWsClient, validate_date_range
from app.core.config import get_settings
from app.core.dates import InvalidDateRangeError, resolve_date_range, today_utc
from app.core.logging import configure_logging
from app.db.session import get_sessionmaker
from app.services.collector import collect_feed

logger = logging.getLogger("app.cli")

EXIT_API_ERROR = 1
EXIT_USAGE_ERROR = 2


class _LoggingArgumentParser(argparse.ArgumentParser):
    """ArgumentParser que também registra erros de uso no log (além do stderr)."""

    def error(self, message: str) -> NoReturn:
        logger.warning("invalid usage: %s", message)
        super().error(message)


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid date {value!r}, expected YYYY-MM-DD") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = _LoggingArgumentParser(prog="python -m app.cli", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    collect = sub.add_parser("collect", help="collect close approaches from NASA NeoWs")
    collect.add_argument("--start", type=_iso_date, help="start date (default: today, UTC)")
    collect.add_argument("--end", type=_iso_date, help="end date (default: start + 6 days)")
    return parser


def resolve_dates(
    start: date | None, end: date | None, today: date | None = None
) -> tuple[date, date]:
    start, end = resolve_date_range(start, end, today or today_utc())
    validate_date_range(start, end)
    return start, end


def main(argv: Sequence[str] | None = None) -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        start, end = resolve_dates(args.start, args.end)
    except InvalidDateRangeError as exc:
        parser.error(str(exc))  # registra no log e sai com código 2

    client = NeoWsClient(
        api_key=settings.nasa_api_key.get_secret_value(),
        base_url=settings.nasa_base_url,
        timeout=settings.http_timeout_seconds,
        max_retries=settings.http_max_retries,
    )
    try:
        with client, get_sessionmaker()() as session:
            result = collect_feed(session, client, start, end)
    except NasaApiError as exc:
        # A mensagem de NasaApiError já é higienizada (nunca contém a chave).
        logger.error("collection %s..%s failed: %s", start, end, exc)
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_API_ERROR

    print(json.dumps(asdict(result), default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
