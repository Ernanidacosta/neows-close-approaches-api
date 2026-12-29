from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_db, get_feed_client
from app.clients.nasa_neows import NasaApiError
from app.main import app
from app.services.collector import collect_feed


@pytest.fixture
def api(session_factory, fake_client) -> Iterator[TestClient]:
    def override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_feed_client] = lambda: fake_client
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
    assert response.json() == {"total": 0, "limit": 50, "offset": 0, "items": []}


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
        ({"start_date": "2026-12-30"}, ["3177201", "54321000"]),
        ({"end_date": "2026-12-29"}, ["2099942", "3177201"]),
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


def test_collect_endpoint_defaults_to_seven_day_window(api, fake_client) -> None:
    assert api.post("/collect").status_code == 200

    start, end = fake_client.calls[0]
    assert (end - start).days == 6


def test_collect_endpoint_rejects_invalid_window(api, fake_client) -> None:
    response = api.post("/collect", params={"start_date": "2026-12-01", "end_date": "2026-12-31"})

    assert response.status_code == 422
    assert "at most 7 days" in response.json()["detail"]
    assert fake_client.calls == []


def test_collect_endpoint_maps_nasa_failure_to_502(api, fake_client, monkeypatch) -> None:
    def failing_fetch(start, end):
        raise NasaApiError("NeoWs returned HTTP 503", status_code=503)

    monkeypatch.setattr(fake_client, "fetch_feed", failing_fetch)

    response = api.post("/collect", params={"start_date": "2026-12-29", "end_date": "2026-12-29"})

    assert response.status_code == 502
    assert response.json() == {"detail": "NeoWs returned HTTP 503"}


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
