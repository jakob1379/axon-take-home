import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from axon_takehome.app import create_app

Handler = Callable[[httpx.Request], httpx.Response]

NOW = datetime(2024, 3, 1, 12, 0, tzinfo=UTC)
JANUARY = {"start": "2024-01-01", "end": "2024-02-01"}
NOTO = {
    "type": "Feature",
    "id": "us6000jllz",
    "properties": {
        "mag": 7.5,
        "magType": "mww",
        "place": "2024 Noto Peninsula, Japan Earthquake",
        "time": 1704093009660,
    },
    "geometry": {"type": "Point", "coordinates": [137.242, 37.498, 10.0]},
}
UNRATED = {
    "type": "Feature",
    "id": "ak0241",
    "properties": {"mag": None, "magType": None, "place": None, "time": 0},
    "geometry": {"type": "Point", "coordinates": [-150.1, 61.2, 30.5]},
}


def collection(*features: Any) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": list(features)}


class FakeTimer:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make_client(
    tmp_path: Path, handler: Handler, timer: FakeTimer | None = None
) -> TestClient:
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(
        http_client=http_client,
        clock=lambda: NOW,
        timer=timer or FakeTimer(),
        db_path=tmp_path / "events.sqlite3",
    )
    return TestClient(app)


def stored_ids(tmp_path: Path) -> list[str]:
    with closing(sqlite3.connect(tmp_path / "events.sqlite3")) as connection:
        rows = connection.execute("SELECT id FROM events ORDER BY id")
        return [row[0] for row in rows]


def test_events_match_spec_shape_in_upstream_order(tmp_path: Path) -> None:
    timer = FakeTimer()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        timer.now += 0.143
        return httpx.Response(200, json=collection(NOTO, UNRATED))

    client = make_client(tmp_path, handler, timer)

    response = client.get("/v1/events", params=JANUARY)

    assert response.status_code == 200
    body = response.json()
    assert body["query"] == {
        "start": "2024-01-01T00:00:00Z",
        "end": "2024-02-01T00:00:00Z",
        "min_magnitude": 4.5,
        "limit": 20,
        "order_by": "time",
    }
    assert body["count"] == 2
    assert [event["id"] for event in body["events"]] == ["us6000jllz", "ak0241"]
    assert body["events"][0] == {
        "id": "us6000jllz",
        "time": "2024-01-01T07:10:09.660Z",
        "magnitude": 7.5,
        "magnitude_type": "mww",
        "depth_km": 10.0,
        "latitude": 37.498,
        "longitude": 137.242,
        "place": "2024 Noto Peninsula, Japan Earthquake",
    }
    assert body["meta"] == {"upstream_status": 200, "duration_ms": 143}
    assert seen[0].url.params["starttime"] == "2024-01-01T00:00:00Z"


def test_null_magnitude_is_returned_as_null(tmp_path: Path) -> None:
    client = make_client(
        tmp_path, lambda _: httpx.Response(200, json=collection(UNRATED))
    )

    event = client.get("/v1/events", params=JANUARY).json()["events"][0]

    assert event["magnitude"] is None
    assert event["magnitude_type"] is None


def test_repeated_request_stores_each_event_once(tmp_path: Path) -> None:
    client = make_client(
        tmp_path, lambda _: httpx.Response(200, json=collection(NOTO, UNRATED))
    )

    client.get("/v1/events", params=JANUARY)
    client.get("/v1/events", params=JANUARY)

    assert stored_ids(tmp_path) == ["ak0241", "us6000jllz"]


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(httpx.Response(204), id="204"),
        pytest.param(httpx.Response(200, json=collection()), id="200-empty"),
    ],
)
def test_no_matches_returns_empty_200(
    tmp_path: Path, response: httpx.Response
) -> None:
    client = make_client(tmp_path, lambda _: response)

    response = client.get("/v1/events", params=JANUARY)

    assert response.status_code == 200
    body = response.json()
    assert (body["count"], body["events"]) == (0, [])
    assert body["meta"]["upstream_status"] == 200


def test_upstream_error_returns_envelope(tmp_path: Path) -> None:
    client = make_client(
        tmp_path, lambda _: httpx.Response(400, text="Error 400: Bad Request")
    )

    response = client.get(
        "/v1/events", params=JANUARY, headers={"X-Request-ID": "r1"}
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_query_parameter"
    assert error["request_id"] == "r1"
