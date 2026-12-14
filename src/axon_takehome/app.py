import asyncio
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi import FastAPI

from axon_takehome.errors import add_exception_handlers
from axon_takehome.middleware import request_id_middleware
from axon_takehome.routes import events, report, summary


def utc_now() -> datetime:
    return datetime.now(UTC)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    yield
    await app.state.http_client.aclose()


def create_app(
    *,
    http_client: httpx.AsyncClient | None = None,
    clock: Callable[[], datetime] = utc_now,
    timer: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    db_path: Path = Path("axon_takehome.sqlite3"),
) -> FastAPI:
    app = FastAPI(title="USGS Gateway", lifespan=lifespan)
    app.state.http_client = http_client or httpx.AsyncClient()
    app.state.clock = clock
    app.state.timer = timer
    app.state.sleep = sleep
    app.state.db_path = db_path
    app.middleware("http")(request_id_middleware)
    add_exception_handlers(app)
    app.include_router(events.router)
    app.include_router(summary.router)
    app.include_router(report.router)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app
