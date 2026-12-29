import logging
from datetime import date

import pytest

from app import cli
from app.cli import build_parser, main, resolve_dates
from app.clients.nasa_neows import InvalidDateRangeError, NasaApiError

TODAY = date(2026, 12, 29)


def test_parser_reads_iso_dates() -> None:
    args = build_parser().parse_args(["collect", "--start", "2026-12-29", "--end", "2026-12-30"])

    assert (args.start, args.end) == (date(2026, 12, 29), date(2026, 12, 30))


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (None, None, (date(2026, 12, 29), date(2027, 1, 4))),
        (date(2026, 12, 1), None, (date(2026, 12, 1), date(2026, 12, 7))),
        (None, date(2026, 12, 10), (date(2026, 12, 4), date(2026, 12, 10))),
    ],
)
def test_resolve_dates_applies_default_window(start, end, expected) -> None:
    assert resolve_dates(start, end, TODAY) == expected


def test_resolve_dates_rejects_window_too_large() -> None:
    with pytest.raises(InvalidDateRangeError):
        resolve_dates(date(2026, 1, 1), date(2026, 1, 8), TODAY)


@pytest.mark.parametrize(
    "argv",
    [
        ["collect", "--start", "29/12/2026"],
        ["collect", "--start", "2026-12-30", "--end", "2026-12-29"],
        ["collect", "--start", "2026-12-01", "--end", "2026-12-31"],
    ],
)
def test_main_exits_with_usage_error_on_invalid_dates(argv, capsys, caplog) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(argv)

    assert exc_info.value.code == 2
    assert "error" in capsys.readouterr().err
    assert any(
        r.name == "app.cli" and r.levelno == logging.WARNING and "invalid usage" in r.message
        for r in caplog.records
    )


def test_main_logs_api_error_and_returns_1(monkeypatch, capsys, caplog) -> None:
    def failing_collect(session, client, start, end):
        raise NasaApiError("NeoWs returned HTTP 429: rate limited", status_code=429)

    monkeypatch.setattr(cli, "collect_feed", failing_collect)

    code = main(["collect", "--start", "2026-12-29", "--end", "2026-12-30"])

    assert code == cli.EXIT_API_ERROR
    assert "HTTP 429" in capsys.readouterr().err
    errors = [r for r in caplog.records if r.name == "app.cli" and r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert "2026-12-29..2026-12-30 failed: NeoWs returned HTTP 429" in errors[0].message
