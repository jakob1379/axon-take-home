import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from axon_takehome.app import create_app

FIXED_NOW = datetime(2024, 2, 8, 12, 0, 0, tzinfo=UTC)

NOTO_FEATURE: dict[str, Any] = {
    "type": "Feature",
    "id": "us6000jllz",
    "properties": {
        "mag": 7.5,
        "magType": "mww",
        "place": "2024 Noto Peninsula, Japan Earthquake",
        "time": 1704093009660,
    },
    "geometry": {
        "type": "Point",
        "coordinates": [137.242, 37.498, 10.0],
    },
}


def make_feature(
    *,
    event_id: str,
    mag: float | None,
    mag_type: str | None,
    place: str,
    time_ms: int,
    lon: float,
    lat: float,
    depth_km: float,
) -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": event_id,
        "properties": {
            "mag": mag,
            "magType": mag_type,
            "place": place,
            "time": time_ms,
        },
        "geometry": {
            "type": "Point",
            "coordinates": [lon, lat, depth_km],
        },
    }


def make_feature_collection(features: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "metadata": {"status": 200, "count": len(features)},
        "features": features,
    }


def make_stepping_timer(step: float = 0.05) -> Callable[[], float]:
    current = 0.0

    def _timer() -> float:
        nonlocal current
        value = current
        current += step
        return value

    return _timer


def make_fake_sleep() -> tuple[list[float], Callable[[float], Awaitable[None]]]:
    calls: list[float] = []

    async def _sleep(seconds: float) -> None:
        calls.append(seconds)

    return calls, _sleep


def assert_error_envelope(
    response: httpx.Response,
    *,
    expected_status: int,
    expected_code: str,
    expected_request_id: str | None = None,
    expected_detail_substring: str | None = None,
) -> dict[str, Any]:
    assert response.status_code == expected_status
    body = response.json()
    assert set(body.keys()) == {"error"}
    error = body["error"]
    assert set(error.keys()) == {"code", "message", "details", "request_id"}
    assert error["code"] == expected_code
    assert isinstance(error["message"], str) and error["message"]
    assert isinstance(error["details"], dict)
    assert isinstance(error["request_id"], str) and error["request_id"]
    assert response.headers.get("x-request-id") == error["request_id"]
    if expected_request_id is not None:
        assert error["request_id"] == expected_request_id
    if expected_detail_substring is not None:
        assert expected_detail_substring in json.dumps(error["details"])
    return error


@pytest.fixture
def make_client(tmp_path: Path) -> Callable[..., TestClient]:
    def _factory(
        handler: Callable[[httpx.Request], httpx.Response],
        *,
        clock: Callable[[], datetime] = lambda: FIXED_NOW,
        timer: Callable[[], float] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        db_name: str = "db.sqlite3",
    ) -> TestClient:
        _, default_sleep = make_fake_sleep()
        app = create_app(
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(handler)
            ),
            clock=clock,
            timer=timer or make_stepping_timer(),
            sleep=sleep or default_sleep,
            db_path=tmp_path / db_name,
        )
        return TestClient(app, raise_server_exceptions=False)

    return _factory


