from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Self

import httpx
from fastapi import Request
from pydantic import BaseModel, ConfigDict, PlainSerializer

from axon_takehome.errors import ApiError

BASE_URL = "https://earthquake.usgs.gov/fdsnws/event/1"
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = 0.5
DEADLINE_SECONDS = 10.0
MAX_MESSAGE_LENGTH = 500
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
PARSE_ERRORS = (AttributeError, KeyError, OverflowError, TypeError, ValueError)


def _utc_millis(value: datetime) -> str:
    utc = value.astimezone(UTC).isoformat(timespec="milliseconds")
    return utc.replace("+00:00", "Z")


UtcMillis = Annotated[datetime, PlainSerializer(_utc_millis, when_used="json")]


class Event(BaseModel):
    id: str
    time: UtcMillis
    magnitude: float | None
    magnitude_type: str | None
    depth_km: float
    latitude: float
    longitude: float
    place: str | None

    @classmethod
    def from_feature(cls, feature: Any) -> Self:
        properties = feature["properties"]
        longitude, latitude, depth_km = feature["geometry"]["coordinates"]
        return cls(
            id=feature["id"],
            time=EPOCH + timedelta(milliseconds=properties["time"]),
            magnitude=properties.get("mag"),
            magnitude_type=properties.get("magType"),
            depth_km=depth_km,
            latitude=latitude,
            longitude=longitude,
            place=properties.get("place"),
        )


class QueryResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    events: list[Event]
    upstream_status: int


class UsgsClient:
    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        sleep: Callable[[float], Awaitable[None]],
        timer: Callable[[], float],
    ) -> None:
        self._http_client = http_client
        self._sleep = sleep
        self._timer = timer

    async def query(self, params: Mapping[str, str]) -> QueryResult:
        response = await self._get("query", {**params, "format": "geojson"})
        if response.status_code == 204:
            return QueryResult(events=[], upstream_status=200)
        _raise_for_status(response)
        events = _parse_events(response)
        return QueryResult(events=events, upstream_status=response.status_code)

    async def count(self, params: Mapping[str, str]) -> int:
        response = await self._get("count", params)
        if response.status_code == 204:
            return 0
        _raise_for_status(response)
        try:
            return int(response.text)
        except ValueError as exc:
            raise _protocol_error() from exc

    async def _get(
        self, method: str, params: Mapping[str, str]
    ) -> httpx.Response:
        started = self._timer()
        attempt = 1
        while True:
            result = await self._attempt(method, params)
            if isinstance(result, httpx.Response):
                return result
            if attempt == MAX_ATTEMPTS:
                raise result
            delay = BACKOFF_SECONDS * 2 ** (attempt - 1)
            if self._timer() - started + delay >= DEADLINE_SECONDS:
                raise _timeout_error()
            await self._sleep(delay)
            attempt += 1

    async def _attempt(
        self, method: str, params: Mapping[str, str]
    ) -> httpx.Response | ApiError:
        try:
            response = await self._http_client.get(
                f"{BASE_URL}/{method}", params=params
            )
        except httpx.TimeoutException as exc:
            raise _timeout_error() from exc
        except httpx.DecodingError as exc:
            raise _protocol_error() from exc
        except httpx.TransportError as exc:
            return ApiError(
                502,
                "upstream_unavailable",
                "USGS could not be reached.",
                {"error": type(exc).__name__},
            )
        if response.status_code == 429 or response.status_code >= 500:
            return _status_error(response.status_code, _message(response))
        return response


def get_usgs_client(request: Request) -> UsgsClient:
    state = request.app.state
    return UsgsClient(state.http_client, sleep=state.sleep, timer=state.timer)


def _parse_events(response: httpx.Response) -> list[Event]:
    try:
        body = response.json()
        metadata = body.get("metadata") or {}
        status = metadata.get("status", 200)
        if status >= 400:
            raise _status_error(status, str(metadata.get("error") or ""))
        return [Event.from_feature(feature) for feature in body["features"]]
    except PARSE_ERRORS as exc:
        raise _protocol_error() from exc


def _raise_for_status(response: httpx.Response) -> None:
    if not response.is_success:
        raise _status_error(response.status_code, _message(response))


def _message(response: httpx.Response) -> str:
    with suppress(KeyError, TypeError, ValueError):
        return str(response.json()["metadata"]["error"] or "")
    text = response.text.strip()
    if text.startswith("Error ") and "\n\n" in text:
        return text.split("\n\n")[1]
    return text


def _status_error(status: int, message: str) -> ApiError:
    message = message.strip()[:MAX_MESSAGE_LENGTH]
    details = {"upstream_status": status, "upstream_message": message}
    if status == 400:
        return ApiError(
            422,
            "invalid_query_parameter",
            "USGS rejected the query parameters.",
            details,
        )
    if status == 404:
        return ApiError(404, "not_found", "USGS found nothing here.", details)
    return ApiError(
        502, "upstream_unavailable", "USGS is unavailable.", details
    )


def _protocol_error() -> ApiError:
    return ApiError(
        502, "upstream_protocol_error", "USGS returned an unreadable response."
    )


def _timeout_error() -> ApiError:
    return ApiError(504, "upstream_timeout", "USGS did not answer in time.")
