from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal

from fastapi import Query, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field, PlainValidator

DEFAULT_WINDOW = timedelta(days=7)
MAX_WINDOW = timedelta(days=90)

OrderBy = Literal["time", "time-asc", "magnitude", "magnitude-asc"]


def _parse_instant(value: str) -> datetime:
    try:
        parsed = datetime.combine(date.fromisoformat(value), time(), UTC)
    except ValueError:
        parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("datetime must include a timezone offset")
    if not 1 < parsed.year < 9999:
        raise ValueError("datetime is out of range")
    return parsed.astimezone(UTC)


Instant = Annotated[datetime, PlainValidator(_parse_instant)]


class EventParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: Instant | None = None
    end: Instant | None = None
    min_magnitude: float = Field(4.5, ge=-1.0, le=10.0)
    limit: int = Field(20, ge=1, le=200)
    order_by: OrderBy = "time"


def _iso_utc(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


class EventQuery(BaseModel):
    model_config = ConfigDict(frozen=True)

    start: datetime
    end: datetime
    min_magnitude: float
    limit: int
    order_by: OrderBy

    def upstream_filters(self) -> dict[str, str]:
        return {
            "starttime": _iso_utc(self.start),
            "endtime": _iso_utc(self.end),
            "minmagnitude": str(self.min_magnitude),
        }

    def upstream_query(self) -> dict[str, str]:
        return {
            **self.upstream_filters(),
            "limit": str(self.limit),
            "orderby": self.order_by,
        }


def _invalid(field: str, message: str) -> RequestValidationError:
    return RequestValidationError(
        [{"loc": ("query", field), "msg": message, "type": "value_error"}]
    )


def get_event_query(
    request: Request, params: Annotated[EventParams, Query()]
) -> EventQuery:
    end = params.end or request.app.state.clock().astimezone(UTC)
    start = params.start or end - DEFAULT_WINDOW
    if end <= start:
        raise _invalid("end", "end must be after start")
    if end - start > MAX_WINDOW:
        raise _invalid(
            "end",
            f"window between start and end exceeds {MAX_WINDOW.days} days",
        )
    return EventQuery(
        start=start,
        end=end,
        min_magnitude=params.min_magnitude,
        limit=params.limit,
        order_by=params.order_by,
    )
