"""Crash-safe transactional outbox claiming, consumer dedup, retries, and pruning (ADR-008)."""

from __future__ import annotations

import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy import CursorResult, delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import ExternalDelivery, OutboxEvent, ProcessedEvent
from app.core.exceptions import DocuMindError
from app.core.models import uuid7


async def enqueue_outbox_event(
    session: AsyncSession,
    *,
    organization_id: UUID,
    aggregate_type: str,
    aggregate_id: UUID,
    event_type: str,
    payload: dict[str, Any],
    idempotency_key: str | None = None,
    max_attempts: int = 10,
) -> OutboxEvent:
    """Persist an outbox event inside the caller's active business transaction."""
    event = OutboxEvent(
        organization_id=organization_id,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        event_type=event_type,
        payload=payload,
        idempotency_key=idempotency_key or f"{event_type}:{aggregate_id}:{uuid7()}",
        status="pending",
        max_attempts=max_attempts,
        next_attempt_at=datetime.now(UTC),
    )
    session.add(event)
    await session.flush()
    return event


def compute_backoff_seconds(attempts: int) -> int:
    """Compute bounded exponential backoff with jitter."""
    base = min(3600, 5 * (2 ** max(0, attempts)))
    jitter = random.randint(0, max(1, base // 5))
    return int(base + jitter)


async def claim_outbox_batch(
    session: AsyncSession,
    *,
    worker_id: str,
    limit: int = 100,
    lease_seconds: int = 60,
) -> list[OutboxEvent]:
    """Atomically claim pending or lease-expired outbox events."""
    now = datetime.now(UTC)
    lease_until = now + timedelta(seconds=lease_seconds)

    dialect_name = session.bind.dialect.name if session.bind is not None else ""
    if dialect_name == "postgresql":
        rows: list[UUID] = list(
            (
                await session.execute(
                    text(
                        """
                    WITH cte AS (
                      SELECT id
                      FROM outbox_events
                      WHERE (status = 'pending' AND next_attempt_at <= :now)
                         OR (status = 'claimed' AND locked_until < :now)
                      ORDER BY created_at ASC
                      LIMIT :limit
                      FOR UPDATE SKIP LOCKED
                    )
                    UPDATE outbox_events o
                    SET status = 'claimed',
                        locked_by = :worker_id,
                        locked_until = :lease_until
                    FROM cte
                    WHERE o.id = cte.id
                    RETURNING o.id
                    """
                    ),
                    {
                        "now": now,
                        "limit": limit,
                        "worker_id": worker_id,
                        "lease_until": lease_until,
                    },
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return []
        claimed = (
            await session.execute(
                select(OutboxEvent).where(OutboxEvent.id.in_(rows)).order_by(OutboxEvent.created_at)
            )
        ).scalars().all()
        return list(claimed)

    # Portable fallback for SQLite unit tests
    candidates = (
        await session.execute(
            select(OutboxEvent)
            .where(
                ((OutboxEvent.status == "pending") & (OutboxEvent.next_attempt_at <= now))
                | ((OutboxEvent.status == "claimed") & (OutboxEvent.locked_until < now))
            )
            .order_by(OutboxEvent.created_at.asc())
            .limit(limit)
        )
    ).scalars().all()
    for ev in candidates:
        ev.status = "claimed"
        ev.locked_by = worker_id
        ev.locked_until = lease_until
    await session.flush()
    return list(candidates)


async def mark_outbox_published(session: AsyncSession, event: OutboxEvent) -> None:
    """Mark an outbox event published after broker acknowledgement."""
    event.status = "published"
    event.published_at = datetime.now(UTC)
    event.locked_by = None
    event.locked_until = None
    await session.flush()


async def mark_outbox_retry_or_dead_letter(
    session: AsyncSession,
    event: OutboxEvent,
    *,
    error_message: str,
) -> None:
    """Increment retry attempts with backoff or transition to dead_letter."""
    event.attempts += 1
    event.last_error = error_message[:2000]
    event.locked_by = None
    event.locked_until = None
    if event.attempts >= event.max_attempts:
        event.status = "dead_letter"
    else:
        event.status = "pending"
        event.next_attempt_at = datetime.now(UTC) + timedelta(
            seconds=compute_backoff_seconds(event.attempts)
        )
    await session.flush()


async def replay_dead_letter_event(
    session: AsyncSession,
    *,
    organization_id: UUID,
    event_id: UUID,
) -> OutboxEvent:
    """Reset a dead_letter event back to pending for relay pickup."""
    event = (
        await session.execute(
            select(OutboxEvent).where(
                OutboxEvent.id == event_id,
                OutboxEvent.organization_id == organization_id,
            )
        )
    ).scalar_one_or_none()
    if event is None:
        raise DocuMindError(
            status_code=404,
            code="OUTBOX_EVENT_NOT_FOUND",
            message="Outbox event not found.",
        )
    if event.status != "dead_letter":
        raise DocuMindError(
            status_code=409,
            code="OUTBOX_EVENT_NOT_DEAD_LETTER",
            message="Only dead-letter events can be replayed.",
        )
    event.status = "pending"
    event.attempts = 0
    event.last_error = None
    event.next_attempt_at = datetime.now(UTC)
    await session.flush()
    return event


async def consume_event_idempotently(
    session: AsyncSession,
    *,
    consumer_name: str,
    event_id: UUID,
    handler: Callable[[], Awaitable[None]],
) -> bool:
    """Execute handler once per (consumer_name, event_id) inside active DB transaction."""
    dialect_name = session.bind.dialect.name if session.bind is not None else ""
    if dialect_name == "postgresql":
        inserted = (
            await session.execute(
                pg_insert(ProcessedEvent)
                .values(consumer_name=consumer_name, event_id=event_id)
                .on_conflict_do_nothing(index_elements=["consumer_name", "event_id"])
                .returning(ProcessedEvent.event_id)
            )
        ).scalar_one_or_none()
        if inserted is None:
            return False
    else:
        existing = (
            await session.execute(
                select(ProcessedEvent).where(
                    ProcessedEvent.consumer_name == consumer_name,
                    ProcessedEvent.event_id == event_id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return False
        session.add(ProcessedEvent(consumer_name=consumer_name, event_id=event_id))
        await session.flush()

    await handler()
    return True


async def create_external_delivery(
    session: AsyncSession,
    *,
    outbox_event: OutboxEvent,
    channel: str,
    destination_id: UUID,
) -> ExternalDelivery:
    """Create durable delivery tracking record anchored to source_outbox_event_id."""
    delivery = ExternalDelivery(
        organization_id=outbox_event.organization_id,
        outbox_event_id=outbox_event.id,
        source_outbox_event_id=outbox_event.id,
        event_type=outbox_event.event_type,
        channel=channel,
        destination_id=destination_id,
        status="pending",
    )
    session.add(delivery)
    await session.flush()
    return delivery


async def purge_published_outbox_events(
    session: AsyncSession,
    *,
    older_than_days: int = 14,
) -> int:
    """Prune published outbox events while preserving external_deliveries audit evidence."""
    cutoff = datetime.now(UTC) - timedelta(days=older_than_days)

    dialect_name = session.bind.dialect.name if session.bind is not None else ""
    if dialect_name != "postgresql":
        # Emulate PostgreSQL ON DELETE SET NULL (outbox_event_id) in SQLite unit tests
        old_ids = (
            await session.execute(
                select(OutboxEvent.id).where(
                    OutboxEvent.status == "published",
                    OutboxEvent.published_at < cutoff,
                )
            )
        ).scalars().all()
        if old_ids:
            deliveries = (
                await session.execute(
                    select(ExternalDelivery).where(ExternalDelivery.outbox_event_id.in_(old_ids))
                )
            ).scalars().all()
            for deliv in deliveries:
                deliv.outbox_event_id = None
            await session.flush()

    result = cast(
        CursorResult[Any],
        await session.execute(
            delete(OutboxEvent).where(
                OutboxEvent.status == "published",
                OutboxEvent.published_at < cutoff,
            )
        ),
    )
    return int(result.rowcount or 0)
