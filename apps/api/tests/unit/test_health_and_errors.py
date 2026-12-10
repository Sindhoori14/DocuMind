"""Unit tests for FastAPI core health endpoints, request IDs, and error envelopes."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from app.core.exceptions import DocuMindError
from app.main import create_app


def test_health_live_and_ready() -> None:
    app = create_app()
    client = TestClient(app)

    live_resp = client.get("/health/live")
    assert live_resp.status_code == 200
    assert live_resp.json() == {"status": "ok"}
    assert live_resp.headers["X-Request-ID"].startswith("req_")

    ready_resp = client.get("/health/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json() == {"status": "ready"}


def test_domain_error_envelope_and_request_id_echo() -> None:
    app: FastAPI = create_app()

    @app.get("/boom")
    async def boom() -> None:
        raise DocuMindError(
            status_code=403,
            code="TENANT_ACCESS_DENIED",
            message="Workspace access denied.",
            details={"workspace": "legal"},
        )

    client = TestClient(app)
    resp = client.get("/boom", headers={"X-Request-ID": "req_custom_123"})
    assert resp.status_code == 403
    assert resp.headers["X-Request-ID"] == "req_custom_123"
    assert resp.json() == {
        "error": {
            "code": "TENANT_ACCESS_DENIED",
            "message": "Workspace access denied.",
            "request_id": "req_custom_123",
            "details": {"workspace": "legal"},
        }
    }


def test_validation_error_serializes_exception_ctx() -> None:
    app: FastAPI = create_app()

    @app.get("/raw-validation-exc")
    async def raw_validation_exc() -> None:
        raise RequestValidationError(
            [
                {
                    "loc": ("query", "q"),
                    "msg": "Invalid query",
                    "type": "value_error",
                    "ctx": {"error": ValueError("non-json-exception")},
                }
            ]
        )

    client = TestClient(app)
    raw_resp = client.get("/raw-validation-exc")
    assert raw_resp.status_code == 422
    body = raw_resp.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"]["errors"][0]["ctx"]["error"] == "non-json-exception"
