from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
import respx

from app.clients.nasa_neows import (
    InvalidDateRangeError,
    NasaApiError,
    NeoWsClient,
    default_date_range,
    parse_feed,
    validate_date_range,
)

BASE_URL = "https://api.nasa.test/neo/rest/v1"
FEED_URL = f"{BASE_URL}/feed"
SECRET_KEY = "super-secret-key-123"
START, END = date(2026, 12, 29), date(2026, 12, 30)


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def client(sleeps: list[float]):
    with NeoWsClient(
        api_key=SECRET_KEY,
        base_url=BASE_URL,
        timeout=5,
        max_retries=2,
        backoff_seconds=0.5,
        sleep=sleeps.append,
    ) as neows:
        yield neows


# --- validação da janela ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (date(2026, 1, 1), date(2026, 1, 1)),
        (date(2026, 1, 1), date(2026, 1, 7)),
        (date(2026, 12, 29), date(2027, 1, 4)),
    ],
)
def test_validate_date_range_accepts_up_to_seven_days(start: date, end: date) -> None:
    validate_date_range(start, end)


def test_validate_date_range_rejects_end_before_start() -> None:
    with pytest.raises(InvalidDateRangeError, match="on or after"):
        validate_date_range(date(2026, 1, 2), date(2026, 1, 1))


def test_validate_date_range_rejects_more_than_seven_days() -> None:
    with pytest.raises(InvalidDateRangeError, match="at most 7 days"):
        validate_date_range(date(2026, 1, 1), date(2026, 1, 8))


def test_default_date_range_is_seven_days_from_today() -> None:
    assert default_date_range(date(2026, 12, 29)) == (date(2026, 12, 29), date(2027, 1, 4))


# --- parsing ------------------------------------------------------------------------------


def test_parse_feed_converts_types_and_merges_duplicate_asteroids(feed_payload) -> None:
    neos = {neo.neo_id: neo for neo in parse_feed(feed_payload)}

    assert set(neos) == {"3177201", "2099942", "54321000"}

    eu22 = neos["3177201"]
    assert eu22.name == "(2004 EU22)"
    assert eu22.is_potentially_hazardous is False
    assert eu22.absolute_magnitude_h == Decimal("23.92")
    assert eu22.diameter_min_m == Decimal("43.7074004031")
    assert eu22.diameter_max_m == Decimal("97.732718421")
    # Aparece em 2 datas do feed: as aproximações são unidas e ordenadas.
    assert [a.approach_at for a in eu22.close_approaches] == [
        datetime(2026, 12, 29, 23, 51, tzinfo=UTC),
        datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
    ]

    first = eu22.close_approaches[0]
    # Strings numéricas viram Decimal exato, sem passar por float.
    assert first.velocity_km_s == Decimal("11.0898493885")
    assert first.miss_distance_km == Decimal("43967184.876039304")
    assert first.miss_distance_lunar == Decimal("114.3280644088")
    assert first.orbiting_body == "Earth"

    assert neos["2099942"].is_potentially_hazardous is True


def test_parse_feed_timestamp_matches_close_approach_date_full(feed_payload) -> None:
    raw = feed_payload["near_earth_objects"]["2026-12-29"][1]["close_approach_data"][0]
    expected = datetime.strptime(raw["close_approach_date_full"], "%Y-%b-%d %H:%M")

    neo = next(n for n in parse_feed(feed_payload) if n.neo_id == "2099942")

    assert neo.close_approaches[0].approach_at == expected.replace(tzinfo=UTC)


def test_parse_feed_handles_missing_optional_fields(feed_payload) -> None:
    raw = feed_payload["near_earth_objects"]["2026-12-30"][0]
    del raw["estimated_diameter"]
    raw["absolute_magnitude_h"] = None

    neo = next(n for n in parse_feed(feed_payload) if n.neo_id == "54321000")

    assert neo.diameter_min_m is None
    assert neo.diameter_max_m is None
    assert neo.absolute_magnitude_h is None


def test_parse_feed_rejects_malformed_payload() -> None:
    with pytest.raises(NasaApiError, match="unexpected NeoWs feed payload"):
        parse_feed({"unexpected": []})


# --- HTTP ---------------------------------------------------------------------------------


