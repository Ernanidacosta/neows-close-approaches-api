import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_feed_client, get_today
from app.clients.nasa_neows import NasaApiError, NeoWsClient
from app.core.config import Settings, get_settings
from app.main import app
from app.services.collector import collect_feed


@dataclass
class Clock:
    """ "Hoje" controlado pelos testes (o relógio real nunca é usado)."""

    today: date = date(2026, 12, 29)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def api(session_factory, fake_client, clock) -> Iterator[TestClient]:
    def override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_feed_client] = lambda: fake_client
    app.dependency_overrides[get_today] = lambda: clock.today
    # Coleta aberta por padrão, independentemente de COLLECT_TOKEN no ambiente de quem testa.
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, collect_token=None)
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
def seeded(db_session, fake_client) -> None:
    collect_feed(db_session, fake_client, date(2026, 12, 29), date(2026, 12, 30))


def _neo_ids(body: dict) -> list[str]:
    return [item["asteroid"]["neo_id"] for item in body["items"]]


# --- /health ------------------------------------------------------------------------------


def test_health(api) -> None:
    response = api.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


# --- /approaches --------------------------------------------------------------------------


def test_list_approaches_empty_database_returns_empty_page(api) -> None:
    response = api.get("/approaches")

    assert response.status_code == 200
    assert response.json() == {
        "start_date": "2026-12-29",
        "end_date": "2027-01-04",
        "total": 0,
        "limit": 50,
        "offset": 0,
        "items": [],
    }


# --- janela de datas padrão (resolvida por requisição) ------------------------------------


@pytest.mark.usefixtures("seeded")
def test_list_approaches_without_dates_uses_today_window(api, clock) -> None:
    clock.today = date(2026, 12, 30)

    body = api.get("/approaches").json()

    assert (body["start_date"], body["end_date"]) == ("2026-12-30", "2027-01-05")
    assert _neo_ids(body) == ["3177201", "54321000"]


@pytest.mark.usefixtures("seeded")
def test_default_window_follows_today_on_each_request(api, clock) -> None:
    assert api.get("/approaches").json()["total"] == 4

    clock.today = date(2027, 2, 1)

    body = api.get("/approaches").json()
    assert body["total"] == 0
    assert (body["start_date"], body["end_date"]) == ("2027-02-01", "2027-02-07")


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize(
    ("params", "window", "expected"),
    [
        ({"start_date": "2026-12-30"}, ("2026-12-30", "2027-01-05"), ["3177201", "54321000"]),
        ({"end_date": "2026-12-29"}, ("2026-12-23", "2026-12-29"), ["2099942", "3177201"]),
        # Consultas aceitam intervalos explícitos maiores que 7 dias.
        (
            {"start_date": "2026-01-01", "end_date": "2026-12-31"},
            ("2026-01-01", "2026-12-31"),
            ["2099942", "3177201", "3177201", "54321000"],
        ),
    ],
)
def test_list_approaches_partial_and_explicit_windows(api, params, window, expected) -> None:
    body = api.get("/approaches", params=params).json()

    assert (body["start_date"], body["end_date"]) == window
    assert _neo_ids(body) == expected


@pytest.mark.usefixtures("seeded")
def test_closest_without_dates_uses_today_window(api, clock) -> None:
    clock.today = date(2026, 12, 23)  # janela 23..29: só as passagens do dia 29

    body = api.get("/approaches/closest").json()

    assert body["asteroid"]["neo_id"] == "2099942"


@pytest.mark.usefixtures("seeded")
def test_closest_404_mentions_resolved_window(api, clock) -> None:
    clock.today = date(2027, 2, 1)

    response = api.get("/approaches/closest")

    assert response.status_code == 404
    assert response.json()["detail"] == (
        "no close approaches found between 2027-02-01 and 2027-02-07"
    )


def test_openapi_date_defaults_follow_today(api, clock) -> None:
    def date_defaults() -> dict[tuple[str, str], str]:
        paths = api.get("/openapi.json").json()["paths"]
        return {
            (path, param["name"]): param["schema"]["default"]
            for path in ("/approaches", "/approaches/closest", "/collect")
            for operation in paths[path].values()
            for param in operation["parameters"]
            if param["name"] in ("start_date", "end_date")
        }

    first = date_defaults()
    clock.today = date(2027, 3, 10)
    second = date_defaults()

    assert len(first) == 6
    for path in ("/approaches", "/approaches/closest", "/collect"):
        assert first[(path, "start_date")] == "2026-12-29"
        assert first[(path, "end_date")] == "2027-01-04"
        assert second[(path, "start_date")] == "2027-03-10"
        assert second[(path, "end_date")] == "2027-03-16"


