from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from axon_takehome.app import create_app

NOW = datetime(2024, 3, 1, 12, 0, tzinfo=UTC)
JANUARY = {"start": "2024-01-01", "end": "2024-02-01"}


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
    return TestClient(app, raise_server_exceptions=False)


def assert_rejected(
    response: httpx.Response, upstream_calls: list[httpx.Request]
) -> list[dict[str, Any]]:
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_query_parameter"
    assert upstream_calls == []
    return error["details"]["errors"]


def test_defaults_use_injected_clock(client: TestClient) -> None:
    response = client.get("/v1/events")

    assert response.status_code == 200
    assert response.json()["query"] == {
        "start": "2024-02-23T12:00:00Z",
        "end": "2024-03-01T12:00:00Z",
        "min_magnitude": 4.5,
        "limit": 20,
        "order_by": "time",
    }


def test_default_start_is_seven_days_before_given_end(
    client: TestClient,
) -> None:
    response = client.get("/v1/events", params={"end": "2024-01-08"})

    assert response.json()["query"]["start"] == "2024-01-01T00:00:00Z"


def test_upstream_params_are_mapped(
    client: TestClient, upstream_calls: list[httpx.Request]
) -> None:
    client.get(
        "/v1/events",
        params={**JANUARY, "min_magnitude": "5", "order_by": "magnitude"},
    )

    assert dict(upstream_calls[0].url.params) == {
        "starttime": "2024-01-01T00:00:00Z",
        "endtime": "2024-02-01T00:00:00Z",
        "minmagnitude": "5.0",
        "limit": "20",
        "orderby": "magnitude",
        "format": "geojson",
    }


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2024-01-01", "2024-01-01T00:00:00Z"),
        ("2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z"),
        ("2024-01-01T02:30:00+02:00", "2024-01-01T00:30:00Z"),
    ],
)
def test_start_is_normalized_to_utc(
    client: TestClient, value: str, expected: str
) -> None:
    response = client.get(
        "/v1/events", params={"start": value, "end": "2024-01-02"}
    )

    assert response.status_code == 200
    assert response.json()["query"]["start"] == expected


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("start", "2024-01-01T00:00:00"),
        ("start", "yesterday"),
        ("start", "0001-01-01T00:00:00+01:00"),
        ("end", "0001-01-02"),
    ],
)
def test_naive_unparseable_or_out_of_range_datetime_is_rejected(
    client: TestClient,
    upstream_calls: list[httpx.Request],
    name: str,
    value: str,
) -> None:
    response = client.get("/v1/events", params={name: value})

    errors = assert_rejected(response, upstream_calls)
    assert errors[0]["loc"] == ["query", name]


@pytest.mark.parametrize(
    "name", ["offset", "format", "jsonerror", "nodata", "foo"]
)
def test_unknown_param_is_rejected(
    client: TestClient, upstream_calls: list[httpx.Request], name: str
) -> None:
    response = client.get("/v1/events", params={name: "1"})

    errors = assert_rejected(response, upstream_calls)
    assert errors == [
        {
            "loc": ["query", name],
            "msg": "Extra inputs are not permitted",
            "type": "extra_forbidden",
        }
    ]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("min_magnitude", "-1.0"),
        ("min_magnitude", "10.0"),
        ("limit", "1"),
        ("limit", "200"),
    ],
)
def test_range_boundary_is_accepted(
    client: TestClient, name: str, value: str
) -> None:
    response = client.get("/v1/events", params={**JANUARY, name: value})

    assert response.status_code == 200
    assert str(response.json()["query"][name]) == value


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("min_magnitude", "-1.1"),
        ("min_magnitude", "10.1"),
        ("min_magnitude", "nan"),
        ("limit", "0"),
        ("limit", "201"),
        ("limit", "2.5"),
        ("order_by", "depth"),
    ],
)
def test_out_of_range_value_is_rejected(
    client: TestClient,
    upstream_calls: list[httpx.Request],
    name: str,
    value: str,
) -> None:
    response = client.get("/v1/events", params={**JANUARY, name: value})

    errors = assert_rejected(response, upstream_calls)
    assert errors[0]["loc"] == ["query", name]


def test_window_of_exactly_90_days_is_accepted(client: TestClient) -> None:
    response = client.get(
        "/v1/events",
        params={"start": "2024-01-01T00:00:00Z", "end": "2024-03-31T00:00:00Z"},
    )

    assert response.status_code == 200


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2024-01-01T00:00:00Z", "2024-03-31T00:00:01Z"),
        ("2024-01-01T00:00:00Z", "2024-01-01T00:00:00Z"),
        ("2024-01-02", "2024-01-01"),
    ],
    ids=["90d+1s", "end==start", "end<start"],
)
def test_invalid_window_is_rejected(
    client: TestClient,
    upstream_calls: list[httpx.Request],
    start: str,
    end: str,
) -> None:
    response = client.get("/v1/events", params={"start": start, "end": end})

    errors = assert_rejected(response, upstream_calls)
    assert errors[0]["loc"] == ["query", "end"]
