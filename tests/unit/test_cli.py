from datetime import date

import pytest

from app.cli import build_parser, main, resolve_dates
from app.clients.nasa_neows import InvalidDateRangeError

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
def test_main_exits_with_usage_error_on_invalid_dates(argv, capsys) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(argv)

    assert exc_info.value.code == 2
    assert "error" in capsys.readouterr().err