@pytest.mark.usefixtures("seeded")
def test_list_approaches_defaults_to_chronological_order_with_embedded_asteroid(api) -> None:
    body = api.get("/approaches").json()

    assert body["total"] == 4
    assert _neo_ids(body) == ["2099942", "3177201", "3177201", "54321000"]
    first = body["items"][0]
    assert first["approach_at"] == "2026-12-29T05:00:00Z"
    assert first["velocity_km_s"] == 7.421
    assert first["miss_distance_km"] == 1500000.5
    assert first["orbiting_body"] == "Earth"
    assert first["asteroid"]["name"] == "99942 Apophis (2004 MN4)"
    assert first["asteroid"]["is_potentially_hazardous"] is True
    assert first["asteroid"]["diameter_max_m"] == 827.4


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"order_by": "miss_distance"}, ["54321000", "2099942", "3177201", "3177201"]),
        (
            {"order_by": "velocity", "direction": "desc"},
            ["54321000", "3177201", "3177201", "2099942"],
        ),
        (
            {"order_by": "approach_at", "direction": "desc"},
            ["54321000", "3177201", "3177201", "2099942"],
        ),
    ],
)
def test_list_approaches_ordering(api, params, expected) -> None:
    assert _neo_ids(api.get("/approaches", params=params).json()) == expected


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"hazardous": "true"}, ["2099942"]),
        ({"hazardous": "false"}, ["3177201", "3177201", "54321000"]),
        (
            {"start_date": "2026-12-30", "end_date": "2026-12-30", "hazardous": "false"},
            ["3177201", "54321000"],
        ),
        ({"start_date": "2027-01-01"}, []),
    ],
)
def test_list_approaches_filters(api, params, expected) -> None:
    body = api.get("/approaches", params=params).json()

    assert _neo_ids(body) == expected
    assert body["total"] == len(expected)


@pytest.mark.usefixtures("seeded")
def test_list_approaches_pagination(api) -> None:
    page1 = api.get("/approaches", params={"limit": 2, "offset": 0}).json()
    page2 = api.get("/approaches", params={"limit": 2, "offset": 2}).json()
    page3 = api.get("/approaches", params={"limit": 2, "offset": 4}).json()

    assert (page1["total"], page2["total"], page3["total"]) == (4, 4, 4)
    assert _neo_ids(page1) == ["2099942", "3177201"]
    assert _neo_ids(page2) == ["3177201", "54321000"]
    assert page3["items"] == []
    assert {i["id"] for i in page1["items"]}.isdisjoint({i["id"] for i in page2["items"]})


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 501},
        {"offset": -1},
        {"order_by": "name"},
        {"start_date": "2026-12-30", "end_date": "2026-12-29"},
        {"start_date": "not-a-date"},
    ],
)
def test_list_approaches_rejects_invalid_params(api, params) -> None:
    assert api.get("/approaches", params=params).status_code == 422


# --- /approaches/closest ------------------------------------------------------------------


@pytest.mark.usefixtures("seeded")
def test_closest_approach(api) -> None:
    response = api.get("/approaches/closest")

    assert response.status_code == 200
    body = response.json()
    assert body["asteroid"]["neo_id"] == "54321000"
    assert body["miss_distance_km"] == 750000.25


@pytest.mark.usefixtures("seeded")
def test_closest_approach_respects_period(api) -> None:
    body = api.get("/approaches/closest", params={"end_date": "2026-12-29"}).json()

    assert body["asteroid"]["neo_id"] == "2099942"


@pytest.mark.usefixtures("seeded")
def test_closest_approach_returns_404_when_period_is_empty(api) -> None:
    response = api.get("/approaches/closest", params={"start_date": "2027-01-01"})

    assert response.status_code == 404
    assert "no close approaches" in response.json()["detail"]


def test_closest_approach_returns_404_on_empty_database(api) -> None:
    assert api.get("/approaches/closest").status_code == 404


# --- /asteroids/{neo_id} ------------------------------------------------------------------


