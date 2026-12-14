import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

from axon_takehome.usgs import Event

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


def connect(db_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path)
    connection.execute(SCHEMA)
    return connection


def save_events(db_path: Path, events: Iterable[Event]) -> None:
    rows = [event.model_dump(mode="json") for event in events]
    with closing(connect(db_path)) as connection, connection:
        connection.executemany(UPSERT, rows)
