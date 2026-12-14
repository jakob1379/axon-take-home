import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from axon_takehome.params import EventQuery, get_event_query
from axon_takehome.store import save_events
from axon_takehome.usgs import UsgsClient, UtcMillis, get_usgs_client

router = APIRouter()


class LargestEvent(BaseModel):
    id: str
    magnitude: float | None
    place: str | None
    time: UtcMillis


class SummaryMeta(BaseModel):
    upstream_requests: int
    duration_ms: int


class SummaryResponse(BaseModel):
    query: EventQuery
    total: int
    largest: LargestEvent | None
    meta: SummaryMeta


@router.get("/v1/events/summary", response_model=SummaryResponse)
async def summarize_events(
    request: Request,
    q: Annotated[EventQuery, Depends(get_event_query)],
    client: Annotated[UsgsClient, Depends(get_usgs_client)],
) -> SummaryResponse:
    state = request.app.state
    started = state.timer()
    filters = q.upstream_filters()
    total = await client.count(filters)
    result = await client.query(
        {**filters, "orderby": "magnitude", "limit": "1"}
    )
    duration_ms = round((state.timer() - started) * 1000)
    await asyncio.to_thread(save_events, state.db_path, result.events)
    largest = result.events[0] if result.events else None
    return SummaryResponse(
        query=q,
        total=total,
        largest=LargestEvent.model_validate(largest.model_dump())
        if largest
        else None,
        meta=SummaryMeta(upstream_requests=2, duration_ms=duration_ms),
    )