@pytest.mark.usefixtures("seeded")
def test_get_asteroid_with_approach_history(api) -> None:
    response = api.get("/asteroids/3177201")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "(2004 EU22)"
    assert body["absolute_magnitude_h"] == 23.92
    assert [a["approach_at"] for a in body["close_approaches"]] == [
        "2026-12-29T23:51:00Z",
        "2026-12-30T10:00:00Z",
    ]


def test_get_asteroid_returns_404_when_missing(api) -> None:
    response = api.get("/asteroids/does-not-exist")

    assert response.status_code == 404
    assert response.json() == {"detail": "asteroid does-not-exist not found"}


# --- POST /collect ------------------------------------------------------------------------


def test_collect_endpoint_is_idempotent(api, fake_client) -> None:
    params = {"start_date": "2026-12-29", "end_date": "2026-12-30"}

    first = api.post("/collect", params=params)
    second = api.post("/collect", params=params)

    assert first.status_code == 200
    assert first.json() == {
        "start_date": "2026-12-29",
        "end_date": "2026-12-30",
        "asteroids_upserted": 3,
        "approaches_received": 4,
        "approaches_inserted": 4,
    }
    assert second.json()["approaches_inserted"] == 0
    assert api.get("/approaches").json()["total"] == 4
    assert fake_client.calls == [(date(2026, 12, 29), date(2026, 12, 30))] * 2


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({}, (date(2026, 12, 29), date(2027, 1, 4))),
        ({"start_date": "2026-12-01"}, (date(2026, 12, 1), date(2026, 12, 7))),
        ({"end_date": "2026-12-10"}, (date(2026, 12, 4), date(2026, 12, 10))),
    ],
)
def test_collect_endpoint_default_window(api, fake_client, params, expected) -> None:
    assert api.post("/collect", params=params).status_code == 200

    assert fake_client.calls == [expected]


def test_collect_endpoint_default_window_follows_today(api, fake_client, clock) -> None:
    clock.today = date(2027, 3, 10)

    response = api.post("/collect")

    assert response.json()["start_date"] == "2027-03-10"
    assert fake_client.calls == [(date(2027, 3, 10), date(2027, 3, 16))]


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"start_date": "2026-12-01", "end_date": "2026-12-31"}, "at most 7 days"),
        ({"start_date": "2026-12-30", "end_date": "2026-12-29"}, "on or after"),
    ],
)
def test_collect_endpoint_rejects_invalid_window(api, fake_client, caplog, params, message) -> None:
    caplog.set_level(logging.INFO, logger="app.api.routes")

    response = api.post("/collect", params=params)

    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert fake_client.calls == []
    assert any(
        r.name == "app.api.routes" and r.levelno == logging.INFO and message in r.message
        for r in caplog.records
    )


def test_collect_endpoint_maps_nasa_failure_to_502(api, fake_client, monkeypatch) -> None:
    def failing_fetch(start, end):
        raise NasaApiError("NeoWs returned HTTP 503", status_code=503)

    monkeypatch.setattr(fake_client, "fetch_feed", failing_fetch)

    response = api.post("/collect", params={"start_date": "2026-12-29", "end_date": "2026-12-29"})

    assert response.status_code == 502
    assert response.json() == {"detail": "NeoWs returned HTTP 503"}


def test_collect_failure_is_logged_without_api_key(api, caplog) -> None:
    secret = "secret-key-for-logs-test"
    leaky_url = f"https://api.nasa.gov/neo/rest/v1/feed?api_key={secret}"

    def nasa(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error_message": f"bad {leaky_url}", "request": leaky_url})

    real_client = NeoWsClient(
        api_key=secret,
        base_url="https://api.nasa.test/neo/rest/v1",
        max_retries=0,
        http_client=httpx.Client(
            transport=httpx.MockTransport(nasa), base_url="https://api.nasa.test/neo/rest/v1"
        ),
    )
    app.dependency_overrides[get_feed_client] = lambda: real_client

    response = api.post("/collect", params={"start_date": "2026-12-29", "end_date": "2026-12-29"})

    assert response.status_code == 502
    failures = [r for r in caplog.records if r.name == "app.api.routes"]
    assert [r.levelno for r in failures] == [logging.WARNING]
    assert "collect 2026-12-29..2026-12-29 failed: NeoWs returned HTTP 400" in failures[0].message
    assert secret not in caplog.text
    assert secret not in response.text


# --- proteção do POST /collect por token --------------------------------------------------

COLLECT_TOKEN = "expected-token-value-123"
COLLECT_PARAMS = {"start_date": "2026-12-29", "end_date": "2026-12-30"}


@pytest.fixture
def collect_token_configured(api) -> None:
    # Depende de `api` para sobrescrever o override padrão (coleta aberta) definido lá.
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, collect_token=COLLECT_TOKEN
    )


