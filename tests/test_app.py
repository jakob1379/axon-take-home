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
        raise ApiError(418, "teapot", "I am a teapot.", {"brew": "tea"})

    @app.get("/bad-gateway")
    async def bad_gateway() -> None:
        raise ApiError(502, "upstream_unavailable", "USGS is unavailable.")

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


def test_healthz_returns_ok(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_incoming_request_id_is_echoed(client: TestClient) -> None:
    response = client.get("/healthz", headers={"X-Request-ID": "abc-123"})

    assert response.headers["X-Request-ID"] == "abc-123"


def test_request_id_is_generated_when_missing(client: TestClient) -> None:
    first = client.get("/healthz").headers["X-Request-ID"]
    second = client.get("/healthz").headers["X-Request-ID"]

    assert first and second and first != second


def test_unsafe_request_id_is_replaced(client: TestClient) -> None:
    response = client.get("/healthz", headers={"X-Request-ID": "a b"})

    assert response.headers["X-Request-ID"] != "a b"


def test_unknown_route_returns_envelope(client: TestClient) -> None:
    response = client.get("/nope")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "Not Found",
            "details": {},
            "request_id": response.headers["X-Request-ID"],
        }
    }


def test_wrong_method_keeps_allow_header(client: TestClient) -> None:
    response = client.post("/healthz")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
    assert response.headers["Allow"] == "GET"


def test_api_error_renders_envelope(client: TestClient) -> None:
    response = client.get("/teapot", headers={"X-Request-ID": "r1"})

    assert response.status_code == 418
    assert response.json() == {
        "error": {
            "code": "teapot",
            "message": "I am a teapot.",
            "details": {"brew": "tea"},
            "request_id": "r1",
        }
    }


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


def test_log_records_carry_request_id(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.handler.addFilter(RequestIdFilter())

    client.get("/log", headers={"X-Request-ID": "r3"})

    records = [r for r in caplog.records if r.name == "test_app"]
    assert [r.__dict__["request_id"] for r in records] == ["r3"]


def test_shutdown_closes_http_client() -> None:
    http_client = httpx.AsyncClient()

    with TestClient(create_app(http_client=http_client)):
        pass

    assert http_client.is_closed


def records(
    caplog: pytest.LogCaptureFixture, name: str
) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == name]


@pytest.mark.parametrize(
    ("path", "logged", "status"),
    [
        ("/healthz", "/healthz", 200),
        ("/boom", "/boom", 500),
        ("/x status=200", "/x%20status%3D200", 404),
    ],
)
def test_each_request_logs_one_access_record(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
    path: str,
    logged: str,
    status: int,
) -> None:
    caplog.set_level(logging.INFO, logger="axon_takehome.access")

    client.get(path, params={"q": "1"}, headers={"X-Request-ID": "r4"})

    [record] = records(caplog, "axon_takehome.access")
    assert record.levelno == logging.INFO
    assert record.getMessage() == (
        f"method=GET path={logged} status={status} duration_ms=0.0"
    )
    assert record.__dict__["request_id"] == "r4"


def test_server_side_api_error_logs_a_warning(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    client.get("/bad-gateway", headers={"X-Request-ID": "r5"})

    [record] = records(caplog, "axon_takehome.errors")
    assert record.levelno == logging.WARNING
    assert record.getMessage() == (
        'code=upstream_unavailable status=502 message="USGS is unavailable."'
    )
    assert record.__dict__["request_id"] == "r5"


def test_client_side_api_error_logs_no_warning(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    client.get("/teapot")

    assert records(caplog, "axon_takehome.errors") == []