def test_healthz_returns_ok_without_upstream_call(
    make_client: Callable[..., TestClient],
) -> None:
    def fail_handler(request: httpx.Request) -> httpx.Response:
        pytest.fail(f"Unexpected upstream request: {request.url}")

    with make_client(fail_handler) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_events_happy_path_maps_fields_preserves_order_and_translates_params(
    make_client: Callable[..., TestClient],
) -> None:
    captured: list[httpx.Request] = []
    null_mag_feature = make_feature(
        event_id="us6000null",
        mag=None,
        mag_type=None,
        place="Offshore Honshu, Japan",
        time_ms=1704074403500,
        lon=141.5,
        lat=38.2,
        depth_km=35.5,
    )
    third_feature = make_feature(
        event_id="us6000next",
        mag=5.2,
        mag_type="mb",
        place="Izu Islands, Japan",
        time_ms=1704096610999,
        lon=139.8,
        lat=33.1,
        depth_km=12.3,
    )
    payload = make_feature_collection(
        [NOTO_FEATURE, null_mag_feature, third_feature]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        assert request.url.path == "/fdsnws/event/1/query"
        return httpx.Response(200, json=payload)

    with make_client(handler) as client:
        response = client.get(
            "/v1/events",
            params={
                "start": "2024-01-01",
                "end": "2024-02-01",
                "min_magnitude": "4.5",
                "limit": "20",
                "order_by": "time",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["query"] == {
        "start": "2024-01-01T00:00:00Z",
        "end": "2024-02-01T00:00:00Z",
        "min_magnitude": 4.5,
        "limit": 20,
        "order_by": "time",
    }
    assert body["count"] == 3
    assert [e["id"] for e in body["events"]] == [
        "us6000jllz",
        "us6000null",
        "us6000next",
    ]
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
    assert body["events"][1]["magnitude"] is None
    assert body["events"][1]["longitude"] == 141.5
    assert body["events"][1]["latitude"] == 38.2
    assert body["events"][1]["depth_km"] == 35.5
    assert body["meta"]["upstream_status"] == 200
    assert isinstance(body["meta"]["duration_ms"], int)
    assert body["meta"]["duration_ms"] >= 0

    assert len(captured) == 1
    sent = captured[0].url.params
    assert datetime.fromisoformat(sent["starttime"]) == datetime(
        2024, 1, 1, 0, 0, tzinfo=UTC
    )
    assert datetime.fromisoformat(sent["endtime"]) == datetime(
        2024, 2, 1, 0, 0, tzinfo=UTC
    )
    assert float(sent["minmagnitude"]) == 4.5
    assert sent["limit"] == "20"
    assert sent["orderby"] == "time"
    assert sent["format"] == "geojson"
    assert "offset" not in sent
    assert "nodata" not in sent
    assert "jsonerror" not in sent


def test_events_uses_clock_for_default_window_and_param_defaults(
    make_client: Callable[..., TestClient],
) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json=make_feature_collection([]))

    with make_client(handler) as client:
        response = client.get("/v1/events")

    assert response.status_code == 200
    body = response.json()
    assert body["query"] == {
        "start": "2024-02-01T12:00:00Z",
        "end": "2024-02-08T12:00:00Z",
        "min_magnitude": 4.5,
        "limit": 20,
        "order_by": "time",
    }
    assert len(captured) == 1
    sent = captured[0].url.params
    assert datetime.fromisoformat(sent["starttime"]) == datetime(
        2024, 2, 1, 12, 0, tzinfo=UTC
    )
    assert datetime.fromisoformat(sent["endtime"]) == datetime(
        2024, 2, 8, 12, 0, tzinfo=UTC
    )
    assert float(sent["minmagnitude"]) == 4.5
    assert sent["limit"] == "20"
    assert sent["orderby"] == "time"
    assert sent["format"] == "geojson"


def test_events_204_mapped_to_empty_200_hiding_204(
    make_client: Callable[..., TestClient],
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(204)

    with make_client(handler) as client:
        response = client.get("/v1/events")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 0
    assert body["events"] == []
    assert body["meta"]["upstream_status"] == 200
    assert isinstance(body["meta"]["duration_ms"], int)
    assert "204" not in response.text


def test_events_200_empty_features_returns_empty_result(
    make_client: Callable[..., TestClient],
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=make_feature_collection([]))

    with make_client(handler) as client:
        response = client.get("/v1/events")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 0
    assert body["events"] == []
    assert body["meta"]["upstream_status"] == 200


@pytest.mark.parametrize(
    "params",
    [
        {"offset": "1"},
        {"format": "csv"},
        {"jsonerror": "true"},
        {"nodata": "204"},
        {"unknown_param": "value"},
        {"limit": "201"},
        {"min_magnitude": "10.5"},
        {"order_by": "depth"},
        {"start": "2024-01-01T00:00:00Z", "end": "2024-04-15T00:00:00Z"},
        {"start": "2024-02-01T00:00:00Z", "end": "2024-01-01T00:00:00Z"},
    ],
)
def test_events_rejects_disallowed_or_invalid_params_without_calling_upstream(
    make_client: Callable[..., TestClient],
    params: dict[str, str],
) -> None:
    called = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called += 1
        return httpx.Response(200, json=make_feature_collection([]))

    with make_client(handler) as client:
        response = client.get("/v1/events", params=params)

    assert_error_envelope(
        response,
        expected_status=422,
        expected_code="invalid_query_parameter",
    )
    assert called == 0


@pytest.mark.parametrize(
    ("status_code", "response_kwargs", "expected_snippet"),
    [
        (
            400,
            {
                "text": (
                    "Error 400: Bad Request\n\n"
                    'Bad limit value "20001". '
                    "Valid values are 0 <= limit <= 20000"
                ),
                "headers": {"content-type": "text/plain"},
            },
            "Bad limit value",
        ),
        (
            400,
            {
                "json": {
                    "metadata": {
                        "status": 400,
                        "error": "Invalid catalog parameter",
                    }
                }
            },
            "Invalid catalog parameter",
        ),
        (
            200,
            {
                "json": {
                    "metadata": {
                        "status": 400,
                        "error": "Bad starttime parameter",
                    }
                }
            },
            "Bad starttime parameter",
        ),
    ],
)
def test_events_upstream_400_mapped_to_422(
    make_client: Callable[..., TestClient],
    status_code: int,
    response_kwargs: dict[str, Any],
    expected_snippet: str,
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, **response_kwargs)

    with make_client(handler) as client:
        response = client.get("/v1/events")

    assert_error_envelope(
        response,
        expected_status=422,
        expected_code="invalid_query_parameter",
        expected_detail_substring=expected_snippet,
    )


def test_events_upstream_404_mapped_to_404(
    make_client: Callable[..., TestClient],
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="Event resource not found")

    with make_client(handler) as client:
        response = client.get("/v1/events")

    assert_error_envelope(
        response,
        expected_status=404,
        expected_code="not_found",
        expected_detail_substring="Event resource not found",
    )


@pytest.mark.parametrize("status_code", [429, 500, 502, 503])
def test_events_upstream_retryable_errors_mapped_to_502(
    make_client: Callable[..., TestClient],
    status_code: int,
) -> None:
    _, fake_sleep = make_fake_sleep()

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code, text="Service temporarily overloaded"
        )

    with make_client(handler, sleep=fake_sleep) as client:
        response = client.get("/v1/events")

    assert_error_envelope(
        response,
        expected_status=502,
        expected_code="upstream_unavailable",
        expected_detail_substring="Service temporarily overloaded",
    )


def test_events_upstream_read_timeout_mapped_to_504(
    make_client: Callable[..., TestClient],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    with make_client(handler) as client:
        response = client.get("/v1/events")

    assert_error_envelope(
        response,
        expected_status=504,
        expected_code="upstream_timeout",
    )


def test_events_upstream_deadline_exceeded_mapped_to_504(
    make_client: Callable[..., TestClient],
) -> None:
    _, fake_sleep = make_fake_sleep()

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Upstream busy")

    with make_client(
        handler,
        timer=make_stepping_timer(step=1000.0),
        sleep=fake_sleep,
    ) as client:
        response = client.get("/v1/events")

    assert_error_envelope(
        response,
        expected_status=504,
        expected_code="upstream_timeout",
    )


@pytest.mark.parametrize(
    "response_kwargs",
    [
        {
            "text": "<html>not json</html>",
            "headers": {"content-type": "text/html"},
        },
        {"json": {"unexpected": "payload"}},
    ],
)
def test_events_upstream_malformed_body_mapped_to_502(
    make_client: Callable[..., TestClient],
    response_kwargs: dict[str, Any],
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, **response_kwargs)

    with make_client(handler) as client:
        response = client.get("/v1/events")

    assert_error_envelope(
        response,
        expected_status=502,
        expected_code="upstream_protocol_error",
    )


def test_summary_returns_total_and_largest_with_expected_upstream_params(
    make_client: Callable[..., TestClient],
) -> None:
    captured: dict[str, httpx.Request] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured[request.url.path] = request
        if request.url.path == "/fdsnws/event/1/count":
            return httpx.Response(
                200, text="412", headers={"content-type": "text/plain"}
            )
        if request.url.path == "/fdsnws/event/1/query":
            return httpx.Response(
                200, json=make_feature_collection([NOTO_FEATURE])
            )
        pytest.fail(f"Unexpected upstream path: {request.url.path}")

    with make_client(handler) as client:
        response = client.get(
            "/v1/events/summary",
            params={
                "start": "2024-01-01",
                "end": "2024-02-01",
                "min_magnitude": "4.5",
                "limit": "50",
                "order_by": "time-asc",
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 412
    assert body["largest"] == {
        "id": "us6000jllz",
        "magnitude": 7.5,
        "place": "2024 Noto Peninsula, Japan Earthquake",
        "time": "2024-01-01T07:10:09.660Z",
    }
    assert body["meta"]["upstream_requests"] == 2
    assert isinstance(body["meta"]["duration_ms"], int)
    assert body["meta"]["duration_ms"] >= 0

    count_params = captured["/fdsnws/event/1/count"].url.params
    assert set(count_params.keys()) == {"starttime", "endtime", "minmagnitude"}
    assert "limit" not in count_params
    assert "orderby" not in count_params
    assert "format" not in count_params

    query_params = captured["/fdsnws/event/1/query"].url.params
    assert query_params["orderby"] == "magnitude"
    assert query_params["limit"] == "1"
    assert query_params["format"] == "geojson"


def test_summary_returns_null_largest_when_no_matches(
    make_client: Callable[..., TestClient],
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/fdsnws/event/1/count":
            return httpx.Response(
                200, text="0", headers={"content-type": "text/plain"}
            )
        if request.url.path == "/fdsnws/event/1/query":
            return httpx.Response(204)
        pytest.fail(f"Unexpected upstream path: {request.url.path}")

    with make_client(handler) as client:
        response = client.get("/v1/events/summary")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 0
    assert body["largest"] is None
    assert body["meta"]["upstream_requests"] in (1, 2)


def test_report_empty_store_returns_zeros_and_nulls(
    make_client: Callable[..., TestClient],
) -> None:
    def fail_handler(request: httpx.Request) -> httpx.Response:
        pytest.fail(f"Unexpected upstream request: {request.url}")

    with make_client(fail_handler) as client:
        response = client.get("/v1/report")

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


def test_report_reflects_events_stored_by_events_endpoint(
    make_client: Callable[..., TestClient],
) -> None:
    features = [
        make_feature(
            event_id="ev-below4",
            mag=3.9,
            mag_type="ml",
            place="Place A",
            time_ms=1704067201123,
            lon=10.0,
            lat=20.0,
            depth_km=5.0,
        ),
        make_feature(
            event_id="ev-4to5",
            mag=4.0,
            mag_type="mb",
            place="Place B",
            time_ms=1704070802250,
            lon=11.0,
            lat=21.0,
            depth_km=6.0,
        ),
        make_feature(
            event_id="ev-5to6",
            mag=5.0,
            mag_type="mb",
            place="Place C",
            time_ms=1704074403500,
            lon=12.0,
            lat=22.0,
            depth_km=7.0,
        ),
        make_feature(
            event_id="ev-6to7",
            mag=6.0,
            mag_type="mww",
            place="Place D",
            time_ms=1704078004750,
            lon=13.0,
            lat=23.0,
            depth_km=8.0,
        ),
        NOTO_FEATURE,
        make_feature(
            event_id="ev-unknown",
            mag=None,
            mag_type=None,
            place="Place F",
            time_ms=1704096610999,
            lon=14.0,
            lat=24.0,
            depth_km=9.0,
        ),
    ]

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=make_feature_collection(features))

    with make_client(handler) as client:
        events_response = client.get("/v1/events")
        assert events_response.status_code == 200
        report_response = client.get("/v1/report")

    assert report_response.status_code == 200
    assert report_response.json() == {
        "total_events": 6,
        "by_magnitude": {
            "below_4": 1,
            "from_4_to_5": 1,
            "from_5_to_6": 1,
            "from_6_to_7": 1,
            "at_least_7": 1,
            "unknown": 1,
        },
        "strongest": {
            "id": "us6000jllz",
            "magnitude": 7.5,
            "place": "2024 Noto Peninsula, Japan Earthquake",
            "time": "2024-01-01T07:10:09.660Z",
        },
        "earliest": "2024-01-01T00:00:01.123Z",
        "latest": "2024-01-01T08:10:10.999Z",
    }


def test_request_id_echoed_on_success_and_error(
    make_client: Callable[..., TestClient],
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="Missing resource")

    with make_client(handler) as client:
        ok_response = client.get(
            "/healthz", headers={"X-Request-ID": "contract-req-1"}
        )
        err_response = client.get(
            "/v1/events", headers={"X-Request-ID": "contract-req-1"}
        )

    assert ok_response.status_code == 200
    assert ok_response.headers.get("x-request-id") == "contract-req-1"
    assert_error_envelope(
        err_response,
        expected_status=404,
        expected_code="not_found",
        expected_request_id="contract-req-1",
    )


def test_request_id_generated_when_missing(
    make_client: Callable[..., TestClient],
) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=make_feature_collection([]))

    with make_client(handler) as client:
        ok_response = client.get("/healthz")
        err_response = client.get("/v1/events", params={"offset": "1"})

    ok_request_id = ok_response.headers.get("x-request-id")
    assert ok_request_id is not None and ok_request_id != ""
    assert_error_envelope(
        err_response,
        expected_status=422,
        expected_code="invalid_query_parameter",
    )
