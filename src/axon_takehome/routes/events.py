import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from axon_takehome.params import EventQuery, get_event_query
from axon_takehome.store import save_events
from axon_takehome.usgs import Event, UsgsClient, get_usgs_client

router = APIRouter()


class EventsMeta(BaseModel):
    upstream_status: int
    duration_ms: int


class EventsResponse(BaseModel):
    query: EventQuery
    count: int
    events: list[Event]
    meta: EventsMeta


@router.get("/v1/events", response_model=EventsResponse)
async def list_events(
    request: Request,
    q: Annotated[EventQuery, Depends(get_event_query)],
    client: Annotated[UsgsClient, Depends(get_usgs_client)],
) -> EventsResponse:
    state = request.app.state
    started = state.timer()
    result = await client.query(q.upstream_query())
    duration_ms = round((state.timer() - started) * 1000)
    await asyncio.to_thread(save_events, state.db_path, result.events)
    return EventsResponse(
        query=q,
        count=len(result.events),
        events=result.events,
        meta=EventsMeta(
            upstream_status=result.upstream_status, duration_ms=duration_ms
        ),
    )
