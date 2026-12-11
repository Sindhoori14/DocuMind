"""Celery queue topology and task routing for ingestion workers (ADR-008)."""

from __future__ import annotations

from celery import Celery

DEFAULT_QUEUE = "default"
INGESTION_FAST_QUEUE = "ingestion_fast"
INGESTION_HEAVY_QUEUE = "ingestion_heavy"
HEAVY_FILE_THRESHOLD_BYTES = 5 * 1024 * 1024

TASK_ROUTES: dict[str, dict[str, str]] = {
    "documind.ingestion.process_fast": {"queue": INGESTION_FAST_QUEUE},
    "documind.ingestion.process_heavy": {"queue": INGESTION_HEAVY_QUEUE},
    "documind.outbox.*": {"queue": DEFAULT_QUEUE},
}


def configure_ingestion_queues(app: Celery) -> None:
    """Apply deterministic queue routing and reliability options to the Celery app."""
    app.conf.update(
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_default_queue=DEFAULT_QUEUE,
        task_routes=TASK_ROUTES,
    )


def select_queue_for_doc(*, doc_type: str, file_size_bytes: int) -> str:
    """Route PDFs and large uploads to ingestion_heavy; smaller text/office files to fast."""
    if doc_type == "pdf" or file_size_bytes >= HEAVY_FILE_THRESHOLD_BYTES:
        return INGESTION_HEAVY_QUEUE
    return INGESTION_FAST_QUEUE
