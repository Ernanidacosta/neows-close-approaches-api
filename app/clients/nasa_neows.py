"""Cliente HTTP da NASA NeoWs (Near Earth Object Web Service) — endpoint `/feed`.

Responsabilidade única: falar HTTP com a NASA e converter a resposta em objetos de domínio
imutáveis. Não conhece banco de dados.

Documentação: https://api.nasa.gov/ (seção "Asteroids - NeoWs").
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Self

import httpx

logger = logging.getLogger(__name__)

MAX_FEED_DAYS = 7
"""A NASA limita o /feed a 7 dias por requisição (contando início e fim)."""

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


class InvalidDateRangeError(ValueError):
    """Intervalo de datas inválido para o /feed."""


class NasaApiError(RuntimeError):
    """Falha ao consultar a NASA. A mensagem nunca contém a chave de API."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class CloseApproach:
    approach_at: datetime
    velocity_km_s: Decimal
    miss_distance_km: Decimal
    miss_distance_lunar: Decimal
    orbiting_body: str


@dataclass(frozen=True, slots=True)
class NearEarthObject:
    neo_id: str
    name: str
    absolute_magnitude_h: Decimal | None
    diameter_min_m: Decimal | None
    diameter_max_m: Decimal | None
    is_potentially_hazardous: bool
    nasa_jpl_url: str | None
    close_approaches: tuple[CloseApproach, ...]


def validate_date_range(start: date, end: date) -> None:
    """Garante `start <= end` e no máximo `MAX_FEED_DAYS` dias (inclusive)."""
    if end < start:
        raise InvalidDateRangeError(
            f"end_date ({end.isoformat()}) must be on or after start_date ({start.isoformat()})"
        )
    days = (end - start).days + 1
    if days > MAX_FEED_DAYS:
        raise InvalidDateRangeError(
            f"date range must span at most {MAX_FEED_DAYS} days (got {days}); "
            "split the collection into smaller windows"
        )


def default_date_range(today: date | None = None) -> tuple[date, date]:
    """Janela padrão: hoje (UTC) + 6 dias = 7 dias, o máximo aceito pela NASA."""
    start = today or datetime.now(UTC).date()
    return start, start + timedelta(days=MAX_FEED_DAYS - 1)


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        # str() evita herdar a imprecisão binária de floats JSON (ex.: diâmetros).
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"invalid numeric value: {value!r}") from exc


def _required_decimal(value: Any, field: str) -> Decimal:
    result = _to_decimal(value)
    if result is None:
        raise ValueError(f"missing required numeric field: {field}")
    return result


def _epoch_ms_to_datetime(epoch_ms: int) -> datetime:
    # timedelta(milliseconds=...) é exato; fromtimestamp(ms / 1000) passa por float.
    return _EPOCH + timedelta(milliseconds=int(epoch_ms))


def _parse_approach(raw: Mapping[str, Any]) -> CloseApproach:
    return CloseApproach(
        approach_at=_epoch_ms_to_datetime(raw["epoch_date_close_approach"]),
        velocity_km_s=_required_decimal(
            raw["relative_velocity"]["kilometers_per_second"], "velocity_km_s"
        ),
        miss_distance_km=_required_decimal(raw["miss_distance"]["kilometers"], "miss_distance_km"),
        miss_distance_lunar=_required_decimal(raw["miss_distance"]["lunar"], "miss_distance_lunar"),
        orbiting_body=raw["orbiting_body"],
    )


def _parse_neo(raw: Mapping[str, Any]) -> NearEarthObject:
    meters = (raw.get("estimated_diameter") or {}).get("meters") or {}
    return NearEarthObject(
        neo_id=str(raw["id"]),
        name=raw["name"],
        absolute_magnitude_h=_to_decimal(raw.get("absolute_magnitude_h")),
        diameter_min_m=_to_decimal(meters.get("estimated_diameter_min")),
        diameter_max_m=_to_decimal(meters.get("estimated_diameter_max")),
        is_potentially_hazardous=bool(raw["is_potentially_hazardous_asteroid"]),
        nasa_jpl_url=raw.get("nasa_jpl_url"),
        close_approaches=tuple(_parse_approach(a) for a in raw.get("close_approach_data", [])),
    )


def parse_feed(payload: Mapping[str, Any]) -> list[NearEarthObject]:
    """Converte o JSON do /feed em objetos de domínio.

    O /feed agrupa objetos por data; o mesmo asteroide pode aparecer em mais de uma data
    dentro da janela. Aqui os registros são consolidados por `neo_id`, unindo as aproximações.
    """
    try:
        by_date = payload["near_earth_objects"]
        merged: dict[str, NearEarthObject] = {}
        for day in sorted(by_date):
            for raw in by_date[day]:
                neo = _parse_neo(raw)
                previous = merged.get(neo.neo_id)
                if previous is not None:
                    approaches = {a.approach_at: a for a in previous.close_approaches}
                    approaches.update({a.approach_at: a for a in neo.close_approaches})
                    neo = replace(
                        neo, close_approaches=tuple(approaches[k] for k in sorted(approaches))
                    )
                merged[neo.neo_id] = neo
    except (KeyError, TypeError, ValueError) as exc:
        raise NasaApiError(f"unexpected NeoWs feed payload: {exc!r}") from exc
    return list(merged.values())


class NeoWsClient:
    """Cliente síncrono do /feed com timeout explícito e retry simples (429, 5xx, rede)."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.nasa.gov/neo/rest/v1",
        timeout: float = 15.0,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
        http_client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._sleep = sleep
        self._http = http_client or httpx.Client(base_url=base_url, timeout=timeout)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def fetch_feed(self, start: date, end: date) -> list[NearEarthObject]:
        validate_date_range(start, end)
        params = {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "api_key": self._api_key,
        }
        response = self._get_with_retry("/feed", params)
        try:
            payload = response.json()
        except ValueError as exc:
            raise NasaApiError("NeoWs returned a non-JSON response", response.status_code) from exc
        return parse_feed(payload)

    def _get_with_retry(self, path: str, params: dict[str, str]) -> httpx.Response:
        attempts = self._max_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                response = self._http.get(path, params=params)
            except httpx.TransportError as exc:
                # Não encadeia a exceção original: ela carrega o request com a URL (e a chave).
                error = NasaApiError(f"network error calling NeoWs: {type(exc).__name__}")
            else:
                if response.is_success:
                    return response
                error = NasaApiError(self._describe_error(response), response.status_code)
                if response.status_code not in _RETRYABLE_STATUS:
                    raise error
            if attempt < attempts:
                delay = self._backoff_seconds * 2 ** (attempt - 1)
                logger.warning(
                    "NeoWs request failed (%s); retry %d/%d in %.1fs",
                    error,
                    attempt,
                    self._max_retries,
                    delay,
                )
                self._sleep(delay)
        raise error

    def _describe_error(self, response: httpx.Response) -> str:
        """Mensagem segura: usa só campos conhecidos do corpo (que pode ecoar a URL com a chave)."""
        detail = ""
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            nested = body.get("error")
            raw_detail = body.get("error_message") or (
                nested.get("message") if isinstance(nested, dict) else None
            )
            if isinstance(raw_detail, str):
                detail = ": " + raw_detail.replace(self._api_key, "***")[:300]
        return f"NeoWs returned HTTP {response.status_code}{detail}"
