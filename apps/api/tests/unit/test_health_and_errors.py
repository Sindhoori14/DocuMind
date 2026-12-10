"""Unit tests for FastAPI core health endpoints, request IDs, and error envelopes."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.database import get_db_session
from app.core.exceptions import DocuMindError
from app.main import create_app


class _HealthySession:
    async def execute(self, _: object) -> None:
        return None


class _BrokenSession:
    async def execute(self, _: object) -> None:
        raise RuntimeError("connection refused")


def test_health_live_and_ready() -> None:
    app = create_app()

    async def _override_healthy() -> AsyncIterator[_HealthySession]:
        yield _HealthySession()

    app.dependency_overrides[get_db_session] = _override_healthy
    client = TestClient(app)

    live_resp = client.get("/health/live")
    assert live_resp.status_code == 200
    assert live_resp.json() == {"status": "ok"}
    assert live_resp.headers["X-Request-ID"].startswith("req_")

    ready_resp = client.get("/health/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json() == {"status": "ready"}


def test_health_ready_returns_503_when_db_unavailable() -> None:
    app = create_app()

    async def _override_broken() -> AsyncIterator[_BrokenSession]:
        yield _BrokenSession()

    app.dependency_overrides[get_db_session] = _override_broken
    client = TestClient(app)

    ready_resp = client.get("/health/ready")
    assert ready_resp.status_code == 503
    assert ready_resp.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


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
