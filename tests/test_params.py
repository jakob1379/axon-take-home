from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from axon_takehome.app import create_app

NOW = datetime(2024, 3, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def upstream_calls() -> list[httpx.Request]:
    return []


@pytest.fixture
def client(upstream_calls: list[httpx.Request], tmp_path: Path) -> TestClient:
    def handler(request: httpx.Request) -> httpx.Response:
        upstream_calls.append(request)
        return httpx.Response(204)

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(
        http_client=http_client,
        clock=lambda: NOW,
        db_path=tmp_path / "events.sqlite3",
    )
    return TestClient(app)


def test_default_start_is_seven_days_before_given_end(
    client: TestClient,
) -> None:
    response = client.get("/v1/events", params={"end": "2024-01-08"})

    assert response.json()["query"]["start"] == "2024-01-01T00:00:00Z"


def test_offset_is_normalized_to_utc(client: TestClient) -> None:
    response = client.get(
        "/v1/events",
        params={"start": "2024-01-01T02:30:00+02:00", "end": "2024-01-02"},
    )

    assert response.json()["query"]["start"] == "2024-01-01T00:30:00Z"


@pytest.mark.parametrize(
    "params",
    [
        {"min_magnitude": "-1.0"},
        {"min_magnitude": "10.0"},
        {"limit": "1"},
        {"limit": "200"},
        {"start": "2024-01-01T00:00:00Z", "end": "2024-03-31T00:00:00Z"},
    ],
    ids=["mag-min", "mag-max", "limit-min", "limit-max", "window-90d"],
)
def test_boundary_value_is_accepted(
    client: TestClient, params: dict[str, str]
) -> None:
    assert client.get("/v1/events", params=params).status_code == 200


@pytest.mark.parametrize(
    ("params", "field"),
    [
        ({"start": "2024-01-01T00:00:00"}, "start"),
        ({"start": "yesterday"}, "start"),
        ({"start": "0001-01-01T00:00:00+01:00"}, "start"),
        ({"end": "9999-12-31"}, "end"),
        ({"min_magnitude": "-1.1"}, "min_magnitude"),
        ({"min_magnitude": "10.1"}, "min_magnitude"),
        ({"min_magnitude": "nan"}, "min_magnitude"),
        ({"limit": "0"}, "limit"),
        ({"limit": "201"}, "limit"),
        (
            {"start": "2024-01-01T00:00:00Z", "end": "2024-03-31T00:00:01Z"},
            "end",
        ),
        (
            {"start": "2024-01-01T00:00:00Z", "end": "2024-01-01T00:00:00Z"},
            "end",
        ),
    ],
    ids=[
        "naive",
        "unparsable",
        "year-1",
        "year-9999",
        "mag-below",
        "mag-above",
        "mag-nan",
        "limit-below",
        "limit-above",
        "window-90d+1s",
        "end==start",
    ],
)
def test_invalid_value_is_rejected_before_upstream(
    client: TestClient,
    upstream_calls: list[httpx.Request],
    params: dict[str, str],
    field: str,
) -> None:
    response = client.get("/v1/events", params=params)

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_query_parameter"
    assert error["details"]["errors"][0]["loc"] == ["query", field]
    assert set(error["details"]["errors"][0]) == {"loc", "msg", "type"}
    assert upstream_calls == []
