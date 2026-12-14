import logging

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from axon_takehome.app import create_app
from axon_takehome.errors import ApiError
from axon_takehome.middleware import RequestIdFilter


def make_app() -> FastAPI:
    app = create_app(timer=lambda: 1.0)

    @app.get("/teapot")
    async def teapot() -> None:
        raise ApiError(418, "teapot", "I am a teapot.")

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internals")

    @app.get("/log")
    async def log() -> None:
        logging.getLogger("test_app").warning("hello")

    return app


@pytest.fixture
def client() -> TestClient:
    return TestClient(make_app(), raise_server_exceptions=False)


def records(
    caplog: pytest.LogCaptureFixture, name: str
) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == name]


def test_missing_or_unsafe_request_id_gets_a_fresh_one(
    client: TestClient,
) -> None:
    first = client.get("/healthz").headers["X-Request-ID"]
    second = client.get("/healthz", headers={"X-Request-ID": "a b"}).headers[
        "X-Request-ID"
    ]

    assert first != second != "a b"


@pytest.mark.parametrize(
    ("method", "path", "status", "code", "allow"),
    [
        ("GET", "/nope", 404, "not_found", None),
        ("POST", "/healthz", 405, "method_not_allowed", "GET"),
    ],
)
def test_framework_error_uses_envelope(
    client: TestClient,
    method: str,
    path: str,
    status: int,
    code: str,
    allow: str | None,
) -> None:
    response = client.request(method, path)

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["message"]
    assert response.headers.get("Allow") == allow


def test_unhandled_error_hides_internals(client: TestClient) -> None:
    response = client.get("/boom", headers={"X-Request-ID": "r2"})

    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "r2"
    assert response.json() == {
        "error": {
            "code": "internal_error",
            "message": "Internal server error.",
            "details": {},
            "request_id": "r2",
        }
    }


def test_client_side_api_error_logs_no_warning(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    client.get("/teapot")

    assert records(caplog, "axon_takehome.errors") == []


def test_log_records_carry_request_id(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.handler.addFilter(RequestIdFilter())

    client.get("/log", headers={"X-Request-ID": "r3"})

    assert [r.__dict__["request_id"] for r in records(caplog, "test_app")] == [
        "r3"
    ]


def test_access_log_escapes_path(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="axon_takehome.access")

    client.get("/x status=200")

    [record] = records(caplog, "axon_takehome.access")
    assert record.getMessage() == (
        "method=GET path=/x%20status%3D200 status=404 duration_ms=0.0"
    )


def test_shutdown_closes_http_client() -> None:
    http_client = httpx.AsyncClient()

    with TestClient(create_app(http_client=http_client)):
        pass

    assert http_client.is_closed
