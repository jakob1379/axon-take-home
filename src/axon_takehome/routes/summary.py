import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from axon_takehome.params import EventQuery, get_event_query
from axon_takehome.store import LargestEvent, save_events
from axon_takehome.usgs import UsgsClient, get_usgs_client

router = APIRouter()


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
    largest_query = q.model_copy(update={"order_by": "magnitude", "limit": 1})
    total, result = await asyncio.gather(
        client.count(q.upstream_filters()),
        client.query(largest_query.upstream_query()),
    )
    duration_ms = round((state.timer() - started) * 1000)
    await asyncio.to_thread(save_events, state.db_path, result.events)
    return SummaryResponse(
        query=q,
        total=total,
        largest=LargestEvent.model_validate(result.events[0])
        if result.events
        else None,
        meta=SummaryMeta(upstream_requests=2, duration_ms=duration_ms),
    )
