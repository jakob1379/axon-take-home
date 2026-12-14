import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel

from axon_takehome.store import connect

router = APIRouter()

TOTALS = """
SELECT COUNT(*) AS total_events, MIN(time) AS earliest, MAX(time) AS latest
FROM events
"""

BANDS = """
SELECT
    COUNT(*) FILTER (WHERE magnitude < 4) AS below_4,
    COUNT(*) FILTER (WHERE magnitude >= 4 AND magnitude < 5) AS from_4_to_5,
    COUNT(*) FILTER (WHERE magnitude >= 5 AND magnitude < 6) AS from_5_to_6,
    COUNT(*) FILTER (WHERE magnitude >= 6 AND magnitude < 7) AS from_6_to_7,
    COUNT(*) FILTER (WHERE magnitude >= 7) AS at_least_7,
    COUNT(*) FILTER (WHERE magnitude IS NULL) AS unknown
FROM events
"""

STRONGEST = """
SELECT id, magnitude, place, time
FROM events
WHERE magnitude IS NOT NULL
ORDER BY magnitude DESC, time
LIMIT 1
"""


class MagnitudeBands(BaseModel):
    below_4: int
    from_4_to_5: int
    from_5_to_6: int
    from_6_to_7: int
    at_least_7: int
    unknown: int


class StrongestEvent(BaseModel):
    id: str
    magnitude: float
    place: str | None
    time: str


class Report(BaseModel):
    total_events: int
    by_magnitude: MagnitudeBands
    strongest: StrongestEvent | None
    earliest: str | None
    latest: str | None


def read_report(db_path: Path) -> Report:
    with closing(connect(db_path)) as connection:
        connection.row_factory = sqlite3.Row
        totals = connection.execute(TOTALS).fetchone()
        bands = connection.execute(BANDS).fetchone()
        strongest = connection.execute(STRONGEST).fetchone()
    return Report(
        **totals,
        by_magnitude=MagnitudeBands(**bands),
        strongest=StrongestEvent(**strongest) if strongest else None,
    )


@router.get("/v1/report", response_model=Report)
async def get_report(request: Request) -> Report:
    return await asyncio.to_thread(read_report, request.app.state.db_path)
