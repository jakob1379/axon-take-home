import logging

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from axon_takehome.app import create_app
from axon_takehome.errors import ApiError
from axon_takehome.middleware import RequestIdFilter


def make_app() -> FastAPI:
    app = create_app()

    @app.get("/teapot")
    async def teapot() -> None:
        raise ApiError(418, "teapot", "I am a teapot.", {"brew": "tea"})

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internals")

    @app.get("/limit")
    async def limit(n: int) -> int:
        return n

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


def test_validation_error_renders_envelope(client: TestClient) -> None:
    response = client.get("/limit", params={"n": "x"})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_query_parameter"
    assert error["details"]["errors"] == [
        {
            "loc": ["query", "n"],
            "msg": "Input should be a valid integer, unable to parse "
            "string as an integer",
            "type": "int_parsing",
        }
    ]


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
