"""Unit tests for DocumentVersion state machine and terminal rejection semantics."""

from __future__ import annotations

import pytest

from app.core.exceptions import DocuMindError
from app.documents.lifecycle import validate_version_transition


def test_allowed_and_blocked_version_transitions() -> None:
    validate_version_transition("UPLOADING", "QUARANTINED")
    validate_version_transition("QUARANTINED", "PROCESSING")
    validate_version_transition("PROCESSING", "DRAFT")
    validate_version_transition("DRAFT", "PUBLISHED")
    validate_version_transition("DRAFT", "IN_REVIEW")
    validate_version_transition("IN_REVIEW", "REJECTED")
    validate_version_transition("IN_REVIEW", "APPROVED")
    validate_version_transition("APPROVED", "PUBLISHED")
    validate_version_transition("PUBLISHED", "ARCHIVED")

    # Rejected is terminal (cannot return to DRAFT or IN_REVIEW or PUBLISHED)
    for forbidden in ("DRAFT", "IN_REVIEW", "APPROVED", "PUBLISHED"):
        with pytest.raises(DocuMindError) as exc:
            validate_version_transition("REJECTED", forbidden)
        assert exc.value.code == "INVALID_STATE_TRANSITION"

    # Cannot skip quarantine directly from UPLOADING to PUBLISHED
    with pytest.raises(DocuMindError):
        validate_version_transition("UPLOADING", "PUBLISHED")
