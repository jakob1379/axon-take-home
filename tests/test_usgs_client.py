import asyncio
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from axon_takehome.errors import ApiError
from axon_takehome.usgs import UsgsClient

Handler = Callable[[httpx.Request], httpx.Response]

OVERFLOW = {
    "type": "Feature",
    "id": "us6000jllz",
    "properties": {"mag": 7.5, "place": "Noto", "time": 10**18},
    "geometry": {"type": "Point", "coordinates": [137.242, 37.498, 10.0]},
}
PARAMS = {"starttime": "2024-01-01", "minmagnitude": "4.5"}
REASON = 'Bad limit value "20001".'


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def timer(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(handler: Handler, fake: FakeTime) -> UsgsClient:
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return UsgsClient(http_client, sleep=fake.sleep, timer=fake.timer)


def collection(*features: Any, **metadata: Any) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "metadata": {"status": 200, **metadata},
        "features": list(features),
    }


def call_error(
    handler: Handler, fake: FakeTime, method: str = "query"
) -> ApiError:
    client = make_client(handler, fake)
    with pytest.raises(ApiError) as caught:
        asyncio.run(getattr(client, method)(PARAMS))
    return caught.value


@pytest.mark.parametrize(
    ("response", "status", "code", "message"),
    [
        pytest.param(
            httpx.Response(400, text=f"Error 400: Bad Request\n\n{REASON}\n\n"),
            422,
            "invalid_query_parameter",
            REASON,
            id="400-text",
        ),
        pytest.param(
            httpx.Response(400, json=collection(status=400, error=None)),
            422,
            "invalid_query_parameter",
            "",
            id="400-json-null",
        ),
        pytest.param(
            httpx.Response(404, text="Not Found"),
            404,
            "not_found",
            "Not Found",
            id="404",
        ),
    ],
)
def test_client_error_maps_without_retry(
    response: httpx.Response, status: int, code: str, message: str
) -> None:
    fake = FakeTime()

    error = call_error(lambda _: response, fake)

    assert (error.status_code, error.code) == (status, code)
    assert error.details["upstream_message"] == message
    assert fake.sleeps == []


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
def test_429_5xx_or_unreachable_is_retried_then_maps_to_upstream_unavailable(
    handler: Handler,
) -> None:
    fake = FakeTime()

    error = call_error(handler, fake)

    assert (error.status_code, error.code) == (502, "upstream_unavailable")
    assert fake.sleeps == [0.5, 1.0]


def read_timeout(request: httpx.Request, _: FakeTime) -> httpx.Response:
    raise httpx.ReadTimeout("slow", request=request)


def slow_503(_: httpx.Request, fake: FakeTime) -> httpx.Response:
    fake.now += 9.5
    return httpx.Response(503)


@pytest.mark.parametrize(
    "respond",
    [
        pytest.param(read_timeout, id="read-timeout"),
        pytest.param(slow_503, id="deadline"),
    ],
)
def test_timeout_or_deadline_maps_to_upstream_timeout_without_retry(
    respond: Callable[[httpx.Request, FakeTime], httpx.Response],
) -> None:
    fake = FakeTime()

    error = call_error(lambda request: respond(request, fake), fake)

    assert (error.status_code, error.code) == (504, "upstream_timeout")
    assert fake.sleeps == []


@pytest.mark.parametrize(
    ("method", "response"),
    [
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
    error = call_error(lambda _: response, FakeTime(), method)

    assert (error.status_code, error.code) == (502, "upstream_protocol_error")


def test_count_204_returns_zero() -> None:
    client = make_client(lambda _: httpx.Response(204), FakeTime())

    assert asyncio.run(client.count(PARAMS)) == 0
