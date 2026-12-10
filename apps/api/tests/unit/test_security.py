"""Unit tests for password verification edge cases."""

from __future__ import annotations

from app.core.security import hash_password, verify_password


def test_verify_password_handles_malformed_hash_safely() -> None:
    assert verify_password("EnterprisePass!2026", "not-an-argon2-hash") is False
    valid = hash_password("EnterprisePass!2026")
    assert verify_password("EnterprisePass!2026", valid) is True