def test_collect_is_open_when_token_not_configured(api, fake_client) -> None:
    response = api.post("/collect", params=COLLECT_PARAMS)

    assert response.status_code == 200
    assert len(fake_client.calls) == 1


@pytest.mark.usefixtures("collect_token_configured")
def test_collect_accepts_correct_token(api, fake_client) -> None:
    response = api.post(
        "/collect", params=COLLECT_PARAMS, headers={"X-Collect-Token": COLLECT_TOKEN}
    )

    assert response.status_code == 200
    assert response.json()["approaches_inserted"] == 4


@pytest.mark.usefixtures("collect_token_configured")
@pytest.mark.parametrize(
    ("headers", "reason"),
    [
        ({}, "missing"),
        ({"X-Collect-Token": "wrong-token-value-456"}, "invalid"),
        ({"X-Collect-Token": ""}, "missing"),  # APIKeyHeader trata vazio como ausente
    ],
)
def test_collect_rejects_missing_or_wrong_token(api, fake_client, caplog, headers, reason) -> None:
    response = api.post("/collect", params=COLLECT_PARAMS, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"detail": "invalid or missing collect token"}
    assert fake_client.calls == []
    warnings = [r for r in caplog.records if r.name == "app.api.deps"]
    assert [r.levelno for r in warnings] == [logging.WARNING]
    assert warnings[0].message == f"collect rejected: {reason} X-Collect-Token header"
    assert COLLECT_TOKEN not in caplog.text
    assert "wrong-token-value-456" not in caplog.text


@pytest.mark.usefixtures("collect_token_configured")
def test_collect_checks_token_before_validating_params(api, fake_client) -> None:
    response = api.post("/collect", params={"start_date": "not-a-date"})

    assert response.status_code == 401
    assert fake_client.calls == []


@pytest.mark.usefixtures("collect_token_configured")
def test_query_endpoints_do_not_require_token(api) -> None:
    assert api.get("/approaches").status_code == 200
    assert api.get("/health").status_code == 200


def test_openapi_declares_token_only_for_collect(api) -> None:
    schema = api.get("/openapi.json").json()

    assert schema["components"]["securitySchemes"]["CollectToken"] == {
        "type": "apiKey",
        "in": "header",
        "name": "X-Collect-Token",
        "description": (
            "Necessário apenas na demo pública, que é somente leitura: os dados são atualizados "
            "automaticamente todos os dias. Para testar a coleta, rode o projeto localmente com "
            "Docker, onde ela não exige token."
        ),
    }
    assert schema["paths"]["/collect"]["post"]["description"].endswith(
        "Na demo pública, exige o header `X-Collect-Token` (retorna 401 sem ele); "
        "localmente, a coleta é aberta."
    )
    secured = {
        (path, method)
        for path, item in schema["paths"].items()
        for method, operation in item.items()
        if operation.get("security")
    }
    assert secured == {("/collect", "post")}
    assert schema["paths"]["/collect"]["post"]["security"] == [{"CollectToken": []}]


# --- logs de /health ----------------------------------------------------------------------


def test_health_failure_is_logged_without_credentials(api, caplog) -> None:
    password = "s3cr3t-db-password"
    broken_engine = create_engine(f"postgresql+psycopg://neows:{password}@127.0.0.1:1/neows")

    def broken_db():
        with Session(broken_engine) as session:
            yield session

    app.dependency_overrides[get_db] = broken_db
    try:
        response = api.get("/health")
    finally:
        broken_engine.dispose()

    assert response.status_code == 503
    assert response.json() == {"detail": "database unavailable"}
    errors = [r for r in caplog.records if r.name == "app.api.routes"]
    assert [r.levelno for r in errors] == [logging.ERROR]
    assert errors[0].message == "health check failed: database unavailable (OperationalError)"
    assert password not in caplog.text
    assert "127.0.0.1:1" not in caplog.text


# --- OpenAPI ------------------------------------------------------------------------------


def test_openapi_documents_all_endpoints(api) -> None:
    paths = api.get("/openapi.json").json()["paths"]

    assert {
        "/health",
        "/approaches",
        "/approaches/closest",
        "/asteroids/{neo_id}",
        "/collect",
    } <= set(paths)
