"""Authoritative document version state machine and immutability rules (ADR-003)."""

from __future__ import annotations

from app.core.exceptions import DocuMindError

DOCUMENT_VERSION_STATES: frozenset[str] = frozenset(
    {
        "UPLOADING",
        "QUARANTINED",
        "PROCESSING",
        "FAILED",
        "DRAFT",
        "IN_REVIEW",
        "REJECTED",
        "APPROVED",
        "PUBLISHED",
        "ARCHIVED",
    }
)

FINALIZED_IMMUTABLE_STATES: frozenset[str] = frozenset(
    {"DRAFT", "IN_REVIEW", "REJECTED", "APPROVED", "PUBLISHED", "ARCHIVED"}
)

ALLOWED_VERSION_TRANSITIONS: dict[str, frozenset[str]] = {
    "UPLOADING": frozenset({"QUARANTINED", "FAILED"}),
    "QUARANTINED": frozenset({"PROCESSING", "FAILED"}),
    "PROCESSING": frozenset({"DRAFT", "FAILED"}),
    "FAILED": frozenset({"PROCESSING"}),
    "DRAFT": frozenset({"IN_REVIEW", "PUBLISHED", "ARCHIVED"}),
    "IN_REVIEW": frozenset({"APPROVED", "REJECTED"}),
    "REJECTED": frozenset(),
    "APPROVED": frozenset({"PUBLISHED", "ARCHIVED"}),
    "PUBLISHED": frozenset({"ARCHIVED"}),
    "ARCHIVED": frozenset(),
}


def validate_version_transition(current_state: str, next_state: str) -> None:
    """Enforce allowed lifecycle transitions per DocuMind v2.4 ADR-003."""
    if current_state not in DOCUMENT_VERSION_STATES or next_state not in DOCUMENT_VERSION_STATES:
        raise DocuMindError(
            status_code=400,
            code="INVALID_LIFECYCLE_STATE",
            message=f"Unknown document version state transition: {current_state} -> {next_state}",
        )
    allowed = ALLOWED_VERSION_TRANSITIONS.get(current_state, frozenset())
    if next_state not in allowed:
        raise DocuMindError(
            status_code=409,
            code="INVALID_STATE_TRANSITION",
            message=f"Transition {current_state} -> {next_state} is not permitted.",
        )
