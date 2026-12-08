"""Smoke verification script for DocuMind local Docker services."""

from __future__ import annotations

import asyncio
import os
import sys


async def verify_postgres() -> None:
    import asyncpg

    url = os.getenv("DATABASE_URL", "postgresql://documind_app:documind_app_dev@localhost:5432/documind")
    url = url.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(url)
    try:
        ext_ver = await conn.fetchval("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        bypass = await conn.fetchval("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'documind_app'")
        assert ext_ver is not None, "pgvector extension missing"
        major, minor = (int(x) for x in ext_ver.split(".")[:2])
        assert (major, minor) >= (0, 8), f"pgvector >= 0.8.0 required, got {ext_ver}"
        assert bypass is False, "documind_app must not have BYPASSRLS"
        print(f"[OK] PostgreSQL + pgvector={ext_ver}, documind_app NOBYPASSRLS={not bypass}")
    finally:
        await conn.close()


def verify_redis() -> None:
    import redis

    client = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    assert client.ping() is True
    print("[OK] Redis PING succeeded")


def verify_minio() -> None:
    import boto3
    from botocore.client import Config

    s3 = boto3.client(
        "s3",
        endpoint_url=os.getenv("S3_ENDPOINT_URL", "http://localhost:9000"),
        aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID", "documind_minio"),
        aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY", "documind_minio_secret"),
        config=Config(signature_version="s3v4"),
    )
    bucket = os.getenv("S3_BUCKET_NAME", "documind-storage")
    s3.head_bucket(Bucket=bucket)
    print(f"[OK] MinIO bucket '{bucket}' reachable")


async def main() -> int:
    await verify_postgres()
    verify_redis()
    verify_minio()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
