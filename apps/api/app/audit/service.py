"""Audit log writer enforcing zero raw PII storage."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog

_FORBIDDEN_PII_KEYS = frozenset({"email", "password", "password_hash", "full_name", "token"})


def sanitize_audit_details(details: dict[str, Any] | None) -> dict[str, Any]:
    """Strip raw PII keys from audit payload dictionaries."""
    if not details:
        return {}
    return {k: v for k, v in details.items() if k.lower() not in _FORBIDDEN_PII_KEYS}


async def record_audit_event(
    session: AsyncSession,
    *,
    organization_id: UUID,
    actor_id: UUID | None,
    action: str,
    resource_type: str | None = None,
    resource_id: UUID | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an immutable audit log entry inside the active transaction."""
    entry = AuditLog(
        organization_id=organization_id,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address=ip_address,
        user_agent=user_agent[:512] if user_agent else None,
        details=sanitize_audit_details(details),
    )
    session.add(entry)
    await session.flush()
    return entry
