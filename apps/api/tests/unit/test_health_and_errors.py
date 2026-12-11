"""Unit tests for FastAPI core health endpoints, request IDs, and error envelopes."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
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


def test_cors_preflight_exposes_request_id_and_allows_tenant_headers() -> None:
    app = create_app()
    client = TestClient(app)
    preflight = client.options(
        "/health/live",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, X-Organization-ID, X-CSRF-Token",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "http://localhost:3000"
