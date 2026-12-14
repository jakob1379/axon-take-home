from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from axon_takehome.app import create_app

Handler = Callable[[httpx.Request], httpx.Response]

JANUARY = {"start": "2024-01-01", "end": "2024-02-01"}
NOTO = {
    "type": "Feature",
    "id": "us6000jllz",
    "properties": {"mag": 7.5, "place": "Noto", "time": 1704093009660},
    "geometry": {"type": "Point", "coordinates": [137.242, 37.498, 10.0]},
}
UNRATED = {
    "type": "Feature",
    "id": "ak0241",
    "properties": {"mag": None, "time": 0},
    "geometry": {"type": "Point", "coordinates": [-150.1, 61.2, 30.5]},
}


def collection(*features: Any) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": list(features)}


def make_client(
    tmp_path: Path, handler: Handler, timer: Callable[[], float] = lambda: 0.0
) -> TestClient:
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(
        http_client=http_client,
        clock=lambda: datetime(2024, 3, 1, tzinfo=UTC),
        timer=timer,
        db_path=tmp_path / "events.sqlite3",
    )
    return TestClient(app)


def route(count: httpx.Response, query: httpx.Response) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        return count if request.url.path.endswith("/count") else query

    return handler


def test_events_duration_ms_measures_the_upstream_call(tmp_path: Path) -> None:
    now = [0.0]

    def handler(_: httpx.Request) -> httpx.Response:
        now[0] += 0.143
        return httpx.Response(200, json=collection(NOTO))

    client = make_client(tmp_path, handler, timer=lambda: now[0])

    meta = client.get("/v1/events", params=JANUARY).json()["meta"]

    assert meta == {"upstream_status": 200, "duration_ms": 143}


def with_properties(feature: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return {**feature, "properties": {**feature["properties"], **changes}}


def test_repeated_event_is_stored_once_with_the_latest_data(
    tmp_path: Path,
) -> None:
    renamed = with_properties(NOTO, place="Noto Peninsula")
    bodies = iter([collection(NOTO, UNRATED), collection(renamed, UNRATED)])
    client = make_client(
        tmp_path, lambda _: httpx.Response(200, json=next(bodies))
    )

    client.get("/v1/events", params=JANUARY)
    client.get("/v1/events", params=JANUARY)

    report = client.get("/v1/report").json()
    assert report["total_events"] == 2
    assert report["strongest"]["place"] == "Noto Peninsula"


def test_magnitude_7_is_reported_in_the_top_band(tmp_path: Path) -> None:
    body = collection(with_properties(NOTO, mag=7.0))
    client = make_client(tmp_path, lambda _: httpx.Response(200, json=body))

    client.get("/v1/events", params=JANUARY)

    assert client.get("/v1/report").json()["by_magnitude"]["at_least_7"] == 1


def test_summary_stores_the_largest_event(tmp_path: Path) -> None:
    query = httpx.Response(200, json=collection(NOTO))
    client = make_client(
        tmp_path, route(httpx.Response(200, text="412"), query)
    )

    client.get("/v1/events/summary", params=JANUARY)

    report = client.get("/v1/report").json()
    assert report["total_events"] == 1
    assert report["strongest"]["id"] == "us6000jllz"


@pytest.mark.parametrize("failing", ["count", "query"])
def test_summary_upstream_error_returns_envelope(
    tmp_path: Path, failing: str
) -> None:
    bad = httpx.Response(400, text="Error 400: Bad Request")
    count = bad if failing == "count" else httpx.Response(200, text="1")
    query = bad if failing == "query" else httpx.Response(204)
    client = make_client(tmp_path, route(count, query))

    response = client.get("/v1/events/summary", params=JANUARY)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_query_parameter"
