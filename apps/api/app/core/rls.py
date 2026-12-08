"""PostgreSQL RLS policy builders, partition safeguards, and HNSW expression helpers."""

from __future__ import annotations

import re

_IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_ALLOWED_OPS_CLASSES = {
    "vector_cosine_ops": "<=>",
    "vector_l2_ops": "<->",
    "vector_ip_ops": "<#>",
}


def validate_identifier(name: str) -> str:
    """Ensure SQL identifiers are safe lowercase snake_case names."""
    if not _IDENT_RE.match(name):
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return name


def tenant_rls_statements(table_name: str, *, schema: str = "public") -> list[str]:
    """Return DDL statements enabling fail-closed RLS on a tenant table or partition."""
    tbl = validate_identifier(table_name)
    sch = validate_identifier(schema)
    fq_table = f"{sch}.{tbl}"
    return [
        f"ALTER TABLE {fq_table} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {fq_table} FORCE ROW LEVEL SECURITY",
        f"DROP POLICY IF EXISTS tenant_isolation_policy ON {fq_table}",
        (
            f"CREATE POLICY tenant_isolation_policy ON {fq_table} "
            "USING (organization_id = "
            "NULLIF(current_setting('app.current_org_id', true), '')::uuid) "
            "WITH CHECK (organization_id = "
            "NULLIF(current_setting('app.current_org_id', true), '')::uuid)"
        ),
    ]


def partition_rls_statements(partition_name: str, *, schema: str = "public") -> list[str]:
    """Enforce identical RLS on a vector partition so direct partition access cannot bypass RLS."""
    return tenant_rls_statements(partition_name, schema=schema)


def hnsw_index_expression(dimensions: int, ops_class: str = "vector_cosine_ops") -> tuple[str, str]:
    """Return the exact HNSW index expression and matching query distance operator (ADR-006)."""
    if dimensions <= 0 or dimensions > 16000:
        raise ValueError(f"Unsupported embedding dimensions: {dimensions}")
    if ops_class not in _ALLOWED_OPS_CLASSES:
        raise ValueError(f"Unsupported pgvector ops class: {ops_class}")
    expr = f"(embedding::vector({dimensions}))"
    operator = _ALLOWED_OPS_CLASSES[ops_class]
    return expr, operator


def pgvector_min_version_sql(min_major: int = 0, min_minor: int = 8) -> str:
    """SQL guard verifying pgvector >= 0.8.0 for iterative HNSW scans."""
    return f"""
DO $$
DECLARE
  v_version TEXT;
  v_parts   INT[];
BEGIN
  SELECT extversion INTO v_version FROM pg_extension WHERE extname = 'vector';
  IF v_version IS NULL THEN
    RAISE EXCEPTION 'pgvector extension is required';
  END IF;
  v_parts := string_to_array(split_part(v_version, '-', 1), '.')::int[];
  IF (v_parts[1] < {min_major}) OR (v_parts[1] = {min_major} AND v_parts[2] < {min_minor}) THEN
    RAISE EXCEPTION 'pgvector >= %.% required; found %', {min_major}, {min_minor}, v_version;
  END IF;
END
$$;
""".strip()
