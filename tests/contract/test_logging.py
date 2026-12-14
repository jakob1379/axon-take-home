import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from axon_takehome.app import create_app

Handler = Callable[[httpx.Request], httpx.Response]

ACCESS_LOGGER = "axon_takehome.access"
ERRORS_LOGGER = "axon_takehome.errors"
NOW = datetime(2024, 3, 1, 12, 0, tzinfo=UTC)
EMPTY_COLLECTION = {
    "type": "FeatureCollection",
    "metadata": {"status": 200},
    "features": [],
}
EVENTS_PARAMS = {
    "start": "2024-01-01",
    "end": "2024-02-01",
    "min_magnitude": "4.5",
    "limit": "20",
}


async def _noop_sleep(_seconds: float) -> None:
    return None


def _ok_handler(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=EMPTY_COLLECTION)


def _503_handler(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(503, text="Service Unavailable")


def _timeout_handler(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("timed out", request=request)


def _make_app(
    tmp_path: Path,
    handler: Handler = _ok_handler,
    *,
    timer: Callable[[], float] = lambda: 1.0,
    db_path: Path | None = None,
) -> FastAPI:
    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return create_app(
        http_client=http_client,
        clock=lambda: NOW,
        timer=timer,
        sleep=_noop_sleep,
        db_path=db_path if db_path is not None else tmp_path / "db.sqlite3",
    )


def _records_for(
    caplog: pytest.LogCaptureFixture, logger: str
) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == logger]


@pytest.mark.parametrize(
    ("path", "params", "handler", "use_dir_db", "expected_status"),
    [
        pytest.param(
            "/healthz", None, _ok_handler, False, 200, id="200-healthz"
        ),
        pytest.param(
            "/v1/events",
            EVENTS_PARAMS,
            _ok_handler,
            False,
            200,
            id="200-events",
        ),
        pytest.param(
            "/does-not-exist", {"q": "1"}, _ok_handler, False, 404, id="404"
        ),
        pytest.param(
            "/v1/events",
            {**EVENTS_PARAMS, "unknown": "1"},
            _ok_handler,
            False,
            422,
            id="422",
        ),
        pytest.param(
            "/v1/events", EVENTS_PARAMS, _503_handler, False, 502, id="502"
        ),
        pytest.param(
            "/v1/events", EVENTS_PARAMS, _timeout_handler, False, 504, id="504"
        ),
        pytest.param(
            "/v1/events", EVENTS_PARAMS, _ok_handler, True, 500, id="500"
        ),
    ],
)
def test_access_log_emits_one_record_with_logfmt_and_request_id(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    path: str,
    params: dict[str, str] | None,
    handler: Handler,
    use_dir_db: bool,
    expected_status: int,
) -> None:
    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER)
    app = _make_app(
        tmp_path,
        handler=handler,
        db_path=tmp_path if use_dir_db else None,
    )

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(path, params=params)

    assert response.status_code == expected_status
    records = _records_for(caplog, ACCESS_LOGGER)
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.INFO
    assert record.getMessage() == (
        f"method=GET path={path} status={expected_status} duration_ms=0.0"
    )
    expected_request_id = (
        response.json()["error"]["request_id"]
        if expected_status == 500
        else response.headers["X-Request-ID"]
    )
    assert expected_request_id
    assert getattr(record, "request_id", None) == expected_request_id


def test_access_log_preserves_valid_client_request_id(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER)
    app = _make_app(tmp_path)

    with TestClient(app) as client:
        response = client.get(
            "/healthz", headers={"X-Request-ID": "client-req_1.0"}
        )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "client-req_1.0"
    records = _records_for(caplog, ACCESS_LOGGER)
    assert len(records) == 1
    assert getattr(records[0], "request_id", None) == "client-req_1.0"


def test_access_log_uses_generated_request_id_when_invalid(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER)
    app = _make_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/healthz", headers={"X-Request-ID": "bad id"})

    assert response.status_code == 200
    generated = response.headers["X-Request-ID"]
    assert generated and generated != "bad id"
    records = _records_for(caplog, ACCESS_LOGGER)
    assert len(records) == 1
    assert getattr(records[0], "request_id", None) == generated


def test_access_log_duration_ms_uses_injected_timer(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER)
    now = 10.0

    def timer() -> float:
        return now

    def advancing_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal now
        now += 0.1234
        return httpx.Response(200, json=EMPTY_COLLECTION)

    app = _make_app(tmp_path, handler=advancing_handler, timer=timer)

    with TestClient(app) as client:
        response = client.get("/v1/events", params=EVENTS_PARAMS)

    assert response.status_code == 200
    records = _records_for(caplog, ACCESS_LOGGER)
    assert len(records) == 1
    assert (
        records[0].getMessage()
        == "method=GET path=/v1/events status=200 duration_ms=123.4"
    )


@pytest.mark.parametrize(
    ("handler", "expected_status", "expected_code"),
    [
        pytest.param(_503_handler, 502, "upstream_unavailable", id="502"),
        pytest.param(_timeout_handler, 504, "upstream_timeout", id="504"),
    ],
)
def test_error_log_emits_warning_for_5xx_api_errors(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    handler: Handler,
    expected_status: int,
    expected_code: str,
) -> None:
    caplog.set_level(logging.INFO, logger=ERRORS_LOGGER)
    app = _make_app(tmp_path, handler=handler)

    with TestClient(app) as client:
        response = client.get(
            "/v1/events",
            params=EVENTS_PARAMS,
            headers={"X-Request-ID": "err-req-1"},
        )

    assert response.status_code == expected_status
    error = response.json()["error"]
    assert error["code"] == expected_code
    records = _records_for(caplog, ERRORS_LOGGER)
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.WARNING
    message = record.getMessage()
    assert f"code={expected_code}" in message
    assert f"status={expected_status}" in message
    assert error["message"] in message
    assert getattr(record, "request_id", None) == "err-req-1"


@pytest.mark.parametrize(
    ("path", "params", "expected_status"),
    [
        pytest.param("/does-not-exist", None, 404, id="404"),
        pytest.param(
            "/v1/events",
            {**EVENTS_PARAMS, "unknown": "1"},
            422,
            id="422",
        ),
    ],
)
def test_error_log_silent_for_4xx_api_errors(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    path: str,
    params: dict[str, str] | None,
    expected_status: int,
) -> None:
    caplog.set_level(logging.INFO, logger=ERRORS_LOGGER)
    app = _make_app(tmp_path)

    with TestClient(app) as client:
        response = client.get(path, params=params)

    assert response.status_code == expected_status
    warnings = [
        r
        for r in _records_for(caplog, ERRORS_LOGGER)
        if r.levelno >= logging.WARNING
    ]
    assert warnings == []
