"""Liveness and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get(
    "/health/live",
    summary="Liveness probe",
    description="Lightweight process liveness check returning HTTP 200 when the API process is up.",
)
async def liveness() -> dict[str, str]:
    """Process liveness check."""
    return {"status": "ok"}


@router.get(
    "/health/ready",
    summary="Readiness probe",
    description="Application readiness probe used to determine whether the API can serve traffic.",
)
async def readiness() -> dict[str, str]:
    """Application readiness probe."""
    return {"status": "ready"}
