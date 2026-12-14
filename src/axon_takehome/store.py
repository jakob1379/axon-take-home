import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from axon_takehome.usgs import Event, UtcMillis

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    time TEXT NOT NULL,
    magnitude REAL,
    magnitude_type TEXT,
    depth_km REAL NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    place TEXT
)
"""

UPSERT = """
INSERT OR REPLACE INTO events VALUES (
    :id, :time, :magnitude, :magnitude_type,
    :depth_km, :latitude, :longitude, :place
)
"""


def _connect(db_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path)
    connection.execute(SCHEMA)
    return connection


def save_events(db_path: Path, events: Iterable[Event]) -> None:
    rows = [event.model_dump(mode="json") for event in events]
    with closing(_connect(db_path)) as connection, connection:
        connection.executemany(UPSERT, rows)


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


class LargestEvent(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    magnitude: float | None
    place: str | None
    time: UtcMillis


class Report(BaseModel):
    total_events: int
    by_magnitude: MagnitudeBands
    strongest: LargestEvent | None
    earliest: UtcMillis | None
    latest: UtcMillis | None


def read_report(db_path: Path) -> Report:
    with closing(_connect(db_path)) as connection:
        connection.row_factory = sqlite3.Row
        totals = connection.execute(TOTALS).fetchone()
        bands = connection.execute(BANDS).fetchone()
        strongest = connection.execute(STRONGEST).fetchone()
    return Report(
        **totals,
        by_magnitude=MagnitudeBands(**bands),
        strongest=LargestEvent(**strongest) if strongest else None,
    )
