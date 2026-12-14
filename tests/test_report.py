from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from axon_takehome.app import create_app
from axon_takehome.store import save_events
from axon_takehome.usgs import Event


def no_upstream(request: httpx.Request) -> httpx.Response:
    pytest.fail(f"report must not call upstream: {request.url}")


def make_client(db_path: Path) -> TestClient:
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(no_upstream))
    return TestClient(create_app(http_client=http_client, db_path=db_path))


def event(event_id: str, magnitude: float | None, day: int) -> Event:
    return Event(
        id=event_id,
        time=datetime(2024, 1, day, tzinfo=UTC),
        magnitude=magnitude,
        magnitude_type=None,
        depth_km=10.0,
        latitude=0.0,
        longitude=0.0,
        place=f"place {event_id}",
    )


def test_empty_store_returns_zero_counts_and_nulls(tmp_path: Path) -> None:
    response = make_client(tmp_path / "events.sqlite3").get("/v1/report")

    assert response.status_code == 200
    assert response.json() == {
        "total_events": 0,
        "by_magnitude": {
            "below_4": 0,
            "from_4_to_5": 0,
            "from_5_to_6": 0,
            "from_6_to_7": 0,
            "at_least_7": 0,
            "unknown": 0,
        },
        "strongest": None,
        "earliest": None,
        "latest": None,
    }


def test_seeded_store_returns_aggregates(tmp_path: Path) -> None:
    db_path = tmp_path / "events.sqlite3"
    save_events(
        db_path,
        [
            event("a", 3.9, 5),
            event("b", 4.0, 2),
            event("c", 4.9, 9),
            event("d", 7.5, 3),
            event("e", None, 1),
            event("f", 6.0, 20),
        ],
    )

    response = make_client(db_path).get("/v1/report")

    assert response.status_code == 200
    assert response.json() == {
        "total_events": 6,
        "by_magnitude": {
            "below_4": 1,
            "from_4_to_5": 2,
            "from_5_to_6": 0,
            "from_6_to_7": 1,
            "at_least_7": 1,
            "unknown": 1,
        },
        "strongest": {
            "id": "d",
            "magnitude": 7.5,
            "place": "place d",
            "time": "2024-01-03T00:00:00.000Z",
        },
        "earliest": "2024-01-01T00:00:00.000Z",
        "latest": "2024-01-20T00:00:00.000Z",
    }
