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


def collection(*features: Any) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": list(features)}


def make_client(tmp_path: Path, handler: Handler) -> TestClient:
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(
        http_client=http_client,
        clock=lambda: NOW,
        timer=lambda: 0.0,
        db_path=tmp_path / "events.sqlite3",
    )
    return TestClient(app)


def route(count: httpx.Response, query: httpx.Response) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        return count if request.url.path.endswith("/count") else query

    return handler


def stored_ids(tmp_path: Path) -> list[str]:
    with closing(sqlite3.connect(tmp_path / "events.sqlite3")) as connection:
        return [row[0] for row in connection.execute("SELECT id FROM events")]


def test_summary_returns_total_and_largest(tmp_path: Path) -> None:
    seen: dict[str, httpx.QueryParams] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        seen[method] = request.url.params
        if method == "count":
            return httpx.Response(200, text="412\n")
        return httpx.Response(200, json=collection(NOTO))

    client = make_client(tmp_path, handler)

    response = client.get("/v1/events/summary", params=JANUARY)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 412
    assert body["largest"] == {
        "id": "us6000jllz",
        "magnitude": 7.5,
        "place": "2024 Noto Peninsula, Japan Earthquake",
        "time": "2024-01-01T07:10:09.660Z",
    }
    assert body["meta"] == {"upstream_requests": 2, "duration_ms": 0}
    assert not {"limit", "orderby", "format"} & set(seen["count"].keys())
    assert seen["query"]["orderby"] == "magnitude"
    assert seen["query"]["limit"] == "1"
    assert stored_ids(tmp_path) == ["us6000jllz"]


def test_no_matches_returns_null_largest(tmp_path: Path) -> None:
    client = make_client(
        tmp_path, route(httpx.Response(200, text="0"), httpx.Response(204))
    )

    response = client.get("/v1/events/summary", params=JANUARY)

    assert response.status_code == 200
    body = response.json()
    assert (body["total"], body["largest"]) == (0, None)


@pytest.mark.parametrize("failing", ["count", "query"])
def test_upstream_error_returns_envelope(tmp_path: Path, failing: str) -> None:
    bad = httpx.Response(400, text="Error 400: Bad Request")
    count = bad if failing == "count" else httpx.Response(200, text="1")
    query = bad if failing == "query" else httpx.Response(204)
    client = make_client(tmp_path, route(count, query))

    response = client.get(
        "/v1/events/summary", params=JANUARY, headers={"X-Request-ID": "r1"}
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_query_parameter"
    assert error["request_id"] == "r1"