@respx.mock
def test_fetch_feed_sends_dynamic_params_and_api_key(client, feed_payload) -> None:
    route = respx.get(FEED_URL).mock(return_value=httpx.Response(200, json=feed_payload))

    neos = client.fetch_feed(START, END)

    assert len(neos) == 3
    params = route.calls.last.request.url.params
    assert params["start_date"] == "2026-12-29"
    assert params["end_date"] == "2026-12-30"
    assert params["api_key"] == SECRET_KEY


@respx.mock
def test_fetch_feed_validates_range_before_calling_api(client) -> None:
    route = respx.get(FEED_URL)

    with pytest.raises(InvalidDateRangeError):
        client.fetch_feed(date(2026, 1, 1), date(2026, 1, 9))

    assert not route.called


@respx.mock
@pytest.mark.parametrize("status", [429, 500, 503])
def test_fetch_feed_retries_on_retryable_status(client, sleeps, feed_payload, status) -> None:
    route = respx.get(FEED_URL).mock(
        side_effect=[httpx.Response(status), httpx.Response(200, json=feed_payload)]
    )

    neos = client.fetch_feed(START, END)

    assert len(neos) == 3
    assert route.call_count == 2
    assert sleeps == [0.5]


@respx.mock
def test_fetch_feed_retries_on_network_error_with_exponential_backoff(
    client, sleeps, feed_payload
) -> None:
    route = respx.get(FEED_URL).mock(
        side_effect=[
            httpx.ConnectTimeout("timed out"),
            httpx.ConnectError("boom"),
            httpx.Response(200, json=feed_payload),
        ]
    )

    client.fetch_feed(START, END)

    assert route.call_count == 3
    assert sleeps == [0.5, 1.0]


@respx.mock
def test_fetch_feed_gives_up_after_max_retries(client, sleeps) -> None:
    route = respx.get(FEED_URL).mock(return_value=httpx.Response(503))

    with pytest.raises(NasaApiError) as exc_info:
        client.fetch_feed(START, END)

    assert exc_info.value.status_code == 503
    assert route.call_count == 3  # 1 tentativa + 2 retries
    assert sleeps == [0.5, 1.0]


@respx.mock
def test_fetch_feed_does_not_retry_client_errors(client, sleeps) -> None:
    route = respx.get(FEED_URL).mock(
        return_value=httpx.Response(
            403, json={"error": {"code": "API_KEY_INVALID", "message": "An invalid api_key"}}
        )
    )

    with pytest.raises(NasaApiError, match="HTTP 403: An invalid api_key") as exc_info:
        client.fetch_feed(START, END)

    assert exc_info.value.status_code == 403
    assert route.call_count == 1
    assert sleeps == []


@respx.mock
def test_error_message_never_leaks_api_key(client) -> None:
    # A NeoWs ecoa a URL (com a chave) no corpo de alguns erros.
    leaky_url = f"http://api.nasa.gov/rest/v1/feed?start_date=2026-12-29&api_key={SECRET_KEY}"
    respx.get(FEED_URL).mock(
        return_value=httpx.Response(
            400,
            json={
                "code": 400,
                "http_error": "BAD_REQUEST",
                "error_message": f"Date Format Exception for {leaky_url}",
                "request": leaky_url,
            },
        )
    )

    with pytest.raises(NasaApiError) as exc_info:
        client.fetch_feed(START, END)

    assert SECRET_KEY not in str(exc_info.value)
    assert "***" in str(exc_info.value)
    assert exc_info.value.__cause__ is None


@respx.mock
def test_network_error_message_never_leaks_api_key(client) -> None:
    respx.get(FEED_URL).mock(side_effect=httpx.ConnectError(f"failed {SECRET_KEY}"))

    with pytest.raises(NasaApiError) as exc_info:
        client.fetch_feed(START, END)

    assert SECRET_KEY not in str(exc_info.value)
    assert exc_info.value.__cause__ is None
    assert exc_info.value.__context__ is None


@respx.mock
def test_retry_logs_never_leak_api_key(client, caplog) -> None:
    respx.get(FEED_URL).mock(return_value=httpx.Response(503))

    with pytest.raises(NasaApiError):
        client.fetch_feed(START, END)

    assert "retry" in caplog.text
    assert SECRET_KEY not in caplog.text
