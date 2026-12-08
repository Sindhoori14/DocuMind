-- DocuMind PostgreSQL 16 + pgvector (>= 0.8.0) bootstrap script

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS citext;

-- Enforce minimum pgvector 0.8.0 for iterative HNSW scans (ADR-006)
DO $$
DECLARE
  v_version TEXT;
  v_parts   INT[];
BEGIN
  SELECT extversion INTO v_version FROM pg_extension WHERE extname = 'vector';
  IF v_version IS NULL THEN
    RAISE EXCEPTION 'pgvector extension is not installed';
  END IF;
  v_parts := string_to_array(split_part(v_version, '-', 1), '.')::int[];
  IF (v_parts[1] < 0) OR (v_parts[1] = 0 AND v_parts[2] < 8) THEN
    RAISE EXCEPTION 'pgvector >= 0.8.0 is required; found %', v_version;
  END IF;
END
$$;

-- 1. Schema migrator role (owns tables, runs Alembic)
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'documind_migrator') THEN
    CREATE ROLE documind_migrator WITH LOGIN PASSWORD 'documind_migrator_dev' NOSUPERUSER NOCREATEDB NOCREATEROLE;
  END IF;
END
$$;

-- 2. Runtime partition & concurrent index ops role (ADR-006)
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'documind_index_ops') THEN
    CREATE ROLE documind_index_ops WITH LOGIN PASSWORD 'documind_index_ops_dev' NOSUPERUSER NOCREATEDB NOCREATEROLE;
  END IF;
END
$$;

-- 3. Restricted application runtime role (MUST NOT have BYPASSRLS - ADR-002)
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'documind_app') THEN
    CREATE ROLE documind_app WITH LOGIN PASSWORD 'documind_app_dev' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
  ELSE
    ALTER ROLE documind_app NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
  END IF;
END
$$;

GRANT ALL PRIVILEGES ON DATABASE documind TO documind_migrator;
GRANT USAGE, CREATE ON SCHEMA public TO documind_migrator;
GRANT USAGE ON SCHEMA public TO documind_app;
GRANT USAGE, CREATE ON SCHEMA public TO documind_index_ops;

ALTER DEFAULT PRIVILEGES FOR ROLE documind_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO documind_app;
ALTER DEFAULT PRIVILEGES FOR ROLE documind_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO documind_app;
