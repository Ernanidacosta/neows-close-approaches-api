from datetime import date

import pytest

from app.core.dates import InvalidDateRangeError, resolve_date_range

TODAY = date(2026, 12, 29)


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (None, None, (date(2026, 12, 29), date(2027, 1, 4))),
        (date(2026, 12, 1), None, (date(2026, 12, 1), date(2026, 12, 7))),
        (None, date(2026, 12, 10), (date(2026, 12, 4), date(2026, 12, 10))),
        # Só end_date no passado: a janela termina em end_date (não começa "hoje").
        (None, date(2025, 1, 1), (date(2024, 12, 26), date(2025, 1, 1))),
        # Intervalos explícitos não têm limite de tamanho aqui (isso é regra da coleta).
        (date(2026, 1, 1), date(2026, 12, 31), (date(2026, 1, 1), date(2026, 12, 31))),
        (date(2026, 5, 5), date(2026, 5, 5), (date(2026, 5, 5), date(2026, 5, 5))),
    ],
)
def test_resolve_date_range(start, end, expected) -> None:
    assert resolve_date_range(start, end, TODAY) == expected


def test_resolve_date_range_rejects_end_before_start() -> None:
    with pytest.raises(InvalidDateRangeError, match="on or after"):
        resolve_date_range(date(2026, 12, 2), date(2026, 12, 1), TODAY)
