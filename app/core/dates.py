"""Regras de janela de datas compartilhadas por API, CLI e coletor.

Todas as datas são dias UTC e os intervalos são inclusivos nas duas pontas.
"""

from datetime import UTC, date, datetime, timedelta

DEFAULT_WINDOW_DAYS = 7
"""Janela padrão: hoje + 6 dias (7 dias), que coincide com o máximo aceito pelo /feed da NASA."""

_WINDOW_SPAN = timedelta(days=DEFAULT_WINDOW_DAYS - 1)


class InvalidDateRangeError(ValueError):
    """Intervalo de datas inválido."""


def today_utc() -> date:
    return datetime.now(UTC).date()


def resolve_date_range(start: date | None, end: date | None, today: date) -> tuple[date, date]:
    """Completa as datas omitidas com a janela padrão de 7 dias.

    - nenhuma data: `today` .. `today + 6`;
    - só `start`: `start` .. `start + 6`;
    - só `end`: `end - 6` .. `end` (janela de 7 dias terminando em `end`; usar `today` como
      início produziria um intervalo invertido sempre que `end` estivesse no passado).

    Não limita o tamanho de intervalos explícitos; isso é regra exclusiva da coleta.
    """
    if start is None and end is None:
        start, end = today, today + _WINDOW_SPAN
    elif end is None:
        end = start + _WINDOW_SPAN
    elif start is None:
        start = end - _WINDOW_SPAN
    if end < start:
        raise InvalidDateRangeError(
            f"end_date ({end.isoformat()}) must be on or after start_date ({start.isoformat()})"
        )
    return start, end
