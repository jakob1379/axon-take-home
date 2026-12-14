import asyncio
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from axon_takehome.errors import ApiError
from axon_takehome.usgs import UsgsClient

Handler = Callable[[httpx.Request], httpx.Response]

FEATURE = {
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

OVERFLOW = {**FEATURE, "properties": {"time": 10**18}}
PARAMS = {"starttime": "2024-01-01", "minmagnitude": "4.5"}


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def timer(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(handler: Handler, fake: FakeTime | None = None) -> UsgsClient:
    fake = fake or FakeTime()
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return UsgsClient(http_client, sleep=fake.sleep, timer=fake.timer)


def collection(*features: Any, **metadata: Any) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "metadata": {"status": 200, **metadata},
        "features": list(features),
    }


def query_error(handler: Handler, fake: FakeTime | None = None) -> ApiError:
    with pytest.raises(ApiError) as caught:
        asyncio.run(make_client(handler, fake).query(PARAMS))
    return caught.value


def test_200_with_feature_collection_returns_events() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=collection(FEATURE))

    result = asyncio.run(make_client(handler).query(PARAMS))

    assert dict(seen[0].url.params) == {**PARAMS, "format": "geojson"}
    assert result.upstream_status == 200
    assert json.loads(result.events[0].model_dump_json()) == {
        "id": "us6000jllz",
        "time": "2024-01-01T07:10:09.660Z",
        "magnitude": 7.5,
        "magnitude_type": "mww",
        "depth_km": 10.0,
        "latitude": 37.498,
        "longitude": 137.242,
        "place": "2024 Noto Peninsula, Japan Earthquake",
    }


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(httpx.Response(204), id="204"),
        pytest.param(httpx.Response(200, json=collection()), id="200-empty"),
    ],
)
def test_no_matches_returns_no_events(response: httpx.Response) -> None:
    result = asyncio.run(make_client(lambda _: response).query(PARAMS))

    assert result.events == []
    assert result.upstream_status == 200


REASON = 'Bad limit value "20001".'
PLAIN_400 = (
    f"Error 400: Bad Request\n\n{REASON}\n\nUsage details are available\n"
)


@pytest.mark.parametrize(
    ("response", "message"),
    [
        pytest.param(httpx.Response(400, text=PLAIN_400), REASON, id="text"),
        pytest.param(
            httpx.Response(400, json=collection(status=400, error=REASON)),
            REASON,
            id="json",
        ),
        pytest.param(
            httpx.Response(400, json=collection(status=400, error=None)),
            "",
            id="json-null",
        ),
    ],
)
def test_400_maps_to_invalid_query_parameter(
    response: httpx.Response, message: str
) -> None:
    error = query_error(lambda _: response)

    assert (error.status_code, error.code) == (422, "invalid_query_parameter")
    assert error.details["upstream_message"] == message


def test_200_with_jsonerror_metadata_maps_to_invalid_query_parameter() -> None:
    body = collection(status=400, title="Search Error", error="Bad orderby")

    error = query_error(lambda _: httpx.Response(200, json=body))

    assert (error.status_code, error.code) == (422, "invalid_query_parameter")
    assert error.details["upstream_message"] == "Bad orderby"


def test_404_maps_to_not_found() -> None:
    error = query_error(lambda _: httpx.Response(404, text="Not Found"))

    assert (error.status_code, error.code) == (404, "not_found")


def refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("refused", request=request)


@pytest.mark.parametrize(
    "handler",
    [
        pytest.param(lambda _: httpx.Response(429), id="429"),
        pytest.param(lambda _: httpx.Response(503), id="503"),
        pytest.param(refuse, id="connect-error"),
    ],
)
def test_429_5xx_or_unreachable_after_retries_maps_to_upstream_unavailable(
    handler: Handler,
) -> None:
    fake = FakeTime()

    error = query_error(handler, fake)

    assert (error.status_code, error.code) == (502, "upstream_unavailable")
    assert fake.sleeps == [0.5, 1.0]


def raise_timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("slow", request=request)


def slow_503(fake: FakeTime) -> Handler:
    def handler(_: httpx.Request) -> httpx.Response:
        fake.now += 60
        return httpx.Response(503)

    return handler


@pytest.mark.parametrize(
    "make_handler",
    [
        pytest.param(lambda _: raise_timeout, id="httpx-timeout"),
        pytest.param(slow_503, id="deadline"),
    ],
)
def test_timeout_or_deadline_maps_to_upstream_timeout(
    make_handler: Callable[[FakeTime], Handler],
) -> None:
    fake = FakeTime()

    error = query_error(make_handler(fake), fake)

    assert (error.status_code, error.code) == (504, "upstream_timeout")


@pytest.mark.parametrize(
    ("method", "response"),
    [
        pytest.param("query", httpx.Response(200, text="<q/>"), id="not-json"),
        pytest.param(
            "query", httpx.Response(200, json={"n": 1}), id="no-features"
        ),
        pytest.param(
            "query",
            httpx.Response(200, json=collection(OVERFLOW)),
            id="time-overflow",
        ),
        pytest.param(
            "query",
            httpx.Response(
                200,
                headers={"Content-Encoding": "gzip"},
                stream=httpx.ByteStream(b"no"),
            ),
            id="bad-gzip",
        ),
        pytest.param("count", httpx.Response(200, text="abc"), id="count"),
    ],
)
def test_unreadable_body_maps_to_upstream_protocol_error(
    method: str, response: httpx.Response
) -> None:
    client = make_client(lambda _: response)

    with pytest.raises(ApiError) as caught:
        asyncio.run(getattr(client, method)(PARAMS))

    assert caught.value.status_code == 502
    assert caught.value.code == "upstream_protocol_error"


def test_count_returns_integer_and_sends_no_format() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text="412\n")

    total = asyncio.run(make_client(handler).count(PARAMS))

    assert total == 412
    assert seen[0].url.path.endswith("/count")
    assert dict(seen[0].url.params) == PARAMS


def test_count_204_returns_zero() -> None:
    client = make_client(lambda _: httpx.Response(204))

    assert asyncio.run(client.count(PARAMS)) == 0
